"""ln_tests.py: the keeper's software against real Lightning nodes (LND), on regtest.

    sh proto/ln.sh start             # three LND nodes and a bitcoind of their own, on a private regtest chain
    python3 proto/ln_tests.py        # every test below, against those nodes
    python3 proto/ln_tests.py --plumbing
                                     # no node needed: how lnd_node.py reads LND's replies, checked
                                     # against replies shaped as LND's API files describe them

driver_tests.py runs the keeper's software (driver.py) against a stand-in for Lightning built from
the specifications (lightning.py). This file runs the same software against LND, with Bitcoin Core
as the chain and the watcher as the judge. It is milestone M4 in docs/ROADMAP.md: the same verdicts
with real payments, and the timing rule with numbers behind it.

Three nodes: keeper, alice and bob. Alice and bob each open a channel to the keeper, with money on
both sides, so each can pay the keeper and the keeper can pay each. Regtest coins only, made by the
regtest node itself. Each test starts a keeper of its own, with keys no earlier run used.
"""
import base64
import os
import sys
import time
from dataclasses import replace

from btc import Key, p2wsh, sha256, single_key_script
from driver import Coins, Driver, consent_message, invoice_details, request_message, spec_details
from keeper import DEAD, DORMANT, LIVE, PAYING, Keeper, Refused
from lightning import FAILED, IN_FLIGHT, SUCCEEDED, LightningError
from lnd_node import LndInvoice, LndNode
from receipts import OPEN, PAID_EARLIER, SETTLED, build_demand, invoice_text
from watcher import Watcher

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
WINDOW = 144  # blocks. An ordinary invoice may ask for a wait far longer than the stand-in's 18
FACTS = []  # what was measured, in words: printed at the end


def wait_for(what: str, check, seconds: float = 90):
    """Ask `check` until it gives something true, and return that. Fail after `seconds`."""
    deadline = time.time() + seconds
    while True:
        got = check()
        if got:
            return got
        if time.time() > deadline:
            raise AssertionError(f"waited {seconds} seconds for {what}")
        time.sleep(0.25)


def synced():
    """Every LND node has seen every block that the chain has."""
    tip = CHAIN.rpc("getblockcount")
    wait_for(f"the LND nodes to reach block {tip}",
             lambda: all(i.get("synced_to_chain") and int(i.get("block_height") or 0) >= tip
                         for i in (n.info() for n in NODES)))


def mine(n: int):
    CHAIN.mine(n)
    synced()


def over(node: LndNode, payment_hash: bytes, seconds: float = 60):
    """Wait until this node's payment for a hash is over, and return it."""
    def done():
        p = node.payment(payment_hash)
        return p if p is not None and p.state != IN_FLIGHT else None
    return wait_for(f"{node.name}'s payment to be over", done, seconds)


def signed(key, verb, note, details):
    return key.sign_msg(request_message(verb, note.hash(), details))


def channel(payer: LndNode, payee: LndNode, size: int = 2_000_000, push: int = 1_000_000) -> str:
    """A channel from payer to payee, with money on both sides. Opened if there is none."""
    def active():
        return any(c.get("remote_pubkey") == payee.pubkey and c.get("active") for c in payer.channels())
    if active():
        return "was there"
    if payer.onchain_balance() < size + 100_000:
        CHAIN.wallet.named("sendtoaddress", address=payer.new_address(), amount="0.05000000", fee_rate=5)
        mine(6)
        wait_for(f"{payer.name}'s wallet to see its coins", lambda: payer.onchain_balance() >= size + 100_000)
    if payee.pubkey not in payer.peers():
        payer.connect(payee)
    payer.open_channel(payee, size, push)
    mine(6)
    wait_for(f"the channel from {payer.name} to {payee.name} to be active", active)
    return "opened"


def balanced() -> str:
    """Money on both sides of each channel before the tests, whatever earlier runs moved. Deposits move money from
    alice to the keeper, and payments to bob move it from the keeper to bob, so after a few runs one side cannot pay.
    The side with more pays the other an ordinary invoice, outside any keeper's books, until both are near half."""
    moved = []
    for payer in (ALICE, BOB):
        ch = next(c for c in KEEPER.channels() if c.get("remote_pubkey") == payer.pubkey and c.get("active"))
        move = (int(ch.get("local_balance") or 0) - int(ch.get("remote_balance") or 0)) // 2
        if abs(move) < 100_000:
            continue
        frm, to = (KEEPER, payer) if move > 0 else (payer, KEEPER)
        inv = to.invoice(abs(move), secret=sha256(f"{to.name} balanced {time.time_ns()}".encode()))
        frm.pay(inv)
        assert over(frm, inv.payment_hash).state == SUCCEEDED, f"{frm.name} could not pay {to.name} {abs(move)} sats"
        moved.append(f"{frm.name} paid {to.name} {abs(move)} sats")
    return "money on both sides of each channel" + (": " + "; ".join(moved) if moved else "")


class World:
    """A keeper of its own, its software and books, in front of the keeper's LND node and the regtest chain."""

    def __init__(self, label: str, window: int = WINDOW, answer_margin: int = 3):
        self.tag = f"ln{time.time_ns() % 10 ** 12}-{label}"  # keys from names no earlier run used
        self.keeper_key = Key(self.tag + "-keeper")
        self.K = Keeper(self.keeper_key, window, 1500)
        ks = single_key_script(self.keeper_key.pub)
        coins = Coins(self.keeper_key, [CHAIN.faucet(p2wsh(ks), 1_000_000) for _ in range(3)])
        CHAIN.mine(window)  # rule D9: the keeper's coins are buried deeper than any reorg it is built for
        synced()
        self.D = Driver(self.K, KEEPER, CHAIN, coins, answer_margin)
        self.purse = Key(self.tag + "-purse")
        self.purse_script = single_key_script(self.purse.pub)
        self.bulletin = {}
        self.n = 0

    def tick(self):
        """The keeper is awake: after anything happens, its software looks again, until no block is added."""
        seen = None
        while seen != CHAIN.height:
            synced()
            seen = CHAIN.height
            self.D.step()
        broke = [line for line in self.D.log if "broke" in line]
        assert not broke, broke

    def blocks(self, n: int = 1):
        for _ in range(n):
            CHAIN.mine(1)
            self.tick()

    def user(self, name: str) -> Key:
        self.n += 1
        return Key(f"{self.tag}-{name}-{self.n}")

    def live_note(self, amount: int = 50_000):
        """A deposit that alice's node pays for. Returns (note, signature, key, release secret, activation secret)."""
        key = self.user("alice")
        s = sha256(b"release" + key.pub)
        n, sig, inv = self.D.deposit(key.pub, amount, sha256(s), f"note-{self.n}")
        ALICE.pay(inv)
        p = over(ALICE, inv.payment_hash)
        assert p.state == SUCCEEDED and sha256(p.secret) == n.activate, p
        self.tick()
        assert self.K.recs[n.hash()].state == LIVE
        return n, sig, key, s, p.secret

    def demand(self, n, sig, tag_secret):
        coin = CHAIN.faucet(p2wsh(self.purse_script), 100_000)
        tx = build_demand(n, tag_secret, coin, self.purse, self.purse_script, p2wsh(self.purse_script))
        res = CHAIN.submit(tx)
        assert res.ok, res
        self.bulletin[tx.txid] = (n, sig)
        return tx

    def verdict(self, demand_tx) -> str:
        rows = [r for r in Watcher(CHAIN, self.bulletin).scan() if r["demand_txid"] == demand_tx.txid]
        assert len(rows) == 1, rows
        return rows[0]["outcome"]

    def paid_to(self, n) -> int:
        """Sats that the chain holds at this note's address."""
        return sum(value for _txid, _vout, value, _height in CHAIN.outputs_to(n.pay_spk()))

    def answered(self, demand_tx) -> str:
        """Let blocks pass until this demand has an answer, and return the verdict. The keeper's software pays a note
        with a transaction of its own and points at it once it is buried (rules D7 and K7)."""
        for _ in range(self.D.reorg_depth + 2):
            if CHAIN.spender(demand_tx.txid, 0) is not None:
                break
            self.blocks(1)
        assert CHAIN.spender(demand_tx.txid, 0) is not None, "no answer in time"
        return self.verdict(demand_tx)


# ------------------------------------------------------------------ the tests


def a_deposit_is_paid_over_lightning():
    """Rule D1. The keeper's invoice states the note's amount, names the note, and its secret is the note's
    activation secret. Alice's node pays it, and so comes to hold that secret. Only then is the note owed."""
    W = World("deposit")
    key = W.user("alice")
    n, sig, inv = W.D.deposit(key.pub, 50_000, sha256(sha256(b"r" + key.pub)), "deposit")
    assert (inv.amount, inv.payment_hash, inv.description, inv.payee) == (50_000, n.activate, invoice_text(n), KEEPER.pubkey)
    W.tick()
    assert W.K.recs[n.hash()].state == DORMANT, "nothing has been paid"
    ALICE.pay(inv)
    p = over(ALICE, inv.payment_hash)
    assert p.state == SUCCEEDED and sha256(p.secret) == n.activate, p
    W.tick()
    assert W.K.recs[n.hash()].state == LIVE and W.D.activation_secret(n.hash()) == p.secret and W.K.audit() == []
    FACTS.append(f"the keeper's deposit invoice, made with LND's own default, asks for {inv.final_wait} blocks at the last hop")


def a_withdrawal_over_lightning_ends_the_note():
    """Rules D2 to D4. The keeper pays alice's invoice for exactly the note. LND hands the keeper the secret that
    ends the note. A demand made afterwards is answered with that secret."""
    W = World("withdraw")
    n, sig, key, s, k = W.live_note()
    inv = ALICE.invoice(n.amount, secret=s, final_wait=40)
    sent_at = CHAIN.height
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    p = over(KEEPER, n.release)
    assert p.state == SUCCEEDED and p.secret == s, p
    W.tick()
    assert W.K.recs[n.hash()].state == DEAD
    d = W.demand(n, sig, k)
    W.tick()
    assert W.verdict(d) == SETTLED and W.K.audit() == []
    FACTS.append(f"a payment for an invoice that asks for {inv.final_wait} blocks was locked until block {p.expiry}: "
                 f"{p.expiry - sent_at} blocks after the height it was sent at")


def an_invoice_whose_text_says_otherwise_is_not_paid():
    """Rule D11 (hole 27), on LND itself. The keeper's rules and the owner's signature look at an invoice's fields,
    and LND pays its text. A stranger who has seen alice's signed request puts the text of an invoice of its own under
    the fields alice signed. The keeper's node reads the text and sends nothing, and alice's note is owed as before.
    Her own invoice, under the same request, is then paid."""
    W = World("text")
    n, sig, key, s, k = W.live_note(20_000)
    inv = ALICE.invoice(n.amount, secret=s, final_wait=40)
    request = signed(key, "withdraw", n, invoice_details(inv))
    theirs = BOB.invoice(n.amount, secret=sha256(W.tag.encode() + b" a stranger's secret"), final_wait=40)
    try:
        W.D.withdraw(n.hash(), replace(inv, payment_request=theirs.payment_request), request)
        raise AssertionError("the keeper's node was asked to pay an invoice whose text says something else")
    except Refused as why:
        assert "rule D11" in str(why), why
    assert KEEPER.payment(theirs.payment_hash) is None and BOB.invoice_state(theirs.payment_hash) == "OPEN", \
        "nothing went out"
    W.tick()
    assert W.K.recs[n.hash()].state == LIVE and W.D.flights == {}, "the note is owed as before"
    W.D.withdraw(n.hash(), inv, request)
    p = over(KEEPER, n.release)
    assert p.state == SUCCEEDED and p.secret == s, p
    W.tick()
    assert W.K.recs[n.hash()].state == DEAD and W.K.audit() == []


def rule_d11_taken_out():
    """The mutant of rule D11, on LND. With the keeper's node no longer reading an invoice's text, the test above must
    fail, because LND pays the stranger's invoice: hole 27 on LND itself, not only in its API files."""
    says, LndNode._says = LndNode._says, lambda self, inv: None
    try:
        an_invoice_whose_text_says_otherwise_is_not_paid()
        failed = "it passed"
    except AssertionError as why:
        failed = str(why)
    finally:
        LndNode._says = says
    assert "says something else" in failed, f"with rule D11 taken out, its test did not fail for that reason: {failed}"
    sent = KEEPER.rest.call("GET", "/v1/payments", params={"include_incomplete": "true", "max_payments": 1_000_000})
    h = bytes.fromhex(sent["payments"][-1]["payment_hash"])  # the keeper's node's latest payment: oldest first
    p = over(KEEPER, h)
    assert p.state == SUCCEEDED and BOB.invoice_state(h) == "SETTLED", (p, BOB.invoice_state(h))
    FACTS.append(f"with rule D11 taken out, the keeper's node paid {p.amount} sats to a stranger's invoice put under "
                 f"the fields that a note's owner had signed for her own (hole 27)")


def a_payment_held_by_the_payee_while_a_demand_waits():
    """Rules K9 and D4. Bob's node holds the payment and decides later. Meanwhile alice demands the pay note, and
    the keeper waits. Then bob takes the payment, or refuses it, and the keeper answers either way in time."""
    for decides in ("takes it", "refuses it"):
        W = World("held")
        n, sig, key, s, k = W.live_note()
        secret = sha256(W.tag.encode() + b" bob's secret")
        inv = BOB.invoice(20_000, payment_hash=sha256(secret), final_wait=40)
        specs = [{"user": key.pub, "amount": 20_000, "release": sha256(b"pr" + key.pub), "payout": inv.payment_hash},
                 {"user": key.pub, "amount": n.amount - 20_000, "release": sha256(b"cr" + key.pub)}]
        (pay, pay_sig), (_change, _) = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
        W.D.tell(s)
        W.D.pay(pay.hash(), inv, signed(key, "pay", pay, invoice_details(inv)))
        wait_for("bob's node to hold the payment", lambda: BOB.held(inv.payment_hash))
        W.tick()
        assert W.K.recs[pay.hash()].state == PAYING
        d = W.demand(pay, pay_sig, s)
        W.tick()
        W.blocks(2)
        assert W.verdict(d) == OPEN and W.K.recs[pay.hash()].state == PAYING, "rule K9: the keeper waits"
        if decides == "takes it":
            assert BOB.settle(secret) == 20_000
            assert over(KEEPER, inv.payment_hash).state == SUCCEEDED
            W.tick()
            assert W.verdict(d) == SETTLED, decides
        else:
            BOB.cancel(inv.payment_hash)
            assert over(KEEPER, inv.payment_hash).state == FAILED
            W.tick()
            assert W.paid_to(pay) == pay.amount, "the payment failed, so the keeper pays alice on the chain"
            assert W.answered(d) == PAID_EARLIER, "and points at that payment once it is buried"
        assert W.K.audit() == []


def a_payee_that_never_decides():
    """The timing rule. Bob's node holds the payment and nobody decides. LND cancels a held invoice some blocks
    before its height by itself (invoices.holdexpirydelta). The keeper sees the payment fail, and pays alice on the
    chain inside its window."""
    W = World("silent")
    n, sig, key, s, k = W.live_note()
    secret = sha256(W.tag.encode() + b" bob's secret")
    inv = BOB.invoice(20_000, payment_hash=sha256(secret), final_wait=40)
    specs = [{"user": key.pub, "amount": 20_000, "release": sha256(b"pr" + key.pub), "payout": inv.payment_hash},
             {"user": key.pub, "amount": n.amount - 20_000, "release": sha256(b"cr" + key.pub)}]
    (pay, pay_sig), _ = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
    W.D.tell(s)
    sent_at = CHAIN.height
    W.D.pay(pay.hash(), inv, signed(key, "pay", pay, invoice_details(inv)))
    wait_for("bob's node to hold the payment", lambda: BOB.held(inv.payment_hash))
    locked_until = KEEPER.payment(inv.payment_hash).expiry
    d = W.demand(pay, pay_sig, s)
    demanded_at = CHAIN.get_tx(d.txid)[1]
    W.tick()
    failed_at = None
    while W.verdict(d) == OPEN:
        assert CHAIN.height < demanded_at + W.K.window, "the window ran out"
        W.blocks(1)
        if failed_at is None and KEEPER.payment(inv.payment_hash).state == FAILED:
            failed_at = CHAIN.height
    assert W.verdict(d) == PAID_EARLIER and failed_at is not None and W.paid_to(pay) == pay.amount and W.K.audit() == []
    answered_at = CHAIN.get_tx(CHAIN.spender(d.txid, 0)[0].txid)[1]
    paid_at = CHAIN.outputs_to(pay.pay_spk())[0][3]
    FACTS.append(f"a payment held by a payee nobody hears from: sent at block {sent_at}, locked until {locked_until}; "
                 f"the payee's node gave it up by block {failed_at}, {locked_until - failed_at} blocks before; the "
                 f"keeper paid on the chain in block {paid_at} and answered in block {answered_at}, "
                 f"{answered_at - demanded_at} blocks into a window of {W.K.window}")


def one_user_pays_another_on_a_real_node():
    """Rules K14, D6 and D10. The keeper's node drops the keeper's own invoice before the note that is to pay it is
    signed. A payment for that invoice from outside then fails at the keeper's node. The keeper pays it by opening
    its secret, and bob's note is owed."""
    W = World("inside")
    a, a_sig, a_key, a_s, a_k = W.live_note(100_000)
    bob = W.user("bob")
    b, b_sig, inv = W.D.deposit(bob.pub, 60_000, sha256(sha256(b"b" + bob.pub)), "bob's note")
    specs = [{"user": a_key.pub, "amount": 60_000, "release": sha256(b"p" + a_key.pub), "payout": inv.payment_hash,
              "consent": bob.sign_msg(consent_message(b.hash()))},
             {"user": a_key.pub, "amount": 40_000, "release": sha256(b"c" + a_key.pub)}]
    (p, p_sig), _ = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
    assert KEEPER.invoice_state(inv.payment_hash) == "CANCELED"
    try:
        ALICE.pay(inv)
        outside = over(ALICE, inv.payment_hash).state
    except LightningError as why:
        outside = f"refused: {why}"
    assert outside != SUCCEEDED, "a payment from outside must not reach a dropped invoice"
    W.tick()
    assert W.K.recs[b.hash()].state == DORMANT
    W.D.tell(a_s)
    W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
    k = W.D.proof_of_payment(p.hash())
    assert k is not None and sha256(k) == b.activate and W.K.recs[b.hash()].state == LIVE
    d = W.demand(b, b_sig, k)
    W.tick()
    assert W.paid_to(b) == b.amount and W.answered(d) == PAID_EARLIER and W.K.audit() == []
    FACTS.append(f"a payment from outside for an invoice the keeper had dropped: {outside}")


def what_an_ordinary_invoice_asks():
    """A number for the timing rule: the wait at the last hop that an LND invoice asks for when its maker says
    nothing. The keeper's window has to be well over it, or the keeper cannot pay such an invoice at all."""
    r = BOB.rest.call("POST", "/v1/invoices", {"value": 1_000, "memo": "an ordinary invoice"})
    inv = BOB.decode(r["payment_request"])
    FACTS.append(f"an LND invoice whose maker states no wait asks for {inv.final_wait} blocks at the last hop")


def lnd_refuses_too_short_a_wait():
    """A number for the timing rule: the shortest wait at the last hop that LND will put in an invoice. BOLT 11's
    default of 18 blocks, which the stand-in uses, is one LND will not make."""
    import re
    try:
        BOB.invoice(1_000, secret=sha256(b"too short a wait " + str(time.time_ns()).encode()), final_wait=18)
        raise AssertionError("LND made an invoice that asks for a wait of 18 blocks")
    except LightningError as why:
        m = re.search(r"CLTV delta of (\d+) must be greater than minimum of (\d+)", str(why))
        assert m, why
        FACTS.append(f"LND refuses an invoice that asks for {m.group(1)} blocks: the wait must be greater than {m.group(2)}")


def deposits_that_nobody_pays_cost_a_look_one_question():
    """Hole 42, on LND. Anybody may ask for a deposit and not pay. The keeper's software once asked its node about every
    such deposit, at every look, and LND answers with the list of all its invoices. It asks once for a look now."""
    W = World("unpaid")
    for i in range(40):
        W.D.deposit(Key(f"{W.tag}-{i}").pub, 1_000, sha256(f"{W.tag} {i}".encode()), "asked for, and never paid")
    asked, call = [], KEEPER.rest.call

    def counts(*args, **kwargs):
        asked.append(args[:2])
        return call(*args, **kwargs)

    KEEPER.rest.call = counts
    started = time.time()
    try:
        W.D._look_at_deposits()
    finally:
        KEEPER.rest.call = call
    took = time.time() - started
    for payment_hash in W.D.deposits:
        KEEPER.cancel(payment_hash)  # or the node's list of invoices grows with every run
    assert asked == [("GET", "/v1/invoices")], f"{len(asked)} requests to LND in one look"
    FACTS.append(f"with 40 deposits asked for and not paid, one look at them took 1 request to LND and {took:.2f} seconds")


def an_invoice_that_pays_by_other_hashes_is_not_paid():
    """An AMP invoice names a hash, and is paid by others that the payer derives: its payer learns no secret that opens
    the hash. A note made with such an invoice's hash as its release hash would be paid and leave the keeper with nothing.
    Reader A of the sixth review feared that LND pays it when it is handed the text. LND 0.21.8 refuses, unless it is told
    to pay by AMP, and the keeper's software never tells it to. This test is here for the next version."""
    W = World("amp")
    r = BOB.rest.call("POST", "/v1/invoices", {"value": 20_000, "memo": W.tag, "is_amp": True})
    inv = KEEPER.decode(r["payment_request"])
    key = W.user("alice")
    n, _sig, deposit = W.D.deposit(key.pub, 20_000, inv.payment_hash, "a note with bob's AMP invoice in it")
    ALICE.pay(deposit)
    assert over(ALICE, deposit.payment_hash).state == SUCCEEDED
    W.tick()
    try:
        W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
        raise AssertionError("the keeper's node paid an AMP invoice")
    except Refused as why:
        assert "AMP" in str(why), why
    assert W.K.recs[n.hash()].state == LIVE and KEEPER.payment(inv.payment_hash) is None and BOB.invoice_state(inv.payment_hash) == "OPEN"
    BOB.cancel(inv.payment_hash)


def a_hop_that_charges_is_not_paid():
    """Hole 53, on LND. The keeper's node once paid up to 100 sats of fee on top of every note, and whoever made the
    invoice may own the hop that takes it. Now it pays nothing on top. The only way from alice to bob is through the
    keeper, whose node charges for it, so alice's node plays the payer here: it finds no way that costs nothing."""
    inv = BOB.invoice(20_000, secret=sha256(f"through a hop {time.time_ns()}".encode()))
    ALICE.pay(inv)
    p = over(ALICE, inv.payment_hash)
    assert p.state == FAILED and "NO_ROUTE" in p.why, p
    ALICE.rest.first("POST", "/v2/router/send", {"payment_request": inv.payment_request, "timeout_seconds": 30, "fee_limit_sat": 100})
    p = over(ALICE, inv.payment_hash)
    paid = next(x for x in ALICE.rest.call("GET", "/v1/payments", params={"include_incomplete": "true", "reversed": "true", "max_payments": 5})
                ["payments"] if x["payment_hash"] == inv.payment_hash.hex())
    assert p.state == SUCCEEDED and int(paid["fee_msat"]) > 0, p
    FACTS.append(f"a payment of 20000 sats through one hop: no way that costs nothing, and {int(paid['fee_msat'])} thousandths of a sat with "
                 f"a fee allowed")


def lists_are_read_to_their_end():
    """Hole 52, on LND. Its lists come so many rows at a time, the oldest first. Read two rows at a time, they say what they
    say read a thousand at a time."""
    import lnd_node
    secrets = [sha256(f"page {i} {time.time_ns()}".encode()) for i in range(5)]
    invs = [BOB.invoice(1_000, secret=s) for s in secrets]
    for i, inv in enumerate(invs[:4]):
        KEEPER.pay(inv)
        assert over(KEEPER, inv.payment_hash).state == SUCCEEDED, i
    BOB.cancel(invs[4].payment_hash)
    hashes, requests = {i.payment_hash for i in invs}, {}
    usual = lnd_node.PAGE
    try:
        for size in (2, 1000):
            lnd_node.PAGE, asked, call = size, [], KEEPER.rest.call
            KEEPER.rest.call = lambda *a, **kw: (asked.append(a[:2]), call(*a, **kw))[1]
            try:
                got = KEEPER.payments(hashes - {invs[4].payment_hash})
            finally:
                KEEPER.rest.call = call
            assert {h: p.secret for h, p in got.items()} == {sha256(s): s for s in secrets[:4]}, size
            assert BOB.invoices_over(hashes) == {i.payment_hash: i is not invs[4] for i in invs}, size
            requests[size] = len(asked)
    finally:
        lnd_node.PAGE = usual
    assert requests[1000] == 1 and requests[2] >= 2, requests


TESTS = [a_deposit_is_paid_over_lightning, a_withdrawal_over_lightning_ends_the_note,
         an_invoice_whose_text_says_otherwise_is_not_paid,
         a_payment_held_by_the_payee_while_a_demand_waits, a_payee_that_never_decides,
         one_user_pays_another_on_a_real_node, what_an_ordinary_invoice_asks, lnd_refuses_too_short_a_wait,
         deposits_that_nobody_pays_cost_a_look_one_question, an_invoice_that_pays_by_other_hashes_is_not_paid,
         a_hop_that_charges_is_not_paid, lists_are_read_to_their_end]


# ------------------------------------------------------------------ without a node: the plumbing


def plumbing():
    """lnd_node.py's reading of LND's replies, against replies shaped as LND's API files describe them:
    64-bit numbers as text, bytes as base64, states by name. This checks this repository's own code. It
    says nothing about LND."""
    from lightning import LightningError as LE
    me = "02" + "11" * 32
    s = sha256(b"plumbing secret")
    h = sha256(s)

    class Fake:
        def __init__(self, replies):
            self.replies, self.asked = replies, []

        def call(self, method, path, body=None, params=None, timeout=60):
            self.asked.append((method, path, body, params))
            for (m, p), reply in self.replies.items():
                if m == method and path.startswith(p):
                    return self.page(reply, params) if params is not None else reply
            raise AssertionError(f"nothing planned for {method} {path}")

        def page(self, reply, params):
            """So many rows of a list after a place, or before its end: as lightning.proto describes LND's paging."""
            [(rows, all_of_it)] = reply.items()
            most = int(params.get("max_payments") or params.get("num_max_invoices"))
            after = len(all_of_it) - most if params.get("reversed") else int(params.get("index_offset", 0))
            page = all_of_it[max(0, after):][:most]
            return {rows: page, "first_index_offset": str(max(0, after) + 1), "last_index_offset": str(max(0, after) + len(page))}

        def first(self, method, path, body=None, timeout=60):
            return self.call(method, path, body)

    def node(replies, network="regtest"):
        x = LndNode.__new__(LndNode)
        x.name, x.rest = "fake", Fake({("GET", "/v1/getinfo"): {"identity_pubkey": me, "chains": [{"chain": "bitcoin", "network": network}]}, **replies})
        info = x.info()
        if {c["network"] for c in info["chains"]} != {"regtest"}:
            raise SystemExit("not regtest")
        x.pubkey, x.learned, x.added, x.sent_after = info["identity_pubkey"], {}, {}, {}
        return x

    decoded = {"destination": me, "payment_hash": h.hex(), "num_satoshis": "50000", "description": "receipt ab",
               "cltv_expiry": "40", "expiry": "86400", "timestamp": "1"}
    n = node({("POST", "/v1/invoices"): {"r_hash": base64.b64encode(h).decode(), "payment_request": "lnbcrt500u1fake",
                                         "add_index": "7"},
              ("GET", "/v1/payreq/"): decoded})
    inv = n.invoice(50_000, secret=s, description="receipt ab", final_wait=40)
    assert isinstance(inv, LndInvoice) and (inv.payee, inv.payment_hash, inv.amount, inv.final_wait) == (me, h, 50_000, 40)
    assert n.rest.asked[1][2]["r_preimage"] == base64.b64encode(s).decode() and n.added == {h: 7}, "the secret goes as base64"
    zero = node({("GET", "/v1/payreq/"): {**decoded, "num_satoshis": "0"}})
    assert zero.decode("lnbcrt1fake").amount is None, "an invoice of 0 states no amount"
    try:
        node({}, network="mainnet")
        raise AssertionError("a node on another network was taken")
    except SystemExit:
        pass
    inv_list = {"invoices": [{"r_hash": base64.b64encode(h).decode(), "state": "SETTLED", "amt_paid_sat": "50000"},
                             {"r_hash": base64.b64encode(sha256(b"x")).decode(), "state": "ACCEPTED"}]}
    m = node({("GET", "/v1/invoices"): inv_list})
    assert m.settled == {h: 50_000} and m.held(sha256(b"x")) and not m.held(h)
    assert m.invoice_state(h) == "SETTLED" and m.invoice_state(sha256(b"none")) is None
    ok_pay = {"payment_hash": h.hex(), "status": "SUCCEEDED", "payment_preimage": s.hex(), "value_sat": "50000",
              "htlcs": [{"route": {"total_time_lock": 143}}]}
    p = node({("GET", "/v1/payments"): {"payments": [{**ok_pay, "status": "FAILED", "payment_preimage": "00" * 32}, ok_pay]}})
    got = p.payment(h)
    assert (got.state, got.secret, got.amount, got.expiry) == (SUCCEEDED, s, 50_000, 143), "the latest payment counts"
    assert p.payment(sha256(b"never")) is None
    bad = node({("GET", "/v1/payments"): {"payments": [{**ok_pay, "payment_preimage": sha256(b"wrong").hex()}]}})
    try:
        bad.payment(h)
        raise AssertionError("a success with a secret that does not fit was taken")
    except LE:
        pass
    send = {"payment_hash": h.hex(), "status": "INITIATED"}
    none_yet = {("GET", "/v1/payments"): {"payments": []}}
    inflight = node({("POST", "/v2/router/send"): send, ("GET", "/v1/payreq/"): decoded, **none_yet})
    assert inflight.pay(inv, amount=50_000, longest_wait=142).state == IN_FLIGHT
    sent = inflight.rest.asked[-1][2]
    assert sent["cltv_limit"] == 142 and "amt" not in sent and sent["payment_request"] == inv.payment_request
    # Rule D3, and hole 53, found by reader B of the sixth review: the owner of an invoice may own a hop in front of its
    # node, and take whatever fee the keeper's node is allowed to pay, for every note.
    assert sent["fee_limit_sat"] == 0, "the keeper pays the note's amount and nothing on top"
    # Hole 52, found by the same reader. LND gives so many rows of a list at a time, the oldest first. Asked for a million
    # from the start, it leaves out the newest once there are more. The payment just sent then looked as if it had never
    # been sent, and the note was paid again.
    import lnd_node
    usual, lnd_node.PAGE = lnd_node.PAGE, 10
    try:
        secrets = [sha256(b"the secret of payment %d" % i) for i in range(35)]
        old = [{**ok_pay, "payment_hash": sha256(x).hex(), "payment_preimage": x.hex()} for x in secrets]
        x = node({("POST", "/v2/router/send"): send, ("GET", "/v1/payreq/"): decoded, ("GET", "/v1/payments"): {"payments": old}})
        x.pay(inv, amount=50_000, longest_wait=142)
        old.append({**ok_pay, "status": "IN_FLIGHT", "payment_preimage": ""})
        x.rest.asked.clear()
        assert getattr(x.payment(h), "state", "not there") == IN_FLIGHT and x.payment(sha256(b"never sent")) is None
        assert len(x.rest.asked) == 1 + 4, "one question for a payment it sent itself, and all the pages for one it knows nothing of"
        assert x.payment(sha256(secrets[17])).state == SUCCEEDED, "a payment from before is found as well"
        rows = [{"r_hash": base64.b64encode(sha256(b"invoice %d" % i)).decode(), "state": state}
                for i, state in enumerate(["OPEN"] * 12 + ["CANCELED"] * 12 + ["SETTLED"] * 12)]
        x = node({("GET", "/v1/invoices"): {"invoices": rows}})
        x.added = {sha256(b"invoice %d" % i): i + 1 for i in range(36)}
        asked = {sha256(b"invoice %d" % i) for i in (11, 12, 23, 24, 35)}
        assert x.invoices_over(asked) == {sha256(b"invoice 12"): False, sha256(b"invoice 23"): False,
                                          sha256(b"invoice 24"): True, sha256(b"invoice 35"): True}, "the open one is left out"
        assert [p["index_offset"] for _m, _path, _b, p in x.rest.asked if p] == [11, 21, 31], "from the first of them to the end"
    finally:
        lnd_node.PAGE = usual
    try:
        inflight.pay(inv, amount=49_999)
        raise AssertionError("a payment of another amount than the invoice's was sent")
    except LE:
        pass
    # Rule D11, found by reader B of the fifth review. LND pays what an invoice's text says (router.proto,
    # payment_request), and the keeper's rules and the owner's signature look at its fields. A stranger who saw one
    # signed request puts the text of its own invoice under the fields the owner signed: the keeper's node must not
    # pay it. Nor an invoice whose text asks for a part of a sat more than its fields say (lightning.proto, num_msat).
    for changed in ({"payment_hash": sha256(b"another").hex()}, {"destination": "02" + "22" * 32},
                    {"num_satoshis": "500000", "num_msat": "500000000"}, {"cltv_expiry": "41"}, {"num_msat": "50000500"}):
        x = node({("GET", "/v1/payreq/"): {**decoded, **changed}, ("POST", "/v2/router/send"): send, **none_yet})
        try:
            x.pay(inv, amount=50_000, longest_wait=142)
            raise AssertionError(f"an invoice whose text says {changed} was paid as one that says otherwise")
        except LE:
            pass
        assert not any(path == "/v2/router/send" for _m, path, _b, _p in x.rest.asked), "nothing goes to LND to pay"
    print("  ok  lnd_node.py reads LND's replies as LND's API files describe them (no node was used)")


if __name__ == "__main__":
    if sys.argv[1:] == ["--plumbing"]:
        plumbing()
        sys.exit(0)
    if sys.argv[1:]:
        sys.exit(__doc__)
    from node_chain import NodeChain
    # The LND nodes' own chain, as ln.sh keeps it (sh proto/ln.sh env), not the one run_all.sh --regtest wipes.
    os.environ.setdefault("BITCOIN_RPC_URL", "http://127.0.0.1:18453")
    os.environ.setdefault("BITCOIN_RPC_COOKIE", os.path.join(ROOT, ".node", "ln-data", "regtest", ".cookie"))
    plumbing()
    CHAIN = NodeChain.from_env()
    KEEPER, ALICE, BOB = LndNode("keeper"), LndNode("alice"), LndNode("bob")
    NODES = (KEEPER, ALICE, BOB)
    # LND counts itself synced only while the newest block is under 2 hours old, and does not finish starting
    # until it is synced (LND v0.21.8-beta: lnwallet/btcwallet/btcwallet.go, IsSynced; lnd.go, "Waiting for chain
    # backend to finish sync"). The chain may have stood still longer than that, so one block is mined first.
    CHAIN.mine(1)
    synced()
    for n in NODES:  # the nodes follow the chain this file talks to, not another regtest chain
        i = n.info()
        assert i["block_hash"] == CHAIN.rpc("getblockhash", int(i["block_height"])), f"LND {n.name} follows another chain"
    print(f"  ok  three LND nodes on regtest, at block {CHAIN.height}: " + ", ".join(
        f"{n.name} {n.info().get('version', '?').split()[0]}" for n in NODES))
    for payer in (ALICE, BOB):
        print(f"  ok  channel {payer.name} -> keeper: {channel(payer, KEEPER)}")
    print(f"  ok  {balanced()}")
    started = time.time()
    for t in TESTS:
        t()
        print(f"  ok  {t.__name__}")
    rule_d11_taken_out()
    print("  ok  rule D11 taken out: its test fails on LND, because the keeper's node pays the stranger's invoice")
    print("\nWhat was measured:")
    for fact in FACTS:
        print(f"  - {fact}")
    print(f"\n{len(TESTS)} tests passed against LND on regtest, in {time.time() - started:.0f} seconds")

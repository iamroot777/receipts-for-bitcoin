"""proposal.py: the third version of docs/TRANSFER.md, tried out without touching proto/.

The proposal is not built. This file is one reader's build of exactly what its section "What changes"
says, and nothing more:

  PKeeper   the keeper's books with the proposal's one rule
  PDriver   the keeper's software with the proposal's one rule
  drop_invoice   the one thing the proposal asks of the keeper's Lightning node; lightning.py has no such call

Where the text leaves a choice open, the choice made here is written next to the line that makes it.
World is the test world of proto/driver_tests.py, copied, because importing that file runs all its tests.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))

from typing import List, Optional  # noqa: E402

from btc import Key, p2wsh, sha256, single_key_script  # noqa: E402
from chain import Chain  # noqa: E402
from driver import Coins, Driver, invoice_details, invoice_problem, request_message, spec_details  # noqa: E402
from keeper import DEAD, DORMANT, LIVE, ON_CHAIN, PAYING, REISSUED, Keeper, Refused  # noqa: E402
from lightning import SUCCEEDED, Lightning  # noqa: E402
from receipts import build_default, build_demand  # noqa: E402
from watcher import Watcher  # noqa: E402


# ------------------------------------------------------------------ the books, with the proposal's one rule


class PKeeper(Keeper):
    """keeper.Keeper, and: a note may name an invoice of the keeper's own as its `payout`."""

    # Switches for the tests that take one condition out, to see that the attacker notices. All on: the proposal.
    need_asleep = True  # the invoice belongs to a deposit note that is still asleep and has not ended
    need_same_amount = True  # the two notes are for the same amount
    need_only_one = True  # no other note names that invoice
    need_live = True  # the secret is opened only while the pay note is live

    _inside_ok = frozenset()

    def own_deposit(self, payment_hash) -> Optional[bytes]:
        """The deposit note of this keeper whose invoice has this payment hash, or None."""
        for h, r in self.recs.items():
            if r.my_secret is not None and r.note.activate == payment_hash:
                return h
        return None

    def namers(self, payment_hash) -> List[bytes]:
        """Every note that names this hash as its `payout`."""
        return [h for h, r in self.recs.items() if r.note.payout == payment_hash]

    def inside_problem(self, payment_hash, amount, namer: Optional[bytes] = None) -> Optional[str]:
        """The three conditions "when the note is signed, and again when the secret is opened". None if they hold."""
        d = self.own_deposit(payment_hash)
        if d is None:
            return "that is not an invoice of this keeper's own"
        rec = self.recs[d]
        if self.need_asleep and rec.state != DORMANT:
            return f"the deposit note behind that invoice is {rec.state}, not asleep"
        if self.need_asleep and any(h in self.secrets for h in rec.note.settle_hashes()):
            return "the deposit note behind that invoice has ended"
        if self.need_same_amount and rec.note.amount != amount:
            return "the pay note and the deposit note are not for the same amount"
        if self.need_only_one and [h for h in self.namers(payment_hash) if h != namer]:
            return "another note names that invoice (rule K5)"
        return None

    def _check_unused(self, *hashes):
        # rule K5, opened for this one case: the hashes in _inside_ok were checked by inside_problem
        super()._check_unused(*[h for h in hashes if h not in self._inside_ok])

    def reissue(self, parent_hash, specs):
        ok = set()
        if isinstance(specs, list):
            for s in specs:
                p = s.get("payout") if isinstance(s, dict) else None
                if isinstance(p, bytes) and self.own_deposit(p) is not None:
                    bad = self.inside_problem(p, s.get("amount"))
                    if bad:
                        raise Refused(bad)
                    ok.add(p)
            # only as a `payout`: a release hash that is some deposit's `activate` stays refused (rule K5)
            ok -= {s.get("release") for s in specs if isinstance(s, dict)}
        self._inside_ok = frozenset(ok)
        try:
            return super().reissue(parent_hash, specs)
        finally:
            self._inside_ok = frozenset()

    def pay_inside(self, note_hash: bytes) -> bytes:
        """The keeper pays its own invoice by opening its secret. One event: the pay note ends, the deposit wakes."""
        rec = self._rec(note_hash)
        n = rec.note
        if n.payout is None:
            raise Refused("not a note made to pay an invoice")
        if self.need_live and rec.state != LIVE:
            raise Refused(f"this note is {rec.state}, not live")
        bad = self.inside_problem(n.payout, n.amount, namer=note_hash)
        if bad:
            raise Refused(bad)
        k = self.recs[self.own_deposit(n.payout)].my_secret
        self.learn(k)
        return k

    def deposit_collected(self, note_hash: bytes):
        # "Opening the secret is the payment. Nothing else is." Once a pay note names a deposit's invoice, the
        # books refuse to hear that the deposit was collected from outside. (A choice: the text does not say
        # what the books do here. The software's rule is what keeps an outside payment from arriving at all.)
        rec = self._rec(note_hash)
        if rec.my_secret is not None and self.namers(rec.note.activate):
            raise Refused("a pay note names this deposit's invoice; only paying that note opens its secret")
        super().deposit_collected(note_hash)

    def audit(self) -> List[str]:
        """Keeper.audit, with rule K5 as the proposal leaves it, and the proposal's own conditions."""
        bad = [line for line in super().audit() if "one hash is used by more than one note" not in line]
        claimed = {}
        for h, r in self.recs.items():
            for own in r.note.settle_hashes() + ([r.note.activate] if r.note.parent is None else []):
                claimed.setdefault(own, []).append(h)
        awake = (LIVE, PAYING, REISSUED, ON_CHAIN)
        for hsh, notes in claimed.items():
            if len(notes) == 1:
                continue
            d = self.own_deposit(hsh)
            if len(notes) != 2 or d not in notes or any(x != d and self.recs[x].note.payout != hsh for x in notes):
                bad.append("one hash is used by more than one note (rule K5)")
                continue
            p = next(x for x in notes if x != d)
            P, D = self.recs[p], self.recs[d]
            if P.note.amount != D.note.amount:
                bad.append("a pay note and the deposit note it pays are not for the same amount")
            if hsh in self.secrets and P.state in awake:
                bad.append(f"a deposit's secret is open and the pay note that names it is {P.state}: both could be paid")
            if hsh not in self.secrets and D.state in awake:
                bad.append(f"a deposit note is {D.state} and its secret was never opened")
        return bad


# ------------------------------------------------------------------ the software, with the proposal's one rule


def drop_invoice(node, payment_hash: bytes):
    """What the proposal's rule for the software asks of the keeper's Lightning node.

    "the keeper's Lightning node is told to drop that invoice, so that nobody can pay it from outside. If
    the node has already taken a payment for it, or holds one, the request is refused."

    lightning.py has no call for this. This is the plainest one that does what the sentence says. After
    it, a payment for that hash fails on arrival: "the payee knows no such invoice".
    """
    if payment_hash in node.settled:
        raise Refused("the keeper's node has already taken a payment for that invoice")
    if node.held(payment_hash):
        raise Refused("the keeper's node holds a payment for that invoice")
    node.invoices.pop(payment_hash, None)
    node.known.pop(payment_hash, None)


class PDriver(Driver):
    """driver.Driver, and: drop the keeper's own invoice before the books hear of a note that names it."""

    drop_first = True  # False: a keeper's software that forgets the proposal's rule, to show what the rule is for
    wait_for_demands = True  # rule D5's second half, "as for any invoice". False: to see whether an inside payment needs it

    def _own_invoice(self, payment_hash) -> bool:
        return isinstance(payment_hash, bytes) and (payment_hash in self.node.invoices
                                                    or self.K.own_deposit(payment_hash) is not None)

    def reissue(self, note_hash, specs, sig):
        self._asked_by_owner("reissue", note_hash, spec_details, specs, sig)  # rule D6, as built
        if self.drop_first:
            for s in specs:  # the proposal's rule, in the order it states: the node first, then the books
                if self._own_invoice(s.get("payout")):
                    drop_invoice(self.node, s["payout"])
                    self.log.append("dropped an invoice of the keeper's own, because a note is about to name it")
        return self.K.reissue(note_hash, specs)

    def pay(self, note_hash, inv, sig):
        """Pay the invoice this note was made for. If the invoice is the keeper's own, by opening its secret."""
        rec = self.K.recs.get(note_hash)
        if rec is None or rec.note.payout is None or self.K.own_deposit(rec.note.payout) is None:
            return super().pay(note_hash, inv, sig)  # somebody else's invoice: over Lightning, as built
        bad = invoice_problem(inv)
        if bad:
            raise Refused(f"{bad} (rule K11)")
        self._asked_by_owner("pay", note_hash, invoice_details, inv, sig)  # rule D6
        n = rec.note
        if inv.payment_hash != n.payout:
            raise Refused("the invoice is for another hash; its secret would end nothing (rule D2)")
        if inv.amount is not None and inv.amount != n.amount:
            raise Refused(f"the invoice asks for {inv.amount} sats and the note is for {n.amount} (rule D3)")
        # Rule D5 "as for any invoice", less the wait: nothing is locked anywhere, so no wait can outlast a window.
        self._read_new_blocks()
        if self.wait_for_demands and any(demanded == note_hash for demanded, _tag, _tx in self.demands.values()):
            raise Refused("a demand on this note is waiting for its answer; no payment starts until it has one (rule D5)")
        k = self.K.pay_inside(note_hash)
        self.deposits.pop(n.payout, None)
        self.log.append(f"paid the keeper's own invoice for note {n.label!r} by opening its secret")
        return k  # the payer's proof of payment


# ------------------------------------------------------------------ the test world of driver_tests.py, copied


class World:
    """One keeper with its driver, a chain, a Lightning stand-in, and whoever else turns up."""

    def __init__(self, window=30, answer_margin=2, settle_margin=0, tag="w", marker_min=1500, coin=1_000_000, coins=8,
                 books=PKeeper, software=PDriver):
        self.chain = Chain()
        self.net = Lightning(lambda: self.chain.height)
        self.keeper_key = Key(tag + "-keeper")
        self.K = books(self.keeper_key, window, marker_min)
        ks = single_key_script(self.keeper_key.pub)
        self.start_coins = [self.chain.faucet(p2wsh(ks), coin) for _ in range(coins)]
        pool = Coins(self.keeper_key, list(self.start_coins))
        self.D = software(self.K, self.net.node("keeper"), self.chain, pool, answer_margin, settle_margin)
        self.purse = Key(tag + "-purse")  # plain coins for whoever posts a demand
        self.purse_script = single_key_script(self.purse.pub)
        self.bulletin = {}  # demand txid -> (note, keeper's signature), as demanders publish them
        self.n = 0

    def close(self):
        self.chain.engine.p.stdin.close()
        self.chain.engine.p.wait(timeout=10)

    def tick(self):
        """The keeper is awake: after anything that happens, its node and its driver look again."""
        seen = None
        while seen != self.chain.height:
            seen = self.chain.height
            self.net.on_block()
            self.D.step()

    def blocks(self, n=1):
        for _ in range(n):
            self.chain.mine(1)
            self.tick()

    def user(self, name):
        self.n += 1
        return Key(f"{name}-{self.n}")

    def live_note(self, amount=50_000, name="user"):
        """A deposit paid for over Lightning. Returns (note, signature, user key, release secret, activation secret)."""
        key = self.user(name)
        s = sha256(b"release" + key.pub)
        n, sig, inv = self.D.deposit(key.pub, amount, sha256(s), f"{name}-{self.n}")
        p = self.net.node(f"wallet-{self.n}").pay(inv)
        assert p.state == SUCCEEDED and sha256(p.secret) == n.activate, p
        self.tick()
        assert self.K.recs[n.hash()].state == LIVE
        return n, sig, key, s, p.secret

    def asleep_note(self, amount=50_000, name="bob"):
        """A deposit note that nobody has paid for, and its invoice. Returns (note, signature, key, release secret, invoice)."""
        key = self.user(name)
        s = sha256(b"release" + key.pub)
        n, sig, inv = self.D.deposit(key.pub, amount, sha256(s), f"{name}-{self.n}")
        assert self.K.recs[n.hash()].state == DORMANT
        return n, sig, key, s, inv

    def coin(self, sats=100_000):
        """A plain coin for a demand, confirmed now. The demand can be posted, and posted again, any time later."""
        return self.chain.faucet(p2wsh(self.purse_script), sats)

    def demand_tx(self, n, tag_secret, coin=None, marker_value=None):
        """A demand, built and signed and not sent."""
        coin = coin or self.coin()
        return build_demand(n, tag_secret, coin, self.purse, self.purse_script, p2wsh(self.purse_script),
                            marker_value=marker_value)

    def demand(self, n, sig, tag_secret, coin=None, marker_value=None):
        """Post a demand on the chain and publish the note. Returns the demand transaction."""
        tx = self.demand_tx(n, tag_secret, coin, marker_value)
        assert self.chain.submit(tx).ok, "a demand was not accepted by the chain"
        self.bulletin[tx.txid] = (n, sig)
        return tx

    def take_back(self, n, user_key, demand_tx):
        tx = build_default(n, user_key, (demand_tx.txid, 0, demand_tx.vout[0].value), p2wsh(self.purse_script))
        return self.chain.submit(tx).ok

    def verdict(self, demand_tx):
        rows = [r for r in Watcher(self.chain, self.bulletin).scan() if r["demand_txid"] == demand_tx.txid]
        assert len(rows) == 1, rows
        return rows[0]["outcome"]

    def paid_to(self, n) -> int:
        """Sats now on the chain at this note's address."""
        return sum(value for _txid, _vout, value, _h in self.chain.outputs_to(n.pay_spk()))


def signed(key, verb, note, details):
    return key.sign_msg(request_message(verb, note.hash(), details))


def name_invoice(W, old, old_key, old_secret, inv, change=True, tag=b"x"):
    """Steps 3 of the proposal: Alice has her note `old` turned into a pay note for `inv`, and change, and opens
    her old release secret. Returns (pay note, its signature, its release secret, change note or None, its signature)."""
    r_pay, r_chg = sha256(b"pay-release" + tag + old.hash()), sha256(b"change-release" + tag + old.hash())
    specs = [{"user": old_key.pub, "amount": inv.amount, "release": sha256(r_pay), "payout": inv.payment_hash,
              "label": "pay-note"}]
    if change and old.amount > inv.amount:
        specs.append({"user": old_key.pub, "amount": old.amount - inv.amount, "release": sha256(r_chg), "label": "change"})
    made = W.D.reissue(old.hash(), specs, signed(old_key, "reissue", old, spec_details(specs)))
    W.D.tell(old_secret)
    (pay, pay_sig), rest = made[0], made[1:]
    chg, chg_sig = rest[0] if rest else (None, None)
    return pay, pay_sig, r_pay, chg, chg_sig


def say(line=""):
    print(line)

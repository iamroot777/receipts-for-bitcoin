"""demo.py: run every path and every attack, and print what happened.

    python3 demo.py                # on the built-in chain model (chain.py)
    python3 demo.py --regtest      # on your own bitcoind -regtest (node_chain.py)
    python3 demo.py --mock-rpc     # node_chain.py against a stand-in for bitcoind (mock_rpc.py)

Lines marked [ok] were accepted by the chain. Lines marked [no] were rejected
by the chain, and say which rule rejected them: "Bitcoin Core's interpreter"
means the real script rules, "BIP68" means the waiting rule.

A cheating ANSWER is different. The chain accepts it, because the marker's
script only says who may spend it. The watcher then reads the answer and
calls it what it is. Every verdict the demo expects is checked at the end.
"""
import sys

from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256, sign_input, single_key_script
from keeper import Keeper, Refused
from proof import DefaultProof, build_default_proof, verify_default_proof
from receipts import (BAD_ANSWER, DEFAULT, FEE, INVALID, NEEDS_CHAIN, PAID, PAID_EARLIER, SETTLED, UNKNOWN, VOID, Note,
                      answer_with_nothing, answer_with_payment, answer_with_ref, answer_with_secret, build_default,
                      build_demand, htlc_claim, htlc_refund, htlc_script, pay_note, sign_note, spend_payout)
from wallet import UserSecrets, check_note
from watcher import Watcher

WINDOW = 6  # blocks a keeper has to answer a demand
REFUND_WAIT = 12  # blocks before an unclaimed deposit or payment can be taken back
MARKER_MIN = 1500  # sats in a demand marker
AMOUNT = 100_000  # sats in most notes

if "--regtest" in sys.argv:
    from node_chain import NodeChain
    chain = NodeChain.from_env()
elif "--mock-rpc" in sys.argv:  # the node adapter, driven end to end against a stand-in for bitcoind
    from mock_rpc import MockRpc
    from node_chain import NodeChain
    chain = NodeChain(MockRpc())
else:
    from chain import Chain
    chain = Chain()

# A real chain keeps what earlier runs left on it. So on a node this run reads only its own blocks, and
# every key gets the run's own suffix: a second run then makes new notes, not the first run's notes again.
START = chain.height
RUN = "/" + chain.rpc("getblockhash", START)[:16] if "--regtest" in sys.argv else ""

KEEPER_KEY = Key("keeper" + RUN)
K = Keeper(KEEPER_KEY, WINDOW, MARKER_MIN)
alice = UserSecrets("alice" + RUN)
bob, carol, stranger = Key("bob" + RUN), Key("carol" + RUN), Key("stranger" + RUN)
bulletin = {}  # what demanders publish: demand txid -> (note, keeper's signature)
expected = {}  # demand txid -> the verdict the demo expects
counts = {"ok": 0, "no": 0}
sizes = {}


def say(s=""):
    print(s)


def head(s):
    say()
    say(s)
    say("-" * len(s))


def ok(res, what):
    assert res.ok, f"{what}: expected acceptance, got {res}"
    counts["ok"] += 1
    say(f"  [ok] {what}  (block {res.height})")
    return res


def no(res, what):
    assert not res.ok, f"{what}: expected rejection, but it was accepted"
    counts["no"] += 1
    say(f"  [no] {what}")
    for r in res.reasons:
        say(f"         rejected: {r}")
    return res


class Wallet:
    """Plain coins locked to one key."""

    def __init__(self, key: Key, coins: int):
        self.key, self.script = key, single_key_script(key.pub)
        self.spk = p2wsh(self.script)
        self.coins = [chain.faucet(self.spk, 1_000_000) for _ in range(coins)]

    def pop(self):
        """The largest coin."""
        self.coins.sort(key=lambda c: c[2])
        return self.coins.pop()

    def add(self, coin):
        self.coins.append(coin)

    def send(self, outputs, what):
        """Spend one coin to `outputs`, with change back to the wallet."""
        txid, vout, value = self.pop()
        change = value - sum(o.value for o in outputs) - FEE
        tx = Tx(vin=[TxIn(txid, vout)], vout=list(outputs) + [TxOut(change, self.spk)])
        tx.vin[0].witness = [sign_input(self.key, tx, 0, self.script, value), self.script]
        ok(chain.submit(tx), what)
        self.add((tx.txid, len(outputs), change))
        return tx


aw = Wallet(Key("alice-coins" + RUN), 28)
kw = Wallet(KEEPER_KEY, 12)
cw = Wallet(carol, 1)
bob_spk = p2wsh(single_key_script(bob.pub))


def read_secret(coin):
    """Read a secret off the chain: the second witness item of whoever spent this hash-locked coin."""
    return chain.spender(coin[0], coin[1])[0].vin[0].witness[1]


def ask_for_deposit_note(i, amount, label):
    """Alice asks for a note, and checks it before she pays a single sat."""
    ukey, s = alice.key(i), alice.secret("release", i)
    n, sig = K.new_deposit(ukey.pub, amount, alice.release_hash(i), label)
    bad = check_note(n, sig, keeper=KEEPER_KEY.pub, user=ukey.pub, amount=amount, activate=n.activate,
                     release=sha256(s), min_window=WINDOW, max_marker_min=MARKER_MIN, my_hashes=alice.hashes)
    assert not bad, bad
    return n, sig, ukey, s


def pay_deposit(wallet, n, what):
    """Lock the deposit to the note's `activate` hash. The keeper can only take it by opening that hash."""
    hs = htlc_script(n.activate, KEEPER_KEY.pub, wallet.key.pub, REFUND_WAIT)
    tx = wallet.send([TxOut(n.amount, p2wsh(hs))], what)
    return (tx.txid, 0, n.amount), hs


def keeper_collects(n, coin, hs, what):
    tx = htlc_claim(hs, KEEPER_KEY, coin, K.deposit_secret(n.hash()), kw.spk)
    ok(chain.submit(tx), what)
    kw.add((tx.txid, 0, tx.vout[0].value))
    K.deposit_collected(n.hash())


def live_note(i, amount=AMOUNT, label=None):
    """A note that is paid for and live. Returns (note, signature, user key, release secret, activation secret)."""
    label = label or f"note-{i}"
    n, sig, ukey, s = ask_for_deposit_note(i, amount, label)
    coin, hs = pay_deposit(aw, n, f"{label}: Alice locks {amount} sats to the note's activation hash")
    keeper_collects(n, coin, hs, f"{label}: keeper collects, which opens the hash: the note is live")
    k = read_secret(coin)
    assert sha256(k) == n.activate
    return n, sig, ukey, s, k


def post_demand(n, sig, secret, what, expect, **broken):
    """Alice posts a demand and publishes the note. Returns the marker coin."""
    coin = aw.pop()
    tx = build_demand(n, secret, coin, aw.key, aw.script, aw.spk, **broken)
    ok(chain.submit(tx), what)
    aw.add((tx.txid, 2, tx.vout[2].value))
    bulletin[tx.txid] = (n, sig)  # the demander publishes the note next to its demand
    assert K.note_for_marker(tx.vout[0].spk) in (n.hash(), None)
    expected[tx.txid] = expect
    sizes.setdefault("demand", tx.vsize)
    return (tx.txid, 0, tx.vout[0].value), tx


def keeper_answers(n, marker, tag_secret, what):
    """The honest keeper's answer, exactly as keeper.py plans it."""
    plan = K.plan_answer(n.hash(), tag_secret, chain, chain.get_tx(marker[0])[0])
    if plan[0] == "secret":
        tx = answer_with_secret(n, KEEPER_KEY, marker, plan[1], kw.spk)
        ok(chain.submit(tx), f"{what}: keeper shows a secret")
        kw.add((tx.txid, 0, tx.vout[0].value))
        sizes.setdefault("answer with a secret", tx.vsize)
    elif plan[0] == "ref":
        tx = answer_with_ref(n, KEEPER_KEY, marker, plan[1], plan[2], kw.spk)
        ok(chain.submit(tx), f"{what}: keeper points at a payment already on the chain")
        kw.add((tx.txid, 0, tx.vout[0].value))
        sizes.setdefault("answer with a pointer", tx.vsize)
    elif plan[0] == "pay":
        coin = kw.pop()
        tx = answer_with_payment(n, KEEPER_KEY, marker, coin, kw.script, kw.spk)
        ok(chain.submit(tx), f"{what}: keeper pays {n.amount} sats to the note's address")
        kw.add((tx.txid, 1, tx.vout[1].value))
        K.record_on_chain_payment(n.hash(), tx.txid, 0)
        sizes.setdefault("answer with a payment", tx.vsize)
    else:
        raise AssertionError(f"unexpected plan {plan}")
    return plan[0]


def lightning_pay(payment_hash, claimer: Key, amount, what):
    """Stand-in for a Lightning payment by the keeper: a coin the payee takes by opening the payment hash."""
    K.pay_guard(payment_hash)
    hs = htlc_script(payment_hash, claimer.pub, KEEPER_KEY.pub, REFUND_WAIT)
    tx = kw.send([TxOut(amount, p2wsh(hs))], what)
    return (tx.txid, 0, amount), hs


# =====================================================================================
say("RECEIPTS FOR BITCOIN, prototype 2")
say("You cannot pay a keeper without getting its signed promise,")
say("and a broken promise proves itself on the chain.")

# ------------------------------------------------------------------ 1
head("1. Pay for a promise")
n1, sig1, u1, s1, k1 = live_note(1)
say(f"       The note is {len(n1.encode())} bytes. Alice holds it, the keeper's signature, and the opened secret.")
sizes["note"] = len(n1.encode())

n0, sig0, u0, s0 = ask_for_deposit_note(0, AMOUNT, "note-0")
coin0, hs0 = pay_deposit(aw, n0, "note-0: Alice locks a deposit for a second note")
say("       This time the keeper never collects.")
no(chain.submit(htlc_refund(hs0, aw.key, coin0, REFUND_WAIT, aw.spk)), "Alice tries to take the deposit back at once")
chain.mine(REFUND_WAIT)
tx = htlc_refund(hs0, aw.key, coin0, REFUND_WAIT, aw.spk)
ok(chain.submit(tx), f"after {REFUND_WAIT} blocks Alice takes it back; note-0 never went live")
aw.add((tx.txid, 0, tx.vout[0].value))

# ------------------------------------------------------------------ 2
head("2. Paid over Lightning, then a false demand")
h = K.begin_withdrawal(n1.hash())
assert h == n1.release
coin, hs = lightning_pay(h, aw.key, n1.amount, "keeper pays Alice's own invoice (payment hash = the note's release hash)")
tx = htlc_claim(hs, aw.key, coin, s1, aw.spk)
ok(chain.submit(tx), "Alice takes the payment, which opens her release secret")
aw.add((tx.txid, 0, tx.vout[0].value))
K.learn(read_secret(coin))
say("       Later Alice claims she was never paid.")
m, _ = post_demand(n1, sig1, k1, "Alice posts a demand on note-1", SETTLED)
assert keeper_answers(n1, m, k1, "answer") == "secret"

# ------------------------------------------------------------------ 3
head("3. Paid on the chain the ordinary way, then a false demand")
n2, sig2, u2, s2, k2 = live_note(2)
K.begin_on_chain_payout(n2.hash())
coin = kw.pop()
tx = pay_note(n2, coin, kw.key, kw.script, kw.spk)
ok(chain.submit(tx), "keeper pays note-2 with a plain payment to the note's own address")
sizes["plain payment of one note"] = tx.vsize
kw.add((tx.txid, 1, tx.vout[1].value))
K.record_on_chain_payment(n2.hash(), tx.txid, 0)
n2_payout = (tx.txid, 0, n2.amount)
no(chain.submit(spend_payout(n2, stranger, n2_payout, bob_spk)), "a stranger tries to move that coin")
tx = spend_payout(n2, u2, n2_payout, aw.spk)
ok(chain.submit(tx), "Alice moves it: the note's address is hers alone")
aw.add((tx.txid, 0, tx.vout[0].value))
m, _ = post_demand(n2, sig2, k2, "Alice posts a demand on note-2 anyway", PAID_EARLIER)
assert keeper_answers(n2, m, k2, "answer") == "ref"

# ------------------------------------------------------------------ 4
head("4. The keeper stalls, the user demands, the keeper pays")
n3, sig3, u3, s3, k3 = live_note(3)
m, d3 = post_demand(n3, sig3, k3, "Alice posts a demand on note-3", PAID)
no(chain.submit(build_default(n3, u3, m, aw.spk)), "Alice tries to call it a default straight away")
assert keeper_answers(n3, m, k3, "answer") == "pay"
m, _ = post_demand(n3, sig3, k3, "Alice demands note-3 a second time", PAID_EARLIER)
assert keeper_answers(n3, m, k3, "answer") == "ref"

# ------------------------------------------------------------------ 5
head("5. The keeper stays silent: default")
n4, sig4, u4, s4, k4 = live_note(4)
m4, d4 = post_demand(n4, sig4, k4, "Alice posts a demand on note-4", DEFAULT)
no(chain.submit(build_default(n4, u4, m4, aw.spk)), "take the marker back before the window has passed")
no(chain.submit(build_default(n4, u4, m4, aw.spk, sequence=0)), "the same, claiming no wait is needed")
chain.mine(WINDOW - 1)
no(chain.submit(build_default(n4, stranger, m4, bob_spk)), "a stranger takes the marker after the window")
no(chain.submit(build_default(n4, KEEPER_KEY, m4, kw.spk)), "the keeper's key on the user's path")
tx = build_default(n4, u4, m4, aw.spk)
ok(chain.submit(tx), f"after {WINDOW} blocks of silence Alice takes the marker back")
aw.add((tx.txid, 0, tx.vout[0].value))
sizes["default"] = tx.vsize
proof4 = build_default_proof(chain, n4, sig4, d4.txid)
good, why = verify_default_proof(DefaultProof.from_json(proof4.to_json()), chain.merkle_root)
assert good and why.startswith(DEFAULT), why
sizes["default proof"] = len(proof4.to_json())
say(f"       A {len(proof4.to_json())}-byte file now proves this default to anyone who has block headers.")

# ------------------------------------------------------------------ 6
head("6. Cheating answers are defaults the keeper signs itself")
n5, sig5, u5, s5, k5 = live_note(5)
say("       The chain accepts each of these: the marker only checks who spends it.")
say("       The watcher reads what the answer shows. See the report at the end.")
m, _ = post_demand(n5, sig5, k5, "demand A on note-5", BAD_ANSWER)
tx = answer_with_nothing(n5, KEEPER_KEY, m, kw.spk)
ok(chain.submit(tx), "keeper takes the marker and shows nothing")
bad_answer_tx, bad_answer_demand = tx, _
m, _ = post_demand(n5, sig5, k5, "demand B on note-5", BAD_ANSWER)
ok(chain.submit(answer_with_secret(n5, KEEPER_KEY, m, sha256(b"made up"), kw.spk)), "keeper shows a made-up secret")
m, _ = post_demand(n5, sig5, k5, "demand C on note-5", BAD_ANSWER)
coin = kw.pop()
tx = answer_with_payment(n5, KEEPER_KEY, m, coin, kw.script, kw.spk, pay_amount=n5.amount - 1)
ok(chain.submit(tx), "keeper pays one sat short")
kw.add((tx.txid, 1, tx.vout[1].value))
m, _ = post_demand(n5, sig5, k5, "demand D on note-5", BAD_ANSWER)
coin = kw.pop()
tx = answer_with_payment(n5, KEEPER_KEY, m, coin, kw.script, kw.spk, pay_spk=kw.spk)
ok(chain.submit(tx), "keeper pays the full amount to itself")
kw.add((tx.txid, 0, tx.vout[0].value))
kw.add((tx.txid, 1, tx.vout[1].value))
m, _ = post_demand(n5, sig5, k5, "demand E on note-5", BAD_ANSWER)
ok(chain.submit(answer_with_ref(n5, KEEPER_KEY, m, n2_payout[0], n2_payout[1], kw.spk)),
   "keeper points at the payment it made for a different note")
m, pointer_demand = post_demand(n5, sig5, k5, "demand F on note-5", BAD_ANSWER)
ok(chain.submit(answer_with_ref(n5, KEEPER_KEY, m, "00" * 31 + "01", 0, kw.spk)),
   "keeper points at a payment that does not exist")
m, _ = post_demand(n5, sig5, k5, "demand G on note-5", PAID)
assert keeper_answers(n5, m, k5, "answer") == "pay"

# ------------------------------------------------------------------ 7
head("7. Paying somebody else through the keeper")
n6, sig6, u6, s6, k6 = live_note(6)
p_bob = sha256(b"bob's invoice secret")
say("       Alice wants 30,000 sats of note-6 paid to Bob's invoice. The keeper signs two new notes:")
say("       one that only ends when the keeper shows the preimage of Bob's invoice, and one for the change.")
r_pay, r_chg = alice.secret("release", 61), alice.secret("release", 62)
u_pay, u_chg = alice.key(61), alice.key(62)
(c_pay, sig_pay), (c_chg, sig_chg) = K.reissue(n6.hash(), [
    {"user": u_pay.pub, "amount": 30_000, "release": sha256(r_pay), "payout": sha256(p_bob), "label": "note-6-pay"},
    {"user": u_chg.pub, "amount": 70_000, "release": sha256(r_chg), "label": "note-6-change"},
])
old = [(n6.pay_spk(), n6.amount)]
mine = dict(my_addresses=[n6.pay_spk()], my_hashes=alice.hashes | {sha256(r_pay), sha256(r_chg)})
assert not check_note(c_pay, sig_pay, keeper=KEEPER_KEY.pub, user=u_pay.pub, amount=30_000, activate=n6.release,
                      release=sha256(r_pay), payout=sha256(p_bob), voids=old, min_window=WINDOW, **mine)
assert not check_note(c_chg, sig_chg, keeper=KEEPER_KEY.pub, user=u_chg.pub, amount=70_000, activate=n6.release,
                      release=sha256(r_chg), voids=old, min_window=WINDOW, **mine)
say("       Alice checks both, then opens note-6's release secret to the keeper. In that one step")
say("       note-6 ends and both new notes go live. Nobody has to go first.")
K.learn(s6)
h = K.begin_payment(c_pay.hash())
coin, hs = lightning_pay(h, bob, 30_000, "keeper pays Bob's invoice")
ok(chain.submit(htlc_claim(hs, bob, coin, p_bob, bob_spk)), "Bob takes the payment, which opens his secret")
K.learn(read_secret(coin))
say("       The keeper keeps Bob's secret to itself. Alice wants her proof of payment.")
m, _ = post_demand(c_pay, sig_pay, s6, "Alice posts a demand on note-6-pay", SETTLED)
assert keeper_answers(c_pay, m, s6, "answer") == "secret"
say("       Bob's secret is now on the chain. Alice has her proof of payment.")
m, _ = post_demand(n6, sig6, k6, "Alice tries the old note-6 as well", SETTLED)
assert keeper_answers(n6, m, k6, "answer") == "secret"
m, _ = post_demand(c_chg, sig_chg, s6, "Alice demands the change note", PAID)
assert keeper_answers(c_chg, m, s6, "answer") == "pay"

# ------------------------------------------------------------------ 8
head("8. Collect the old note on the chain, then try the new ones")
n7, sig7, u7, s7, k7 = live_note(7)
r_a, r_b = alice.secret("release", 71), alice.secret("release", 72)
u_a, u_b = alice.key(71), alice.key(72)
(d1, sig_d1), (d2, sig_d2) = K.reissue(n7.hash(), [
    {"user": u_a.pub, "amount": 60_000, "release": sha256(r_a), "label": "note-7-a"},
    {"user": u_b.pub, "amount": 40_000, "release": sha256(r_b), "label": "note-7-b"},
])
say("       Alice has two new notes signed but never opens note-7's release secret.")
m, _ = post_demand(n7, sig7, k7, "Alice demands the old note-7", PAID)
assert keeper_answers(n7, m, k7, "answer") == "pay"
say("       Now she opens the secret and demands the new notes too.")
m, _ = post_demand(d1, sig_d1, s7, "Alice demands note-7-a", VOID)
assert keeper_answers(d1, m, s7, "answer") == "ref"
m, _ = post_demand(d2, sig_d2, s7, "Alice demands note-7-b", VOID)
assert keeper_answers(d2, m, s7, "answer") == "ref"

# ------------------------------------------------------------------ 9
head("9. A payment that fails is rolled into a new note")
n8, sig8, u8, s8, k8 = live_note(8)
p_x = sha256(b"an invoice nobody will claim")
r_p, u_p = alice.secret("release", 81), alice.key(81)
[(c8, sig_c8)] = K.reissue(n8.hash(), [
    {"user": u_p.pub, "amount": AMOUNT, "release": sha256(r_p), "payout": sha256(p_x), "label": "note-8-pay"}])
K.learn(s8)
h = K.begin_payment(c8.hash())
coin, hs = lightning_pay(h, stranger, AMOUNT, "keeper tries to pay the invoice")
chain.mine(REFUND_WAIT)
tx = htlc_refund(hs, KEEPER_KEY, coin, REFUND_WAIT, kw.spk)
ok(chain.submit(tx), "nobody claims it; the keeper takes its coin back")
kw.add((tx.txid, 0, tx.vout[0].value))
K.payment_failed(c8.hash())
r_q, u_q = alice.secret("release", 82), alice.key(82)
[(c9, sig_c9)] = K.reissue(c8.hash(), [
    {"user": u_q.pub, "amount": AMOUNT, "release": sha256(r_q), "label": "note-8-again"}])
assert not check_note(c9, sig_c9, keeper=KEEPER_KEY.pub, user=u_q.pub, amount=AMOUNT, activate=c8.release,
                      release=sha256(r_q), voids=[(c8.pay_spk(), c8.amount)], min_window=WINDOW,
                      my_addresses=[c8.pay_spk()], my_hashes=alice.hashes)
K.learn(r_p)
say("       Alice opens the failed note's release secret: it ends, and a fresh note for the same money goes live.")
m, _ = post_demand(c9, sig_c9, r_p, "Alice demands the fresh note", PAID)
assert keeper_answers(c9, m, r_p, "answer") == "pay"
m, _ = post_demand(c8, sig_c8, s8, "Alice tries the failed note too", SETTLED)
assert keeper_answers(c8, m, s8, "answer") == "secret"

# ------------------------------------------------------------------ 10
head("10. Being paid by somebody else while offline")
u9, s9 = alice.key(9), alice.secret("release", 9)
say("       Alice gave the keeper a release hash and a key in advance. Carol pays her through the keeper.")
n9, sig9 = K.new_deposit(u9.pub, 50_000, sha256(s9), "note-9")
coin, hs = pay_deposit(cw, n9, "Carol pays the keeper's invoice for Alice")
keeper_collects(n9, coin, hs, "keeper collects; Carol's proof of payment is the secret that wakes Alice's note")
k9 = read_secret(coin)
say("       Carol passes the note and the secret to Alice. The keeper says nothing arrived.")
assert not check_note(n9, sig9, keeper=KEEPER_KEY.pub, user=u9.pub, amount=50_000, activate=sha256(k9),
                      release=sha256(s9), min_window=WINDOW, my_hashes=alice.hashes)
m, _ = post_demand(n9, sig9, k9, "Alice posts a demand on note-9", PAID)
assert keeper_answers(n9, m, k9, "answer") == "pay"

# ------------------------------------------------------------------ 11
head("11. Demands that prove nothing")
say("       Each of these is a real transaction on the chain. None of them can hurt the keeper.")
m, _ = post_demand(n0, sig0, sha256(b"guess"), "a demand on note-0, which never went live", INVALID)
chain.mine(WINDOW - 1)
tx = build_default(n0, u0, m, aw.spk)
ok(chain.submit(tx), "Alice even takes that marker back after the window")
aw.add((tx.txid, 0, tx.vout[0].value))
fake_proof = build_default_proof(chain, n0, sig0, m[0])
good, why = verify_default_proof(fake_proof, chain.merkle_root)
assert not good
say(f"       As a proof it fails: {why}")

forged = Note(keeper=KEEPER_KEY.pub, user=alice.key(99).pub, amount=5_000_000, activate=sha256(b"x"),
              release=sha256(b"y"), window=WINDOW, marker_min=MARKER_MIN, nonce=b"\x07" * 16, label="forged")
post_demand(forged, sign_note(stranger, forged), b"x" + b"\x00" * 31, "a demand on a note the keeper never signed", INVALID)

inflated = Note.decode(n4.encode())
inflated.amount = 10 * n4.amount
inflated.label = "note-4-inflated"
post_demand(inflated, sig4, k4, "a demand on note-4 with the amount changed", INVALID)

n10, sig10, u10, s10, k10 = live_note(10)
post_demand(n10, sig10, k10, "a demand whose marker the keeper cannot spend", INVALID, marker_spk=aw.spk)
post_demand(n10, sig10, k10, "a demand with a marker below the agreed size", INVALID, marker_value=400)

secret_note = Note(keeper=KEEPER_KEY.pub, user=alice.key(98).pub, amount=1, activate=sha256(b"q"),
                   release=sha256(b"z"), window=WINDOW, marker_min=MARKER_MIN, nonce=b"\x08" * 16, label="unpublished")
coin = aw.pop()
tx = build_demand(secret_note, b"q" + b"\x00" * 31, coin, aw.key, aw.script, aw.spk)
ok(chain.submit(tx), "a demand whose note nobody publishes")
aw.add((tx.txid, 2, tx.vout[2].value))
expected[tx.txid] = UNKNOWN

m, _ = post_demand(n10, sig10, k10, "and a proper demand on note-10, to show it was owed", PAID)
assert keeper_answers(n10, m, k10, "answer") == "pay"

# ------------------------------------------------------------------ 12
head("12. What the keeper refuses to sign")
say("       The chain can only punish a keeper for what it signed. These refusals are what keep it safe.")
n11, sig11, u11, s11, k11 = live_note(11)
half = {"user": alice.key(111).pub, "amount": 50_000, "release": sha256(alice.secret("release", 111))}
other = {"user": alice.key(112).pub, "amount": 50_000, "release": sha256(alice.secret("release", 112))}
big = {"user": alice.key(113).pub, "amount": 50_001, "release": sha256(alice.secret("release", 113))}


def refuses(what, call):
    try:
        call()
    except Refused as e:
        say(f"  [--] {what}")
        say(f"         refused: {e}")
        return
    raise AssertionError(f"the keeper should have refused to {what}")


refuses("sign new notes worth more than the old one", lambda: K.reissue(n11.hash(), [half, big]))
K.reissue(n11.hash(), [half, other])
say("  [ok] note-11 is turned into two new notes, which sleep until Alice opens its release secret")
refuses("turn note-11 into new notes a second time", lambda: K.reissue(n11.hash(), [half]))
refuses("also pay note-11 out over Lightning", lambda: K.begin_withdrawal(n11.hash()))
refuses("pay an invoice whose secret would wake those sleeping notes", lambda: K.pay_guard(n11.release))
refuses("pay an invoice no live note asked for", lambda: K.pay_guard(sha256(b"some invoice")))
refuses("accept a release hash another note already uses",
        lambda: K.new_deposit(alice.key(114).pub, 1000, n10.release, "dup"))
refuses("sign anything with a window longer than Bitcoin can enforce",
        lambda: Keeper(Key("careless keeper" + RUN), 70_000, MARKER_MIN))

# ------------------------------------------------------------------ 13
head("13. What the wallet refuses to take")
say("       A watcher sees only what the keeper signed. Only the user's wallet knows what was agreed,")
say("       so these checks happen before a sat is paid or a secret is opened.")


def wallet_refuses(what, reasons, rule):
    mine = [r for r in reasons if r.startswith(rule)]
    assert mine, f"the wallet should have refused: {what}"
    say(f"  [--] {what}")
    for r in mine:
        say(f"         refused: {r}")


n12, sig12, u12, s12, k12 = live_note(12)
bob_release = sha256(b"bob's release secret")
[(gift, gift_sig)] = K.reissue(n12.hash(), [
    {"user": bob.pub, "amount": AMOUNT, "release": bob_release, "label": "note-12-for-bob"}])
wallet_refuses("Bob is handed a note made from Alice's note-12. Alice could void it by paying her own old address",
               check_note(gift, gift_sig, keeper=KEEPER_KEY.pub, user=bob.pub, amount=AMOUNT, activate=n12.release,
                          release=bob_release, voids=[(n12.pay_spk(), n12.amount)], min_window=WINDOW,
                          my_hashes=[bob_release]), "U5")

trap = Note(keeper=KEEPER_KEY.pub, user=alice.key(131).pub, amount=20_000, activate=sha256(b"some deposit"),
            release=alice.release_hash(131), payout=n10.release, window=WINDOW, marker_min=MARKER_MIN,
            nonce=b"\x09" * 16, label="trap")
wallet_refuses("a note to pay an invoice that is locked to the release hash of Alice's own note-10",
               check_note(trap, sign_note(KEEPER_KEY, trap), keeper=KEEPER_KEY.pub, user=alice.key(131).pub,
                          amount=20_000, activate=trap.activate, release=trap.release, payout=n10.release,
                          min_window=WINDOW, my_hashes=alice.hashes), "U4")

slow_keeper = Keeper(Key("slow keeper" + RUN), 60_000, MARKER_MIN)
slow, slow_sig = slow_keeper.new_deposit(alice.key(132).pub, AMOUNT, alice.release_hash(132), "slow")
wallet_refuses("a note whose keeper may take 60,000 blocks, more than a year, to answer a demand",
               check_note(slow, slow_sig, keeper=slow_keeper.key.pub, user=alice.key(132).pub, amount=AMOUNT,
                          activate=slow.activate, release=slow.release, min_window=WINDOW,
                          my_hashes=alice.hashes), "U6")

# ------------------------------------------------------------------ report
head("WATCHER REPORT: every demand on the chain, judged from the chain and the published notes")
rows = Watcher(chain, bulletin).scan(START + 1)  # the blocks this run added, and no block that was there before
for r in rows:
    say(f"  block {r['demand_height']:>3}  {r['note']:<16} {r['outcome']:<21} {r['detail']}")
got = {r["demand_txid"]: r["outcome"] for r in rows}
assert got == expected, {k: (got.get(k), expected.get(k)) for k in set(got) | set(expected) if got.get(k) != expected.get(k)}

bad_proof = build_default_proof(chain, n5, sig5, bad_answer_demand.txid)
good, why = verify_default_proof(bad_proof, chain.merkle_root)
assert good and why.startswith(BAD_ANSWER), why
paid_proof = build_default_proof(chain, n3, sig3, d3.txid)
good, why = verify_default_proof(paid_proof, chain.merkle_root)
assert not good
pointer_proof = build_default_proof(chain, n5, sig5, pointer_demand.txid)
good, why = verify_default_proof(pointer_proof, chain.merkle_root)
assert not good and NEEDS_CHAIN in why, why
good, why = verify_default_proof(pointer_proof, chain.merkle_root, lookup_output=Watcher(chain, {}).output_at)
assert good and why.startswith(BAD_ANSWER), why
say()
say("  The pointer at nothing (demand F on note-5) is a default to this watcher, which has the chain.")
say("  A checker with block headers only cannot tell: headers cannot show that a payment does not exist.")

# How big a default proof gets with Merkle branches in it: 12 levels cover a block of 4,096 transactions.
deep = DefaultProof.from_json(proof4.to_json())
deep.demand_branch = (deep.demand_branch + ["00" * 32] * 12)[:12]
deep.spend_branch = (deep.spend_branch + ["00" * 32] * 12)[:12]
sizes["default proof, 12 levels"] = len(deep.to_json())

head("SIZES")
for name, v in sizes.items():
    unit = "bytes" if name in ("note", "default proof", "default proof, 12 levels") else "vbytes"
    say(f"  {name:<28} {v:>5} {unit}")

head("SUMMARY")
tally = {}
for o in got.values():
    tally[o] = tally.get(o, 0) + 1
say(f"  {counts['ok']} transactions accepted, {counts['no']} rejected by the chain, chain height {chain.height}")
if hasattr(chain, "engine"):
    say(f"  {chain.engine.checks} inputs checked by Bitcoin Core's script interpreter")
say(f"  {len(rows)} demands judged: " + ", ".join(f"{v} {k}" for k, v in sorted(tally.items())))
say("  Every verdict matches what was expected.")

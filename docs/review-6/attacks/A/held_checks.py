"""held_checks.py: attacks that were tried and did NOT work. Each prints one line. An assertion that fails here
would be a finding; none does.

All on the chain model, through the keeper's software (driver.py), with the watcher as judge.
"""
from world import World, signed

from btc import Tx, TxIn, TxOut, p2wsh, sha256, sign_input
from driver import consent_message, invoice_details, spec_details
from keeper import DEAD, DORMANT, LIVE, ON_CHAIN, Refused
from receipts import (BAD_ANSWER, FEE, PAID_EARLIER, SETTLED, VOID, answer_with_ref, answer_with_secret, build_demand,
                      marker_script, tag_output)

GOOD = (SETTLED, PAID_EARLIER, VOID)


def keeper_paid(W, *notes):
    """Sats the chain holds at the addresses of these notes, whoever sent them."""
    return sum(W.paid_to(n) for n in notes)


def settle(W, demands, blocks=12):
    W.tick()
    for _ in range(blocks):
        if all(W.chain.spender(d.txid, 0) is not None for d in demands):
            break
        W.blocks(1)
    return [W.verdict(d) for d in demands]


def child_of(W, o, o_key, amount, tag=b"c"):
    specs = [{"user": o_key.pub, "amount": amount, "release": sha256(b"held-release-" + tag)}]
    [(n, n_sig)] = W.D.reissue(o.hash(), specs, signed(o_key, "reissue", o, spec_details(specs)))
    return n, n_sig


# H1. A note and the note made from it are demanded in ONE block, the secret that wakes the new one never told
# before. The tag of the demand on the new note is the old note's release secret. Whichever is planned first, the
# keeper pays once.
for first in ("old", "new"):
    W = World(window=16)
    o, o_sig, o_key, o_s, o_k = W.live_note(60_000)
    n, n_sig = child_of(W, o, o_key, 60_000)
    coins = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(2)]
    on_o = build_demand(o, o_k, coins[0], W.purse, W.purse_script, p2wsh(W.purse_script))
    on_n = build_demand(n, o_s, coins[1], W.purse, W.purse_script, p2wsh(W.purse_script))
    W.bulletin[on_o.txid], W.bulletin[on_n.txid] = (o, o_sig), (n, n_sig)
    with W.chain.block():
        for tx in ((on_o, on_n) if first == "old" else (on_n, on_o)):
            assert W.chain.submit(tx).ok
    verdicts = settle(W, [on_o, on_n])
    assert all(v in GOOD for v in verdicts) and keeper_paid(W, o, n) == 60_000 and W.K.audit() == [], verdicts
    print(f"held H1 ({first} first): old and new note demanded in one block -> {verdicts}, paid once: {keeper_paid(W, o, n)}")
    W.close()

# H2. The owner asks for the OLD note to be paid on the chain between the block that holds a demand on the NEW
# note and the keeper's look. One payment; the new note reads VOID.
W = World(window=16)
o, o_sig, o_key, o_s, o_k = W.live_note(60_000)
n, n_sig = child_of(W, o, o_key, 60_000)
on_n = W.demand(n, n_sig, o_s)
W.D.withdraw_on_chain(o.hash(), signed(o_key, "withdraw on chain", o, [n.hash().hex()]))
verdicts = settle(W, [on_n])
assert verdicts == [VOID] and keeper_paid(W, o, n) == 60_000 and W.K.audit() == [], verdicts
print(f"held H2: old note withdrawn on chain while a demand on the new one is unread -> {verdicts}, paid once")
W.close()


def alice_and_bob(W, amount=60_000):
    a, a_sig, a_key, a_s, a_k = W.live_note(100_000)
    b_key, b_s = W.user("bob"), sha256(b"bob-release")
    b, b_sig, inv = W.D.deposit(b_key.pub, amount, sha256(b_s), "bob")
    specs = [{"user": a_key.pub, "amount": amount, "release": sha256(b"p-release"), "payout": inv.payment_hash,
              "consent": b_key.sign_msg(consent_message(b.hash()))},
             {"user": a_key.pub, "amount": 100_000 - amount, "release": sha256(b"c-release")}]
    [(p, p_sig), (c, c_sig)] = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
    W.D.tell(a_s)
    return a, a_key, a_s, b, b_sig, b_key, inv, p, p_sig, c


# H3. Rule K14. Alice demands her pay note and, before the keeper has looked, asks for the payment inside.
W = World(window=16)
a, a_key, a_s, b, b_sig, b_key, inv, p, p_sig, c = alice_and_bob(W)
on_p = W.demand(p, p_sig, a_s)
W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
verdicts = settle(W, [on_p])
assert verdicts == [SETTLED] and keeper_paid(W, p) == 0 and W.K.recs[b.hash()].state == LIVE and W.K.audit() == []
print(f"held H3: demand on a pay note, then the payment inside before the keeper looks -> {verdicts}, nothing paid on chain, Bob's note live")
# ... and the other order: the keeper has planned to pay Alice on the chain. The payment inside is refused.
W2 = World(window=16)
a, a_key, a_s, b, b_sig, b_key, inv, p, p_sig, c = alice_and_bob(W2)
on_p = W2.demand(p, p_sig, a_s)
W2.tick()
try:
    W2.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
    raise AssertionError("FINDING: paid inside after the note was paid on the chain")
except Refused:
    pass
verdicts = settle(W2, [on_p])
assert verdicts == [PAID_EARLIER] and W2.K.recs[b.hash()].state == DORMANT and keeper_paid(W2, p) == p.amount
print(f"held H3b: the keeper pays the pay note on chain first -> payment inside refused, Bob's note asleep, {verdicts}")
W.close(), W2.close()

# H4. Rule K14. Alice pays her pay note's address herself, waits until that is buried, then has Bob paid inside.
# One note is owed for one deposit: Bob's.
W = World(window=16)
a, a_key, a_s, b, b_sig, b_key, inv, p, p_sig, c = alice_and_bob(W)
W.chain.faucet(p.pay_spk(), p.amount)  # Alice's own coin, to her own note's address
W.blocks(4)
W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
on_p = W.demand(p, p_sig, a_s)
on_b = W.demand(b, b_sig, W.D.activation_secret(b.hash()))
verdicts = settle(W, [on_p, on_b])
assert verdicts[0] in GOOD and verdicts[1] == PAID_EARLIER and W.K.audit() == []
assert keeper_paid(W, p) == p.amount and keeper_paid(W, b) == b.amount, "p holds Alice's own coin only; b was paid once"
print(f"held H4: Alice pays her own pay note's address, then pays Bob inside -> {verdicts}; the keeper paid only Bob's note")
W.close()

# H5. A signed request to be paid on the chain, sent a second and third time after it was granted.
W = World(window=16)
n, sig, key, s, k = W.live_note(50_000)
ask = signed(key, "withdraw on chain", n, [])
W.D.withdraw_on_chain(n.hash(), ask)
for _ in range(2):
    W.blocks(1)
    try:
        W.D.withdraw_on_chain(n.hash(), ask)
        raise AssertionError("FINDING: a second payment")
    except Refused:
        pass
assert keeper_paid(W, n) == 50_000 and W.K.recs[n.hash()].state == ON_CHAIN and W.K.audit() == []
print("held H5: a request to be paid on the chain sent again twice -> refused, paid once, books still 'paying on chain'")
W.close()

# H6. A payment over Lightning is held; the owner tells the keeper the release secret; then takes the payment; then
# demands. Paid once, over Lightning.
W = World(window=20)
n, sig, key, s, k = W.live_note(50_000)
own = W.net.node("own", own_software=True)
inv = own.invoice(n.amount, payment_hash=n.release, final_wait=3)
W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
W.D.tell(s)
assert W.K.recs[n.hash()].state == DEAD
d = W.demand(n, sig, k)
own.settle(s)
verdicts = settle(W, [d])
sent = sum(p.amount for p in W.net.payments if p.payer == "keeper" and p.state == "succeeded")
assert verdicts == [SETTLED] and keeper_paid(W, n) == 0 and sent == 50_000 and W.K.audit() == []
print(f"held H6: secret told while the payment is held, then taken -> {verdicts}, paid once over Lightning, nothing on chain")
W.close()

# H7. The judge. A keeper (dishonest here) answers with a pointer at an output that pays the note but confirms
# AFTER the answer, with a pointer at the demand's own change, and with the secret that WAKES the note.
W = World(window=16)
n, sig, key, s, k = W.live_note(50_000)
ks = W.D.coins.script
for what in ("a payment that comes later", "the demand's own change", "the activation secret"):
    d = W.demand(n, sig, k)
    marker = (d.txid, 0, d.vout[0].value)
    if what == "a payment that comes later":
        coin = W.chain.faucet(W.D.coins.spk, 60_000)
        later = Tx(vin=[TxIn(coin[0], coin[1])], vout=[TxOut(50_000, n.pay_spk()), TxOut(60_000 - 50_000 - FEE, W.D.coins.spk)])
        later.vin[0].witness = [sign_input(W.keeper_key, later, 0, ks, 60_000), ks]
        ans = answer_with_ref(n, W.keeper_key, marker, later.txid, 0, W.D.coins.spk)
        assert W.chain.submit(ans).ok and W.chain.submit(later).ok
    elif what == "the demand's own change":
        ans = answer_with_ref(n, W.keeper_key, marker, d.txid, 2, W.D.coins.spk)
        assert W.chain.submit(ans).ok
    else:
        ans = answer_with_secret(n, W.keeper_key, marker, k, W.D.coins.spk)
        assert W.chain.submit(ans).ok
    assert W.verdict(d) == BAD_ANSWER, (what, W.verdict(d))
    print(f"held H7: a keeper answers with {what} -> {W.verdict(d)}")
W.close()

# H8. The user's demand itself pays the note's address (output 2). The keeper pays the note itself while that is
# not buried, and a second demand later is answered with a pointer. The keeper has paid once.
W = World(window=16)
n, sig, key, s, k = W.live_note(50_000)
coin = W.chain.faucet(p2wsh(W.purse_script), 200_000)
d1 = Tx(vin=[TxIn(coin[0], coin[1])],
        vout=[TxOut(n.marker_min, p2wsh(marker_script(n))), tag_output(k), TxOut(50_000, n.pay_spk()),
              TxOut(200_000 - n.marker_min - 50_000 - FEE, p2wsh(W.purse_script))])
d1.vin[0].witness = [sign_input(W.purse, d1, 0, W.purse_script, 200_000), W.purse_script]
assert W.chain.submit(d1).ok
W.bulletin[d1.txid] = (n, sig)
v1 = settle(W, [d1])
d2 = W.demand(n, sig, k)
v2 = settle(W, [d2])
from_keeper = sum(tx.vout[i].value for tx, own, _h in W.D.sent.values() if own
                  for i in range(len(tx.vout)) if tx.vout[i].spk == n.pay_spk())
assert v1 == [PAID_EARLIER] and v2 == [PAID_EARLIER] and from_keeper == 50_000 and W.K.audit() == []
print(f"held H8: a demand that pays its own note's address -> {v1 + v2}, the keeper paid {from_keeper} once")
W.close()

print("all held")

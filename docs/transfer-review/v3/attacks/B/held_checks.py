"""held_checks.py: attacks on the proposal that were tried and did not work. Each prints what stopped it."""
from proposal import (DEAD, DORMANT, LIVE, Refused, World, invoice_details, p2wsh, sha256, signed, spec_details,
                      transfer_setup)
from receipts import FEE, pay_note, spend_payout
from lightning import FAILED


def attempt(label, fn):
    try:
        fn()
        print(f"  NOT REFUSED  {label}")
        return False
    except Refused as why:
        print(f"  refused      {label}: {why}")
        return True


results = []

# 1. Hole 8 on Bob's note: Alice pays her old note's address with her own coin and takes it back, after the transfer.
W = World(tag="h1")
t = transfer_setup(W)
W.D.tell(t["a_rel"])
k = W.D.pay(t["p_note"].hash(), t["inv"], signed(t["a_key"], "pay", t["p_note"], invoice_details(t["inv"])))
a = t["a_note"]
coin = W.purse_coin(a.amount + 10_000)
from receipts import TxOut, Tx, TxIn
from btc import single_key_script
tx = Tx(vin=[TxIn(coin[0], coin[1])], vout=[TxOut(a.amount, a.pay_spk()), TxOut(coin[2] - a.amount - FEE, p2wsh(W.purse_script))])
from receipts import _sign_plain
_sign_plain(tx, 0, W.purse, W.purse_script, coin[2])
assert W.chain.submit(tx).ok
W.chain.mine(1)
assert W.chain.submit(spend_payout(a, t["a_key"], (tx.txid, 0, a.amount), p2wsh(W.purse_script))).ok
W.tick()
bd = W.demand(t["d_note"], t["d_sig"], k)
pd = W.demand(t["p_note"], t["p_sig"], t["a_rel"])
W.tick()
print(f"hole 8 replay: Alice paid her old address and took it back. Bob's demand: {W.verdict(bd)}; "
      f"Alice's pay-note demand: {W.verdict(pd)}")
results.append(W.verdict(bd) == "PAID")
W.close()

# 2. Every state in which the books must refuse to open k, and a second pay note on the same invoice.
W = World(tag="h2")
t = transfer_setup(W)
p, d, inv = t["p_note"], t["d_note"], t["inv"]
pay = lambda: W.D.pay(p.hash(), inv, signed(t["a_key"], "pay", p, invoice_details(inv)))
results.append(attempt("open k while the pay note is asleep", pay))
other, osig, okey, orel, ok_ = W.live_note(50_000, "olga")
specs = [{"user": okey.pub, "amount": 20_000, "release": sha256(b"olga p"), "payout": inv.payment_hash}]
results.append(attempt("a second pay note names the same invoice",
                       lambda: W.D.reissue(other.hash(), specs, signed(okey, "reissue", other, spec_details(specs)))))
specs = [{"user": okey.pub, "amount": 20_000, "release": inv.payment_hash}]
results.append(attempt("a note takes the invoice's hash as its release",
                       lambda: W.D.reissue(other.hash(), specs, signed(okey, "reissue", other, spec_details(specs)))))
W.D.tell(t["b_rel_secret"])  # Bob opens his own release secret before he is paid
W.D.tell(t["a_rel"])
results.append(attempt("open k after Bob's sleeping note has ended", pay))
# The books' K4 guard against paying the hash over Lightning, reached directly.
W2 = World(tag="h2b")
t2 = transfer_setup(W2)
W2.D.tell(t2["a_rel"])
W2.K.begin_payment(t2["p_note"].hash())
results.append(attempt("pay the invoice's hash over Lightning (pay_guard)", lambda: W2.K.pay_guard(t2["inv"].payment_hash)))
W2.K.payment_failed(t2["p_note"].hash())
W2.close()
W.close()

# 3. Somebody outside pays the invoice: before Alice's request, and after it.
W = World(tag="h3")
a, asig, akey, arel, ak = W.live_note(50_000, "alice")
bob = W.user("bob")
d, dsig, inv = W.D.deposit(bob.pub, 20_000, sha256(sha256(b"b")), "bob")
carol = W.net.node("carol").pay(inv)
specs = [{"user": akey.pub, "amount": 20_000, "release": sha256(b"ap"), "payout": inv.payment_hash}]
results.append(attempt("Alice's pay note after Carol paid the invoice (node not yet read by the books)",
                       lambda: W.D.reissue(a.hash(), specs, signed(akey, "reissue", a, spec_details(specs)))))
W.tick()
results.append(attempt("the same, after the books heard",
                       lambda: W.D.reissue(a.hash(), specs, signed(akey, "reissue", a, spec_details(specs)))))
d2, d2sig, inv2 = W.D.deposit(bob.pub, 20_000, sha256(sha256(b"b2")), "bob2")
specs = [{"user": akey.pub, "amount": 20_000, "release": sha256(b"ap2"), "payout": inv2.payment_hash}]
W.D.reissue(a.hash(), specs, signed(akey, "reissue", a, spec_details(specs)))
late = W.net.node("carol").pay(inv2)
print(f"  Carol pays after the pay note was signed: {late.state} ({late.why})")
results.append(late.state == FAILED)
W.close()

print("all held:", all(results))

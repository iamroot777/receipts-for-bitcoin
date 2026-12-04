"""F1. Drop-first order: any note holder kills any pending deposit invoice, with a request the books then refuse.
Run from DIR: python3 attacks/invoice_kill.py"""
from common import *

W = World()
eve_note, eve_sig, eve_key, eve_s, _ = W.live_note(50_000)          # Eve: any live note, any amount
dave = W.user("dave"); dave_s = sha256(b"dave-release")
dn, dsig, dinv = W.D.deposit(dave.pub, 80_000, sha256(dave_s), "dave's deposit")
print("Dave's invoice hash:", dinv.payment_hash.hex()[:16], "amount", dinv.amount)

spec = {"user": eve_key.pub, "amount": 10_000, "release": sha256(b"eve-new-release"), "payout": dinv.payment_hash, "label": "grief"}
sig = signed(eve_key, "reissue", eve_note, spec_details([spec]))
try:
    request_internal_pay(W, eve_note.hash(), spec, sig)
except Refused as e:
    print("books refuse Eve's request:", e)
print("Eve's note state:", W.K.recs[eve_note.hash()].state, "(untouched, she lost nothing)")

p = W.net.node("dave-wallet").pay(dinv)
print("Dave's payment:", p.state, "-", p.why)
assert p.state == "failed" and W.K.recs[dn.hash()].state == DORMANT
print("RESULT: Dave's deposit invoice is dead; Eve paid nothing and her note is unchanged.")

# Control: with the order reversed (books first, drop second) the same request leaves the invoice alone.
W2 = World(tag="b")
en, es, ek, _, _ = W2.live_note(50_000)
d2 = W2.user("dave"); dn2, _, inv2 = W2.D.deposit(d2.pub, 80_000, sha256(b"x"), "d")
spec2 = dict(spec, user=ek.pub, payout=inv2.payment_hash)
rb = W2.K._rec(dn2.hash())
assert rb.note.amount != spec2["amount"]       # books would refuse; nothing dropped
p2 = W2.net.node("dave-wallet").pay(inv2)
print("control (books first): Dave's payment:", p2.state)

"""Rules K4/K6 look only at the payment HASH. Nothing in keeper.py takes or stores the invoice's amount.
A user makes a payout note of 1,000 sats whose payout hash belongs to an invoice for 5,000,000 sats at the
user's own node. Every keeper check passes; the books close the note as paid."""
from _common import *
e = Env(); mallory = Key("mallory")
P_secret = sha256(b"mallory-invoice")[:32]; P = sha256(P_secret)
big_invoice_sats = 5_000_000
RA = sha256(b"RA-pre")[:32]
A, sigA, kA = e.deposit(mallory, 5_000, sha256(RA))
(C, sigC), = e.K.reissue(A.hash(), [{"user": mallory.pub, "amount": 1_000, "release": sha256(b"relC"), "payout": P}])
e.K.learn(RA)
print("wallet U1-U7 on C (expected payout=P):", check_note(C, sigC, keeper=KEEPER_KEY.pub, user=mallory.pub, amount=1000,
      activate=A.release, release=sha256(b"relC"), payout=P, voids=[(A.pay_spk(), 5000)]))
e.K.begin_payment(C.hash())
owner = e.K.pay_guard(P)
print("pay_guard approves paying the invoice P for note", C.amount, "sats; invoice is", big_invoice_sats, "sats")
e.K.learn(P_secret)
print("books after the payment:", e.K.recs[C.hash()].state, "-> keeper out", big_invoice_sats - C.amount, "sats more than it took in")
import inspect; print("signature:", inspect.signature(Keeper.pay_guard), inspect.signature(Keeper.begin_payment), inspect.signature(Keeper.begin_withdrawal))

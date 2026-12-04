"""Class 1/5. D5 and the answer margin are computed from the keeper's one configured window (Driver.longest_wait,
Keeper.window), but every note carries its own signed window_blocks and the judge and the marker use that one.
A keeper whose configured window changes (or a book that holds notes of two windows) pays Lightning payments
that outlast the SHORTER notes' windows. Honest keeper, awake at every block, gets a DEFAULT."""
from common import *

W = World(window=12)                      # the keeper's window when the note is signed
a, a_sig, a_key, a_s, a_k = W.live_note(amount=50_000)
print("note window:", a.window, "driver longest_wait:", W.D.longest_wait)
# operator changes configuration to a longer window for NEW notes (books and driver rebuilt with the same records)
W.K.window = 40
W.D.longest_wait = 40 - 2 - 0 - 3
print("after config change: driver longest_wait:", W.D.longest_wait, "(the old note still has window", a.window, ")")
crowd = W.net.node("payee", own_software=True)
inv = crowd.invoice(50_000, payment_hash=sha256(a_s), final_wait=30)
W.D.withdraw(a.hash(), inv, signed(a_key, "withdraw", a, invoice_details(inv)))   # accepted: 30 <= 35
print("payment accepted, state:", W.K.recs[a.hash()].state)
d = W.demand(a, a_sig, a_k)               # Alice (payee holds the HTLC) demands her own note
W.blocks(a.window)                        # the note's window passes; the payee still holds
took = W.take_back(a, a_key, d)
print("user takes the marker back after the note's own window:", took, "| verdict:", W.verdict(d))
print("keeper log tail:", W.D.log[-2:])

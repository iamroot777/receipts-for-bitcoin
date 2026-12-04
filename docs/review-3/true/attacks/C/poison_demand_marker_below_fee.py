"""Attack: one valid demand whose marker is smaller than the flat FEE crashes the keeper's answer loop, for every user.

Keeper(marker_min=...) accepts any 0..MAX (K11 / note_problem). receipts.answer_with_secret / _ref build the
output `value - FEE`, which is negative for a marker under FEE (600 sats in this prototype). The exception is not
Refused; Driver._answer_demands does not catch it and does not delete the demand, so every later step() dies on the
same demand first. Other users' demands, posted later, are never answered.

Run: python3 attacks/poison_demand_marker_below_fee.py
"""
from _world import World, p2wsh  # noqa: F401
import receipts

w = World(window=12, marker_min=500, tag="poison")          # a keeper that signs marker_min = 500 sats
a = w.live_note()
b = w.live_note()
(na, siga, ka, ra, acta), (nb, sigb, kb, rb, actb) = a, b

# user A's note is already ended by a Lightning payment (keeper holds the release secret), so the answer is
# an "answer with a secret": the cheapest, most ordinary answer there is.
w.D.tell(ra)
print("note A ended by its release secret:", w.K.recs[na.hash()].state)

da = w.demand(na, siga, acta, marker_value=500)             # valid: value >= marker_min
print("demand A (marker 500 sats) valid per judge:", receipts.check_demand(na, siga, da) is None)
crash = None
try:
    w.tick()
except Exception as e:
    crash = e
print("keeper step() on demand A raised:", type(crash).__name__, "-", crash)

db = w.demand(nb, sigb, actb, marker_value=2000)                            # user B, an ordinary demand, posted afterwards
w.D.tell(rb)                                                # B's note is ended too: B is trivially answerable
for _ in range(12):
    w.chain.mine(1)
    try:
        w.D.step()
    except Exception as e:
        last = e
print("every later step() still raises:", type(last).__name__)
print("demand B answered?", w.chain.spender(db.txid, 0) is not None)
tb = w.take_back(nb, kb, db)
print("user B takes the marker back:", "accepted" if tb.ok else tb)
print("verdict on B's demand:", w.verdict(db))
w.close()

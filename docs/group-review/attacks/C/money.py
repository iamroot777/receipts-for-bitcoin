"""Arithmetic on the document's own numbers (sizes from group_demand.measure, shares from the demo). INFERENCE, not a run of a keeper."""
import sys
sys.path.insert(0, "../proto")
from chain import Chain
import group_demand as gd
from receipts import NOTE_FEE, FEE
c = Chain()
d1, b1, _a1, s1, p1 = gd.measure(1, c)
dN, bN, _aN, sN, pN = gd.measure(250, c)
alone_d, alone_back, _ = gd.alone()
entry_demand = (dN - d1) / 249          # vbytes the demand grows by per extra person
entry_pay_out = 43                      # vbytes of one more output in the keeper's payment (receipts.NOTE_FEE comment)
share = 300                             # sats each further person adds to the marker (group_demand.measure, 300*(people-1))
print("demand grows %.1f vb per entry; answer by pointer %d vb; alone: demand %d vb" % (entry_demand, pN, alone_d))
print("rate  attacker-outlay/entry  keeper-net-loss/entry  | single: attacker  keeper")
for f in (4, 10, 37, 55, 100, 400):
    A = entry_demand * f + share
    K = entry_pay_out * f - share
    A1 = alone_d * f + 1500 + 0           # one demand alone, marker lost to keeper
    K1 = (entry_pay_out + pN) * f - 1500  # payment output + pointer answer, less the marker it gets
    print("%4d  %8.0f  %8.0f  ratio %.2f | %8.0f %8.0f ratio %.2f" % (f, A, K, K / A, A1, K1, K1 / A1))

"""Sanity: my version of the proposal answers a plain demand."""
from pworld import *
W = pworld(window=20)
n, sig, key, s, k = W.live_note()
d = W.demand(n, sig, k)
W.tick()
for _ in range(12):
    W.blocks(1)
print(W.verdict(d), W.D.log[-4:], W.K.audit())
W.close()

"""dust_band.py: the user picks the marker's value (>= marker_min). The driver answers a secret/pointer demand with the
marker alone when marker > FEE. For marker in (FEE, FEE+dust) the answer's only output is dust: the chain MODEL accepts
it, Bitcoin Core's default policy would not relay it (argued, not run). Honest keeper then cannot get its answer in.
Only bites when marker_min < FEE + dust_threshold, which the repo's own tests (marker_min=500) configure.
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))
sys.argv = sys.argv[:1]
from reorg_fuzz import World, signed  # noqa
from btc import sha256
from receipts import FEE
import receipts

DUST_P2WSH = 330  # Bitcoin Core default dust limit for a P2WSH output at 3000 sat/kvB (policy.cpp GetDustThreshold: 3*(43+67)=330)

W = World(window=12, marker_min=500)
key = W.user("u"); s = sha256(b"r1"); n, sig, inv = W.D.deposit(key.pub, 50_000, sha256(s), "d")
p = W.net.node("c").pay(inv); W.tick()
W.D.tell(s)  # note ended by release: a demand is answered with the secret
d = W.demand(n, sig, p.secret, marker_value=FEE + 100)  # a legal marker (>= 500)
W.tick()
ans = W.chain.spender(d.txid, 0)[0]
print("marker value:", d.vout[0].value, " FEE:", FEE)
print("answer outputs (value):", [o.value for o in ans.vout])
print("answer pays", ans.vout[0].value, "sats to the keeper; dust threshold for P2WSH =", DUST_P2WSH)
assert ans.vout[0].value < DUST_P2WSH
print("=> a default-policy node would refuse this answer as dust; the keeper's driver has no dust rule and would retry the same tx forever")

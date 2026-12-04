"""plan_answer(note_hash, activation_secret, chain) is documented as the place that decides whether a demand
is valid ('ignore: the demand is not valid'). It never sees the marker value, so a demand the judge calls
INVALID (marker below marker_min) still moves the books to 'paying on chain' and voids pending children (K8)."""
from _common import *
e = Env(); alice = Key("alice")
SA, SB = sha256(b"a")[:32], sha256(b"b")[:32]
A, sigA, kA = e.deposit(alice, 100_000, sha256(SA))
(B, sigB), = e.K.reissue(A.hash(), [{"user": alice.pub, "amount": 100_000, "release": sha256(SB), "payout": None}])
d = build_demand(A, kA, e.coin(), e.coins, e.cs, p2wsh(e.cs), marker_value=400)   # asks 1500
assert e.chain.submit(d).ok; e.bulletin[d.txid] = (A, sigA)
print("keeper recognises the marker:", e.K.note_for_marker(d.vout[0].spk) == A.hash())
print("judge:", e.verdict(d)["outcome"], "-", e.verdict(d)["detail"])
print("plan_answer:", e.K.plan_answer(A.hash(), kA, e.chain)[0], "| A =", e.K.recs[A.hash()].state)

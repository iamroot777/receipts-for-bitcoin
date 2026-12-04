"""check_demand never asks who posts the demand. Anyone who knows the activation secret (the payer's
routing nodes in real Lightning; anyone watching the keeper's on-chain claim in the stand-in) can post it.
The honest keeper must answer: it pays the user on the chain, and every pending note made from it is void (K8)."""
from _common import *
e = Env(); alice, bob = Key("alice"), Key("bob")
SA, SB = sha256(b"a")[:32], sha256(b"b")[:32]
A, sigA, kA = e.deposit(alice, 100_000, sha256(SA))
(B, sigB), = e.K.reissue(A.hash(), [{"user": alice.pub, "amount": 100_000, "release": sha256(SB), "payout": None}])
# a stranger who only knows kA (not Alice's key, not the note signature held by Alice; the keeper has both)
stranger = Key("stranger"); scs = single_key_script(stranger.pub)
coin = e.chain.faucet(p2wsh(scs), 50_000)
d = build_demand(A, kA, coin, stranger, scs, p2wsh(scs))
assert e.chain.submit(d).ok
print("check_demand on stranger's demand:", check_demand(A, sigA, d))
plan = e.K.plan_answer(A.hash(), kA, e.chain)
print("keeper plan:", plan[0], "| A =", e.K.recs[A.hash()].state)
ans = answer_with_payment(A, KEEPER_KEY, (d.txid, 0, MARKER_MIN), e.kcoin(), e.kcs, p2wsh(e.kcs))
assert e.chain.submit(ans).ok
e.K.record_on_chain_payment(A.hash(), ans.txid, 0)
e.K.learn(SA)  # Alice later opens R as planned
print("Alice's pending note B in the books:", e.K.recs[B.hash()].state, "(void: A was paid on the chain)")
print("stranger lost marker:", MARKER_MIN, "- it went to the keeper; Alice never asked for any of this")

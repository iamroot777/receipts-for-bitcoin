"""Same family as a3, but Alice is paid: she hands Bob B and R (so Bob sees B live: sha256(R) == B.activate),
Bob pays her off-chain, then she demands A. The honest keeper pays A on the chain (R unknown to it, K8 applies).
Bob's B is void. Alice holds A's money AND Bob's payment. Needs children that name a user other than the parent's."""
from _common import *
e = Env(); alice, bob = Key("alice"), Key("bob")
SA, SB = sha256(b"a")[:32], sha256(b"b")[:32]
A, sigA, kA = e.deposit(alice, 100_000, sha256(SA))
(B, sigB), = e.K.reissue(A.hash(), [{"user": bob.pub, "amount": 100_000, "release": sha256(SB), "payout": None}])
print("Bob's wallet accepts B:", check_note(B, sigB, keeper=KEEPER_KEY.pub, user=bob.pub, amount=100_000,
      activate=A.release, release=sha256(SB), voids=[(A.pay_spk(), 100_000)]) == [], "| B live by sha256(R)==activate:", sha256(SA) == B.activate)
dA = e.demand(A, sigA, kA)                       # Alice demands A; R never went to the keeper
plan = e.K.plan_answer(A.hash(), kA, e.chain); print("keeper on Alice's demand:", plan[0])
ans = answer_with_payment(A, KEEPER_KEY, (dA.txid, 0, MARKER_MIN), e.kcoin(), e.kcs, p2wsh(e.kcs)); assert e.chain.submit(ans).ok
e.K.record_on_chain_payment(A.hash(), ans.txid, 0)
dB = e.demand(B, sigB, SA)                       # Bob demands with R in the tag
plan = e.K.plan_answer(B.hash(), SA, e.chain); print("keeper on Bob's demand:", plan[0])
ansB = answer_with_ref(B, KEEPER_KEY, (dB.txid, 0, MARKER_MIN), plan[1], plan[2], p2wsh(e.kcs)); assert e.chain.submit(ansB).ok
print("verdicts: A ->", e.verdict(dA)["outcome"], "| B ->", e.verdict(dB)["outcome"])

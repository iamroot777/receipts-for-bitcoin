"""keeper.deposit_collected(h) wakes ANY dormant note, including a child whose parent's release is not public.
A child must wake only when its parent's release secret is public (K8's assumption). Called on a child
(e.g. by an HTLC watcher that maps 'payment hash == note.activate' to a note: a child's activate is the parent's
release hash, which is also the hash of the user's own invoice), the same value can be paid twice."""
from _common import *
e = Env(); alice = Key("alice")
RA, RB = sha256(b"ra")[:32], sha256(b"rb")[:32]
A, sigA, kA = e.deposit(alice, 100_000, sha256(RA))
(B, sigB), = e.K.reissue(A.hash(), [{"user": alice.pub, "amount": 100_000, "release": sha256(RB), "payout": None}])
e.K.deposit_collected(B.hash())                       # the unexpected call
print("B state:", e.K.recs[B.hash()].state, "| A state:", e.K.recs[A.hash()].state)
e.K.pay_guard(e.K.begin_withdrawal(B.hash())); e.K.learn(RB)     # Lightning payout of B: 100000 out
print("after LN payout of B: B =", e.K.recs[B.hash()].state, "| A =", e.K.recs[A.hash()].state)
d = e.demand(A, sigA, kA)
print("plan on A:", e.K.plan_answer(A.hash(), kA, e.chain)[0], "-> 100000 more on chain; took in 100000, pays 200000")

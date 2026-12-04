"""Alice's note A is turned into B for Bob. Alice opens A's release (B wakes). Then Alice pays A's own
address from her own coin and takes it straight back. The judge calls B void. The keeper owes Bob nothing,
and was never paid or released by Bob."""
from _common import *
e = Env(); alice, bob = Key("alice"), Key("bob")
SA, SB = sha256(b"a")[:32], sha256(b"b")[:32]
A, sigA, kA = e.deposit(alice, 100_000, sha256(SA))
(B, sigB), = e.K.reissue(A.hash(), [{"user": bob.pub, "amount": 100_000, "release": sha256(SB), "payout": None}])
print("wallet (Bob) accepts B:", check_note(B, sigB, keeper=KEEPER_KEY.pub, user=bob.pub, amount=100_000,
      activate=A.release, release=sha256(SB), voids=[(A.pay_spk(), 100_000)]) == [])
e.K.learn(SA)
print("books: A =", e.K.recs[A.hash()].state, " B =", e.K.recs[B.hash()].state)
# Alice pays A's address 100000 from her own coin, then spends it back
pay = pay_note(A, e.coin(), e.coins, e.cs, p2wsh(e.cs))
assert e.chain.submit(pay).ok
back = spend_payout(A, alice, (pay.txid, 0, 100_000), p2wsh(single_key_script(alice.pub)))
assert e.chain.submit(back).ok
print("Alice's own coin is back in her hands: spend accepted")
# Bob demands B (activate = A.release = SA, public once Alice opened it)
d = e.demand(B, sigB, SA)
plan = e.K.plan_answer(B.hash(), SA, e.chain)
print("keeper plan:", plan[0])
ans = answer_with_ref(B, KEEPER_KEY, (d.txid, 0, MARKER_MIN), plan[1], plan[2], p2wsh(e.kcs))
assert e.chain.submit(ans).ok
print("verdict on Bob's demand:", e.verdict(d)["outcome"])
# the same, but Bob's books-side view before the demand: keeper still thought B was owed

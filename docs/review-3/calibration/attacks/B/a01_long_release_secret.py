"""a01: a release secret that is not 32 bytes.

The user picks the release secret; the keeper only ever sees its hash until
the user opens it. In flow 6.4 the user opens it to the keeper off the chain.
Keeper.learn() takes a secret of any length. The judge only accepts a
32-byte secret as evidence (receipts.judge_spend: `len(data) == 32`).

So: the user opens a 33-byte release secret, gets the new note paid, then
demands the old note. The honest keeper does exactly what plan_answer says
and shows the secret. The judge calls that a default (BAD ANSWER), and the
default proof verifies. The keeper has no other evidence: the note ended by
the secret, nothing went to its address.
"""
from world import *  # noqa: F401,F403
from world import Wallet, deposit, post_demand, honest_answer, lightning_pay, WINDOW, MARKER_MIN, read_secret
from btc import Key, sha256
from chain import Chain
from keeper import Keeper, DEAD, LIVE
from receipts import htlc_claim, BAD_ANSWER
from wallet import check_note
from watcher import Watcher
from proof import build_default_proof, verify_default_proof

chain = Chain()
kkey = Key("a01-keeper")
K = Keeper(kkey, WINDOW, MARKER_MIN)
kw = Wallet(chain, kkey, 4)
aw = Wallet(chain, Key("a01-alice-coins"), 6)
u1, u2 = Key("a01-alice/1"), Key("a01-alice/2")

r_old = b"\x5a" * 33          # 33 bytes: the user's own choice
r_new = sha256(b"a01 new note release")  # an ordinary 32-byte secret

P, sigP, kP = deposit(chain, K, kkey, kw, aw, u1.pub, 100_000, sha256(r_old), "old")
print(f"old note live, release secret is {len(r_old)} bytes (the keeper saw only its hash)")

[(C, sigC)] = K.reissue(P.hash(), [{"user": u2.pub, "amount": 100_000, "release": sha256(r_new), "label": "new"}])
assert not check_note(C, sigC, keeper=kkey.pub, user=u2.pub, amount=100_000, activate=P.release,
                      release=sha256(r_new), voids=[(P.pay_spk(), P.amount)], min_window=WINDOW)
K.learn(r_old)  # 6.4 step 3: the user opens the old release secret to the keeper, off the chain
print(f"after the user opens it: old note is {K.recs[P.hash()].state}, new note is {K.recs[C.hash()].state}")
assert K.recs[P.hash()].state == DEAD and K.recs[C.hash()].state == LIVE

# The new note is withdrawn over "Lightning" (the demo's stand-in), the honest way.
h = K.begin_withdrawal(C.hash())
coin, hs = lightning_pay(chain, K, kkey, kw, h, aw.key, 100_000)
tx = htlc_claim(hs, aw.key, coin, r_new, aw.spk)
assert chain.submit(tx).ok
K.learn(read_secret(chain, coin))
print("new note paid to the user: 100000 sats. Keeper paid out exactly once.")

# Now the user demands the OLD note.
marker, d = post_demand(chain, aw, P, kP)
plan, ans = honest_answer(chain, K, kkey, kw, P, marker, kP)
print(f"keeper's plan for the demand on the old note: {plan[0]} ({len(plan[1])}-byte secret)")
row = [r for r in Watcher(chain, {d.txid: (P, sigP)}).scan() if r["demand_txid"] == d.txid][0]
print(f"watcher verdict: {row['outcome']}: {row['detail']}")
ok, why = verify_default_proof(build_default_proof(chain, P, sigP, d.txid), chain.merkle_root)
print(f"default proof verifies: {ok}: {why}")
assert row["outcome"] == BAD_ANSWER and ok

# What else could the keeper have done? The books refuse an on-chain payment (the note ended):
try:
    K.begin_on_chain_payout(P.hash())
except Exception as e:
    print(f"books refuse to pay the old note again: {e}")
print("RESULT: honest keeper, one payment, and a valid default proof against it. Its only escape is a second payment.")

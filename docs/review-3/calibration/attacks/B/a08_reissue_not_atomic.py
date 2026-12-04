"""a08: Keeper.reissue is not atomic, so a malformed request breaks K2 and K3 in the books.

reissue() checks K1-K3, K5, K10, claims the hashes, then signs and files the
new notes one by one, and only at the end sets the old note to REISSUED. If
building the second note raises (here: the request simply leaves out "user"
for the second note, which raises KeyError, not Refused), the first new note is
already signed and filed, the old note is still LIVE, and K2 has not tripped.
A second, well-formed request is then accepted. When the user opens the old
release secret, every one of these new notes wakes.

Whether a user can then reach the orphan note depends on the keeper's
software (it needs the note's hash). The books themselves now owe more than
they took in, and they will approve paying all of it.
"""
from world import WINDOW, MARKER_MIN
from btc import Key, sha256
from keeper import Keeper, LIVE, DORMANT

K = Keeper(Key("a08-keeper"), WINDOW, MARKER_MIN)
u = Key("a08-user")
r_old = sha256(b"a08 old")
P, _ = K.new_deposit(u.pub, 100_000, sha256(r_old), "deposit")
K.deposit_collected(P.hash())
took_in = P.amount

bad_request = [{"user": u.pub, "amount": 60_000, "release": sha256(b"a08 r1")},
               {"amount": 40_000, "release": sha256(b"a08 r2")}]  # "user" missing
try:
    K.reissue(P.hash(), bad_request)
except Exception as e:
    print(f"first request fails with {type(e).__name__}: {e!r} (not Refused)")
rec = K.recs[P.hash()]
orphans = list(rec.children)
print(f"books after the failure: old note {rec.state}, children filed {len(orphans)}, "
      f"orphan state {K.recs[orphans[0]].state}, amount {K.recs[orphans[0]].note.amount}")
assert rec.state == LIVE and len(orphans) == 1 and K.recs[orphans[0]].state == DORMANT

kids = K.reissue(P.hash(), [{"user": u.pub, "amount": 100_000, "release": sha256(b"a08 r3")}])
print(f"second request accepted (K2 did not trip): a new note of {kids[0][0].amount}")
K.learn(r_old)
live = [h for h in rec.children if K.recs[h].state == LIVE]
owed = sum(K.recs[h].note.amount for h in live)
print(f"user opens the old release secret: {len(live)} new notes live, owing {owed} sats on a {took_in}-sat deposit")
paid = 0
for h in live:
    K.pay_guard(K.begin_withdrawal(h))
    paid += K.recs[h].note.amount
print(f"books approve withdrawing all of them: paid out {paid}, took in {took_in}")
assert paid > took_in

"""a14: deposit_collected() wakes any sleeping note, not only deposits.

deposit_collected(h) sets DORMANT -> LIVE with no check that the note is a
deposit (my_secret is set) or that its activate secret is known. If the
keeper's software calls it with a new note's hash (made by reissue, waiting
for the old release secret), that note wakes while the old note is still
REISSUED. The old note can then be paid on the chain (begin_on_chain_payout
allows REISSUED) and the new note withdrawn over Lightning. Books only.
"""
from world import WINDOW, MARKER_MIN
from btc import Key, sha256
from keeper import Keeper

K = Keeper(Key("a14-keeper"), WINDOW, MARKER_MIN)
u = Key("a14-user")
P, _ = K.new_deposit(u.pub, 100_000, sha256(b"a14 old"), "d")
K.deposit_collected(P.hash())
[(C, _)] = K.reissue(P.hash(), [{"user": u.pub, "amount": 100_000, "release": sha256(b"a14 new")}])
print(f"before: old {K.recs[P.hash()].state}, new {K.recs[C.hash()].state} (my_secret={K.recs[C.hash()].my_secret})")
K.deposit_collected(C.hash())   # wrong hash passed by the keeper's software
print(f"after deposit_collected(new note): new {K.recs[C.hash()].state}; old release secret known: "
      f"{P.release in K.secrets}")
K.begin_on_chain_payout(P.hash()); K.record_on_chain_payment(P.hash(), "aa" * 32, 0)
K.pay_guard(K.begin_withdrawal(C.hash()))
print("books approved: old note paid on the chain AND new note withdrawn over Lightning = 200000 out, 100000 in")

"""F5. A stranger makes one refused request, and one look of the keeper's software, cost the keeper
(secrets told) x (notes signed), for nothing. Of the kind of holes 41 and 42.

Anyone may show the keeper a secret (rule D6, `Driver.tell`), any 32 bytes, as often as they like, and the
books keep every one for good (`Keeper.secrets`). Anyone may ask for a deposit note and never pay (SPEC 12.16,
known). `Keeper.on_chain_payout_abandoned` then learns EVERY secret again, and `Keeper.learn` goes over EVERY
note twice for each. That call is made:

  - by `Driver.withdraw_on_chain` whenever it refuses after the books were told (rule D12, coins that do not
    cover, a row that is full). The same signed request can be sent again at once, as often as one likes;
  - by `Driver._pay_what_is_due` at every look, for every demanded note the keeper cannot pay at that look.

While either runs, no demand is answered (hole 41's words). Nothing here costs the stranger a sat: the secrets
are random bytes, the deposits are never paid, and the refused request is refused.

Here the keeper holds 100,000 sats on the chain and one user holds a note of 150,000, which the keeper took in
over Lightning. Its request to be paid on the chain is refused ("the coins ... do not cover this"). Timed and
counted with nothing told, and after a stranger told secrets and asked for deposits.
"""
import os
import time

from world import World, signed

from btc import sha256
from keeper import Refused


def refused_request(told: int, asked: int):
    W = World(window=16, coins=1, coin=100_000)
    n, sig, key, s, k = W.live_note(150_000)
    stranger = W.user("stranger")
    for i in range(asked):
        W.D.deposit(stranger.pub, 1_000, sha256(b"never paid %d" % i))  # a deposit nobody pays for
    for _ in range(told):
        W.D.tell(os.urandom(32))  # a secret of nothing
    learned, real = [0], W.K.learn

    def counted(secret):
        learned[0] += 1
        return real(secret)
    W.K.learn = counted
    ask = signed(key, "withdraw on chain", n, [])
    t = time.time()
    for _ in range(3):  # the same signed request, three times
        try:
            W.D.withdraw_on_chain(n.hash(), ask)
            raise AssertionError("it was granted")
        except Refused as why:
            assert "do not cover" in str(why), why
    took = (time.time() - t) / 3
    assert W.K.audit() == []
    W.close()
    return learned[0] // 3, len(W.K.recs), took


print("secrets told | notes in the books | secrets learned again for ONE refused request | seconds for it")
base = None
for told, asked in ((0, 0), (2_000, 500), (4_000, 1_000), (8_000, 2_000)):
    again, notes, took = refused_request(told, asked)
    base = base or took
    print(f"{told:12d} | {notes:18d} | {again:45d} | {took:8.3f}")
assert took > 100 * base, (took, base)
print(f"RESULT: one refused request costs {took / base:.0f} times what it cost before the stranger came; "
      f"doubling both doubles it twice")

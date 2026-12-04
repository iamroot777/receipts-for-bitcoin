"""Anybody may show the keeper secrets, for nothing. Each one makes every refusal of a payment on the chain slower, for good.

`Keeper.learn` goes over every note of the keeper's, twice, and `Driver.tell` takes any 32 bytes from anybody and keeps them.
`Keeper.on_chain_payout_abandoned` shows the books every secret they hold once more: (secrets) x (notes) steps. It is called
for every request to be paid on the chain that the keeper's coins do not cover or rule D12 refuses, and at every look for every
demand that cannot be paid now. While that runs no demand is answered, whoever's it is (holes 41 and 42 were of this kind).
"""
import time

from common import *


def measure(told, notes):
    W = World(window=20, coins=1, coin=60_000)
    n, sig, key, s, k = W.live_note(90_000)  # more than the keeper holds on the chain: the request is refused, and nothing is sent
    for i in range(notes):  # deposits that nobody pays for, which are free as well. An honest keeper has as many notes in time
        W.D.deposit(key.pub, 1_000, sha256(b"r%d" % i), "d")
    for i in range(told):
        W.D.tell(sha256(b"a stranger's random bytes %d" % i))
    ask = signed(key, "withdraw on chain", n, [])
    t = time.perf_counter()
    raises(Refused, lambda: W.D.withdraw_on_chain(n.hash(), ask))
    took = time.perf_counter() - t
    d = W.demand(n, sig, k)  # and one demand that the keeper cannot pay now
    t = time.perf_counter()
    W.look()
    look = time.perf_counter() - t
    assert W.K.audit() == [] and W.verdict(d) == OPEN
    W.close()
    return took, look


print(__doc__.split("\n")[0])
print("  secrets shown by strangers | notes in the books | one refused request | one look with one demand that cannot be paid now")
for told, notes in ((0, 1_000), (1_000, 1_000), (4_000, 1_000), (4_000, 4_000), (16_000, 4_000)):
    took, look = measure(told, notes)
    print(f"  {told:>26,} | {notes:>18,} | {took:>17.2f} s | {look:.2f} s", flush=True)

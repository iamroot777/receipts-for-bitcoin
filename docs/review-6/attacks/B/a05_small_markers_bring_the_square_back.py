"""Hole 41 again, for demands with small markers: the work of one look still grows with the square of the demands.

The fix for hole 41 works out once whether a transaction is a demand, and its test counts those checks, with markers that need no
help. An answer whose marker is too small asks `_small_coin`, and that asks `_must_keep`, which goes over every demand that waits
(two questions to the chain for each) once more for every single answer. Then it looks at every coin of the keeper's.
"""
import time

from common import *


def look_costs(many, marker):
    W = World(window=20, marker_min=500)
    spk = p2wsh(W.purse_script)
    z, z_sig, z_key, z_s, z_k = W.live_note(1_000)
    W.D.tell(z_s)  # one note that has ended. Whoever holds it may demand it as often as it likes (SPEC 12.14)
    coins, left = [], many
    while left:
        now = min(left, 250)
        split = pay_plain([(spk, 3_000)] * now, W.chain.faucet(spk, 3_160 * now + 10_000), W.purse, W.purse_script, spk)
        assert W.chain.submit(split).ok
        coins += [(split.txid, i, 3_000) for i in range(now)]
        left -= now
    W.blocks(W.D.reorg_depth + 1)
    with W.chain.block():  # one block holds every demand
        for c in coins:
            assert W.chain.submit(build_demand(z, z_k, c, W.purse, W.purse_script, spk, marker_value=marker)).ok
    asked, node = [0], W.D.chain

    class Counts:
        def __getattr__(self, name):
            if name in ("get_tx", "spender", "outputs_to"):
                asked[0] += 1
            return getattr(node, name)

    W.D.chain = Counts()
    t = time.perf_counter()
    W.look()
    took = time.perf_counter() - t
    W.D.chain = node
    done = many - len(W.D.demands)
    W.close()
    return asked[0], took, done


print(__doc__.split("\n")[0])
for marker, what in ((1_500, "markers of 1,500 sats, which pay for their answers"), (500, "markers of 500 sats, which need a small coin each")):
    print(f"  {what}:")
    last = None
    for many in (100, 200, 400, 800):
        asked, took, done = look_costs(many, marker)
        print(f"     {many:>4} demands in one block: the keeper's next look asks its node {asked:>9,} things ({asked // many:>5} for each demand), "
              f"{took:6.2f} s, and answers {done}" + (f"   x{asked / last:.1f}" if last else ""), flush=True)
        last = asked

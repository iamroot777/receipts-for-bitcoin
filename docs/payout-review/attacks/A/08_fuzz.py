"""08_fuzz.py: the project's own random attacker (proto/driver_tests.py, attack_the_driver_once), let loose on the
reviewer's short version of the proposed software (payout.py).

The attacker's code is taken from driver_tests.py as it stands. Three things are changed in it, in memory only: the
world it builds is World2; the windows it draws are 13, 14, 20 and 30, because the proposed software does not
start under 3R + 4 = 13; and its endgame waits R + 4 blocks for the last answers where it waited 2.

    python3 08_fuzz.py [runs] [seed] [order] [windows]

Every run that fails is printed with its seed, so that it can be run again alone:  python3 08_fuzz.py 1 SEED
"""
import random
import sys

import payout
from payout import *

runs = int(sys.argv[1]) if len(sys.argv) > 1 else 200
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 4417
order = sys.argv[3] if len(sys.argv) > 3 else "as found"
windows = sys.argv[4] if len(sys.argv) > 4 else "13, 14, 20, 30"

body = payout.SOURCE.split("# ------------------------------------------------------------------ a random attacker "
                           "against the keeper's software")[1].split("@test\ndef a_random_attacker_cannot_beat")[0]
old = "W = World(window=rng.choice([10, 12, 20, 30]), answer_margin=2, tag=f\"fz{rng.randrange(10 ** 9)}\")"
assert body.count(old) == 1
body = body.replace(old, f"W = World2(window=rng.choice([{windows}]), answer_margin=3, tag=f\"fz{{rng.randrange(10 ** 9)}}\", "
                         f"order={order!r})\n    LAST[0] = W")
# The attacker's last move gives the keeper two blocks to answer the demands of the endgame. A forced answer now
# comes R + 2 blocks after its demand, so it gets R + 4. Everything else in the attacker is as it stands.
end = "            W.tick()\n    W.blocks(2)\n    took_in, paid_out = check()"
assert body.count(end) == 1
body = body.replace(end, "            W.tick()\n    W.blocks(W.D.reorg_depth + 4)\n    took_in, paid_out = check()")
LAST = [None]
exec(compile(body, "the random attacker of driver_tests.py", "exec"), globals())

failed = 0
for i in range(runs):
    rng = random.Random(seed + i)
    steps = rng.randint(10, 70)
    try:
        took_in, paid_out, judged = attack_the_driver_once(rng, steps)
    except AssertionError as why:
        failed += 1
        W = LAST[0]
        print(f"seed {seed + i}: window {W.K.window}, {steps} steps: {str(why)[:300]}")
        try:
            W.close()
        except Exception:
            pass
print(f"{runs} random attacks on the short version of the proposal (order of work: {order}; windows {windows}): {failed} failed")

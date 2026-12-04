"""fuzz.py: the project's own random attacker (driver_tests.attack_the_driver_once) against the proposed driver.

Two changes to the attacker, both forced by the proposal and nothing else:
  - windows are drawn from 13 and up, because the proposal runs with no window under 3R + 4 = 13;
  - at the end it waits R + 4 blocks, not 2, because an answer now comes R + 1 blocks after its payment.

    python3 fuzz.py [runs] [seed] [order]      order: deadline (default) or seen
"""
import os
import random
import sys
import traceback

from proposal import PROTO, Proposed

runs = int(sys.argv[1]) if len(sys.argv) > 1 else 100
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
Proposed.ORDER = sys.argv[3] if len(sys.argv) > 3 else "deadline"

with open(os.path.join(PROTO, "driver_tests.py"), encoding="utf-8") as f:
    text = f.read()
head = text.split("# ------------------------------------------------------------------ the rules of the driver")[0]
attacker = text.split("# ------------------------------------------------------------------ a random attacker against the keeper's software")[1]
attacker = attacker.split("@test\ndef a_random_attacker_cannot_beat_the_keepers_software")[0]
old_w = "W = World(window=rng.choice([10, 12, 20, 30]), answer_margin=2,"
old_end = "    W.blocks(2)\n    took_in, paid_out = check()"
assert attacker.count(old_w) == 1 and attacker.count(old_end) == 1
attacker = attacker.replace(old_w, "W = World(window=rng.choice([13, 14, 16, 20, 30]), answer_margin=3,")
attacker = attacker.replace(old_end, "    W.blocks(W.D.reorg_depth + 4)\n    took_in, paid_out = check()")
g = {"__name__": "fuzz"}
exec(compile(head, "the head of driver_tests.py", "exec"), g)
g["Driver"] = Proposed
exec(compile(attacker, "the random attacker of driver_tests.py", "exec"), g)

rng = random.Random(seed)
fails, judged = 0, 0
for run in range(runs):
    state = rng.getstate()
    try:
        _i, _o, j = g["attack_the_driver_once"](rng, rng.randint(10, 70))
        judged += j
    except AssertionError as e:
        fails += 1
        print(f"run {run}: {e}")
        if fails <= 2:
            traceback.print_exc(limit=3)
print(f"{runs} runs, seed {seed}, order {Proposed.ORDER}: {fails} failed, {judged} demands judged in the runs that ended")

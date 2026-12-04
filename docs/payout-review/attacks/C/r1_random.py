"""The project's own random attacker (attack_the_driver_once, copied from driver_tests.py by text), run against
my version of the proposal. usage: python3 r1_random.py [runs] [seed]"""
import random, sys, re
from pworld import *
import pworld as P

src = open(os.path.join(PROTO, "driver_tests.py"), encoding="utf-8").read()
a = src.index("GOOD = (PAID")
b = src.index("@test\ndef a_random_attacker_cannot_beat_the_keepers_software")
body = src[a:b]
assert "    W.blocks(2)\n    took_in, paid_out = check()" in body
body = body.replace("    W.blocks(2)\n    took_in, paid_out = check()", "    W.blocks(2 + 3 * W.D.reorg_depth + 4)  # the proposal answers a demand 3R+2 blocks after it is seen\n    took_in, paid_out = check()")
real_World = P.World
COINS = dict(coins=int(os.environ.get("COINS", 8)), coin=int(os.environ.get("COIN", 1_000_000)))
def World(window=30, answer_margin=2, tag="w", **kw):
    return P.pworld(window=window, answer_margin=3, tag=tag, **{**kw, **COINS})
ns = dict(P.__dict__)
ns["World"] = World
exec(compile(body, "attacker", "exec"), ns)

runs = int(sys.argv[1]) if len(sys.argv) > 1 else 40
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
rng = random.Random(seed)
# the attacker picks windows 10 and 12 too, which the proposal refuses to run with (3R+4 = 13): use only legal ones
orig_choice = rng.choice
def choice(seq):
    seq = list(seq)
    if seq == [10, 12, 20, 30]:
        return orig_choice([16, 20, 30])
    return orig_choice(seq)
rng.choice = choice
bad = 0
for i in range(runs):
    try:
        ns["attack_the_driver_once"](rng, rng.randint(10, 70))
    except AssertionError as e:
        bad += 1
        print(f"run {i}: ASSERT {str(e)[:300]}")
    except Exception as e:
        bad += 1
        print(f"run {i}: {type(e).__name__}: {str(e)[:300]}")
print(f"{runs} runs, {bad} failed; reorgs made: {ns['REORGS'][0]}")

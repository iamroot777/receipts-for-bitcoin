"""Run the existing random attacker of tests.py (attack_once) on seeds and lengths it was not run with.

tests.py runs each test at import, so this loads its source with the @test decorator switched to "register only",
then calls attack_once itself. Nothing in proto/ is changed. Run: python3 attacks/fuzz_books_new_seeds.py [runs]
"""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROTO = os.path.join(HERE, "..", "proto")
sys.path.insert(0, PROTO)
src = open(os.path.join(PROTO, "tests.py")).read()
marker = "def test(fn):\n    fn()\n"
assert marker in src
src = src.replace(marker, "def test(fn):\n    return fn\n")
g = {"__name__": "tests_noexec", "__file__": os.path.join(PROTO, "tests.py")}
exec(compile(src, "tests.py(no-exec)", "exec"), g)
attack_once = g["attack_once"]

runs = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
rng = random.Random(987654321)
tin = tout = 0
for i in range(runs):
    a, b = attack_once(rng, rng.randint(20, 220))
    tin, tout = tin + a, tout + b
print(f"{runs} runs, seed 987654321, steps 20..220: took in {tin}, paid out {tout}; no assertion fired")

"""The project's own random attackers, unchanged, from seeds nobody has used: python3 own_attackers_new_seeds.py books|driver SEED RUNS"""
import contextlib
import io
import random

from common import *

which, seed, runs = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rng, wrong = random.Random(seed), {}
if which == "books":
    with contextlib.redirect_stdout(io.StringIO()):
        import tests
    for _ in range(runs):
        try:
            tests.attack_once(rng, rng.randint(5, 80))
        except AssertionError as why:
            wrong[str(why)[:150]] = wrong.get(str(why)[:150], 0) + 1
else:
    for i in range(runs):
        try:
            driver_tests.attack_the_driver_once(rng, rng.randint(10, 70), miner_leaves_out=i % 3 == 1, keeper_is_poor=i % 3 == 2)
        except AssertionError as why:
            k = f"kind {i % 3}: {str(why)[:150]}"
            wrong[k] = wrong.get(k, 0) + 1
print(f"{which}: {runs} runs from seed {seed}: {wrong or 'nothing went wrong'}")

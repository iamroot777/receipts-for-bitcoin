"""13_fuzz_buried_in_time.py: the project's random attacker again, asked a sharper question.

The attacker of proto/driver_tests.py calls a run bad when a demand reads DEFAULT, BAD ANSWER or OVERDUE. It cannot
move while the keeper is inside one look, and under the proposal one look can be many blocks long, so an answer that
comes late still reads PAID EARLIER to it. Here every answer of the keeper's is also held to what the proposal
promises: buried R deep before the take-back is valid (answer + R < demand + window).

To keep "reorgs that keep taking it out", the limit the proposal names, out of the count, a run makes at most
LIMIT reorgs (0 or 1). With one reorg a single note is always in time, by the proposal's own arithmetic and by
10_the_spare_block.py. What is left is what several things at once do to the count.

    python3 13_fuzz_buried_in_time.py [runs] [seed] [limit] [order]
"""
import random
import sys

import payout
from payout import *

runs = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 500000
LIMIT = int(sys.argv[3]) if len(sys.argv) > 3 else 1
order = sys.argv[4] if len(sys.argv) > 4 else "as found"

body = payout.SOURCE.split("# ------------------------------------------------------------------ a random attacker "
                           "against the keeper's software")[1].split("@test\ndef a_random_attacker_cannot_beat")[0]


def swap(old, new):
    global body
    assert body.count(old) == 1, old
    body = body.replace(old, new)


swap("W = World(window=rng.choice([10, 12, 20, 30]), answer_margin=2, tag=f\"fz{rng.randrange(10 ** 9)}\")",
     f"W = World2(window=rng.choice([13, 14, 20, 30]), answer_margin=3, tag=f\"fz{{rng.randrange(10 ** 9)}}\", order={order!r})\n"
     f"    LAST[0] = W")
swap("            W.tick()\n    W.blocks(2)\n    took_in, paid_out = check()",
     "            W.tick()\n    W.blocks(W.D.reorg_depth + 4)\n    took_in, paid_out = check()")
swap("            elif move == \"reorg\":", "            elif move == \"reorg\" and REORGS[0] < LIMIT:")
swap("            assert row[\"outcome\"] not in (DEFAULT, BAD_ANSWER, OVERDUE), \\\n"
     "                f\"an honest keeper that was awake got: {row['outcome']}: {row['detail']}\"",
     "            assert row[\"outcome\"] not in (DEFAULT, BAD_ANSWER, OVERDUE), \\\n"
     "                f\"an honest keeper that was awake got: {row['outcome']}: {row['detail']}\"\n"
     "            if row[\"answer_height\"] is not None and row[\"answer_height\"] + W.D.reorg_depth >= row[\"demand_height\"] + mine[h][\"note\"].window:\n"
     "                UNBURIED[d.txid] = (row[\"demand_height\"], row[\"answer_height\"], row[\"demand_height\"] + mine[h][\"note\"].window, row[\"outcome\"])")
LAST, UNBURIED = [None], {}
exec(compile(body, "the random attacker of driver_tests.py", "exec"), globals())

bad_runs, failed, shown = 0, 0, 0
for i in range(runs):
    rng = random.Random(seed + i)
    steps = rng.randint(10, 70)
    UNBURIED.clear()
    REORGS[0] = 0
    try:
        attack_the_driver_once(rng, steps)
    except AssertionError as why:
        failed += 1
        print(f"seed {seed + i}: window {LAST[0].K.window}, {REORGS[0]} reorgs: {str(why)[:200]}")
        try:
            LAST[0].close()
        except Exception:
            pass
    if UNBURIED:
        bad_runs += 1
        if shown < 12:
            shown += 1
            print(f"seed {seed + i}: window {LAST[0].K.window}, {REORGS[0]} reorgs, {steps} steps: answers not buried in time "
                  f"(demand, answer, take-back valid, verdict): {sorted(UNBURIED.values())[:4]}")
print(f"{runs} random attacks, at most {LIMIT} reorg(s) each, order of work {order!r}: {bad_runs} runs with an answer that "
      f"was not buried R deep before its take-back was valid; {failed} runs the attacker itself calls bad")

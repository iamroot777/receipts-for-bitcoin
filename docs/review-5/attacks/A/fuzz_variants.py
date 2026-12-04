"""fuzz_variants.py: the project's own random attacker on the keeper's software, with settings it never uses.

It copies the text of proto/driver_tests.py (the World and attack_the_driver_once), changes a few
lines of the copy, and runs it. Nothing in proto/ is changed.

    python3 fuzz_variants.py VARIANT RUNS [SEED]

Variants:
  base      as the project runs it (a check that the copy works)
  small     windows of 6 and 7 blocks, the smallest the driver accepts
  marker    the keeper's smallest marker is 500 sats, and demands carry markers of 500 to 3000 sats
  late      a payee gone silent for up to 3 blocks past a payment's height, and a settle margin to match
"""
import os
import random
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
PROTO = os.path.join(HERE, "..", "proto")
sys.path.insert(0, PROTO)


def load(variant: str):
    src = open(os.path.join(PROTO, "driver_tests.py")).read()
    head = src[:src.index("# ------------------------------------------------------------------ the rules of the driver")]
    start = src.index("GOOD = (PAID, PAID_EARLIER, SETTLED, VOID)")
    end = src.index("@test\ndef a_random_attacker_cannot_beat_the_keepers_software")
    body = src[start:end]
    world = 'W = World(window=rng.choice([8, 12, 20, 30]), answer_margin=2, tag=f"fz{rng.randrange(10 ** 9)}")'
    assert world in body
    if variant == "small":
        body = body.replace(world, world.replace("[8, 12, 20, 30]", "[6, 7]"))
    elif variant == "marker":
        body = body.replace(world, world.replace("answer_margin=2,", "answer_margin=2, marker_min=500,"))
        one = 'demands.append((W.demand(m["note"], m["sig"], tag), h))'
        assert one in body
        body = body.replace(one, 'demands.append((W.demand(m["note"], m["sig"], tag, marker_value=rng.choice([500, 600, 929, 930, 931, 1500, 3000])), h))')
        took = 'took = W.take_back(mine[dh]["note"], mine[dh]["key"], d)'
        assert took in body  # a marker under the fee cannot pay for its own take-back: the copied builder would break
        body = body.replace(took, 'took = d.vout[0].value > 600 and W.take_back(mine[dh]["note"], mine[dh]["key"], d)')
    elif variant == "late":
        body = body.replace(world, "late = rng.randint(0, 3)\n    " + world.replace("answer_margin=2,", "answer_margin=2, settle_margin=late,").replace("[8, 12, 20, 30]", "[9, 12, 20, 30]")
                            + "\n    W.net.late = late")
    else:
        assert variant == "base"
    ns = {"__name__": "copied_driver_tests"}
    exec(compile(head + "\n" + body, "copied_driver_tests", "exec"), ns)
    return ns


def main():
    variant, runs = sys.argv[1], int(sys.argv[2])
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    ns = load(variant)
    rng = random.Random(seed)
    failures, judged = 0, 0
    for i in range(runs):
        state = rng.getstate()
        try:
            _i, _o, j = ns["attack_the_driver_once"](rng, rng.randint(10, 70))
            judged += j
        except AssertionError as why:
            failures += 1
            print(f"run {i}: FAILED: {why}")
            if failures <= 2:
                traceback.print_exc(limit=3)
        except Exception as why:
            failures += 1
            print(f"run {i}: BROKE: {type(why).__name__}: {why}")
            if failures <= 2:
                traceback.print_exc(limit=6)
    print(f"{variant}: {runs} runs, seed {seed}: {failures} failed; {judged} demands judged; "
          f"{ns['REORGS'][0]} reorgs, {ns['INSIDE'][0]} invoices paid inside")


if __name__ == "__main__":
    main()

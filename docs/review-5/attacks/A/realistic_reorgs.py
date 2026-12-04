"""realistic_reorgs.py: the project's random attacker, with reorgs made the way Bitcoin makes them.

In proto/driver_tests.py a reorg is `chain.rewind(height - depth)`, depth at most `reorg_depth`,
and the chain is left shorter. The next reorg is counted from the new, lower tip. Three of them in
a row take away blocks that were nine deep. A Bitcoin node only follows a chain with more work, so
the tip does not go down: after a reorg the new fork is at least one block taller than the old.

This copy changes that one thing. After each rewind, and after the miner has put in what it likes,
empty blocks are mined until the chain is one block taller than it was. Nothing in proto/ is changed.

    python3 realistic_reorgs.py VARIANT RUNS [SEED]

VARIANT: base, small (windows 6 and 7), manycoins (150 small coins, so that every payout takes several),
manycoins-projectreorgs (the same coins, with the project's reorgs left as they are).
"""
import random
import sys
import traceback

import fuzz_variants


def load(variant):
    src_load = fuzz_variants.load

    def patched_exec(variant):
        import os
        src = open(os.path.join(fuzz_variants.PROTO, "driver_tests.py")).read()
        head = src[:src.index("# ------------------------------------------------------------------ the rules of the driver")]
        start = src.index("GOOD = (PAID, PAID_EARLIER, SETTLED, VOID)")
        end = src.index("@test\ndef a_random_attacker_cannot_beat_the_keepers_software")
        body = src[start:end]
        world = 'W = World(window=rng.choice([8, 12, 20, 30])'
        assert world in body
        if variant == "small":
            body = body.replace(world, 'W = World(window=rng.choice([6, 7])')
        elif variant == "manycoins":  # no one coin covers a note: every payout takes several coins
            body = body.replace(world, 'W = World(coin=rng.choice([20_000, 30_000, 45_000]), coins=150, window=rng.choice([8, 12, 20, 30])')
        elif variant == "manycoins-projectreorgs":
            body = body.replace(world, 'W = World(coin=rng.choice([20_000, 30_000, 45_000]), coins=150, window=rng.choice([8, 12, 20, 30])')
        old = """                    dropped = W.chain.rewind(W.chain.height - depth)
"""
        new = """                    tip_before = W.chain.height
                    dropped = W.chain.rewind(W.chain.height - depth)
"""
        assert old in body
        body = body.replace(old, new)
        old = """                    for tx in dropped:
                        if rng.random() < 0.6:
                            W.chain.submit(tx)
"""
        new = old + ("" if variant.endswith("projectreorgs") else """                    while W.chain.height <= tip_before:  # the new fork has more work: it is taller than the old
                        W.chain.mine(1)
""")
        assert old in body
        body = body.replace(old, new)
        ns = {"__name__": "copied_driver_tests"}
        exec(compile(head + "\n" + body, "copied_driver_tests", "exec"), ns)
        return ns

    return patched_exec(variant)


def main():
    variant, runs = sys.argv[1], int(sys.argv[2])
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    ns = load(variant)
    rng = random.Random(seed)
    failures, judged = 0, 0
    for i in range(runs):
        try:
            _i, _o, j = ns["attack_the_driver_once"](rng, rng.randint(10, 70))
            judged += j
        except AssertionError as why:
            failures += 1
            print(f"run {i}: FAILED: {why}")
        except Exception as why:
            failures += 1
            print(f"run {i}: BROKE: {type(why).__name__}: {why}")
            if failures <= 2:
                traceback.print_exc(limit=6)
    kind = "the project's reorgs" if variant.endswith("projectreorgs") else "reorgs with a taller new fork"
    print(f"{kind}, {variant}: {runs} runs, seed {seed}: {failures} failed; {judged} demands judged; "
          f"{ns['REORGS'][0]} reorgs, {ns['INSIDE'][0]} invoices paid inside")


if __name__ == "__main__":
    main()

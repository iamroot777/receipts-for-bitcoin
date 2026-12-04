"""13b_trace_a_seed.py: one run of 13_fuzz_buried_in_time.py again, with what each block held, to see why an answer came late.

    python3 13b_trace_a_seed.py SEED LIMIT FROM_BLOCK TO_BLOCK
"""
import random
import sys

import payout
from payout import *
from receipts import parse_evidence, parse_tag

seed, LIMIT, lo, hi = (int(x) for x in sys.argv[1:5])
body = payout.SOURCE.split("# ------------------------------------------------------------------ a random attacker "
                           "against the keeper's software")[1].split("@test\ndef a_random_attacker_cannot_beat")[0]


def swap(old, new):
    global body
    assert body.count(old) == 1, old
    body = body.replace(old, new)


swap("W = World(window=rng.choice([10, 12, 20, 30]), answer_margin=2, tag=f\"fz{rng.randrange(10 ** 9)}\")",
     "W = World2(window=rng.choice([13, 14, 20, 30]), answer_margin=3, tag=f\"fz{rng.randrange(10 ** 9)}\")\n    LAST[0] = W")
swap("            W.tick()\n    W.blocks(2)\n    took_in, paid_out = check()",
     "            W.tick()\n    W.blocks(W.D.reorg_depth + 4)\n    took_in, paid_out = check()")
swap("            elif move == \"reorg\":", "            elif move == \"reorg\" and REORGS[0] < LIMIT:")
swap("                    REORGS[0] += 1\n", "                    REORGS[0] += 1\n                    MOVES.append(f'a reorg of {depth} blocks from tip {top}')\n")
LAST, MOVES = [None], []
exec(compile(body, "the random attacker of driver_tests.py", "exec"), globals())
rng = random.Random(seed)
steps = rng.randint(10, 70)
REORGS[0] = 0
attack_the_driver_once(rng, steps)
W = LAST[0]
of_note = {r.note.pay_spk(): h.hex()[:6] for h, r in W.K.recs.items()}
of_marker = {spk: h.hex()[:6] for spk, h in W.K.by_marker.items()}


def describe(tx):
    if tx.is_coinbase:
        return "a coin from the faucet"
    if len(tx.vout) >= 2 and parse_tag(tx.vout[1].spk) is not None:
        return f"DEMAND {tx.txid[:6]} on note {of_marker.get(tx.vout[0].spk, '?')}"
    for o in tx.vout:
        ev = parse_evidence(o.spk)
        if ev:
            return f"ANSWER ({'a secret' if ev[0] == 1 else 'a pointer'}) to demand {tx.vin[0].txid[:6]}"
    if tx.vout[0].spk in of_note:
        return f"PAYMENT of note {of_note[tx.vout[0].spk]}"
    return "another transaction"


print(f"seed {seed}: window {W.K.window}; {'; '.join(MOVES) or 'no reorg'}. The chain as it ended, blocks {lo} to {hi}:")
for h in range(lo, min(hi, W.chain.height) + 1):
    print(f"    {h}: " + ("; ".join(describe(tx) for tx in W.chain.blocks[h]) or "empty"))

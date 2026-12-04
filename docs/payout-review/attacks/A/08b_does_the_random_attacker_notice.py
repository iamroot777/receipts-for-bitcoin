"""Does the random attacker notice anything at all in the short version? Two mutants of payout.py, in memory only."""
import random, sys
import payout
from payout import *

which = sys.argv[1]
if which == "unburied":   # the books point at a payment of any depth (hole 21 again)
    real = Keeper2.plan_answer
    def plan(self, note_hash, activation_secret, chain, demand_tx, buried=0):
        return real(self, note_hash, activation_secret, chain, demand_tx, buried=0)
    Keeper2.plan_answer = plan
elif which == "forget":   # a payment that dropped out is not handed over again
    Driver2._look_at_sent = lambda self: None
elif which == "longer":   # a payment over Lightning may stay locked R blocks longer
    Driver2.longest_wait_for = lambda self, window: window - self.answer_margin - self.settle_margin - 2 * self.reorg_depth

body = payout.SOURCE.split("# ------------------------------------------------------------------ a random attacker "
                           "against the keeper's software")[1].split("@test\ndef a_random_attacker_cannot_beat")[0]
old = "W = World(window=rng.choice([10, 12, 20, 30]), answer_margin=2, tag=f\"fz{rng.randrange(10 ** 9)}\")"
body = body.replace(old, "W = World2(window=rng.choice([13, 14, 20, 30]), answer_margin=3, tag=f\"fz{rng.randrange(10 ** 9)}\")")
end = "            W.tick()\n    W.blocks(2)\n    took_in, paid_out = check()"
body = body.replace(end, "            W.tick()\n    W.blocks(W.D.reorg_depth + 4)\n    took_in, paid_out = check()")
exec(compile(body, "the random attacker", "exec"), globals())
failed = 0
for i in range(600):
    rng = random.Random(7000 + i)
    try:
        attack_the_driver_once(rng, rng.randint(10, 70))
    except AssertionError as why:
        failed += 1
        if failed <= 2:
            print("   ", str(why)[:200])
print(f"mutant {which!r}: {failed} of 600 random attacks noticed it")

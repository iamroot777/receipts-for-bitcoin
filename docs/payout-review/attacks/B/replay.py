"""replay.py: replay one run of fuzz.py with a trace. python3 replay.py SEED RUN [order]"""
import random
import sys
seed, target = int(sys.argv[1]), int(sys.argv[2])
order = sys.argv[3] if len(sys.argv) > 3 else "deadline"
sys.argv = ["fuzz.py", "0", "1", order]
import fuzz
g = fuzz.g
rng = random.Random(seed)
for run in range(target):
    try:
        g["attack_the_driver_once"](rng, rng.randint(10, 70))
    except AssertionError:
        pass
made = []
orig = g["World"].__init__
def spy(self, *a, **k):
    orig(self, *a, **k)
    made.append(self)
g["World"].__init__ = spy
# trace every chain change
import chain as chainmod
osub, orew, omine = chainmod.Chain.submit, chainmod.Chain.rewind, chainmod.Chain.mine
TR = []
def submit(self, tx):
    r = osub(self, tx)
    if r.ok:
        TR.append(f"h{self.height}: tx {tx.txid[:8]} in={[i.txid[:8]+':'+str(i.vout) for i in tx.vin]} out={[o.value for o in tx.vout]}")
    return r
def rewind(self, h):
    TR.append(f"REORG: rewind from {self.height} to {h}")
    return orew(self, h)
chainmod.Chain.submit, chainmod.Chain.rewind = submit, rewind
try:
    g["attack_the_driver_once"](rng, rng.randint(10, 70))
    print("no failure")
except AssertionError as e:
    print("FAIL:", e)
W = made[0]
print("window", W.K.window, "R", W.D.reorg_depth, "longest wait", W.D.longest_wait, "tip", W.chain.height)
for line in TR:
    print("  ", line)
print("driver log:")
for l in W.D.log:
    print("  ", l)

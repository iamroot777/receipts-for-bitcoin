"""One run of fuzz_gap.py again, with its trace: python3 one_run.py SEED RUN [options]"""
import random

import fuzz_gap as F

seed, i, opts = int(F.sys.argv[1]), int(F.sys.argv[2]), F.sys.argv[3:]
for o in opts:
    if o.startswith("row="):
        F.chain_module.MAX_CONNECTED = int(o[4:])
    if o.startswith("pay="):
        F.driver_module.MAX_POINTER_VOUT = int(o[4:]) - 1
if "asis" not in opts:
    F.patch_a02()
trace = []
rng = random.Random(f"{seed}-{i}")
worlds = []
real = F.World
F.World = lambda *a, **k: worlds.append(real(*a, **k)) or worlds[-1]
try:
    print(F.once(rng, rng.randint(8, 45), poor="poor" in opts, leaves_out="leaves_out" in opts,
                 count_spare="nospare" not in opts and not any(o.startswith("row=") for o in opts), trace=trace))
except F.Wrong as why:
    W = worlds[0]
    print("\n".join(trace[-int(next((o[5:] for o in opts if o.startswith("last=")), "45")):]))
    print("WRONG:", why)
    print("window", W.K.window, "marker_min", W.K.marker_min, "coins", len(W.D.coins.coins))
    print("keeper's log:", *W.D.log[-12:], sep="\n   ")

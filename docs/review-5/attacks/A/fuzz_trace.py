"""fuzz_trace.py: run one failing run of fuzz_variants.py again, and print every move it made.

    python3 fuzz_trace.py VARIANT SEED RUN
"""
import random
import sys

import fuzz_variants


def main():
    variant, seed, run = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    ns = fuzz_variants.load(variant)
    rng = random.Random(seed)
    for i in range(run):  # the runs before it, to bring the random numbers to the same place
        try:
            ns["attack_the_driver_once"](rng, rng.randint(10, 70))
        except Exception:
            pass
    state = rng.getstate()
    # The same run again, with a World that writes down what happens.
    src = open(fuzz_variants.os.path.join(fuzz_variants.PROTO, "driver_tests.py")).read()
    ns2 = fuzz_variants.load(variant)
    World = ns2["World"]
    trace = []
    worlds = []

    class Loud(World):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            worlds.append(self)
            trace.append(f"world: window {self.K.window}, longest wait {self.D.longest_wait}, height {self.chain.height}")
            real_submit, real_rewind, real_mine = self.chain.submit, self.chain.rewind, self.chain.mine
            chain = self.chain

            def submit(tx):
                res = real_submit(tx)
                kinds = []
                for o in tx.vout:
                    h = self.K.note_for_marker(o.spk)
                    if h is not None:
                        kinds.append(f"marker of {self.K.recs[h].note.label}/{h.hex()[:6]}")
                    for nh, r in self.K.recs.items():
                        if o.spk == r.note.pay_spk():
                            kinds.append(f"pays {nh.hex()[:6]} {o.value}")
                trace.append(f"  submit {tx.txid[:8]} ins={[(i.txid[:8], i.vout) for i in tx.vin]} {kinds} -> {res}")
                return res

            def rewind(height):
                trace.append(f"  REWIND from {chain.height} to {height}")
                return real_rewind(height)

            def mine(n=1):
                real_mine(n)
                trace.append(f"  mined {n}: height {chain.height}")

            self.chain.submit, self.chain.rewind, self.chain.mine = submit, rewind, mine
            real_step = self.D.step

            def step():
                before = len(self.D.log)
                real_step()
                for line in self.D.log[before:]:
                    trace.append(f"    keeper: {line}")

            self.D.step = step

    ns2["World"] = Loud
    rng.setstate(state)
    steps = rng.randint(10, 70)

    class LoudRng(random.Random):
        pass

    real_choice = rng.choice

    def choice(seq):
        got = real_choice(seq)
        if isinstance(got, str) and got in ("deposit", "pay deposit", "reissue", "tell", "withdraw", "pay", "decide", "on chain",
                                            "demand", "blocks", "take back", "stranger", "inside", "pay a user", "reorg",
                                            "again", "pocket"):
            h = worlds[-1].chain.height if worlds else "?"
            trace.append(f"move: {got}   (height {h})")
        return got

    rng.choice = choice
    try:
        ns2["attack_the_driver_once"](rng, steps)
        print("it did not fail this time")
    except AssertionError as why:
        print("\n".join(trace[-int(sys.argv[4]) if len(sys.argv) > 4 else -120:]))
        print("FAILED:", why)
        W = worlds[-1]
        from watcher import Watcher
        for r in Watcher(W.chain, W.bulletin).scan():
            print("  verdict", r["demand_txid"][:8], "h", r["demand_height"], r["note"], (r["note_hash"] or "")[:6], r["outcome"], "| answer", r["answer_height"])
        print("  height", W.chain.height, "read_to", W.D.read_to)
        print("  states", {h.hex()[:6]: (r.state, r.note.label, r.note.amount) for h, r in W.K.recs.items()})
        print("  coins", [(c[0][:8], c[1], c[2], (W.chain.get_tx(c[0]) or (None, None))[1]) for c in W.D.coins.coins])
        print("  flights", {k.hex()[:6]: v.hex()[:6] for k, v in W.D.flights.items()})
        print("  pending demands", [(m[0][:8], v[0].hex()[:6]) for m, v in W.D.demands.items()])


if __name__ == "__main__":
    main()

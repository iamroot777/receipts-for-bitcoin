"""fuzz_teeth.py: does fuzz_books.py notice a broken rule? A fuzzer that finds nothing proves nothing until it has.

It applies each mutant of proto/mutants.py to the keeper and expects fuzz_books.attack_once to object.
Then it lets the three known holes back in, one at a time, and expects an objection there too.
"""
import contextlib
import io
import random
import sys

sys.argv = [sys.argv[0]]
import fuzz_books  # noqa: E402
from _common import say, sha256, Keeper  # noqa: E402

with contextlib.redirect_stdout(io.StringIO()):
    import mutants  # noqa: E402  (this runs proto/tests.py once, silently)


def notices(runs=8000, seed=7):      # the K4 mutant needs about 4,800 runs with this seed; the others under 60
    rng = random.Random(seed)
    for i in range(runs):
        try:
            fuzz_books.attack_once(rng, rng.randint(5, 80))
        except (fuzz_books.Found, AssertionError) as e:
            return i, str(e)[:90]
    return None


if __name__ == "__main__":
    base = notices()
    say(f"  unbroken keeper: {'OBJECTION ' + str(base) if base else 'no objection'}")
    missed = 0
    for name, breaker in mutants.MUTANTS:
        breaker()
        got = notices()
        mutants.restore()
        say(f"  {'caught' if got else 'MISSED'}  {name}" + (f"   (run {got[0]}: {got[1]})" if got else ""))
        missed += got is None

    # the known holes, let back in
    orig_sha = fuzz_books.sha256

    def long_secret_sha(b):          # every secret the attacker makes is 33 bytes long
        return orig_sha(b) + b"!" if b[:3] in (b"rel", b"inv") else orig_sha(b)
    fuzz_books.sha256 = long_secret_sha
    got = notices()
    fuzz_books.sha256 = orig_sha
    say(f"  {'caught' if got else 'MISSED'}  secrets of 33 bytes (a01)" + (f"   (run {got[0]}: {got[1]})" if got else ""))
    missed += got is None

    orig_broadcast = fuzz_books.ModelChain.broadcast
    fuzz_books.ModelChain.broadcast = lambda self, spk, value, vout=0: orig_broadcast(self, spk, value, 256)
    try:
        got = notices()
    except ValueError as e:          # receipts.evidence_ref refuses to build the pointer the books planned
        got = (0, "ValueError: " + str(e))
    fuzz_books.ModelChain.broadcast = orig_broadcast
    say(f"  {'caught' if got else 'MISSED'}  payouts at output 256 (a02)" + (f"   (run {got[0]}: {got[1]})" if got else ""))
    missed += got is None

    say(f"\n  {'every broken rule was noticed' if not missed and not base else 'SOMETHING WAS MISSED'}")
    sys.exit(1 if missed or base else 0)

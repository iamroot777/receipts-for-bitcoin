"""A request for many new notes that is refused in its last check costs (entries) x (notes in the books), as often as it is sent.

`Keeper._checked` asks `_may_name` about every `payout` in the request, and that goes over every note of the keeper's
(`own_invoice`), before it looks whether the hashes are unused at all. Nothing changes when the request is refused, and a signed
request can be sent again.
"""
import time

from common import *

print(__doc__.split("\n")[0])
for entries, notes in ((1_000, 1_000), (2_000, 1_000), (4_000, 1_000), (4_000, 4_000)):
    W = World(window=20)
    n, sig, key, s, k = W.live_note(1_000 * entries)
    for i in range(notes):
        W.D.deposit(key.pub, 1_000, sha256(b"r%d" % i), "d")
    specs = [{"user": key.pub, "amount": 1_000, "release": sha256(b"a%d" % i), "payout": sha256(b"p%d" % i)} for i in range(entries)]
    specs[-1]["release"] = n.release  # already used: rule K5 refuses the whole request, at the end
    ask = signed(key, "reissue", n, spec_details(specs))
    t = time.perf_counter()
    assert "K5" in raises(Refused, lambda: W.D.reissue(n.hash(), specs, ask))
    print(f"  {entries:>6,} entries, {notes:>6,} notes in the books: refused after {time.perf_counter() - t:6.2f} s; the note is still {W.K.recs[n.hash()].state}", flush=True)
    W.close()

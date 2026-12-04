"""A keeper that takes the marker and adds a pointer to nothing. The watcher (full chain) says default.
The default proof (headers only) refuses to call it a default: 'NEEDS THE CHAIN'."""
from _common import *
e = Env(); user = Key("alice")
n, sig, k = e.deposit(user, 100_000, sha256(b"R2"))
d = e.demand(n, sig, k)
junk = answer_with_ref(n, KEEPER_KEY, (d.txid, 0, MARKER_MIN), "ab"*32, 0, p2wsh(e.kcs))
assert e.chain.submit(junk).ok
print("watcher:", e.verdict(d)["outcome"])
p = build_default_proof(e.chain, n, sig, d.txid)
print("proof  :", verify_default_proof(p, e.chain.merkle_root))
# control: no pointer at all
e2 = Env(); n2, sig2, k2 = e2.deposit(user, 100_000, sha256(b"R2b")); d2 = e2.demand(n2, sig2, k2)
assert e2.chain.submit(answer_with_nothing(n2, KEEPER_KEY, (d2.txid, 0, MARKER_MIN), p2wsh(e2.kcs))).ok
print("control:", verify_default_proof(build_default_proof(e2.chain, n2, sig2, d2.txid), e2.chain.merkle_root)[0])

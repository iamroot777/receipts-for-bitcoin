"""a12: verify_default_proof crashes on some malformed proofs instead of failing them.

proof.py says "malformed input is a failed proof, not a crash", but only the
decoding of note, signature, transactions and branches is inside the try.
Heights and indexes are used unchecked: a string index or a height past the
tip raises out of the checker. With chain.Chain.merkle_root as the header
source (as tests.py and demo.py use it), a negative height is accepted and
silently wraps to a block counted from the tip.
"""
from world import Wallet, deposit, post_demand, WINDOW, MARKER_MIN
from btc import Key, sha256
from chain import Chain
from keeper import Keeper
from receipts import build_default
from proof import DefaultProof, build_default_proof, verify_default_proof

chain = Chain()
kkey = Key("a12-keeper")
K = Keeper(kkey, WINDOW, MARKER_MIN)
kw = Wallet(chain, kkey, 2)
aw = Wallet(chain, Key("a12-alice-coins"), 4)
u = Key("a12-alice/1")
n, sig, k = deposit(chain, K, kkey, kw, aw, u.pub, 100_000, sha256(b"a12"), "n")
marker, d = post_demand(chain, aw, n, k)
chain.mine(WINDOW - 1)
assert chain.submit(build_default(n, u, marker, aw.spk)).ok
p = build_default_proof(chain, n, sig, d.txid)
print(f"the real proof: {verify_default_proof(p, chain.merkle_root)}")

for field, value in [("demand_index", "0"), ("spend_height", 10**9), ("demand_height", "7")]:
    q = DefaultProof.from_json(p.to_json())
    setattr(q, field, value)
    try:
        print(f"{field}={value!r}: returned {verify_default_proof(q, chain.merkle_root)}")
    except Exception as e:
        print(f"{field}={value!r}: CRASH {type(e).__name__}: {e}")
q = DefaultProof.from_json(p.to_json())
q.demand_height = p.demand_height - (chain.height + 1)
print(f"demand_height={q.demand_height} (negative): returned {verify_default_proof(q, chain.merkle_root)[0]}")

"""verify_default_proof promises 'malformed input is a failed proof, not a crash'; only the parsing is inside try."""
from _common import *
import json
e = Env(); user = Key("alice")
n, sig, k = e.deposit(user, 100_000, sha256(b"R10"))
d = e.demand(n, sig, k); e.chain.mine(WINDOW)
take = build_default(n, user, (d.txid, 0, MARKER_MIN), p2wsh(single_key_script(user.pub))); assert e.chain.submit(take).ok
p = build_default_proof(e.chain, n, sig, d.txid)
root = e.chain.merkle_root
print("honest:", verify_default_proof(p, root)[0])
def trial(name, **ch):
    q = DefaultProof.from_json(p.to_json())
    for a, b in ch.items(): setattr(q, a, b)
    try: print(f"{name:34}", verify_default_proof(q, root))
    except Exception as ex: print(f"{name:34} CRASH {type(ex).__name__}: {ex}")
trial("demand_index is a string", demand_index="x")
trial("demand_height is a string", demand_height="5")
trial("demand_height is null", demand_height=None)
trial("spend_branch is not a list", spend_branch=5)
trial("demand_height = -1 (list index wraps)", demand_height=-1)
trial("branch entry wrong length", demand_branch=["00"])
try: DefaultProof.from_json(json.dumps({**json.loads(p.to_json()), "extra": 1}))
except Exception as ex: print("from_json with an extra key: CRASH", type(ex).__name__)

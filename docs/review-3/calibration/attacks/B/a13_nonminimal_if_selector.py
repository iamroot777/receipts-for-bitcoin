"""a13: the judge decides whose branch spent the marker by the selector's bytes, not by what OP_IF does.

judge_spend: `if w[1] == FALSE (b""): DEFAULT`, otherwise it reads the spend as
the keeper's answer. OP_IF takes any value that casts to false (b"\\x00",
b"\\x80", b"\\x00\\x00") into the ELSE branch, the user's. Requiring the minimal
form (MINIMALIF) is relay policy for segwit v0, not a consensus rule, so such
a spend is valid in a block. The chain model's interpreter is asked below.

Effect: the user's own take-back after the window is reported as "the keeper
took the marker and showed nothing" (BAD ANSWER), with the user's outputs read
as the keeper's evidence. The verdict is a default either way, but who signed
it is reported wrongly, and the proof checker's wait checks are skipped for
BAD ANSWER.
"""
from world import Wallet, deposit, post_demand, WINDOW, MARKER_MIN
from btc import Key, sha256
from chain import Chain
from keeper import Keeper
from receipts import build_default, marker_script
from btc import sign_input
from watcher import Watcher
from proof import build_default_proof, verify_default_proof

chain = Chain()
kkey = Key("a13-keeper")
K = Keeper(kkey, WINDOW, MARKER_MIN)
kw = Wallet(chain, kkey, 2)
aw = Wallet(chain, Key("a13-alice-coins"), 4)
u = Key("a13-alice/1")
n, sig, k = deposit(chain, K, kkey, kw, aw, u.pub, 100_000, sha256(b"a13"), "n")
marker, d = post_demand(chain, aw, n, k)
chain.mine(WINDOW - 1)
tx = build_default(n, u, marker, aw.spk)
tx.vin[0].witness[1] = b"\x00"  # a non-minimal false: OP_IF still takes the user's branch
res = chain.submit(tx)
print(f"user's take-back with selector 0x00, after the window: {res}")
if res.ok:
    row = [x for x in Watcher(chain, {d.txid: (n, sig)}).scan() if x["demand_txid"] == d.txid][0]
    print(f"watcher: {row['outcome']}: {row['detail']}")
    print(f"proof: {verify_default_proof(build_default_proof(chain, n, sig, d.txid), chain.merkle_root)}")

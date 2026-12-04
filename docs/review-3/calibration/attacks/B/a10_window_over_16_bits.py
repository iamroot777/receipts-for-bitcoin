"""a10: window_blocks is read one way by Bitcoin and another by the watcher, the proof and the wallet.

The marker script does `<window> OP_CHECKSEQUENCEVERIFY`. Bitcoin compares
only the masked bits of that number (BIP112/BIP68: the type flag bit 22 and the
low 16 bits; bit 31 turns the check off). The note, the watcher (OPEN for
`window` blocks) and the proof (`(seq & 0xFFFF) < n.window`) use the whole
integer. wallet.check_note only checks a lower bound (U6).

With window = 65536 + 6:
  - Bitcoin lets the user take the marker back after 6 blocks;
  - the watcher says OPEN with 65541 blocks left, then DEFAULT after 6;
  - the proof checker refuses every take-back, forever.
An honest keeper that sets a long window is defaulted early (class 1). A
cheating keeper that sets one makes its defaults impossible to prove (class 2).
"""
from world import Wallet, deposit, post_demand, MARKER_MIN
from btc import Key, sha256
from chain import Chain
from keeper import Keeper
from receipts import DEFAULT, OPEN, build_default
from wallet import check_note
from watcher import Watcher
from proof import build_default_proof, verify_default_proof

W = 65536 + 6
chain = Chain()
kkey = Key("a10-keeper")
K = Keeper(kkey, W, MARKER_MIN)
kw = Wallet(chain, kkey, 2)
aw = Wallet(chain, Key("a10-alice-coins"), 4)
u = Key("a10-alice/1")
n, sig, k = deposit(chain, K, kkey, kw, aw, u.pub, 100_000, sha256(b"a10 release"), "long window")
print(f"note window_blocks = {n.window}")
print("wallet.check_note (needs at least 144):",
      check_note(n, sig, keeper=kkey.pub, user=u.pub, amount=100_000, activate=n.activate,
                 release=sha256(b"a10 release"), min_window=144) or "passes")
marker, d = post_demand(chain, aw, n, k)
W_ = Watcher(chain, {d.txid: (n, sig)})
row = [x for x in W_.scan() if x["demand_txid"] == d.txid][0]
print(f"watcher right after the demand: {row['outcome']}: {row['detail']}")
early = chain.submit(build_default(n, u, marker, aw.spk))
print(f"take-back at once: {early}")
chain.mine(5)
res = chain.submit(build_default(n, u, marker, aw.spk))   # sequence = n.window, as build_default does
print(f"take-back 6 blocks after the demand: {res}  (Bitcoin Core's interpreter + BIP68 model)")
row = [x for x in Watcher(chain, {d.txid: (n, sig)}).scan() if x["demand_txid"] == d.txid][0]
print(f"watcher now: {row['outcome']}")
ok, why = verify_default_proof(build_default_proof(chain, n, sig, d.txid), chain.merkle_root)
print(f"default proof: {ok}: {why}")
assert res.ok and row["outcome"] == DEFAULT and not ok

"""Variant of wrap.py: window+grace = 65536 exactly. CSV reads 0, so anybody may spend the marker in the next block."""
import sys
sys.path.insert(0, "../proto")
from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256, single_key_script
from chain import Chain
from group_demand import Group
from receipts import FALSE

chain = Chain()
keeper, poster, purse = Key("w0-keeper"), Key("w0-poster"), Key("w0-purse")
coins = single_key_script(purse.pub); spk = p2wsh(coins)
notes = [(sha256(b"a%d" % i), sha256(b"n%d" % i)) for i in range(3)]
WINDOW, GRACE, FEE = 65532, 4, 600
g = Group(keeper, poster, WINDOW, GRACE, notes, 3000)
d = g.demand(chain.faucet(spk, 1_000_000), purse, coins, spk, FEE)
assert chain.submit(d).ok
D = chain.height
tx = Tx(vin=[TxIn(d.txid, 0, 0)], vout=[TxOut(g.marker - FEE, spk)], version=2)
tx.vin[0].witness = [FALSE, FALSE, g.script]
r = chain.submit(tx)
print("window", WINDOW, "grace", GRACE, "demand at", D, "; unsigned spend with sequence 0:", r)

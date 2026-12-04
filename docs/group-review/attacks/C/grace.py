"""Attack: grace is in the marker's script but not in the list and not in the note's terms, so the poster picks it.
A poster that is a friend of the keeper (or just one that picked a dead key) makes a group demand that satisfies every
condition under 'When it counts for a note' and that nobody can turn into a default for a long time."""
import sys
sys.path.insert(0, "../proto")
from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256, single_key_script
from chain import Chain
from group_demand import Group
from receipts import FALSE, TRUE

chain = Chain()
keeper, purse = Key("g-keeper"), Key("g-purse")
dead = type("Dead", (), {})()   # a 33-byte string that is on the curve for nobody we know: hash of a name, as a key prefix 02
dead_pub = b"\x02" + sha256(b"nobody has this key")
poster = Key("g-poster"); poster.pub = dead_pub  # Group only reads .pub
coins = single_key_script(purse.pub); spk = p2wsh(coins)
notes = [(sha256(b"a%d" % i), sha256(b"n%d" % i)) for i in range(5)]
WINDOW, GRACE, FEE = 12, 5000, 600     # window is the note's; grace is whatever the poster wrote
g = Group(keeper, poster, WINDOW, GRACE, notes, 3000)
d = g.demand(chain.faucet(spk, 1_000_000), purse, coins, spk, FEE)
assert chain.submit(d).ok
D = chain.height
def anybody(seq):
    tx = Tx(vin=[TxIn(d.txid, 0, seq)], vout=[TxOut(g.marker - FEE, spk)], version=2)
    tx.vin[0].witness = [FALSE, FALSE, g.script]; return tx
chain.mine(WINDOW + 100)
tx = anybody(WINDOW + 100)
print("D+%d (window over by 100 blocks), anybody path with the largest sequence it may state:" % (chain.height + 1 - D), chain.submit(tx))
chain.mine(GRACE - 200)
print("D+%d, anybody path with sequence %d:" % (chain.height + 1 - D, WINDOW + GRACE - 1), chain.submit(anybody(WINDOW + GRACE - 1)))
print("keeper path still open the whole time (late answer reads PAID, SPEC 12.15):")
ans = g.answer(d, b"\x01" + b"\x00" * 32, spk, FEE)
print("  ", chain.submit(ans))

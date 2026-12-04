"""Attack: window+grace overflows the 16 bits that CSV reads. A poster who picks window 65535 (legal for every note,
since a note's window is at most 65535) gets a marker that ANYBODY can spend without a signature after grace-1 blocks."""
import sys
sys.path.insert(0, "../proto")
from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256, single_key_script
from chain import Chain
from group_demand import Group, evidence_for_each
from receipts import FALSE

chain = Chain()
keeper, poster, purse = Key("w-keeper"), Key("w-poster"), Key("w-purse")
coins = single_key_script(purse.pub); spk = p2wsh(coins)
notes = [(sha256(b"a%d" % i), sha256(b"n%d" % i)) for i in range(3)]
WINDOW, GRACE, FEE = 65535, 4, 600
g = Group(keeper, poster, WINDOW, GRACE, notes, 3000)
d = g.demand(chain.faucet(spk, 1_000_000), purse, coins, spk, FEE)
assert chain.submit(d).ok
D = chain.height
print("demand at", D, "window", WINDOW, "grace", GRACE, "window+grace =", WINDOW + GRACE, "-> CSV reads", (WINDOW + GRACE) & 0xFFFF)

def anybody(seq):
    tx = Tx(vin=[TxIn(d.txid, 0, seq)], vout=[TxOut(g.marker - FEE, spk)], version=2)
    tx.vin[0].witness = [FALSE, FALSE, g.script]
    return tx

# too early: one block short of D+3
chain.mine(1)   # now the next block is D+2... model: next block must be >= D+3
print("sequence 3, next block is", chain.height + 1, "(D+%d):" % (chain.height + 1 - D), chain.submit(anybody(3)))
chain.mine(1)
# the take-back that group_demand.py itself builds for 'by anybody' (sequence 65539), unchanged
r = chain.submit(g.take_back(d, spk, FEE, by_anybody=True))
print("group_demand.Group.take_back(by_anybody=True), next block D+%d:" % (chain.height + 1 - D), r)
assert r.ok and r.height == D + 3
sp = chain.spender(d.txid, 0)
print("=> marker spent with no signature at D+3 although window =", WINDOW, "; spend states sequence", sp[0].vin[0].sequence)
print("   proof.py-style test 'seq & 0xFFFF >= window':", (sp[0].vin[0].sequence & 0xFFFF) >= WINDOW, "-> read as the keeper's own empty spend")

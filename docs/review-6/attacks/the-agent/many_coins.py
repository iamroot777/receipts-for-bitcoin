"""Hole 43, found by the agent while the readers of the sixth pass were at work.

A keeper whose coins are many and small. One large note and an honest small one are demanded in the same block. The payment
for both spends more coins than a transaction may be large, and a node refuses it at every block.

    python3 many_coins.py PROTO            on the chain model of that code
    python3 many_coins.py PROTO --node     on the Bitcoin Core node of BITCOIN_RPC_URL (sh proto/node.sh start, and env)

PROTO is the folder with the code: tree-as-reviewed.tar.gz unpacked, with its proto/verifier linked to a built one. What it
printed there is in many_coins_on_the_model.txt and many_coins_on_bitcoin_core.txt. On the code as fixed the small note is
paid on both, and the large one on neither: one payment spends 1,200 coins at most.
"""
import sys
proto, node = sys.argv[1], "--node" in sys.argv
sys.path.insert(0, proto)
sys.argv = ["driver_tests.py"] + (["--node"] if node else []) + ["--attacks", "0", "1"]
from driver_tests import *  # noqa: it defines the world, and with these words runs no test

COINS, EACH, LARGE, SMALL = 2000, 1_000, 1_200_000, 50_000
w = World(window=20, coins=0, tag="many-coins")
ks = single_key_script(w.keeper_key.pub); spk = p2wsh(ks)
for _ in range(2):  # a transaction of 1,000 outputs each: somebody paid the keeper in small coins
    coin = w.chain.faucet(p2wsh(w.purse_script), COINS // 2 * EACH + 200_000)
    tx = pay_plain([(spk, EACH)] * (COINS // 2), coin, w.purse, w.purse_script, p2wsh(w.purse_script))
    res = w.chain.submit(tx); assert res.ok, res
    for i in range(COINS // 2):
        w.D.coins.add((tx.txid, i, EACH))
w.blocks(5)
print(f"the keeper holds {COINS:,} coins of {EACH:,} sats. Its software says it can spend {w.D._can_spend():,}")
n1, s1, k1, r1, a1 = w.live_note(LARGE)
n2, s2, k2, r2, a2 = w.live_note(SMALL)
c1, c2 = (w.chain.faucet(p2wsh(w.purse_script), 100_000) for _ in range(2))
with w.chain.block():
    d1 = w.demand(n1, s1, a1, coin=c1); d2 = w.demand(n2, s2, a2, coin=c2)
before = len(w.D.log)
w.tick()
at = w.chain.get_tx(d1.txid)[1]
while w.chain.height < at + 19:
    w.blocks(1)
print("paid to the large note:", w.paid_to(n1), "  to the small one:", w.paid_to(n2))
for line in dict.fromkeys(w.D.log[before:]):
    print("   the keeper's log:", line[:230])
for name, n, k, d in (("large", n1, k1, d1), ("small", n2, k2, d2)):
    print(f"the {name} note's owner takes the marker back:", w.take_back(n, k, d), "-> verdict", w.verdict(d))

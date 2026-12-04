"""Item 0/3: PAYOUT.md says that under the proposal "the keeper's payment is not the miner's to keep out with the answer".
A miner that makes the reorgs the proposal defines (<= R blocks out, R+1 in) can keep the keeper's PAYMENT out too,
because it is not buried until R blocks after it. Plain demand, no Lightning. Run on my version of the proposal."""
from pworld import *

W = pworld(window=16)
R = W.D.reorg_depth
n, sig, key, s, k = W.live_note()
coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
W.blocks(5)
demand = W.demand(n, sig, k, coin=coin)
W.tick()
d = W.chain.get_tx(demand.txid)[1]
valid_at = d + W.K.window
tb = build_default(n, key, (demand.txid, 0, demand.vout[0].value), p2wsh(W.purse_script))
print(f"demand in block {d}; take-back valid in block {valid_at}; R = {R}")
took, reorgs = False, 0
while not took:
    pay = next(tx for txid, (tx, nh, h) in W.D.sent.items() if nh == n.hash())
    p = W.chain.get_tx(pay.txid)[1]
    while W.chain.height < p + R - 1:     # as late as a reorg of R blocks still reaches the payment
        W.blocks(1)
    tip = W.chain.height
    W.chain.rewind(p - 1); reorgs += 1
    while W.chain.height <= tip:           # R+1 blocks in the new fork, the payment left out
        if W.chain.height + 1 >= valid_at and not took and W.chain.submit(tb).ok:
            took = True
        else:
            W.chain.mine(1)
    print(f"reorg {reorgs}: payment was in block {p}; {tip-(p-1)} out, {W.chain.height-(p-1)} in; tip {W.chain.height}"
          + ("; take-back in" if took else ""))
    W.tick()
W.blocks(3)
row = [r for r in Watcher(W.chain, W.bulletin).scan() if r["demand_txid"] == demand.txid][0]
print("verdict:", row["outcome"], "|", row["detail"], "| audit:", W.K.audit())
W.close()

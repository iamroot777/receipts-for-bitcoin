"""demand_below_lightning.py: the control for demand_below_request.py. The same keeper and notes, but B is asked
for over Lightning, not on the chain, and A's kept-back demand is put by a reorg as low as it can go: R - 1 blocks
below the height at which B's payment started (hole 22). B's payee holds the payment to its last block, then
either takes it (--take) or lets it fail (default). A has to wait behind B's payment (section 4); the question
is whether the arithmetic of section 5 still gets A answered in time.
"""
import sys

from proposal import world

take_it = "--take" in sys.argv
W, g = world(window=20, coins=1)  # longest wait 20 - 3 - 9 = 8
R = W.D.reorg_depth
a, a_sig, a_key, _s, a_k = W.live_note(400_000)
b, b_sig, b_key, b_s, _k = W.live_note(700_000)
coin = W.chain.faucet(g["p2wsh"](W.purse_script), 100_000)
W.blocks(R + 1)
demand = g["build_demand"](a, a_k, coin, W.purse, W.purse_script, g["p2wsh"](W.purse_script))
W.bulletin[demand.txid] = (a, a_sig)
own = W.net.node("B's payee", own_software=True)
inv = own.invoice(b.amount, payment_hash=b.release, final_wait=W.D.longest_wait)
S = W.chain.height
W.D.withdraw(b.hash(), inv, g["signed"](b_key, "withdraw", b, g["invoice_details"](inv)))
W.chain.rewind(S - R)
assert W.chain.submit(demand).ok
W.chain.mine(R)
W.tick()
dh = W.chain.get_tx(demand.txid)[1]
print(f"B's payment started at {S}, may stay locked {W.D.longest_wait}; A's demand in block {dh}; "
      f"take-back valid in {dh + a.window}; the keeper can spend {W.D._have()}")
take = g["build_default"](a, a_key, (demand.txid, 0, demand.vout[0].value), g["p2wsh"](W.purse_script))
while W.chain.spender(demand.txid, 0) is None and W.chain.height < dh + a.window + 1:
    p = own.held(b.release)
    if take_it and p and W.chain.height + 1 >= p[0].expiry:
        own.settle(b_s)  # B's payee takes it at the last moment
    W.chain.submit(take)
    W.blocks(1)
ans = W.chain.spender(demand.txid, 0)
W.blocks(R + 2)
print(f"B's payment {'taken' if take_it else 'let run out'}; A's answer in block {ans[2]}; buried R deep before the "
      f"take-back: {ans[2] + R < dh + a.window}; verdict on A: {W.verdict(demand)}; audit: {W.K.audit()}")
W.close()

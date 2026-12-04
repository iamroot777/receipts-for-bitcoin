"""The coin behind a payment is freed when the payment fails, before the keeper has read the block that
holds a demand on its note. In that one look, an older demand on another note takes the coin.

Found by the agent on 2 December 2026, reading rule D12 again.

A keeper with two coins. Note X has a payment that its payee holds to the last block. Note Y is larger than
one coin and is demanded: its answer has to wait, because one coin stands behind X's payment. A reorg of
three blocks puts a demand on X, signed and kept back, below the tip, and its new fork ends in the very
block at which X's payment runs out. A second reorg, of two blocks, then takes X's late answer out and puts
the take-back in.
"""
from world import *

W = World(window=10, coins=2)
R = W.D.reorg_depth
assert W.D.longest_wait == 2
x, x_sig, x_key, x_s, x_k = W.live_note(50_000)
y, y_sig, y_key, y_s, y_k = W.live_note(1_500_000)
coin_x, coin_y = (W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(2))  # older than the reorgs
W.blocks(8)
pocket = build_demand(x, x_k, coin_x, W.purse, W.purse_script, p2wsh(W.purse_script))  # signed, and kept back
W.bulletin[pocket.txid] = (x, x_sig)
on_y = build_demand(y, y_k, coin_y, W.purse, W.purse_script, p2wsh(W.purse_script))
W.bulletin[on_y.txid] = (y, y_sig)
own = W.net.node("x's own node", own_software=True)
inv = own.invoice(x.amount, payment_hash=x.release, final_wait=W.D.longest_wait)
S = W.chain.height
W.D.withdraw(x.hash(), inv, signed(x_key, "withdraw", x, invoice_details(inv)))
assert W.chain.submit(on_y).ok
W.tick()
print(f"X's payment starts at height {S}. Y is demanded in block {W.chain.get_tx(on_y.txid)[1]}, and its answer waits:")
print("   ", [line for line in W.D.log if "could not" in line][-1])
top = W.chain.height
W.chain.rewind(top - R)  # the first reorg: three blocks out
assert W.chain.submit(pocket).ok and W.chain.submit(on_y).ok
W.chain.mine(top + 1 - W.chain.height)  # four in: the new tip is the block at which X's payment runs out
print(f"first reorg: {R} blocks out, {R + 1} in. X's demand is in block {W.chain.get_tx(pocket.txid)[1]}, "
      f"Y's in block {W.chain.get_tx(on_y.txid)[1]}, the tip is {W.chain.height}")
W.tick()
print("after the keeper looked: Y is", "answered" if W.chain.spender(on_y.txid, 0) else "open",
      "and X is", "answered" if W.chain.spender(pocket.txid, 0) else "open")
print("   ", W.D.log[-1])
d = W.chain.get_tx(pocket.txid)[1]
while W.chain.spender(pocket.txid, 0) is None and W.chain.height < d + W.K.window + 3:
    W.blocks(1)
a = W.chain.spender(pocket.txid, 0)[2]
print(f"X's demand is in block {d} and its answer in block {a}. The take-back is valid in block {d + W.K.window}. "
      f"Is the answer buried {R} deep before that: {a + R < d + W.K.window}")
W.blocks(1)
tip = W.chain.height
W.chain.rewind(a - 1)  # the second reorg takes the answer's block away
take_back = build_default(x, x_key, (pocket.txid, 0, pocket.vout[0].value), p2wsh(W.purse_script))
while W.chain.height <= tip:
    if not W.chain.submit(take_back).ok:
        W.chain.mine(1)
print(f"second reorg: {tip - (a - 1)} blocks out, {W.chain.height - (a - 1)} in, the take-back among them")
W.tick()
W.blocks(3)
print("verdict on X's demand:", W.verdict(pocket), "| on Y's:", W.verdict(on_y), "| the books' own check:", W.K.audit())
W.close()

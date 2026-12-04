"""smoke.py: does attacks/proposal.py do what PAYOUT.md says, on the plain paths? Run before trusting any attack."""
from proposal import world, Proposed

# 1. A demand on a live note: paid by a plain payment, answered by a pointer once that payment is buried.
W, g = world(window=13)
R = W.D.reorg_depth
n, sig, key, s, k = W.live_note()
d = W.demand(n, sig, k)
dh = W.chain.get_tx(d.txid)[1]
W.tick()
pay = W.D.payment_of[n.hash()]
ph = W.chain.get_tx(pay.txid)[1]
assert W.chain.spender(d.txid, 0) is None, "answered before the payment was buried"
W.blocks(R + 2)
sp = W.chain.spender(d.txid, 0)
assert sp is not None
print(f"1. demand in {dh}, payment in {ph}, answer in {sp[2]}, take-back valid in {dh + W.K.window};",
      "verdict:", W.verdict(d), "| audit:", W.K.audit())
assert W.verdict(d) == g["PAID_EARLIER"] and sp[2] - ph == R + 1
W.close()

# 2. A Lightning payment held to its last block, its demand put below its start by a reorg: answered in time.
W, g = world(window=13)
R = W.D.reorg_depth
n, sig, key, s, k = W.live_note()
coin = W.chain.faucet(g["p2wsh"](W.purse_script), 100_000)
W.blocks(5)
pocket = g["build_demand"](n, k, coin, W.purse, W.purse_script, g["p2wsh"](W.purse_script))
W.bulletin[pocket.txid] = (n, sig)
own = W.net.node("own", own_software=True)
inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
S = W.chain.height
W.D.withdraw(n.hash(), inv, g["signed"](key, "withdraw", n, g["invoice_details"](inv)))
W.chain.rewind(S - R)
assert W.chain.submit(pocket).ok
W.chain.mine(R)
W.tick()
d = W.chain.get_tx(pocket.txid)[1]
take = g["build_default"](n, key, (pocket.txid, 0, pocket.vout[0].value), g["p2wsh"](W.purse_script))
while W.chain.spender(pocket.txid, 0) is None and W.chain.height < d + W.K.window + 2:
    W.chain.submit(take)
    W.blocks(1)
a = W.chain.spender(pocket.txid, 0)[2]
print(f"2. payment started at {S}, longest wait {W.D.longest_wait}; demand in {d}; answer in {a}; take-back valid in "
      f"{d + W.K.window}; buried before: {a + R < d + W.K.window}; verdict:", W.verdict(pocket))
W.close()

# 3. A keeper with one coin pays four demands at once, one after another from the change (12.20 under the proposal).
W, g = world(window=13, coins=1)
notes = [W.live_note() for _ in range(4)]
ds = [W.demand(n, sig, k) for n, sig, key, s, k in notes]
W.tick()
W.blocks(W.K.window + 2)
print("3. four demands, one coin:", [W.verdict(d) for d in ds], "| audit:", W.K.audit())
W.close()

# 4. A small marker: the keeper cuts a coin and adds only that.
W, g = world(window=13, marker_min=100)
n, sig, key, s, k = W.live_note()
W.D.tell(s)
d = W.demand(n, sig, k, marker_value=100)
W.tick()
W.blocks(2)
ans = W.chain.spender(d.txid, 0)[0]
print("4. small marker answered:", W.verdict(d), "| answer inputs:", len(ans.vin), "values in:",
      [W.chain.get_tx(i.txid)[0].vout[i.vout].value for i in ans.vin])
W.close()
print("smoke ok; log lines with 'broke':", [l for l in W.D.log if "broke" in l])

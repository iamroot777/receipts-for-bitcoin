"""demand_below_request.py: a request costs a demand its answer (PAYOUT.md rule 5), with one reorg of the kind defined.

Section 4 of the proposal checks a request against "every note that has a payment over Lightning under way or a
demand running on it" at the moment of asking. A demand that is not yet in a block is not running. A Lightning
payment that a later demand lands below is safe: the demand waits for its outcome and the 3R arithmetic covers
that. A payment on the chain made on request is not: it is signed at once and never undone.

The keeper holds one coin of 1,000,000 sats. Notes A (400,000) and B (700,000) are live; it can pay either, not
both. Nothing is running, so by the proposal's own measure it holds enough.

  1. A's demand is signed (by A's owner, or broadcast and not yet mined). It is in no block.
  2. B's owner asks for B on the chain. Section 4: nothing is running, 1,000,000 covers 700,930. Paid.
  3. A miner makes a reorg of one block, two in: A's demand first, then the keeper's payment of B, as Bitcoin
     allows. On a real chain the same order needs no reorg at all: A's demand and the payment of B mined in
     the same block, which no check at the moment of asking can see.
  4. A's demand is now running, in a block below the payment that took the money. The keeper has 299,400 sats
     it can spend. The answer waits; the take-back goes in.

With --seen the demand goes in a block before the request instead: section 4 then refuses B, and A is paid.
"""
import sys

from proposal import world

seen_first = "--seen" in sys.argv
W, g = world(window=13, coins=1)
R = W.D.reorg_depth
a, a_sig, a_key, _s, a_k = W.live_note(400_000)
b, b_sig, b_key, _s, _k = W.live_note(700_000)
coin = W.chain.faucet(g["p2wsh"](W.purse_script), 100_000)
W.blocks(R + 1)
demand = g["build_demand"](a, a_k, coin, W.purse, W.purse_script, g["p2wsh"](W.purse_script))
W.bulletin[demand.txid] = (a, a_sig)
if seen_first:
    assert W.chain.submit(demand).ok
    W.tick()
print("the keeper can spend", W.D._have(), "sats; notes running:", len(W.D._running()))
t = W.chain.height
try:
    txid = W.D.withdraw_on_chain(b.hash(), g["signed"](b_key, "withdraw on chain", b, []))
    print(f"2. B paid on the chain on request, in block {W.chain.get_tx(txid)[1]}")
except g["Refused"] as why:
    txid = None
    print("2. B's request refused:", why)
if not seen_first:
    pay_b = W.D.payment_of[b.hash()]
    W.chain.rewind(t)  # 3. one block out ...
    assert W.chain.submit(demand).ok  # ... A's demand first
    assert W.chain.submit(pay_b).ok  # ... then the keeper's payment of B: two blocks in
    print(f"3. after the reorg: A's demand in block {W.chain.get_tx(demand.txid)[1]}, B's payment in block "
          f"{W.chain.get_tx(pay_b.txid)[1]}")
W.tick()
print("4. the keeper can spend", W.D._have(), "sats; A needs", a.amount + 930)
dh = W.chain.get_tx(demand.txid)[1]
take = g["build_default"](a, a_key, (demand.txid, 0, demand.vout[0].value), g["p2wsh"](W.purse_script))
while W.chain.spender(demand.txid, 0) is None and W.chain.height < dh + a.window + 1:
    W.chain.submit(take)
    W.blocks(1)
W.blocks(R + 2)
print("verdict on A's demand:", W.verdict(demand), "| B paid on the chain:", W.paid_to(b), "| audit:", W.K.audit())
print("the keeper's log:", [line for line in W.D.log if "note-1" in line or "waits" in line][:2])
W.close()

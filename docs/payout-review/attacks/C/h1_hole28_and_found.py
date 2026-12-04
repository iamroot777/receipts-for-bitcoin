"""Held: the three found/ scenarios run against my version of the proposal.
  (a) request sent twice / hole 28: a large on-chain withdrawal just before two held payments run out
  (b) the coin freed one look early (2 coins; Y larger than one coin)"""
import sys
from pworld import *

# (a)
W = pworld(window=24)
R = W.D.reorg_depth; L = W.D.longest_wait
held = [W.live_note() for _ in range(2)]
big, big_sig, big_key, _s, big_k = W.live_note(amount=7_500_000)
coins = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in held]
W.blocks(8)
kept = []
for (n, sig, key, s, k), coin in zip(held, coins):
    d = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script)); W.bulletin[d.txid] = (n, sig); kept.append(d)
own = W.net.node("own", own_software=True); S = W.chain.height
asked = []
for n, sig, key, s, k in held:
    inv = own.invoice(n.amount, payment_hash=n.release, final_wait=L)
    ask = signed(key, "withdraw", n, invoice_details(inv)); W.D.withdraw(n.hash(), inv, ask); asked.append((n, inv, ask))
for n, inv, ask in asked:
    try: W.D.withdraw(n.hash(), inv, ask)
    except Refused as why: print("(a) copy refused:", why)
W.chain.rewind(S - R)
for d in kept: assert W.chain.submit(d).ok
W.chain.mine(R - 1); W.tick()
while W.chain.height < S + L - 1: W.blocks(1)
try:
    W.D.withdraw_on_chain(big.hash(), signed(big_key, "withdraw on chain", big, [])); print("(a) large withdrawal PAID")
except Refused as why: print("(a) large withdrawal refused:", why)
takes = [build_default(n, key, (d.txid, 0, d.vout[0].value), p2wsh(W.purse_script)) for (n, sig, key, s, k), d in zip(held, kept)]
until = max(W.chain.get_tx(d.txid)[1] for d in kept) + 24 + 3
while any(W.chain.spender(d.txid, 0) is None for d in kept) and W.chain.height < until:
    for d, tb in zip(kept, takes):
        if W.chain.spender(d.txid, 0) is None: W.chain.submit(tb)
    W.blocks(1)
W.blocks(6)
print("(a) verdicts:", [W.verdict(d) for d in kept], "audit", W.K.audit()); W.close()

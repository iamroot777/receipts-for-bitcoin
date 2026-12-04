"""A request for a payment that is already under way, sent a second time, frees the coin behind that payment.

Found by the agent on 2 December 2026, reading rule D12 again. Rule D12 was that morning's fix for hole 28.

This is the test a_coin_stands_behind_every_payment of proto/driver_tests.py with one more move: each
withdrawal request is sent again while its payment is held. A request is signed once, and anyone who has
seen it can send it again. With --once the extra move is left out, to show that it is what does it.
"""
import sys

from world import *

twice = "--once" not in sys.argv
W = World(window=12)
R = W.D.reorg_depth
held = [W.live_note() for _ in range(2)]
big, _big_sig, big_key, _s, _k = W.live_note(amount=7_500_000)  # more than seven of the keeper's eight coins
coins = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in held]  # the user's, older than the reorg
W.blocks(8)
kept = []
for (n, sig, key, s, k), coin in zip(held, coins):
    d = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))  # signed, and kept back
    W.bulletin[d.txid] = (n, sig)
    kept.append(d)
own = W.net.node("the user's own node", own_software=True)  # it holds a payment, and lets it run out
started = W.chain.height
asked = []
for n, sig, key, s, k in held:
    inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
    ask = signed(key, "withdraw", n, invoice_details(inv))
    W.D.withdraw(n.hash(), inv, ask)
    asked.append((n, inv, ask))
print("coins set aside once both payments have started:", len(W.D.coins.held))
if twice:
    for n, inv, ask in asked:
        try:
            W.D.withdraw(n.hash(), inv, ask)  # the same signed request, once more
            print("the second copy of a request was taken")
        except Refused as why:
            print("the second copy of a request was refused:", why)
in_flight = sum(p.state == IN_FLIGHT for p in W.net.payments if p.payer == "keeper")
print(f"coins set aside now: {len(W.D.coins.held)}, with {in_flight} payments still under way")
W.chain.rewind(started - R)  # the reorg of hole 22: three blocks out, four in, the kept-back demands first
for d in kept:
    assert W.chain.submit(d).ok
W.chain.mine(R - 1)
W.tick()
while W.chain.height < started + W.D.longest_wait - 1:
    W.blocks(1)
try:  # one block before the payments run out
    W.D.withdraw_on_chain(big.hash(), signed(big_key, "withdraw on chain", big, []))
    print("the large withdrawal on the chain was paid")
except Refused as why:
    print("the large withdrawal on the chain was refused:", why)
W.tick()
takes = [build_default(n, key, (d.txid, 0, d.vout[0].value), p2wsh(W.purse_script))
         for (n, sig, key, s, k), d in zip(held, kept)]
until = max(W.chain.get_tx(d.txid)[1] for d in kept) + W.K.window + 3
while any(W.chain.spender(d.txid, 0) is None for d in kept) and W.chain.height < until:
    for d, tb in zip(kept, takes):
        if W.chain.spender(d.txid, 0) is None:
            W.chain.submit(tb)  # the user tries at every block
    W.blocks(1)
W.blocks(3)
print("verdicts on the two demands:", [W.verdict(d) for d in kept], "| the books' own check:", W.K.audit())
W.close()

"""Same as a1b_margin.py, on today's code (answers pay inside), to see whether the several-notes effect is new. Needs >= 1."""
from pworld import *
def margin(k, lag, window=24):
    W = World(window=window, answer_margin=2, coins=10)
    R = W.D.reorg_depth; L = W.D.longest_wait_for(window); W.net.late = lag
    held = [W.live_note(amount=50_000) for _ in range(k)]
    coins = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in held]
    W.blocks(8)
    kept = []
    for (n, sig, key, s, tk), coin in zip(held, coins):
        d = build_demand(n, tk, coin, W.purse, W.purse_script, p2wsh(W.purse_script)); W.bulletin[d.txid] = (n, sig); kept.append(d)
    own = W.net.node("own", own_software=True); S = W.chain.height
    for n, sig, key, s, tk in held:
        inv = own.invoice(n.amount, payment_hash=n.release, final_wait=L)
        W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    W.chain.rewind(S - R)
    for d in kept: assert W.chain.submit(d).ok
    while W.chain.height <= S: W.chain.mine(1)
    W.tick()
    for _ in range(L + 4 * R + 3 * k + 5): W.blocks(1)
    out = []
    for d in kept:
        dh = W.chain.get_tx(d.txid)[1]; sp = W.chain.spender(d.txid, 0)
        out.append(None if not sp else dh + window - (sp[2] + R))
    W.close(); return out
for k in (1, 4, 6, 8):
    print("today k=%d lag=0 margins %s" % (k, margin(k, 0)))

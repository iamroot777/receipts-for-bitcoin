"""margin = (block in which the take-back is valid) - (answer's block + R), per demand. Needs > 0 (a + R < d + window)."""
import sys
from pworld import *
import a1_several_notes_one_height as A

def margin(k, lag, window=24, settle=0):
    # re-run, but report
    W = pworld(window=window, settle_margin=settle)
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
        dh = W.chain.get_tx(d.txid)[1]
        sp = W.chain.spender(d.txid, 0)
        a = sp[2] if sp else None
        out.append((dh, a, None if a is None else dh + window - (a + R)))
    W.close(); return S, L, out

if __name__ == "__main__":
    for k in (4, 5, 6, 7, 8):
        for lag in (0, 1):
            S, L, out = margin(k, lag)
            print(f"k={k} lag={lag} L={L} margins={[m for _,_,m in out]}  (need >=1)")

"""d5_margin_spent_twice.py: rule D5 keeps back `reorg_depth` once; rules D5 and D9 can each need it.

Rule D5 keeps `reorg_depth` blocks back from a Lightning payment's wait, so that a reorg that puts a
demand into a block below the payment's start (hole 22) still leaves the keeper time to pay. Rule
D9 lets the keeper pay only with coins buried `reorg_depth` blocks deep. After a payment fails, the
keeper may therefore wait up to `reorg_depth` more blocks for a coin it may spend. Nothing keeps
back time for that wait.

A user arranges the wait: one block before its held Lightning payment runs out, it withdraws a large
note on the chain. The keeper pays that note with every coin it has (its coin selection takes the
largest coins until they cover the note) and is left with one change coin that is not buried.

With the reorg of hole 22 (the very reorg D5 is sized for, here one block longer than what it
replaces) the keeper's paying answer comes one block after the user's take-back became valid. No
second reorg. The keeper is awake at every block, and honest.

Control runs: the same without the large withdrawal (the keeper is in time), and the same without
the reorg (the keeper is in time).

Run from anywhere:  python3 attacks/d5_margin_spent_twice.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from world import World, signed  # noqa: E402

from btc import p2wsh  # noqa: E402
from driver import invoice_details  # noqa: E402
from receipts import build_demand  # noqa: E402


def run(reorg: bool, drain: bool, window: int = 12):
    W = World(window=window, tag=f"twice-{reorg}-{drain}-{window}")
    R = W.D.reorg_depth
    coin_total = sum(c[2] for c in W.D.coins.coins)
    v, v_sig, v_key, v_s, v_k = W.live_note(amount=50_000)
    b, b_sig, b_key, b_s, b_k = W.live_note(amount=coin_total - 1_000_000 + 500_000)  # needs all 8 coins
    purse_coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorg
    W.blocks(8)
    pocket = build_demand(v, v_k, purse_coin, W.purse, W.purse_script, p2wsh(W.purse_script))
    W.bulletin[pocket.txid] = (v, v_sig)
    payee = W.net.node("v's own node", own_software=True)
    inv = payee.invoice(v.amount, payment_hash=v.release, final_wait=W.D.longest_wait)
    started = W.chain.height
    W.D.withdraw(v.hash(), inv, signed(v_key, "withdraw", v, invoice_details(inv)))
    if reorg:  # hole 22's reorg: disconnect R blocks, connect R + 1, the kept-back demand first
        W.chain.rewind(started - R)
        assert W.chain.submit(pocket).ok
        W.chain.mine(R)
    else:
        assert W.chain.submit(pocket).ok  # the demand in the block after the payment started
    W.tick()
    d = W.chain.get_tx(pocket.txid)[1]
    expiry = started + W.D.longest_wait
    while W.chain.height < expiry - 1:
        W.blocks(1)
    if drain:  # B's payout lands in the block where V's payment runs out
        W.D.withdraw_on_chain(b.hash(), signed(b_key, "withdraw on chain", b, []))
    W.tick()
    took_back_at = None
    while W.chain.spender(pocket.txid, 0) is None and W.chain.height < d + window + 5:
        if W.chain.submit(W.take_back_tx(v, v_key, pocket)).ok:  # the user tries at every block
            took_back_at = W.chain.height
            break
        W.blocks(1)
    W.tick()
    W.blocks(3)
    sp = W.chain.spender(pocket.txid, 0)
    facts = {"payment started": started, "payment runs out at": expiry, "demand at": d,
             "take-back valid from": d + window, "marker spent at": sp[2] if sp else None,
             "spent by": "the user's take-back" if took_back_at else "the keeper's answer",
             "D9 waits logged": sum("rule D9" in line for line in W.D.log),
             "paid to V's address in the end": W.paid_to(v), "audit": W.K.audit(),
             "driver broke": [line for line in W.D.log if "broke" in line]}
    row = W.verdict_row(pocket)
    W.close()
    return row["outcome"], row["detail"], facts


if __name__ == "__main__":
    for reorg, drain in ((True, True), (True, False), (False, True)):
        outcome, detail, facts = run(reorg, drain)
        print(f"hole 22's reorg: {reorg}; large on-chain withdrawal as the payment runs out: {drain}")
        for k, value in facts.items():
            print(f"    {k}: {value}")
        print(f"    VERDICT: {outcome}: {detail}")
        print()

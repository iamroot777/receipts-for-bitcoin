"""late_answer_one_reorg.py: one reorg of two blocks defaults an honest keeper whose answer rule D9 made late.

Rule D5 lets a Lightning payment hang until `window - 5` blocks after it started (with the default
margins). Rule D9 lets the keeper pay only with coins buried 3 blocks deep. The keeper's coin
selection pays a note bigger than any one coin with all its coins, and leaves one change coin.

So: the user holds a Lightning withdrawal of note V to its last block and demands V. One block
before that payment runs out, the same user (or a friend) withdraws a large note B on the chain. The
keeper pays B with every coin it has. When V's payment fails, the keeper has nothing buried to pay V
with, and waits three blocks. Its answer then lands two blocks before the take-back becomes valid.
A reorg that replaces those two blocks with three carries the take-back.

No reorg is deeper than the keeper is built for (3). The fork is one block longer than what it
replaces. Without the reorg the keeper is in time (shown as the control).

Run from anywhere:  python3 attacks/late_answer_one_reorg.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from world import World, signed  # noqa: E402

from btc import p2wsh  # noqa: E402
from driver import invoice_details  # noqa: E402
from receipts import FEE  # noqa: E402


def run(with_reorg: bool, window: int = 12):
    W = World(window=window, tag=f"late-{with_reorg}-{window}")
    coin_total = sum(c[2] for c in W.D.coins.coins)
    v, v_sig, v_key, v_s, v_k = W.live_note(amount=50_000)
    # B: bigger than any 7 of the keeper's 8 coins, so paying it takes all 8.
    b, b_sig, b_key, b_s, b_k = W.live_note(amount=coin_total - 1_000_000 + 500_000)
    purse_coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's coin for the demand, made in advance
    W.blocks(4)
    payee = W.net.node("v's own node", own_software=True)  # holds the payment, then lets it run out
    inv = payee.invoice(v.amount, payment_hash=v.release, final_wait=W.D.longest_wait)
    started = W.chain.height
    W.D.withdraw(v.hash(), inv, signed(v_key, "withdraw", v, invoice_details(inv)))
    d_tx = W.demand(v, v_sig, v_k, coin=purse_coin)  # the next block: the keeper waits for the payment (rule K9)
    W.tick()
    d = W.chain.get_tx(d_tx.txid)[1]
    expiry = started + W.D.longest_wait
    while W.chain.height < expiry - 1:
        W.blocks(1)
    # B is withdrawn on the chain so that its payout lands in the block where V's payment runs out:
    # the keeper spends all its coins on B, and its one change coin is not buried for three blocks.
    W.D.withdraw_on_chain(b.hash(), signed(b_key, "withdraw on chain", b, []))
    W.tick()
    coins_after_b = list(W.D.coins.coins)
    while W.chain.spender(d_tx.txid, 0) is None:
        assert W.chain.height < d + window, "the keeper never answered"
        W.blocks(1)
    _ans, _i, a = W.chain.spender(d_tx.txid, 0)
    facts = {"keeper's coins before": "8 x 1,000,000", "B's amount": b.amount,
             "keeper's coins after paying B": coins_after_b, "payment started": started,
             "payment runs out at": expiry, "demand at": d, "answer at": a,
             "take-back valid from": d + window,
             "log": [line for line in W.D.log if "could not" in line][:2]}
    if with_reorg:
        W.blocks(1)  # the honest chain: the answer's block and one more
        tip = W.chain.height
        W.chain.rewind(a - 1)
        take_back = W.take_back_tx(v, v_key, d_tx)
        put_in = False
        for _ in range(tip - (a - 1) + 1):  # one block more than was disconnected
            if not put_in and W.chain.submit(take_back).ok:
                put_in = True
            else:
                W.chain.mine(1)
        facts.update({"reorg disconnected": tip - (a - 1), "reorg connected": W.chain.height - (a - 1),
                      "take-back in the new fork": put_in})
        W.tick()
    W.blocks(3)
    row = W.verdict_row(d_tx)
    facts.update({"paid to V's address": W.paid_to(v), "audit": W.K.audit(),
                  "driver broke": [line for line in W.D.log if "broke" in line]})
    W.close()
    return row["outcome"], row["detail"], facts


if __name__ == "__main__":
    for with_reorg in (False, True):
        outcome, detail, facts = run(with_reorg)
        print(f"with a reorg of two blocks after the answer: {with_reorg}")
        for k, value in facts.items():
            print(f"    {k}: {value}")
        print(f"    VERDICT: {outcome}: {detail}")
        print()

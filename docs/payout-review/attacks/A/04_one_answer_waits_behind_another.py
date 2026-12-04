"""04_one_answer_waits_behind_another.py: the wait for a payment to be buried lets work for one note fall due in the very
look in which another note's payment over Lightning runs out. The proposal does not say in which order the keeper
does the work of one look. Done in the order in which the demands were first seen, as proto/driver.py does it
today, two cheap demands on one note push the payment of another note two blocks back, and the spare block of
section "Time" is one.

Two notes of one user, X and Y. Window 20, R = 3, so a payment over Lightning may stay locked 8 blocks.

  1. Height S - 4. The user asks for a withdrawal of Y over Lightning, to a node of its own, wait 8. It holds it.
  2. Blocks S - 3 and S - 2. Two demands on Y. Each costs the user a marker. The keeper waits (rule K9).
  3. Height S. The user asks for a withdrawal of X, wait 8, and holds it.
  4. A reorg of 3 blocks at height S. In the 4 new blocks: a demand on X, signed and kept back, in the lowest; then
     the second demand on Y again. This is the reorg of hole 22. The keeper has seen Y's demands before X's.
  5. Height S + 4. Y's payment runs out. The keeper pays Y in block S + 5. It is buried at height S + 8.
  6. Height S + 8. X's payment runs out, and Y's payment is buried, in one look. In the order found the keeper
     answers Y's two demands first (blocks S + 9 and S + 10) and pays X in block S + 11.
  7. X's payment is buried at S + 14, its answer is in block S + 15, and the take-back on X's demand, which sits in
     block S - 2, is valid in block S + 18. The answer is not buried 3 deep before that.
  8. The reorg of hole 29: 3 blocks out, 4 in, X's answer left out, the take-back in.
"""
from payout import *

R = 3


def play(name, W, wait=8):
    x, x_sig, x_key, x_s, x_k = W.live_note()
    y, y_sig, y_key, y_s, y_k = W.live_note()
    cx, cy1, cy2 = (W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(3))  # the user's, older than the reorgs
    W.blocks(R + 2)
    own = W.net.node("the user's own node", own_software=True)
    inv_y = own.invoice(y.amount, payment_hash=y.release, final_wait=wait)
    W.D.withdraw(y.hash(), inv_y, signed(y_key, "withdraw", y, invoice_details(inv_y)))  # step 1, at height S - 4
    dy1 = W.demand(y, y_sig, y_k, coin=cy1)  # step 2
    W.tick()
    dy2 = W.demand(y, y_sig, y_k, coin=cy2)
    W.tick()
    W.blocks(2)
    S = W.chain.height
    kept = build_demand(x, x_k, cx, W.purse, W.purse_script, p2wsh(W.purse_script))  # signed, and kept back
    W.bulletin[kept.txid] = (x, x_sig)
    inv_x = own.invoice(x.amount, payment_hash=x.release, final_wait=wait)
    W.D.withdraw(x.hash(), inv_x, signed(x_key, "withdraw", x, invoice_details(inv_x)))  # step 3
    W.chain.rewind(S - R)  # step 4
    assert W.chain.submit(kept).ok and W.chain.submit(dy2).ok
    W.chain.mine(2)
    assert W.chain.height == S + 1 and where(W, kept) == S - R + 1
    W.tick()
    d, t = where(W, kept), where(W, kept) + x.window
    while W.chain.spender(kept.txid, 0) is None and W.chain.height < t + 2:
        W.blocks(1)
    a, _answer = answer_of(W, kept)
    paid_x = [h for _t, _v, _val, h in W.chain.outputs_to(x.pay_spk())]
    print(f"{name}: S = {S}. Y's demands in blocks {where(W, dy1)}, {where(W, dy2)}, answered in blocks "
          f"{answer_of(W, dy1)[0]}, {answer_of(W, dy2)[0]}")
    print(f"    X's demand in block {d}, X paid in block {paid_x[0] if paid_x else None}, answered in block {a}; "
          f"take-back valid in block {t}; buried in time: {a is not None and a + R < t}")
    if a is not None and not a + R < t:
        while W.chain.height < t - 1:
            W.blocks(1)
        tip = W.chain.height
        W.chain.rewind(a - 1)  # step 8
        take_back = build_default(x, x_key, (kept.txid, 0, kept.vout[0].value), p2wsh(W.purse_script))
        while W.chain.height < t - 1:
            W.chain.mine(1)
        assert W.chain.submit(take_back).ok and W.chain.height == tip + 1 and tip - (a - 1) <= R
        print(f"    the last reorg: {tip - (a - 1)} blocks out, {tip - (a - 1) + 1} in, X's answer left out, the take-back in")
        W.tick()
        W.blocks(R + 3)
    print(f"    verdicts: X {W.verdict(kept)}, Y {W.verdict(dy1)} and {W.verdict(dy2)}; at X's address: {W.paid_to(x)} sats; "
          f"the books' own check: {W.K.audit()}")
    W.close()


play("the proposal, work in the order found", World2(window=20, order="as found"))
play("the proposal, payments first", World2(window=20, order="payments first"))
play("today's software, the same waits", World(window=20))

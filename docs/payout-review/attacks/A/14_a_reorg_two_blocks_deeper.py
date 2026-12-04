"""14_a_reorg_two_blocks_deeper.py: not a break of the proposal, which claims nothing beyond R. A cost it does not name.

Today the answer to a demand that forces a payment pays inside itself, and an answer made while the keeper's own
payment is not yet buried spends a coin that the payment made (rule D7). Neither can be in a chain that lacks the
payment, however deep the reorg: a reorg deeper than the software is built for can make today's keeper late with
them, and cannot make them false. (An answer made after the payment is buried stands by itself today as well.)

Under the proposal the pointer stands by itself and is true only because the payment is R deep. A reorg of R + 2
blocks (5, where the software is built for 3) takes out the payment, the demand and the answer. Whoever holds them
sends the demand and the answer again, and not the payment. The keeper sends its payment again at once, and it
lands above the answer: the judge reads a pointer at nothing, signed by a keeper that paid, and it stays (SPEC 7.2:
"a pointer names an output confirmed no later than the answer itself").

A note is paid on the chain at its owner's request and then demanded. Window 20. The same reorg, five blocks out
and six in, is made against today's software.
"""
from payout import *

R = 3

for name, make in (("the proposal", World2), ("today's software", World)):
    W = make(window=20)
    n, sig, key, s, k = W.live_note()
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorg
    W.blocks(R + 2)
    before = W.chain.height
    W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
    W.tick()
    d = W.demand(n, sig, k, coin=coin)
    W.tick()
    while W.chain.spender(d.txid, 0) is None or W.chain.height < before + R + 2:
        W.blocks(1)
    a, answer = answer_of(W, d)
    was = (where(W, d), a, W.verdict(d))
    tip = W.chain.height
    assert tip - before == R + 2
    W.chain.rewind(before)  # the payment's block and the four after it
    again = (W.chain.submit(d).ok, W.chain.submit(answer).ok)  # the demand and the keeper's own answer, and not the payment
    while W.chain.height <= tip:
        W.chain.mine(1)
    assert W.chain.height == tip + 1
    W.tick()
    W.blocks(R + 3)
    print(f"{name}: paid in block {before + 1}, demand in block {was[0]}, answer in block {was[1]}: {was[2]}. A reorg of "
          f"{tip - before} blocks, {tip - before + 1} in. The demand was taken again by the new chain: {again[0]}; the old answer: "
          f"{again[1]}. Verdict now: {W.verdict(d)}; at the note's address: {W.paid_to(n)} sats")
    W.close()

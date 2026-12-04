"""One note with a payment over Lightning under way moves the answer for all the others to the last blocks of the window.

The page, first row of its table: "Put a note with a payment over Lightning under way into a group, to delay the answer for the others. Rule D5 makes that
payment end in time for the note's own window, and the group's window is at least that." In time by how much? D5 leaves one block to spare over the
reorgs. The keeper has ONE answer for the group. So the block in which 250 verdicts are decided is chosen by whoever holds one small payment.

  1. The attacker has one small note paid over Lightning to a node of its own, with the longest wait the keeper allows, and holds the payment.
  2. A list with 249 honest people's notes and that one is posted. The keeper pays the 249 in the next block.
  3. It cannot answer: an answer that leaves the attacker's note out is a default on it, and there is only one answer.
  4. The payment runs out near the end of the window. The keeper pays that note, waits 3 blocks, and answers.
  5. For some blocks no miner takes the answer. One who leaves it out will do. If the others in the list are notes that have ended, the answer is 250 secrets, the
     marker pays 9 sats for each of its vbytes, and fees above that for as long will do too.

The same with a demand for each note is run beside it.
"""
from group_keeper import *
from driver_tests import invoice_details
from receipts import build_default


def run(window, people, grouped, low=False, short_by=0):
    """`low`: the demand was signed before and kept back, and a reorg of 3 blocks puts it below the block in which the payment started (hole 22).
    `short_by`: the blocks without the answer are so many fewer than it takes."""
    W = GroupWorld(window=window, coins=8)
    R, spk = W.D.reorg_depth, p2wsh(W.purse_script)
    honest, his = [W.live_note(5_000) for _ in range(people - 1)], W.live_note(1_000)
    everybody = honest + [his]
    coins = [W.chain.faucet(spk, 100_000) for _ in everybody] if not grouped else [W.chain.faucet(spk, 1_000_000)]
    if grouped:
        g, d = W.build_group(everybody, coin=coins[0])
        demands = [d]
    else:
        demands = [build_demand(n, k, c, W.purse, W.purse_script, spk) for (n, sig, key, s, k), c in zip(everybody, coins)]
        W.bulletin.update({t.txid: (n, sig) for t, (n, sig, *_r) in zip(demands, everybody)})
    W.blocks(R + 2)
    own = W.net.node("his own node", own_software=True)
    inv = own.invoice(his[0].amount, payment_hash=his[0].release, final_wait=W.D.longest_wait)
    W.D.withdraw(his[0].hash(), inv, signed(his[2], "withdraw", his[0], invoice_details(inv)))
    if low:
        W.chain.rewind(W.chain.height - R)
    with W.chain.block():
        assert all(W.chain.submit(t).ok for t in demands)
    at = W.chain.height
    W.chain.mine(R if low else 0)
    W.tick()
    paid_in = {W.chain.outputs_to(n.pay_spk())[0][3] for n, *_ in honest}
    W.blocks(5)
    early = sum(W.chain.spender(t.txid, 0) is not None for t in demands)
    while W.K.recs[his[0].hash()].payout_at is None:
        W.blocks(1)
    while W.chain.height < W.chain.get_tx(W.K.recs[his[0].hash()].payout_at[0])[1] + R - 1:
        W.blocks(1)
    due = W.chain.height + 2  # the next block buries his payment, and the one after it would hold the answer
    without = at + window - due - short_by
    W.chain.mine(1 + without)  # no block takes anything of the keeper's
    with W.chain.block():
        for i, t in enumerate(demands):
            if W.chain.spender(t.txid, 0) is None:
                n, sig, key, s, k = everybody[i]
                W.chain.submit(g.take_back(t, spk, 600) if grouped else build_default(n, key, (t.txid, 0, t.vout[0].value), spk))
    W.tick()
    W.blocks(3)
    verdicts = W.verdicts(everybody, d) if grouped else [W.verdict(t) for t in demands]
    defaults = sum(v not in GOOD for v in verdicts)
    print(f"  {'one list' if grouped else 'a demand each'}, window {window}{', put low by a reorg of 3' if low else ''}: the others are paid in block {min(paid_in) - at} after the demand. "
          f"5 blocks later {early} of {len(demands)} demands are answered. The last answer is due in block {due - at}. {without} blocks without it: {defaults} defaults")
    assert W.K.audit() == []
    W.close()
    return defaults


print("an honest keeper that looks at every block and holds plenty:")
for window in (30, 144):
    for low in (False, True):
        assert run(window, 250, True, low, short_by=1) == 0
        assert run(window, 250, True, low) == 250
assert run(144, 250, False, True) == 1

"""F3. A backlog of demands with small markers on ONE note that has ended keeps an honest answer out until its
window is over. The keeper gets 32 such answers into a block, however many coins it holds.

Needs a keeper that signs notes whose smallest marker is under what an answer costs (FEE + DUST = 930 sats).
SPEC 12.14 says a keeper protects itself by not signing such notes, and that the prototype's keeper signs
them. What 12.14 names as the price is the keeper's fee for each answer. This is another price: a default.

Why 32. An answer to a small marker needs a small coin, cut off by a transaction of the keeper's own
(rule D9). `Coins.take` picks the smallest coin that will do, which is the change of the cut before. So every
cut and every answer of one look hang together, and the keeper's node takes 64 transactions in a row that are
in no block yet (chain.KeepersNode, as Bitcoin Core was seen to do). The 33rd cut is refused, and so is every
one after it in that look: the other seven coins of the keeper, each of which would start a row of its own,
are never tried. Answers go out in the order in which their windows end (`_answer_demands`), so demands that
were posted first are served first, and the attacker's were posted first.

The attacker holds one note that has ended (it was paid over Lightning). It costs the attacker a marker of
500 sats and a fee for each demand. The honest user's note is live and is PAID in the next block. Its answer,
a pointer at that payment, waits behind the backlog.

control: 20 demands before the honest one -> answered in time.
attack: 600 demands in one block before the honest one, window 16 -> DEFAULT (the watcher notes the payment).
"""
import time

from world import World, signed

from btc import p2wsh
from driver import invoice_details
from receipts import DEFAULT, build_demand


def run(backlog: int, honest_marker=None):
    W = World(window=16, marker_min=500)  # eight coins of 1,000,000: money is not short
    e, e_sig, e_key, e_s, e_k = W.live_note(50_000)  # the attacker's note
    inv = W.net.node("the attacker's wallet").invoice(e.amount, secret=e_s, final_wait=3)
    W.D.withdraw(e.hash(), inv, signed(e_key, "withdraw", e, invoice_details(inv)))  # paid over Lightning: it has ended
    h, h_sig, h_key, h_s, h_k = W.live_note(50_000)  # the honest user's note
    with W.chain.block():  # one block holds every demand of the attacker's
        for _ in range(backlog):
            coin = W.chain.faucet(p2wsh(W.purse_script), 2_000)
            tx = build_demand(e, e_k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))  # marker: 500 sats
            assert W.chain.submit(tx).ok
            W.bulletin[tx.txid] = (e, e_sig)
    d = W.demand(h, h_sig, h_k, marker_value=honest_marker)  # the honest demand, one block later; its marker is
    # the 500 sats the note asks for, unless said otherwise
    demanded = W.chain.get_tx(d.txid)[1]
    took, per_block = False, []
    while not took and W.chain.spender(d.txid, 0) is None:
        # One look of the keeper for each block, and one block for each look: what it hands over goes into the next
        # block (World.look). The user tries its take-back at every block; the chain takes it only once the window is over.
        before, height = sum(1 for line in W.D.log if line.startswith("answered a demand")), W.chain.height
        W.net.on_block()
        W.look()
        if W.chain.height == height:
            W.chain.mine(1)  # the keeper handed nothing over: an empty block
        per_block.append(sum(1 for line in W.D.log if line.startswith("answered a demand")) - before)
        if W.chain.spender(d.txid, 0) is None:
            took = W.take_back(h, h_key, d)
    row = W.row(d)
    print(f"  {backlog} demands on the ended note, then the honest demand in block {demanded}")
    print(f"  the honest note was paid {W.paid_to(h)} sats; answers per block after that: {per_block[:6]}...")
    print(f"  marker spent in block {row['answer_height']}: {row['outcome']}")
    print(f"  watcher: {row['detail'][:150]}")
    refused = sum(1 for line in W.D.log if "too-large-cluster" in line)
    print(f"  the keeper's node said 'too-large-cluster' {refused} times; the keeper could spend {W.D._can_spend()} sats; "
          f"audit: {W.K.audit()}")
    W.close()
    return row["outcome"]


t = time.time()
print("control")
control = run(20)
print("attack")
attack = run(600)
print("the same backlog, and the honest user puts 1,000 sats into its marker, more than the note asks for")
bounded = run(600, honest_marker=1_000)
assert bounded != DEFAULT, bounded  # an answer that needs no small coin hangs on no row
assert control != DEFAULT and attack == DEFAULT, (control, attack)
print(f"RESULT: DEFAULT on a note that was paid in time, behind a backlog the keeper had coins for ({time.time() - t:.0f} s)")

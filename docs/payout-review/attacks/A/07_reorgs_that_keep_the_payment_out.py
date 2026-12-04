"""07_reorgs_that_keep_the_payment_out.py: the one limit the proposal names is "reorgs that keep taking the answer out".
Under the proposal there is a second thing to take out, and it comes first: the keeper's payment.

A plain demand on a live note. No Lightning. Each reorg is no deeper than R and its new fork is one block longer.
The miner leaves out whichever transaction of the keeper's this demand is waiting for: the payment while it is not
buried (the answer cannot even be sent), and after that the answer. Each reorg is made as late as it still reaches.
The last one puts the user's take-back in.

It is docs/payout-review/found/reorgs_that_keep_an_answer_out.py with one more thing the miner may leave out, run
against the reviewer's short version of the proposal and against today's software, for the same windows.
"""
from payout import *

R = 3


def play(W):
    n, sig, key, s, k = W.live_note()
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
    W.blocks(5)
    demand = W.demand(n, sig, k, coin=coin)
    W.tick()
    d = where(W, demand)
    valid_at = d + n.window
    take_back = build_default(n, key, (demand.txid, 0, demand.vout[0].value), p2wsh(W.purse_script))
    reorgs, took, story = 0, False, []
    while not took and reorgs < 12:
        sp = W.chain.spender(demand.txid, 0)
        paid = [h for _t, _v, _val, h in W.chain.outputs_to(n.pay_spk())]
        if sp is not None:
            what, at = "answer", sp[2]
            if at + R < valid_at:
                until = at + R - 1  # it would be buried in time: take it out as late as a reorg still reaches it
            else:
                until = valid_at - 1  # not buried in time: this reorg can put the take-back in
        elif paid and paid[0] + R + 1 + R < valid_at:
            what, at, until = "payment", paid[0], paid[0] + R - 1  # its answer would be buried in time: take the payment out
        else:
            W.blocks(1)  # nothing to take out yet, or an answer that will come too late to be buried: let it come
            continue
        while W.chain.height < until:
            W.blocks(1)
        now = W.chain.spender(demand.txid, 0)
        if (what == "payment" and now is not None) or (what == "answer" and (now is None or now[2] != at)):
            continue  # things moved while waiting: look again
        tip = W.chain.height
        if tip - (at - 1) > R:
            break  # buried: no reorg of this kind reaches it any more
        W.chain.rewind(at - 1)
        reorgs += 1
        while W.chain.height <= tip:
            if W.chain.height + 1 >= valid_at and not took and W.chain.submit(take_back).ok:
                took = True
            else:
                W.chain.mine(1)
        story.append(f"{what} in block {at} taken out by {tip - (at - 1)} blocks, {W.chain.height - (at - 1)} in"
                     + (", the take-back among them" if took else ""))
        W.tick()
    W.blocks(R + 3)
    out = (reorgs, W.verdict(demand), W.paid_to(n), [d] + story)
    W.close()
    return out


for window in (13, 14, 16, 20):
    for name, make in (("the proposal", World2), ("today's software", World)):
        reorgs, verdict, paid, story = play(make(window=window))
        print(f"window {window}, {name}: demand in block {story[0]}; {reorgs} reorgs, verdict {verdict}, {paid} sats at the note's address")
        story = story[1:]
        for line in story:
            print(f"        {line}")

"""payment_kept_out.py: reorgs that keep the keeper's PAYMENT out, not its answer.

PAYOUT.md names one limit of rule 4: "reorgs that keep taking the answer out". Under the proposal there is a
phase before any answer exists: the keeper's payment must be buried before it is pointed at. A reorg of the
kind defined (at most R blocks out, one more in) that takes the payment out just before it is buried sets the
burial back R + 1 blocks. Found first by the project's own random attacker run against attacks/proposal.py
(fuzz.py, seed 4417, run 142: three such reorgs, OVERDUE). This is the plainest form: a demand on a live note,
no Lightning, and the user's take-back at the first block it is valid.

The miner's rule, the same for both drivers: take the keeper's newest transaction for this note that is not
buried (the payment, else the answer) out of the chain with a reorg of R blocks, one block longer, as late as
such a reorg still reaches it. Stop when the keeper has an answer buried R deep. Each reorg is printed with
what it took out, so one can see which of them took a payment and which an answer.
"""
from proposal import today_world, world


def run(make, window, label, max_reorgs=10):
    W, g = make(window=window)
    R = W.D.reorg_depth
    n, sig, key, s, k = W.live_note()
    coin = W.chain.faucet(g["p2wsh"](W.purse_script), 100_000)
    W.blocks(5)
    d = W.demand(n, sig, k, coin=coin)
    W.tick()
    dh = W.chain.get_tx(d.txid)[1]
    valid_at = dh + n.window
    take = g["build_default"](n, key, (d.txid, 0, d.vout[0].value), g["p2wsh"](W.purse_script))
    took, what = False, []

    def keepers():
        """(kind, height) of the keeper's payment and answer for this note that are in the chain now."""
        out = []
        sp = W.chain.spender(d.txid, 0)
        for txid, vout, value, h in W.chain.outputs_to(n.pay_spk()):
            out.append(("paying answer" if sp is not None and sp[0].txid == txid else "payment", h))
        if sp is not None and all(h != sp[2] for _k, h in out):
            out.append(("answer", sp[2]))
        return sorted(set(out), key=lambda x: x[1])

    while not took and len(what) < max_reorgs:
        ks = keepers()
        answered = [h for kind, h in ks if kind == "answer"]
        if answered and W.chain.height - answered[0] >= R:
            break  # buried before the take-back: the keeper has won
        if not ks or (all(W.chain.height - h >= R for _k, h in ks) and not answered):
            W.blocks(1)  # nothing of the keeper's to take out yet
            if W.chain.height >= valid_at + 2:
                break
            continue
        kind, x = [kh for kh in ks if W.chain.height - kh[1] < R][-1]
        while W.chain.height < x + R - 1:
            W.blocks(1)
        if (kind, x) not in keepers():
            continue
        tip = W.chain.height
        W.chain.rewind(x - 1)
        what.append(f"{kind}@{x}")
        while W.chain.height <= tip:  # the new fork: one block longer; the keeper's transaction left out
            if W.chain.height + 1 >= valid_at and W.chain.submit(take).ok:
                took = True
            else:
                W.chain.mine(1)
        W.tick()
    while W.chain.spender(d.txid, 0) is None and W.chain.height < valid_at + 2:
        W.blocks(1)
    W.blocks(2)
    print(f"{label:9} window {window:2}: demand in {dh}, take-back valid in {valid_at}; reorgs ({len(what)}): "
          f"{', '.join(what) or '-'}; verdict: {W.verdict(d)}; audit: {W.K.audit()}")
    row = [r for r in g["Watcher"](W.chain, W.bulletin).scan() if r["demand_txid"] == d.txid][0]
    print(f"{'':9} the watcher says: {row['detail']}")
    W.close()


for window in (9, 13, 14, 17):
    run(today_world, window, "today")
for window in (13, 14, 17, 18):
    run(world, window, "proposal")

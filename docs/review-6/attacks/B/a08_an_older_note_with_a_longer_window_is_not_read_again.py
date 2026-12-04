"""Rule D7 reads the last blocks again "as many as the window". The code takes the keeper's window of today, not the note's.

An operator chooses a shorter window for the notes signed from now on. A note signed before keeps its longer one, and its demand can
wait long for its answer: here a payment over Lightning runs out first (rule D5 allows that note a longer wait). The answer drops out
in a reorg. It is handed over again and refused, because the small coin it spends is itself refused: 64 payments made on request go
back before it, and fill the row a node takes. The software forgets an answer that is refused and counts on reading its demand again.
The demand is deeper than today's window, so it is never read again, and the software has nothing left to do with it.

With the keeper's window unchanged the same reorg costs the answer one block.
"""
from common import *


def scene(today, requests=64):
    W = World(window=40, marker_min=500, coins=1, coin=10_000_000)
    n, sig, key, s, k = W.live_note(50_000)  # signed with a window of 40 blocks and a smallest marker of 500 sats
    p, p_sig, p_key, p_s, p_k = W.live_note(100_000)  # somebody else, with many small notes
    specs = [{"user": p_key.pub, "amount": 1_000, "release": sha256(b"%d" % i + p_key.pub)} for i in range(100)]
    kids = W.D.reissue(p.hash(), specs, signed(p_key, "reissue", p, spec_details(specs)))
    W.D.tell(p_s)
    asks = [(c, signed(p_key, "withdraw on chain", c, [])) for c, _ in kids]
    W.K.window = today  # the operator's new setting, and the software started again with it, as the project's own test does it
    W.D = Driver(W.K, W.D.node, W.D.chain, W.D.coins)
    W.blocks(2)
    own = W.net.node("the user's own node", own_software=True)
    inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait_for(40))
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    d = W.demand(n, sig, k, marker_value=500)
    W.tick()
    while W.paid_to(n) == 0:
        W.blocks(1)
    paid = W.chain.outputs_to(n.pay_spk())[0][3]
    while W.chain.height < paid + W.D.reorg_depth - 1:  # until the block before the one in which the payment is buried
        W.blocks(1)
    with W.chain.look():  # the block before the answer holds 64 payments made on request
        for c, ask in asks[:requests]:
            W.D.withdraw_on_chain(c.hash(), ask)
    W.look()  # the payment of n is buried: the small coin and the answer, in one block
    demanded, sp = W.chain.get_tx(d.txid)[1], W.chain.spender(d.txid, 0)
    assert sp is not None and len(sp[0].vin) == 2
    answered, top = sp[2], W.chain.height
    W.chain.rewind(top - 2)  # a reorg of two blocks takes both out; its three new blocks hold nothing of the keeper's
    W.chain.mine(3)
    left = demanded + 40 - W.chain.height
    W.tick()
    while W.chain.spender(d.txid, 0) is None and W.chain.height < demanded + 42:
        if W.chain.height + 1 >= demanded + 40 and W.take_back(n, key, d):
            break
        W.blocks(1)
    again = W.chain.spender(d.txid, 0)[2]
    print(f"  the note's window is 40, the keeper's window of today {today}, {requests} requests: demanded in {demanded}, paid in {paid}, answered in {answered}; one reorg of two "
          f"blocks with {left} blocks of the window left; then the marker is spent in {again} and reads {W.verdict(d)}; paid {W.paid_to(n)}; audit {W.K.audit()}", flush=True)
    got = W.verdict(d)
    W.close()
    return got


def scene_short(today):
    """No reorg and no requests. The keeper is short when an older note is demanded, the operator makes the change while the demand waits, and
    then the money arrives, with many blocks of the demand's window left."""
    W = World(window=40, coins=0)
    n, sig, key, s, k = W.live_note(50_000)
    d = W.demand(n, sig, k)
    W.tick()
    W.blocks(24)
    W.K.window = today
    W.D = Driver(W.K, W.D.node, W.D.chain, W.D.coins)
    W.give_the_keeper(1_000_000)
    demanded, left = W.chain.get_tx(d.txid)[1], W.chain.get_tx(d.txid)[1] + 40 - W.chain.height
    W.tick()
    while W.chain.spender(d.txid, 0) is None:
        if W.chain.height + 1 >= demanded + 40 and W.take_back(n, key, d):
            break
        W.blocks(1)
    print(f"  the note's window is 40, the keeper's window of today {today}: the money arrived with {left} blocks left; the demand reads {W.verdict(d)}; paid {W.paid_to(n)}; "
          f"waiting in the software: {len(W.D.demands)}; the keeper can spend {W.D._can_spend():,}", flush=True)
    got = W.verdict(d)
    W.close()
    return got


print(__doc__.split("\n")[0])
assert scene_short(40) == PAID_EARLIER
assert scene_short(20) == DEFAULT
assert scene(40) == PAID_EARLIER
assert scene(20, requests=10) == PAID_EARLIER
assert scene(20) == DEFAULT

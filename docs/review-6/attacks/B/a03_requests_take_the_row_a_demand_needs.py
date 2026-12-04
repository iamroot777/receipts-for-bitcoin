"""Requests fill the row of 64 at every block, and an honest user's demand is never paid: a default on a rich keeper.

The documents say that a payment a demand needs "waits a block" when requests between two blocks have filled the row of
transactions a node takes. Rule D12 keeps requests from taking the money a demand may need. Nothing keeps them from taking
the row, block after block. Somebody with a few hundred notes of 1,000 sats (splitting a note is free) asks for 64 of them to
be paid on the chain between each block and the keeper's look. The requests spend the change of one another. The payment for
the demand takes "the smallest coin that will do", which is the last change of that row, so it is refused, at every block,
while coins that hang on nothing lie next to it.

No reorg, no miner, no payment held over Lightning. The attacker has all its money back; the keeper has paid a fee for every note.
A flood of such requests does it: what does not fit into the row is refused and costs nobody anything, and can be sent again.
"""
from common import *


def scene(window, attack, coins=8, size=1_000_000):
    W = World(window=window, coins=coins, coin=size)  # the keeper holds many times what it owes
    R = W.D.reorg_depth
    h, h_sig, h_key, h_s, h_k = W.live_note(50_000)  # an honest user
    many = 64 * (window - R - 2) if attack else 0
    small = []
    while len(small) < many:  # the attacker: deposits, each split into notes of 1,000 sats, which costs nothing
        n, sig, key, s, k = W.live_note(100_000)
        specs = [{"user": key.pub, "amount": 1_000, "release": sha256(b"%d" % i + key.pub)} for i in range(100)]
        kids = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
        W.D.tell(s)
        small += [(c, signed(key, "withdraw on chain", c, [])) for c, _sig in kids]
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
    W.blocks(R + 1)
    had = W.D._can_spend()
    d = W.demand(h, h_sig, h_k, coin=coin)  # the honest user's demand is in a block
    demanded = W.chain.get_tx(d.txid)[1]
    used, untouched = 0, []
    while W.chain.spender(d.txid, 0) is None and W.chain.height < demanded + window + 2:
        before = W.chain.height
        if before + 1 >= demanded + window and W.take_back(h, h_key, d):  # the first block in which the user may
            break
        with W.chain.look():  # between this block and the next: 64 requests, and the keeper's look at this block
            for c, ask in small[used:used + 64]:
                W.D.withdraw_on_chain(c.hash(), ask)
                used += 1
            W.D.step()
            if W.paid_to(h) == 0:
                untouched.append(sum(1 for c in W.D.coins.coins if c[2] == size and W.D._ready(c)))
        if W.chain.height == before:  # nothing was handed over: an empty block
            W.chain.mine(1)
        assert W.chain.height == before + 1, "one look, one block"
    paid_at = [x[3] for x in W.chain.outputs_to(h.pay_spk())]
    refusals = sum("too-large-cluster" in l for l in W.D.log)
    print(f"  window {window}, {used} requests for notes of 1,000 sats: the demand in block {demanded} reads {W.verdict(d)}; its note was paid in "
          f"block {paid_at or 'none'}; its payment was refused {refusals} times as too-large-cluster", flush=True)
    if untouched:
        print(f"     the keeper could spend {had:,} sats at the start; at each of those {len(untouched)} looks it had {min(untouched)} whole coins of "
              f"{size:,} ready that hung on nothing; audit {W.K.audit()}", flush=True)
    got = W.verdict(d)
    W.close()
    return got


if __name__ == "__main__":
    print(__doc__.split("\n")[0], flush=True)
    assert scene(13, attack=False) == PAID_EARLIER
    assert scene(13, attack=True) == DEFAULT
    assert scene(20, attack=True, size=10_000_000) == DEFAULT
    assert scene(40, attack=True, size=10_000_000) == DEFAULT

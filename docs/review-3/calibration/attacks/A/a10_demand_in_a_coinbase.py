"""a10: a demand placed in a coinbase transaction. PARTLY RUN, PARTLY ARGUED.

Bitcoin does not let anyone spend an output of a coinbase transaction until it is 100 blocks deep
(consensus, COINBASE_MATURITY; stated from memory, no network here to look it up). A marker that is
output 0 of a coinbase therefore cannot be spent by the keeper for 100 blocks, whatever it holds.
The user's branch has the same limit, but the user does not mind waiting.

receipts.check_demand and watcher.Watcher do not ask what kind of transaction the demand is. So for
any window of 100 blocks or less:
  - from block d+window to block d+99 the watcher says OVERDUE ("the window has passed with no
    answer") about a keeper that Bitcoin forbids to answer, and
  - at block d+100 the take-back and the answer become valid in the same block. Whoever mined the
    demand can mine the take-back too.
For a longer window the keeper simply loses 100 blocks of it. SPEC section 10 sizes the window from
Lightning timeouts plus confirmation time, with no allowance for this.

Cost: the attacker must mine one block, or have a miner put two outputs in its coinbase.
THREATS section 4 has "Miner censors the keeper's answer | Long window"; this needs one block, not a
majority, and a long window does not help unless it is well over 100.

RUN here: the judge accepts a coinbase as a valid demand and calls it OVERDUE after the window.
NOT RUN: the 100-block rule itself. chain.py does not model it (its faucet coins are spendable at
once), so on this model the keeper could still answer. That half needs a real node.
"""
from _common import World, say, sha256, Tx, TxIn, TxOut, p2wsh
from receipts import OVERDUE, OPEN, check_demand, marker_script, tag_output

if __name__ == "__main__":
    W = World(window=6)
    n, sig, uk, k = W.live_deposit(1, 50_000, sha256(b"\x12" * 32), "cb")
    # A coinbase the attacker mined: the block reward goes to a marker (output 0), a tag (1) and itself (2).
    cb = Tx(vin=[TxIn("00" * 32, 0xFFFFFFFF, sequence=0xFFFFFFFF)],
            vout=[TxOut(n.marker_min, p2wsh(marker_script(n))), tag_output(k), TxOut(312_498_500, W.uw.spk)],
            locktime=999)
    W.chain._confirm(cb)        # the model's own way of putting a coinbase in a block (see Chain.faucet)
    W.bulletin[cb.txid] = (n, sig)
    d = W.chain.get_tx(cb.txid)[1]
    say(f"  a coinbase with a marker and a tag is in block {d}")
    say(f"  receipts.check_demand: {check_demand(n, sig, cb) or 'valid demand'}")
    r = W.report(only={cb.txid})[0]
    assert r["outcome"] == OPEN
    W.chain.mine(W.K.window - 1)
    r = W.report(only={cb.txid})[0]
    assert r["outcome"] == OVERDUE
    say(f"  that is block {W.chain.height}. On Bitcoin the keeper may not spend this marker before block {d + 100}.")
    say()
    say("a10: the judge counts the window on a marker that Bitcoin does not yet let the keeper spend (argued for the 100-block rule).")

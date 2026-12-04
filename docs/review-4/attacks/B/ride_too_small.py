"""ride_too_small.py: a pointer answer that must ride on a coin too small to carry it. No reorg needed.

Rule D7 (hole 21's fix): while the keeper's payout is not buried, an answer that points at it spends
`Driver.rides[payout]`, at first the payout's change. `Driver._answer` then builds the answer from the
marker and that coin alone:

    if ride is not None or coin[2] > FEE:   # the marker pays for its own answer, or the answer rides

A marker smaller than an answer's fee is a case the driver otherwise handles (it adds a coin of its own;
SPEC 12.14, and driver_tests.py runs it with marker_min=500). On the ride path it adds nothing. When the
marker plus the ride is less than the fee, the answer's output 0 is below zero, building it raises, and the
driver tries again at the next block, until the payout is buried as deep as the window.

The user picks the note's amount so that the keeper's payout leaves no change. The keeper's coins all sit
at one address, so their sizes are public. Here every coin is 1,000,000 sats and the fee is 600, so a note
of 999,400 is paid from one coin with a change of 0.

Run A: the keeper looks at every block before the user acts. The demand comes one block after the payout.
Run B: the demand and the withdrawal request reach the chain before the keeper looks (on a node: the
       request is sent while the demand waits in the mempool, and both land in one block).
"""
from _world import World, signed

from btc import Tx, TxIn, TxOut, p2wsh, sign_input
from proof import build_default_proof, verify_default_proof
from receipts import DEFAULT, FALSE, FEE, OPEN, marker_script

COIN = 1_000_000
AMOUNT = COIN - FEE  # the payout uses one whole coin: change 0


def setup(tag):
    W = World(window=12, marker_min=500, coin=COIN, tag=tag)
    n, sig, key, s, k = W.live_note(amount=AMOUNT)
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the coin the user will post its demand from
    return W, n, sig, key, k, coin


def take_back(W, n, key, d, fee=100):
    """The user's take-back. receipts.build_default spends a flat 600 sats, more than a 500-sat marker holds."""
    v = d.vout[0].value
    tx = Tx(vin=[TxIn(d.txid, 0, n.window)], vout=[TxOut(v - fee, p2wsh(W.purse_script))])
    ms = marker_script(n)
    tx.vin[0].witness = [sign_input(key, tx, 0, ms, v), FALSE, ms]
    return W.chain.submit(tx).ok


def broke(W):
    return [line for line in W.D.log if "broke on a demand" in line]


# ---------------------------------------------------------------- run A
W, n, sig, key, k, coin = setup("ride-A")
P = W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
W.tick()
ptx, hp = W.chain.get_tx(P)
print(f"A: payout in block {hp}: {ptx.vout[0].value} sats to the note's address, change {ptx.vout[1].value} sats")
d = W.demand(n, sig, k, coin=coin)  # marker 500, as the note allows
hd = W.chain.get_tx(d.txid)[1]
last_inside = hd + W.K.window - 1
print(f"A: demand in block {hd}, marker {d.vout[0].value} sats; an answer must be in block {last_inside} or "
      f"earlier; the take-back is valid from block {hd + W.K.window}")
W.tick()
while W.chain.height < last_inside - 1:
    assert W.verdict(d) == OPEN and W.chain.spender(d.txid, 0) is None
    W.blocks(1)
print(f"A: at height {W.chain.height}, the keeper has looked at every block and not answered; it broke "
      f"{len(broke(W))} times: {broke(W)[0]!r}")
W.chain.mine(1)  # block `last_inside` arrives. Whatever the keeper sends now goes into the block after it.
snapshot = W.chain.height
print(f"A: block {snapshot} arrives; marker unspent: {W.chain.spender(d.txid, 0) is None}")
# A1: the user's take-back is the one mined in the next block.
took = take_back(W, n, key, d)
row = W.row(d)
print(f"A1, the take-back is mined first: accepted {took}, block {W.chain.height}: {row['outcome']}: {row['detail'][:150]}")
proof = build_default_proof(W.chain, n, sig, d.txid)
ok, why = verify_default_proof(proof, W.chain.merkle_root, keeper=W.keeper_key.pub)
print(f"A1: default proof file checks: {ok}")
assert took and row["outcome"] == DEFAULT and ok
# A2: the keeper goes first instead.
W.chain.rewind(snapshot)
W.tick()
spent = W.chain.spender(d.txid, 0)
print(f"A2, the keeper goes first: its answer is in block {spent[2]}, after the window (last block inside: "
      f"{last_inside}); the watcher reads {W.verdict(d)} only because no rule reads the heights (SPEC 12.15)")
assert spent[2] == hd + W.K.window
W.close()

# ---------------------------------------------------------------- run B
W, n, sig, key, k, coin = setup("ride-B")
d = W.demand(n, sig, k, coin=coin)
P = W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))  # the keeper has not looked yet
hd, hp = W.chain.get_tx(d.txid)[1], W.chain.get_tx(P)[1]
print(f"B: demand in block {hd}, payout (change {W.chain.get_tx(P)[0].vout[1].value}) in block {hp}; "
      f"take-back valid from block {hd + W.K.window}")
W.tick()
took = False
while W.chain.spender(d.txid, 0) is None:
    took = take_back(W, n, key, d)  # the keeper has already looked at this height
    if took:
        break
    W.blocks(1)
row = W.row(d)
print(f"B: the keeper broke {len(broke(W))} times; take-back accepted {took} in block {W.chain.height}: "
      f"{row['outcome']}: {row['detail'][:150]}")
proof = build_default_proof(W.chain, n, sig, d.txid)
ok, why = verify_default_proof(proof, W.chain.merkle_root, keeper=W.keeper_key.pub)
print(f"B: default proof file checks: {ok}; books' audit: {W.K.audit()}")
assert took and row["outcome"] == DEFAULT and ok
W.close()

# ---------------------------------------------------------------- control
C = World(window=12, marker_min=500, coin=COIN, tag="ride-C")
m, msig, mkey, ms, mk = C.live_note(amount=50_000)  # an ordinary amount: the change is large
ccoin = C.chain.faucet(p2wsh(C.purse_script), 100_000)
C.D.withdraw_on_chain(m.hash(), signed(mkey, "withdraw on chain", m, []))
C.tick()
c = C.demand(m, msig, mk, coin=ccoin)
C.tick()
print(f"control (amount 50,000, same marker, same timing): {C.verdict(c)}, broke {len(broke(C))} times")
C.close()
print("RESULT: a note paid on the chain, demanded with the note's own smallest marker, cannot be answered in time")

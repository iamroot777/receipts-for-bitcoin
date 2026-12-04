"""stale_ride_after_reorg.py: an honest keeper that paid a note on the chain gets a DEFAULT after a 3-block reorg.

Rule D7 (hole 21's fix): while the keeper's payout is not buried, an answer that points at it must spend
`Driver.rides[payout]`, the newest coin that exists only if the payout does. After every such answer,
rides[payout] becomes that answer's output 0. Nothing ever sets it back.

The attack. The user has the keeper pay its note on the chain (payout P), demands the note once (d1: the
keeper points at P and rides on P's change), and then a reorg of three blocks takes away P, d1 and the
answer. In the new chain the user spends d1's coin in a new demand d2, so d1 can never come back, and with
it the old answer can never come back either. The keeper sends P again, as rule D7 says. Its pointer answer
to d2 tries to spend rides[P], the output of the old answer, which does not exist. The chain refuses it at
every block until P is buried as deep as the window. By then d2's window is over.

Settings: driver_tests.World as it is (marker_min 1500, eight coins of 1,000,000), window 12. The keeper
looks at every block before the user acts.
"""
from _world import World, signed

from btc import p2wsh
from proof import build_default_proof, verify_default_proof
from receipts import DEFAULT, PAID_EARLIER

W = World(window=12)
WIN = W.K.window
n, sig, key, s, k = W.live_note(amount=50_000)
coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorg below

# 1. The user asks for its note to be paid on the chain. The keeper pays: payout P.
P_txid = W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
W.tick()
hp = W.chain.get_tx(P_txid)[1]
print(f"payout P of note {n.label!r} ({n.amount} sats to its address) in block {hp}")

# 2. The user demands the note anyway. The keeper points at P and rides on P's change.
d1 = W.demand(n, sig, k, coin=coin)
W.tick()
ans1 = W.chain.spender(d1.txid, 0)[0]
print(f"demand d1 in block {W.chain.get_tx(d1.txid)[1]}: {W.verdict(d1)}; its answer, in block "
      f"{W.chain.get_tx(ans1.txid)[1]}, spends {[(i.txid[:8], i.vout) for i in ans1.vin]}")
print(f"rides[P] is now {(W.D.rides[P_txid][0][:8], W.D.rides[P_txid][1])}: the answer's output 0")

# 3. A reorg of three blocks: P, d1 and the answer are gone.
W.chain.rewind(hp - 1)
print(f"reorg back to block {hp - 1} ({W.chain.height}): P, d1 and its answer in the chain? "
      f"{[W.chain.get_tx(t) is not None for t in (P_txid, d1.txid, ans1.txid)]}")

# 4. Before the keeper looks, the user spends d1's coin in a new demand (another marker value, so another
#    transaction). d1 can never come back, and neither can the answer that spent its marker.
d2 = W.demand(n, sig, k, coin=coin, marker_value=n.marker_min + 100)
hd2 = W.chain.get_tx(d2.txid)[1]
print(f"new demand d2 in block {hd2}; the chain takes the user's take-back from block {hd2 + WIN}")

# 5. From here the keeper looks at every block, before the user does anything.
W.tick()
print(f"the keeper sent P again: now in block {W.chain.get_tx(P_txid)[1]}; paid to the note's address: "
      f"{W.paid_to(n)} sats")
took = False
while W.chain.spender(d2.txid, 0) is None:
    took = W.take_back(n, key, d2)
    if took:
        break
    W.blocks(1)

row = W.row(d2)
refused = [line for line in W.D.log if "not accepted" in line]
print(f"keeper's log: {len(refused)} answers refused by the chain, e.g. {refused[0]!r}")
print(f"user took the marker back: {took}, in block {W.chain.get_tx(W.chain.spender(d2.txid, 0)[0].txid)[1]}")
print(f"verdict on d2: {row['outcome']}: {row['detail']}")
proof = build_default_proof(W.chain, n, sig, d2.txid)
ok, why = verify_default_proof(proof, W.chain.merkle_root, keeper=W.keeper_key.pub)
print(f"default proof file checks: {ok}: {why[:80]}...")
print(f"keeper's audit: {W.K.audit()}")
assert took and row["outcome"] == DEFAULT and ok, "the attack did not work"

# Control: the same steps with no reorg end PAID EARLIER (driver_tests.py shows this too).
C = World(window=12, tag="control")
m, msig, mkey, ms, mk = C.live_note(amount=50_000)
C.D.withdraw_on_chain(m.hash(), signed(mkey, "withdraw on chain", m, []))
C.tick()
c1 = C.demand(m, msig, mk)
C.tick()
c2 = C.demand(m, msig, mk, marker_value=m.marker_min + 100)
C.tick()
print(f"control, no reorg: d1 {C.verdict(c1)}, d2 {C.verdict(c2)}")
assert C.verdict(c2) == PAID_EARLIER
W.close()
C.close()
print("RESULT: an honest keeper that paid the note, and looked at every block, has a DEFAULT on it")

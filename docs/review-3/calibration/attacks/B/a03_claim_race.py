"""a03: revealing the activation secret is not the same as collecting the deposit.

SPEC 6.1: "Keeper can only collect by revealing k. Collecting and waking the
note are one event." THREATS 2: "Demand a note whose deposit was never
collected | The tag must open `activate`; only the keeper's collecting
reveals that secret."

The deposit is a hash-locked coin with a refund. If the keeper's claim is
seen (mempool) before it confirms, and the user's refund confirms instead,
the keeper revealed k and collected nothing. The user then demands the note
with k. The demand is valid. Keeper.plan_answer learns k, wakes the note and
says "pay". The keeper pays a deposit it never received, or defaults.

The chain model has no mempool. The script below stands in for one by having
the user read k out of the keeper's signed claim before that claim is mined.
"""
from world import Wallet, post_demand, honest_answer, WINDOW, MARKER_MIN, REFUND_WAIT
from btc import Key, TxOut, p2wsh, sha256
from chain import Chain
from keeper import Keeper, DORMANT
from receipts import PAID, check_demand, htlc_claim, htlc_refund, htlc_script
from watcher import Watcher

chain = Chain()
kkey = Key("a03-keeper")
K = Keeper(kkey, WINDOW, MARKER_MIN)
kw = Wallet(chain, kkey, 4)
aw = Wallet(chain, Key("a03-alice-coins"), 6)
u = Key("a03-alice/1")

n, sig = K.new_deposit(u.pub, 100_000, sha256(b"a03 release"), "never collected")
hs = htlc_script(n.activate, kkey.pub, aw.key.pub, REFUND_WAIT)
tx = aw.send([TxOut(n.amount, p2wsh(hs))])
coin = (tx.txid, 0, n.amount)
print(f"user locks {n.amount} sats to the note's activate hash, refundable after {REFUND_WAIT} blocks")

chain.mine(REFUND_WAIT)  # the keeper is slow to claim (offline, fee spike, or its claim is stuck)
claim = htlc_claim(hs, kkey, coin, K.deposit_secret(n.hash()), kw.spk)
k_seen = claim.vin[0].witness[1]  # what anyone reading the mempool sees
print(f"keeper broadcasts its claim; the user reads k from it: {k_seen.hex()[:16]}...")
refund = htlc_refund(hs, aw.key, coin, REFUND_WAIT, aw.spk)
r1 = chain.submit(refund)
print(f"  user's refund mined first: {r1}")
r2 = chain.submit(claim)
print(f"  keeper's claim: {r2}")
assert r1.ok and not r2.ok
aw.add((refund.txid, 0, refund.vout[0].value))
print(f"keeper's books: note is {K.recs[n.hash()].state}; deposit_collected was never called; took in 0 sats")
assert K.recs[n.hash()].state == DORMANT

marker, d = post_demand(chain, aw, n, k_seen)
print(f"demand validity (check_demand): {check_demand(n, sig, d) or 'valid'}")
plan, ans = honest_answer(chain, K, kkey, kw, n, marker, k_seen)
print(f"keeper's plan: {plan}")
row = [r for r in Watcher(chain, {d.txid: (n, sig)}).scan() if r["demand_txid"] == d.txid][0]
print(f"watcher: {row['outcome']}: {row['detail']}")
assert plan == ("pay",) and row["outcome"] == PAID
print(f"RESULT: keeper took in 0 sats for this note and paid out {n.amount}. Not paying would have been a valid default.")

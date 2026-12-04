"""a06: the keeper pays in its answer to a demand that is still unconfirmed, and the demander pulls the demand.

HALF RUN, HALF ARGUED. The chain model has no mempool. What is run: the keeper's books and
the watcher. What is argued, from how Bitcoin Core replaces transactions (not looked up
here: no network): when an unconfirmed transaction is replaced by one that spends the same
coin and pays more, every unconfirmed transaction that spends its outputs leaves the
mempool with it.

SPEC 7.4: "A keeper may answer a demand that is still unconfirmed." node_tests.py section 5
does it, with a paying answer, and calls `record_on_chain_payment`.

A paying answer spends the demand's marker, so it is a child of the demand. The demand is
the USER's transaction. The user can replace it (spend the same coin again, pay more).
The keeper's payment is then gone and can never confirm. The books do not know: the note
is "paying on chain" with a payout on record. Rule K9 makes every later demand wait for a
payout that no longer exists. The user's second demand confirms, its window runs out:
DEFAULT, unless the keeper's software notices in time that its own answer was thrown out.
driver.py never answers an unconfirmed demand, so the reference driver is not hit. A keeper
written from SPEC 7.4 and node_tests.py section 5 is.

The model stands in for the mempool like this: the first demand and the answer are built
and signed and not submitted; the second demand, which spends the same coin, is submitted.
The model then refuses both of the others, as a node would refuse them for good.
"""
from _world import World
from btc import p2wsh
from receipts import answer_with_payment, build_demand

W = World(window=12, tag="a06")
n, sig, key, s, k = W.live_note(50_000)
purse = p2wsh(W.purse_script)
coin = W.chain.faucet(purse, 100_000)
W.tick()

d1 = build_demand(n, k, coin, W.purse, W.purse_script, purse)  # "in the mempool": built, signed, not confirmed
plan = W.K.plan_answer(n.hash(), k, W.chain, d1)  # the keeper answers at once (SPEC 7.4)
kc = W.D.coins.pop()
a1 = answer_with_payment(n, W.keeper_key, (d1.txid, 0, 1500), kc, W.D.coins.script, W.D.coins.spk)
W.K.record_on_chain_payment(n.hash(), a1.txid, 0)
print(f"   plan for the unconfirmed demand: {plan}; books: note is {W.K.recs[n.hash()].state!r}, payout on record")

d2 = build_demand(n, k, coin, W.purse, W.purse_script, purse, marker_value=1600)  # the same coin, spent again
assert W.chain.submit(d2).ok
W.bulletin[d2.txid] = (n, sig)
gone = (W.chain.submit(d1).ok, W.chain.submit(a1).ok)
print(f"   the user's second demand confirms; first demand / keeper's paying answer can still confirm: {gone}")
W.D.coins.add(kc)  # the keeper's coin was never spent
plans = set()
while W.verdict(d2) == "OPEN":
    W.tick()  # the keeper's driver, awake at every block, asks the books
    plans.add(W.K.plan_answer(n.hash(), k, W.chain, d2))
    W.chain.mine(1)
print(f"   every plan for the confirmed demand: {plans}; audit: {W.K.audit()}")
assert W.verdict(d2) == "OVERDUE" and W.take_back(n, key, d2)
row = W.row(d2)
print(f"   watcher: {row['outcome']}: {row['detail']}")
assert row["outcome"] == "DEFAULT" and gone == (False, False)
print("RESULT  books and watcher: run. That a node drops the answer together with the replaced demand: argued, not run")

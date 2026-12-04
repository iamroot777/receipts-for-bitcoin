"""a05: the keeper's own software records a payout at an output number above 255.

Rule K7: "A payment at an output number above 255 does not count: no pointer could name it."
The books apply that when they look at the chain. They do not apply it when the keeper's own
software tells them where its payout is: `record_on_chain_payment(note, txid, 300)` is taken
without a word, and `audit` stays empty. This is the keeper's software calling the books
with an argument nobody expected, where the books can tell from what they hold.

A keeper that pays many notes in one transaction (SPEC 6.3) and puts one of them at output
256 or later has paid, and can never say so:
  - a demand on that note is planned as "wait: my payout is not confirmed yet", for ever;
  - so is a demand on any note made from it.
The window runs out: DEFAULT. The only way out the books offer is `on_chain_payout_abandoned`,
and after that they plan to pay a second time.
"""
from _world import World
from btc import Key, Tx, TxIn, TxOut, p2wsh, sign_input, single_key_script

W = World(window=12, tag="a05")
K, chain = W.K, W.chain
n, sig, key, s, k = W.live_note(50_000)
ks = single_key_script(W.keeper_key.pub)

# The keeper's batch: 300 other payouts first, then this note at output 300, past what a pointer can name.
K.begin_on_chain_payout(n.hash())
coin = W.D.coins.pop()
outs = [TxOut(1_000, p2wsh(single_key_script(Key(f"other-{i}").pub))) for i in range(300)] + [TxOut(n.amount, n.pay_spk())]
batch = Tx(vin=[TxIn(coin[0], coin[1])], vout=outs + [TxOut(coin[2] - 300_000 - n.amount - 600, p2wsh(ks))])
batch.vin[0].witness = [sign_input(W.keeper_key, batch, 0, ks, coin[2]), ks]
assert chain.submit(batch).ok
K.record_on_chain_payment(n.hash(), batch.txid, 300)
print(f"   the books took a payout at output 300; note is {K.recs[n.hash()].state!r}; audit: {K.audit()}")

d = W.demand(n, sig, k)
plans = set()
while W.verdict(d) == "OPEN":
    plans.add(K.plan_answer(n.hash(), k, chain, d))
    W.blocks(1)
print(f"   every plan while the window ran: {plans}")
assert W.verdict(d) == "OVERDUE" and W.take_back(n, key, d)
row = W.row(d)
print(f"   watcher: {row['outcome']}: {row['detail']}")
K.on_chain_payout_abandoned(n.hash())  # not true: the payout is confirmed. It is the only way out the books offer.
d2 = W.demand(n, sig, k)
print(f"   after 'abandoned', the plan for a new demand: {K.plan_answer(n.hash(), k, chain, d2)}  (a second payment)")
assert row["outcome"] == "DEFAULT"
print("RESULT  the keeper paid, the books recorded it, and the keeper is in default or pays twice")

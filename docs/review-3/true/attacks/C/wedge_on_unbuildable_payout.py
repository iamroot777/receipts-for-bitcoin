"""Attack: when the keeper's best single coin is too small, paying a note raises a non-Refused error AFTER the books
have already moved the note to ON_CHAIN and the coin has been popped. The note then waits for ever.

keeper.begin_on_chain_payout (via plan_answer) marks the note ON_CHAIN; driver pops the largest coin; receipts.
answer_with_payment builds change = c_value + m_value - amount - FEE, negative if no single coin covers the note;
Tx.ser raises OverflowError (not Refused, so neither `except Refused` in the driver nor the books' abandon runs).
Result: note stuck ON_CHAIN, coin gone, plan_answer says "wait" for ever, even after the keeper is topped up.
The keeper holds enough money in TOTAL (8 coins of 30,000 vs a note of 50,000).

Run: python3 attacks/wedge_on_unbuildable_payout.py
"""
from _world import World, p2wsh, single_key_script  # noqa: F401

w = World(window=12, n_coins=8, coin_value=30_000, tag="frag")
total = sum(c[2] for c in w.D.coins.coins)
n, sig, ukey, rel, act = w.live_note(amount=50_000)       # the keeper owes 50,000; holds 8 x 30,000 = 240,000
print("keeper coins total:", total, "; largest single coin:", max(c[2] for c in w.D.coins.coins), "; note:", n.amount)
d = w.demand(n, sig, act)
err = None
try:
    w.tick()
except Exception as e:
    err = e
print("step() raised:", type(err).__name__, "-", err)
rec = w.K.recs[n.hash()]
print("books say note is:", rec.state, "; payout_at:", rec.payout_at, "; coins left in pool:", len(w.D.coins.coins))
# the keeper is topped up with a big coin; it is awake for the whole window
ks = single_key_script(w.keeper_key.pub)
w.D.coins.add(w.chain.faucet(p2wsh(ks), 1_000_000))
for _ in range(12):
    w.chain.mine(1)
    w.D.step()
print("after top-up and 12 more blocks, plan:", w.K.plan_answer(n.hash(), act, w.chain, d))
print("answered?", w.chain.spender(d.txid, 0) is not None)
print("take-back:", "accepted" if w.take_back(n, ukey, d).ok else "refused")
print("verdict:", w.verdict(d))
w.close()

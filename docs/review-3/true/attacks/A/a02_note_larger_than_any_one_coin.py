"""a02: a note larger than any single coin of the keeper's.

driver.py pays every on-chain payout from ONE coin (`Coins.pop`, the largest). If that coin
is smaller than the note, the builders in receipts.py make a change output with a negative
value, and signing it raises OverflowError. That is not `Refused`, so nothing puts the books
back: `plan_answer` has already moved the note to "paying on chain", and the coin that was
popped is never put back in the driver's list.

From then on every demand on the note gets the plan "wait: my on-chain payout of this note
is not confirmed yet". No payout was ever made. The window runs out: DEFAULT.

The keeper is solvent on the chain the whole time (8 coins of 1,000,000 sats here). The
user only has to deposit more than the keeper's largest coin. Deposits arrive over
Lightning, so the size of the keeper's coins on the chain says nothing about what it accepts.

Rule D7 says: "A payout that could not be sent is told to the books as never sent."
Here it is not told.
"""
from _world import World, signed
from proof import build_default_proof, verify_default_proof

for path in ("a demand", "a withdrawal on the chain, then a demand"):
    print(f"--- {path}")
    W = World(window=12, answer_margin=2, tag="a02" + path[:3])
    on_chain = sum(c[2] for c in W.D.coins.coins)
    n, sig, key, s, k = W.live_note(1_200_000)  # paid in full over Lightning
    print(f"   keeper holds {on_chain} sats on the chain in {len(W.D.coins.coins)} coins; "
          f"it took in {W.net.node('keeper').settled[n.activate]} sats for a note of {n.amount}")
    if path.startswith("a withdrawal"):
        try:
            W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
        except Exception as e:
            print(f"   withdraw_on_chain raised {type(e).__name__}: {e}")
    d = W.demand(n, sig, k)
    crashes = 0
    while W.verdict(d) == "OPEN":
        try:
            W.tick()
        except Exception as e:  # the keeper's software dies in step(); it is started again at the next block
            crashes += 1
            print(f"   step() raised {type(e).__name__}: {e}")
        W.chain.mine(1)
    rec = W.K.recs[n.hash()]
    plan = W.K.plan_answer(n.hash(), k, W.chain, d)
    print(f"   step() raised {crashes} time(s). Books: note is {rec.state!r}, payout on record: {rec.payout_at}, audit: {W.K.audit()}")
    print(f"   the books' plan for the demand, every block: {plan}")
    print(f"   coins the driver still knows of: {len(W.D.coins.coins)} worth {sum(c[2] for c in W.D.coins.coins)} sats (it had {on_chain})")
    print(f"   paid to the note's address on the chain: {W.chain.outputs_to(n.pay_spk())}")
    assert W.verdict(d) == "OVERDUE"
    assert W.take_back(n, key, d)
    row = W.row(d)
    print(f"   watcher: {row['outcome']}: {row['detail']}")
    ok, why = verify_default_proof(build_default_proof(W.chain, n, sig, d.txid), W.chain.merkle_root, keeper=W.keeper_key.pub)
    print(f"   default proof checks: {ok}")
    assert row["outcome"] == "DEFAULT" and ok
print("RESULT  an honest, solvent keeper is in provable default on a note it could have paid from two coins")

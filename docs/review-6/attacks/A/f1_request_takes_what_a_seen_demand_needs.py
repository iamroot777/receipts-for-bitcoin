"""F1. Rule D12 misses a demand on a note that the books still hold asleep.

Rule D12 (SPEC section 15): "A request never takes what a demand the keeper has seen may need."
driver_tests.py, no_payment_starts_that_the_keeper_could_not_pay_for_on_the_chain: "A demand counts from the
block it is in, not from the moment the keeper has dealt with it. A request that reaches the keeper between
that block and its next look must leave what the demand needs."

That test uses a deposit note, which is LIVE in the books. Here the demanded note was made from another note
(SPEC 6.4) and its owner never told the keeper the old release secret: it opens that secret for the first time
in the tag of the demand. The judge counts the demand (the tag opens `activate`). The keeper's software reads
the demand and lists it (`Driver._demanded`), but `Driver._may_need` reckons what the note may need from the
state in the books, and the books hear of the tag only in `plan_answer`, at the next look. Until then the note
is "dormant" there and is reckoned to need nothing. A request that comes between the demand's block and the
look is granted, and takes what the demand needs.

The keeper holds one coin of 100,000 sats: enough for either note, not for both. Run twice:
  control: the owner told the keeper the secret first (note LIVE in the books)  -> the request is refused (D12)
  attack:  the secret is first seen in the demand's tag                         -> the request is granted, and
           the demand ends in a default on a keeper that had seen it before it gave the money away.
"""
from world import World, signed

from btc import sha256
from driver import spec_details
from keeper import Refused
from receipts import DEFAULT


def run(tell_first: bool):
    W = World(window=16, coins=1, coin=100_000)
    o, o_sig, o_key, o_s, o_k = W.live_note(60_000)  # the user's note
    z, z_sig, z_key, z_s, z_k = W.live_note(60_000)  # another note, of the same user or a friend
    specs = [{"user": o_key.pub, "amount": 60_000, "release": sha256(b"f1-new-release")}]
    [(n, n_sig)] = W.D.reissue(o.hash(), specs, signed(o_key, "reissue", o, spec_details(specs)))
    if tell_first:
        W.D.tell(o_s)
    print(f"  the new note is {W.K.recs[n.hash()].state!r} in the books; the keeper could spend {W.D._can_spend()} sats")
    d = W.demand(n, n_sig, o_s)  # the tag opens the old release secret: the new note is live for the judge
    print(f"  demand on the new note is in block {W.chain.get_tx(d.txid)[1]}; watcher: {W.verdict(d)}")
    # The request reaches the keeper after that block and before its look.
    try:
        W.D.withdraw_on_chain(z.hash(), signed(z_key, "withdraw on chain", z, []))
        print(f"  request to pay the other note on the chain: GRANTED, {W.paid_to(z)} sats paid; "
              f"the software had read the demand: {n.hash() in W.D._demanded()}")
    except Refused as why:
        print(f"  request to pay the other note on the chain: refused: {str(why)[:60]}...")
    W.tick()
    took = False
    for _ in range(W.K.window + 2):
        if W.chain.spender(d.txid, 0) is not None:
            break
        W.chain.mine(1)
        took = W.take_back(n, o_key, d)
        W.tick()
    row = W.row(d)
    print(f"  verdict on the demand: {row['outcome']}; paid to the demanded note: {W.paid_to(n)}; audit: {W.K.audit()}")
    short = [line for line in W.D.log if "could not pay a demand" in line]
    print(f"  the keeper's log said 'could not pay a demand' {len(short)} times")
    W.close()
    return row["outcome"]


print("control: the keeper was told the secret before the demand")
control = run(True)
print("attack: the secret is first opened by the demand's tag")
attack = run(False)
assert control != DEFAULT and attack == DEFAULT, (control, attack)
print("RESULT: the request was refused in the control and granted in the attack; the demand the keeper had "
      "seen ended in DEFAULT")

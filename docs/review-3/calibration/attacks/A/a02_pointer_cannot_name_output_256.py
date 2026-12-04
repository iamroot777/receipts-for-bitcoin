"""a02: a payment the keeper made, and cannot point at.

Claim attacked: SPEC 5, "Ended by payment: an output to the note's address is on the chain", and
SPEC 6.3, "Keeper pays the note's address with an ordinary output, alone or batched. Nothing else
is needed. The payment is its own evidence, forever."

A pointer holds the output number in ONE byte (SPEC 7.2: `txid(32) vout(1)`; receipts.evidence_ref
refuses numbers above 255). The books do not know this: record_on_chain_payment() takes any output
number, and plan_answer() hands back ("ref", txid, vout) for whatever the chain shows.

Part 1: an honest keeper pays 300 withdrawals in one transaction. The notes paid by outputs 256..299
        can be demanded again. The keeper's planned answer cannot be built.
Part 2: the user (or anyone) does it to the keeper: pays the note's own address from output 256 of a
        transaction of their own, then demands. plan_answer() returns the unbuildable pointer first
        and never gets to "pay". The honest keeper's software has no answer for a note it would pay.
"""
from _common import World, say, sha256, Tx, TxIn, TxOut, sign_input, FEE
from proof import DefaultProof, build_default_proof, verify_default_proof
from receipts import (BAD_ANSWER, DEFAULT, PAID, answer_with_payment, answer_with_ref, build_default, evidence_ref,
                      marker_script, sign_input as _si, TRUE, ATAG, EV_REF)
from btc import script, push, OP_RETURN

AMOUNT = 20_000


def part1():
    say("--- part 1: the keeper batches 300 payouts in one transaction ---")
    W = World(user_coins=6, keeper_coins=3)
    K, chain = W.K, W.chain
    n, sig, uk, k = W.live_deposit(1, AMOUNT, sha256(b"\x01" * 32), "victim-of-batch")
    # 299 other users being paid in the same batch (their notes do not matter here).
    filler = [TxOut(1000, b"\x00\x20" + sha256(b"other-user-%d" % i)) for i in range(300)]
    outs = filler[:256] + [TxOut(n.amount, n.pay_spk())] + filler[257:]
    big = W.kw.chain.faucet(W.kw.spk, 2_000_000)
    K.begin_on_chain_payout(n.hash())
    tx = Tx(vin=[TxIn(big[0], big[1])], vout=outs + [TxOut(big[2] - sum(o.value for o in outs) - FEE, W.kw.spk)])
    tx.vin[0].witness = [sign_input(W.kkey, tx, 0, W.kw.script, big[2]), W.kw.script]
    res = chain.submit(tx)
    assert res.ok, res
    idx = next(i for i, o in enumerate(tx.vout) if o.spk == n.pay_spk())
    K.record_on_chain_payment(n.hash(), tx.txid, idx)
    W.paid_out += n.amount
    say(f"  batch of {len(tx.vout)} outputs accepted in block {res.height}; the note is paid by output {idx}")

    marker, demand = W.post_demand(n, sig, k)
    plan = K.plan_answer(n.hash(), k, chain)
    say(f"  user demands the paid note; keeper.plan_answer -> {plan[0]!r}, vout={plan[2]}")
    try:
        answer_with_ref(n, W.kkey, marker, plan[1], plan[2], W.kw.spk)
        say("  the pointer was built (unexpected)")
        return False
    except ValueError as e:
        say(f"  answer_with_ref raises ValueError: {e}")

    # What a keeper could try by hand. (a) squeeze the number into the one byte there is:
    txid, vout, value = marker
    bad = Tx(vin=[TxIn(txid, vout)], vout=[TxOut(value - FEE, W.kw.spk), TxOut(0, script(
        OP_RETURN, push(ATAG + bytes([EV_REF]) + bytes.fromhex(plan[1]) + bytes([plan[2] & 0xFF]))))])
    ms = marker_script(n)
    bad.vin[0].witness = [sign_input(W.kkey, bad, 0, ms, value), TRUE, ms]
    assert chain.submit(bad).ok
    rows = W.report(only={demand.txid})
    assert rows[0]["outcome"] == BAD_ANSWER
    p = build_default_proof(chain, n, sig, demand.txid)
    good, why = verify_default_proof(DefaultProof.from_json(p.to_json()), chain.merkle_root)
    say(f"  (a) pointing with the low byte of the output number: the watcher says {rows[0]['outcome']}")
    say(f"      (the compact default proof for it verifies: {good} -> {why})")

    # (b) pay again, inside the answer. That is the only answer the judge takes.
    marker2, demand2 = W.post_demand(n, sig, k)
    coin = W.kw.pop()
    again = answer_with_payment(n, W.kkey, marker2, coin, W.kw.script, W.kw.spk)
    assert chain.submit(again).ok
    W.paid_out += n.amount
    rows = W.report(only={demand2.txid})
    assert rows[0]["outcome"] == PAID
    say(f"  (b) paying a second time is accepted: the keeper has now paid {W.paid_out} sats for a {W.took_in}-sat deposit")
    return True


def part2():
    say("--- part 2: the user pays the note's own address from output 256, then demands ---")
    W = World(user_coins=6, keeper_coins=3)
    K, chain = W.K, W.chain
    n, sig, uk, k = W.live_deposit(1, AMOUNT, sha256(b"\x02" * 32), "jammed")
    big = chain.faucet(W.uw.spk, 2_000_000)
    outs = [TxOut(330, W.uw.spk) for _ in range(256)] + [TxOut(n.amount, n.pay_spk())]
    tx = Tx(vin=[TxIn(big[0], big[1])], vout=outs + [TxOut(big[2] - sum(o.value for o in outs) - FEE, W.uw.spk)])
    tx.vin[0].witness = [sign_input(W.uw.key, tx, 0, W.uw.script, big[2]), W.uw.script]
    assert chain.submit(tx).ok
    say(f"  the user pays {n.amount} sats to the note's own address at output 256 of its own transaction (it keeps the coin)")
    marker, demand = W.post_demand(n, sig, k)
    plans = [K.plan_answer(n.hash(), k, chain) for _ in range(3)]
    say(f"  keeper.plan_answer, asked three times -> {[(p[0], p[2]) for p in plans]}; books state: {K.recs[n.hash()].state}")
    try:
        answer_with_ref(n, W.kkey, marker, plans[0][1], plans[0][2], W.kw.spk)
        return False
    except ValueError as e:
        say(f"  answer_with_ref raises ValueError: {e}")
    chain.mine(W.K.window - 1)
    take = build_default(n, uk, marker, W.uw.spk)
    assert chain.submit(take).ok
    rows = W.report(only={demand.txid})
    assert rows[0]["outcome"] == DEFAULT
    p = build_default_proof(chain, n, sig, demand.txid)
    good, why = verify_default_proof(DefaultProof.from_json(p.to_json()), chain.merkle_root)
    say(f"  default proof verifies: {good} -> {why}")
    say(f"  the keeper paid out {W.paid_out} of {W.took_in}: it never got to 'pay', because its books kept planning a pointer")
    return good


if __name__ == "__main__":
    ok1 = part1()
    say()
    ok2 = part2()
    assert ok1 and ok2
    say()
    say("a02: a payment at output 256 or later exists on the chain and cannot be shown; the books plan it anyway.")

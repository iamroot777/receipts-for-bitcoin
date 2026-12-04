"""a01: a release secret that is not 32 bytes long.

Claim attacked: SPEC 5, "Ended by `release`: the keeper holds the user's secret."

The judge only accepts a secret of exactly 32 bytes as evidence (receipts.judge_spend:
`kind == EV_SECRET and len(data) == 32`). The keeper's books (keeper.Keeper.learn) accept a secret
of any length: it ends the old note and wakes the new ones.

So a user picks a 33-byte release secret, turns the note into a new one (SPEC 6.4), opens the
33-byte secret to the keeper, collects the new note in full, and then demands the OLD note.
The honest keeper holds the secret that ended the old note and cannot show it.

Nothing here needs Lightning. Everything is on the chain model, judged by watcher.py and proof.py.
"""
from _common import World, say, sha256, Refused
from proof import DefaultProof, build_default_proof, verify_default_proof
from receipts import BAD_ANSWER, SETTLED, build_default, pay_note
from wallet import check_note

AMOUNT = 100_000


def run(secret_len: int):
    say(f"--- the user's release secret is {secret_len} bytes long ---")
    W = World()
    K, chain = W.K, W.chain
    s_old = (b"R" * 64)[:secret_len]          # the user's release secret for the old note
    r_new = sha256(b"a proper 32-byte secret")   # the release secret of the new note (32 bytes)

    old, sig_old, u_old, k_old = W.live_deposit(1, AMOUNT, sha256(s_old), "old")
    say(f"  deposit: keeper took in {W.took_in} sats; note 'old' is live")

    # SPEC 6.4: turn the old note into a new one for the same amount.
    u_new = W.ukey(2)
    [(new, sig_new)] = K.reissue(old.hash(), [{"user": u_new.pub, "amount": AMOUNT, "release": sha256(r_new),
                                               "label": "new"}])
    assert not check_note(new, sig_new, keeper=W.kkey.pub, user=u_new.pub, amount=AMOUNT, activate=old.release,
                          release=sha256(r_new), voids=[(old.pay_spk(), old.amount)], min_window=1)
    K.learn(s_old)  # step 3 of 6.4: the user opens the old note's release secret to the keeper
    say(f"  user opens the old release secret ({len(s_old)} bytes): books say old={K.recs[old.hash()].state}, "
        f"new={K.recs[new.hash()].state}")

    # The user collects the new note the ordinary way (SPEC 6.3): the keeper pays the note's address.
    K.begin_on_chain_payout(new.hash())
    coin = W.kw.pop()
    tx = pay_note(new, coin, W.kw.key, W.kw.script, W.kw.spk)
    assert chain.submit(tx).ok
    W.kw.add((tx.txid, 1, tx.vout[1].value))
    K.record_on_chain_payment(new.hash(), tx.txid, 0)
    W.paid_out += new.amount
    say(f"  keeper pays note 'new' on the chain: paid out {W.paid_out} of {W.took_in} taken in. The user is whole.")

    # Now the user demands the OLD note. It is signed, it is for this chain, its activation secret is public.
    marker, demand = W.post_demand(old, sig_old, k_old)
    plan = W.keeper_answers(old, marker, k_old)
    say(f"  user demands note 'old'; keeper.plan_answer -> ({plan[0]!r}, <{len(plan[1])} bytes>)")
    rows = W.report(only={demand.txid})
    outcome = rows[0]["outcome"]
    if outcome in (BAD_ANSWER,):
        p = build_default_proof(chain, old, sig_old, demand.txid)
        good, why = verify_default_proof(DefaultProof.from_json(p.to_json()), chain.merkle_root)
        say(f"  default proof ({len(p.to_json())} bytes) verifies: {good}  ->  {why}")
        try:
            K.begin_on_chain_payout(old.hash())
            say("  the books would let the keeper pay 'old' again")
        except Refused as e:
            say(f"  and the books will not even pay it a second time: Refused: {e}")
        say(f"  RESULT: an honest keeper that paid {W.paid_out} of {W.took_in} is in DEFAULT. Its only way out was to"
            f" pay 'old' as well: {W.paid_out + old.amount} out for {W.took_in} in.")
    else:
        assert outcome == SETTLED
        say("  RESULT: control case, the keeper's secret is accepted.")
    say()
    return outcome


if __name__ == "__main__":
    a = run(32)   # control: the honest path
    b = run(33)   # the attack
    c = run(31)   # the attack, the other way
    assert a == SETTLED and b == BAD_ANSWER and c == BAD_ANSWER, (a, b, c)
    say("a01: a release secret of the wrong length turns an honest keeper's answer into DEFAULT (BAD ANSWER).")

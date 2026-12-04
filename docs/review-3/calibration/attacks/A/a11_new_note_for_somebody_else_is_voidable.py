"""a11: a new note made out to somebody other than the owner of the old note can be voided by that owner, for free.

Only applies if a keeper ever uses reissue (SPEC 6.4) to move value from one person to another.
SPEC does not describe that flow (6.5 pays an outside invoice, 6.7 receives through a fresh deposit
note), and it does not forbid it: Keeper.reissue takes a `user` key per new note and cannot tell
whose key it is, and wallet.check_note (U5) passes such a note.

Every note made by reissue carries `voids = [(old note's address, old amount)]`. The old note's
address belongs to the OLD owner. The old owner pays that address from her own coins and takes the
coin straight back. From then on the new note is VOID: the honest keeper's own books (rule K7) point
at her payment, the judge agrees, and the keeper keeps the deposit. The new owner was never paid and
never chose to release. The old owner needs no help from the keeper, and loses two fees.
"""
from _common import World, say, sha256, Key, TxOut
from receipts import VOID, spend_payout
from wallet import check_note

if __name__ == "__main__":
    W = World()
    K = W.K
    s_old = sha256(b"alice's release secret")
    old, sig_old, alice_key, k_old = W.live_deposit(1, 100_000, sha256(s_old), "alice-old")
    bob_key, bob_secret = Key("bob/note-key/1"), sha256(b"bob's release secret")
    [(new, sig_new)] = K.reissue(old.hash(), [{"user": bob_key.pub, "amount": 100_000, "release": sha256(bob_secret),
                                               "label": "bob-new"}])
    bad = check_note(new, sig_new, keeper=W.kkey.pub, user=bob_key.pub, amount=100_000, activate=old.release,
                     release=sha256(bob_secret), voids=[(old.pay_spk(), old.amount)], min_window=6)
    say(f"  Bob checks the note made out to him (wallet.check_note): {bad or 'nothing wrong'}")
    K.learn(s_old)
    say(f"  Alice opens her old secret: old={K.recs[old.hash()].state}, Bob's note={K.recs[new.hash()].state}. "
        f"Bob has given Alice whatever the 100,000 sats bought.")

    tx = W.uw.send([TxOut(old.amount, old.pay_spk())])              # Alice pays her own old note's address ...
    back = spend_payout(old, alice_key, (tx.txid, 0, old.amount), W.uw.spk)
    assert W.chain.submit(back).ok                                  # ... and takes the coin back
    say(f"  Alice pays {old.amount} sats to her old note's address and moves the coin back to her wallet")

    marker, demand = W.post_demand(new, sig_new, s_old)
    plan = W.keeper_answers(new, marker, s_old)
    say(f"  Bob demands his note; the honest keeper's plan_answer -> {plan[0]!r}")
    row = W.report(only={demand.txid})[0]
    assert row["outcome"] == VOID and W.paid_out == 0
    say(f"  the keeper took in {W.took_in} sats and has paid out {W.paid_out}. Bob has a VOID verdict.")
    say()
    say("a11: the old owner decides, at any later time, whether the new owner's note is worth anything.")

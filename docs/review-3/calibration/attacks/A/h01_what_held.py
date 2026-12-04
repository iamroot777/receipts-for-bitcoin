"""h01: attacks that were tried and did NOT work. Each line printed is one attack and what stopped it.

These are here so that "it held" is a result somebody can run again, not a memory.
"""
from _common import World, say, sha256, Key, Keeper, Refused, Tx, TxIn, TxOut, FEE
from btc import sign_input
from receipts import (BAD_ANSWER, TRUE, Note, answer_with_ref, answer_with_secret, build_default, marker_script,
                      pay_note, sign_note)


class NoChain:
    def outputs_to(self, spk):
        return []

    def get_tx(self, txid):
        return None


def a_note_in_another_spelling():
    n = Note(keeper=Key("hk").pub, user=Key("hu").pub, amount=50_000, activate=sha256(b"k"), release=sha256(b"s"),
             window=6, marker_min=1500, nonce=b"\xab" * 16, label="t")
    raw = n.encode()
    changes = {
        "amount as 50000.0": raw.replace(b'"amount_sats":50000', b'"amount_sats":50000.0'),
        "amount as a string": raw.replace(b'"amount_sats":50000', b'"amount_sats":"50000"'),
        "amount as 5e4": raw.replace(b'"amount_sats":50000', b'"amount_sats":5e4'),
        "upper-case hex": raw.replace(b"ab" * 16, b"AB" * 16),
        "a space after a comma": raw.replace(b'","', b'", "', 1),
        "a key written twice": raw.replace(b'"v":2', b'"v":2,"v":2'),
        "one more field": raw.replace(b'"v":2', b'"v":2,"zzz":1'),
        "payout as an empty string": raw.replace(b'"payout":null', b'"payout":""'),
        "an escaped letter in the label": raw.replace(b'"label":"t"', b'"label":"\\u0074"'),
    }
    refused = 0
    for what, other in changes.items():
        assert other != raw, what
        try:
            Note.decode(other)
        except Exception:  # noqa: BLE001
            refused += 1
    assert refused == len(changes)
    say(f"  held: {refused} other spellings of one note, all refused by Note.decode (one canonical form)")


def a_pointer_to_a_payment_made_later():
    W = World()
    n, sig, uk, k = W.live_deposit(1, 50_000, sha256(b"\x21" * 32), "later")
    marker, demand = W.post_demand(n, sig, k)
    coin = W.kw.pop()
    pay = pay_note(n, coin, W.kw.key, W.kw.script, W.kw.spk)          # built, not sent yet
    assert W.chain.submit(answer_with_ref(n, W.kkey, marker, pay.txid, 0, W.kw.spk)).ok
    assert W.chain.submit(pay).ok                                    # the payment lands after the answer
    row = W.report(only={demand.txid})[0]
    assert row["outcome"] == BAD_ANSWER
    say("  held: an answer that points at a payment confirmed only afterwards is a bad answer (watcher._lookup)")


def one_answer_signature_for_two_markers():
    W = World()
    s = sha256(b"\x22" * 32)
    n, sig, uk, k = W.live_deposit(1, 50_000, sha256(s), "replay")
    W.K.learn(s)
    m1, _ = W.post_demand(n, sig, k)
    m2, _ = W.post_demand(n, sig, k)
    a1 = answer_with_secret(n, W.kkey, m1, s, W.kw.spk)
    assert W.chain.submit(a1).ok
    a2 = answer_with_secret(n, W.kkey, m2, s, W.kw.spk)
    a2.vin[0].witness[0] = a1.vin[0].witness[0]                       # the keeper's signature from the other answer
    res = W.chain.submit(a2)
    assert not res.ok
    say("  held: the keeper's signature on one answer does not open a second marker of the same note (Core's interpreter)")


def a_take_back_with_one_more_witness_item():
    W = World()
    n, sig, uk, k = W.live_deposit(1, 50_000, sha256(b"\x23" * 32), "extra")
    marker, _ = W.post_demand(n, sig, k)
    W.chain.mine(W.K.window - 1)
    tx = build_default(n, uk, marker, W.uw.spk)
    tx.vin[0].witness = [b"\x01"] + tx.vin[0].witness
    res = W.chain.submit(tx)
    assert not res.ok
    say("  held: a marker spend with an extra witness item is refused, so the judge always sees three items (Core's interpreter)")


def a_secret_the_keeper_knew_before_the_note():
    worst = 0
    for path in ("demand", "withdraw", "reissue"):
        K = Keeper(Key("h-" + path), 6, 1500)
        s = sha256(b"told to the keeper first")
        K.learn(s)                                                    # K5 looks at used hashes, not at known secrets
        n, _ = K.new_deposit(Key("hu").pub, 40_000, sha256(s), "pre")
        K.deposit_collected(n.hash())
        took_in, paid = 40_000, 0
        if path == "withdraw":
            K.pay_guard(K.begin_withdrawal(n.hash()))
            paid += n.amount
            K.learn(s)
        if path == "reissue":
            r = sha256(b"child")
            [(c, _)] = K.reissue(n.hash(), [{"user": Key("hc").pub, "amount": 40_000, "release": sha256(r)}])
            K.learn(s)
            if K.plan_answer(c.hash(), s, NoChain())[0] == "pay":
                paid += c.amount
        plan = K.plan_answer(n.hash(), K.deposit_secret(n.hash()), NoChain())
        assert plan[0] == "secret", plan
        assert paid <= took_in
        worst = max(worst, paid)
    say(f"  held: a release secret given to the keeper before the note exists never makes it pay twice (most paid: {worst} of 40000)")


if __name__ == "__main__":
    a_note_in_another_spelling()
    a_pointer_to_a_payment_made_later()
    one_answer_signature_for_two_markers()
    a_take_back_with_one_more_witness_item()
    a_secret_the_keeper_knew_before_the_note()
    say()
    say("h01: five attacks tried, none worked.")

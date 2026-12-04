"""a07: an amount that is not a number gets past rules K3 and K10, and the keeper signs two notes for one.

keeper.Keeper.reissue checks
    sum(amounts) > parent.amount      -> refuse (K3)
    any(amount < min_note)            -> refuse (K10)
Every comparison with NaN is False, so a request with one NaN amount is never refused, whatever the
other amounts are. Python's own json.loads turns the bare word NaN into that value, so a keeper's
front end that reads requests with the standard library passes it straight to the books. The books
never check that an amount is a whole number.

The user asks to turn a 100,000-sat note into three: NaN, 100,000 and 100,000. The keeper signs all
three. The two real ones are ordinary notes: canonical, signed, live once the old secret is open.
Both are demanded on the chain and both are owed. The honest keeper pays 200,000 for 100,000, or
defaults on one of them.
"""
import json

from _common import World, say, sha256
from receipts import PAID, Note
from wallet import check_note

if __name__ == "__main__":
    W = World()
    K = W.K
    s_old = sha256(b"old release secret")
    old, sig_old, u_old, k_old = W.live_deposit(1, 100_000, sha256(s_old), "old")

    request = '{"old": "%s", "new": [{"amount": NaN}, {"amount": 100000}, {"amount": 100000}]}' % old.hash().hex()
    body = json.loads(request)                      # what a front end written in Python would do
    say(f"  the request, as json.loads reads it: {body['new']}")
    secrets = [sha256(b"new-%d" % i) for i in range(3)]
    keys = [W.ukey(10 + i) for i in range(3)]
    specs = [{"user": keys[i].pub, "amount": part["amount"], "release": sha256(secrets[i]), "label": f"new-{i}"}
             for i, part in enumerate(body["new"])]
    kids = K.reissue(bytes.fromhex(body["old"]), specs)
    say(f"  keeper.reissue signed {len(kids)} notes for a {old.amount}-sat note: amounts {[c.amount for c, _ in kids]}")

    real = []
    for i, (c, sig) in enumerate(kids[1:], start=1):
        assert Note.decode(c.encode()).hash() == c.hash()
        assert not check_note(c, sig, keeper=W.kkey.pub, user=keys[i].pub, amount=100_000, activate=old.release,
                              release=sha256(secrets[i]), voids=[(old.pay_spk(), old.amount)], min_window=1)
        real.append((c, sig))
    say("  the two 100,000-sat notes are canonical, signed by the keeper, and pass wallet.check_note")

    K.learn(s_old)                                  # SPEC 6.4 step 3
    demands = set()
    for c, sig in real:
        marker, demand = W.post_demand(c, sig, s_old)
        plan = W.keeper_answers(c, marker, s_old)
        demands.add(demand.txid)
        say(f"  demand on {c.label}: keeper.plan_answer -> {plan[0]!r}")
    rows = W.report(only=demands)
    assert [r["outcome"] for r in rows] == [PAID, PAID]
    assert W.paid_out > W.took_in
    say(f"  the keeper took in {W.took_in} sats and paid out {W.paid_out}")
    say()
    say("a07: one NaN in a request and rule K3 (and K10) never fires; both notes are debts the judge enforces.")

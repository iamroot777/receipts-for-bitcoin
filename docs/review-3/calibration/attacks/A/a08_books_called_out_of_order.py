"""a08: the keeper's own software calls the books with a bad argument or in an order nobody expected.

No user can do these alone. Each needs one slip in the code around keeper.py. The books are meant
to be the place where such a slip is caught ("Most of the safety of an honest keeper lives in this
file"), and in these three cases they are not.

1. reissue() is not all-or-nothing. A request whose SECOND new note lacks a field raises KeyError
   after the first new note is signed and filed, and before the old note is marked as replaced.
   The old note stays live and can be replaced again. Rules K2 and K3 are both passed.
   (The first note's signature is not returned by the failed call. The books owe it all the same:
   it wakes with the others and every paying path accepts its hash.)

2. pay_guard() (rule K6) passes for either settle hash of a paying note, and passes any number of
   times. A note that asked for a withdrawal also clears a payment to its `payout` invoice, and a
   retry while the first payment is still in flight clears a second payment.

3. deposit_collected() wakes any sleeping note, not only a deposit. Called for a note made by
   reissue(), it wakes the new note while the old one is still owed.
"""
from _common import say, sha256, Key, Keeper, Refused

AMOUNT = 100_000


class NoChain:
    def outputs_to(self, spk):
        return []

    def get_tx(self, txid):
        return None


def fresh(name):
    K = Keeper(Key(name), 6, 1500)
    s = sha256(b"release of the deposit note")
    n, sig = K.new_deposit(Key("u").pub, AMOUNT, sha256(s), "old")
    K.deposit_collected(n.hash())
    return K, n, s


def case1():
    say("--- 1. a malformed request in the middle of reissue() ---")
    K, old, s = fresh("k1")
    took_in, paid_out = AMOUNT, 0
    try:
        K.reissue(old.hash(), [{"user": Key("a").pub, "amount": 99_000, "release": sha256(b"\x01" * 32)},
                               {"amount": 1_000, "release": sha256(b"\x02" * 32)}])      # no "user"
    except KeyError as e:
        say(f"  first request: KeyError {e}. The old note is '{K.recs[old.hash()].state}', "
            f"{len(K.recs[old.hash()].children)} new note already filed")
    K.reissue(old.hash(), [{"user": Key("b").pub, "amount": 100_000, "release": sha256(b"\x03" * 32)}])
    kids = K.recs[old.hash()].children
    say(f"  second request accepted. The old {AMOUNT}-sat note now has new notes worth "
        f"{[K.recs[h].note.amount for h in kids]}")
    K.learn(s)
    for h in kids:
        plan = K.plan_answer(h, s, NoChain())
        if plan[0] == "pay":
            paid_out += K.recs[h].note.amount
            K.record_on_chain_payment(h, "aa" * 32, 0)
    say(f"  after the old secret is opened the books plan 'pay' for both: {paid_out} out for {took_in} in")
    return paid_out > took_in


def case2():
    say("--- 2. pay_guard() for the other hash, and twice ---")
    K, old, s = fresh("k2")
    took_in, paid_out = AMOUNT, 0
    r, bob = sha256(b"user's new release"), sha256(b"bob's invoice secret")
    [(c, _)] = K.reissue(old.hash(), [{"user": Key("a").pub, "amount": AMOUNT, "release": sha256(r),
                                       "payout": sha256(bob)}])
    K.learn(s)
    h = K.begin_withdrawal(c.hash())
    flights = []
    for what, hsh, secret in (("the user's invoice (release hash)", c.release, r),
                              ("Bob's invoice (payout hash)", c.payout, bob),
                              ("the user's invoice again", c.release, r)):
        try:
            K.pay_guard(hsh)
            flights.append(secret)
            say(f"  pay_guard passes for {what}")
        except Refused as e:
            say(f"  pay_guard refuses {what}: {e}")
    for secret in flights:            # every payee takes its money
        paid_out += c.amount
        K.learn(secret)
    say(f"  {len(flights)} payments were cleared for one {AMOUNT}-sat note: {paid_out} out for {took_in} in")
    return paid_out > took_in


def case3():
    say("--- 3. deposit_collected() for a note that is not a deposit ---")
    K, old, s = fresh("k3")
    took_in, paid_out = AMOUNT, 0
    r = sha256(b"new release")
    [(c, _)] = K.reissue(old.hash(), [{"user": Key("a").pub, "amount": AMOUNT, "release": sha256(r)}])
    K.deposit_collected(c.hash())
    say(f"  the new note is '{K.recs[c.hash()].state}' and the old one is '{K.recs[old.hash()].state}'; "
        f"the old release secret was never opened")
    K.pay_guard(K.begin_withdrawal(c.hash()))
    paid_out += c.amount
    K.learn(r)                        # the user takes the Lightning payment for the new note
    plan = K.plan_answer(old.hash(), K.deposit_secret(old.hash()), NoChain())
    if plan[0] == "pay":
        paid_out += old.amount
    say(f"  the new note is paid over Lightning, then a demand on the old note gets the plan {plan[0]!r}: "
        f"{paid_out} out for {took_in} in")
    return paid_out > took_in


if __name__ == "__main__":
    results = [case1(), case2(), case3()]
    assert all(results), results
    say()
    say("a08: in each case the books let the keeper pay twice for one deposit.")

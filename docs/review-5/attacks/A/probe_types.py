"""probe_types.py: requests of a kind nobody expected, to the books and to the keeper's software.

tests.py says of such requests: "refused, and never a crash", and tries text, None and numbers
where a hash or a key should be. A request that arrives as JSON can also hold a list or an object
there. This looks for requests that are a crash and not a refusal, and for one the books accept.

    cd DIR/attacks && python3 probe_types.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))
from btc import Key, p2wsh, sha256, single_key_script  # noqa: E402
from chain import Chain  # noqa: E402
from driver import Coins, Driver  # noqa: E402
from keeper import LIVE, Keeper, Refused  # noqa: E402
from lightning import Lightning  # noqa: E402

COUNT = {"crash": 0, "refused": 0, "accepted": 0}


def attempt(what, fn):
    try:
        fn()
        COUNT["accepted"] += 1
        print(f"  ACCEPTED   {what}")
    except Refused as e:
        COUNT["refused"] += 1
        print(f"  refused    {what}: {str(e)[:60]}")
    except Exception as e:
        COUNT["crash"] += 1
        print(f"  CRASH      {what}: {type(e).__name__}: {str(e)[:70]}")


def the_books():
    print("The books (keeper.py), called directly:")
    K = Keeper(Key("probe-keeper"), 6, 1500)
    user = Key("probe-user")
    n, _ = K.new_deposit(user.pub, 50_000, sha256(b"r" * 32), "n")
    K.deposit_collected(n.hash())
    before = (set(K.used), set(K.recs), dict(K.secrets), K._n)
    spec = {"user": user.pub, "amount": 5000, "release": sha256(b"x" * 32)}
    attempt("new_deposit, release a list", lambda: K.new_deposit(user.pub, 5000, [1, 2, 3], "x"))
    attempt("new_deposit, release an object", lambda: K.new_deposit(user.pub, 5000, {}, "x"))
    attempt("new_deposit, release a bytearray", lambda: K.new_deposit(user.pub, 5000, bytearray(sha256(b"a")), "x"))
    attempt("new_deposit, key a bytearray", lambda: K.new_deposit(bytearray(user.pub), 5000, sha256(b"b"), "x"))
    attempt("reissue, payout a list", lambda: K.reissue(n.hash(), [{**spec, "payout": [1]}]))
    attempt("reissue, payout a bytearray", lambda: K.reissue(n.hash(), [{**spec, "payout": bytearray(32)}]))
    attempt("reissue, release a list", lambda: K.reissue(n.hash(), [{**spec, "release": [1]}]))
    attempt("learn, a list of 32", lambda: K.learn([0] * 32))
    attempt("learn, text of 32", lambda: K.learn("x" * 32))
    attempt("learn, None", lambda: K.learn(None))
    attempt("begin_withdrawal, note hash a list", lambda: K.begin_withdrawal([1]))
    unchanged = before == (set(K.used), set(K.recs), dict(K.secrets), K._n) and K.recs[n.hash()].state == LIVE
    print("  the books after all of that:", "unchanged" if unchanged else "CHANGED", "| audit:", K.audit())
    assert unchanged
    # One the books accept. They cannot tell a true transaction id from a false one. They can tell None from an id.
    attempt("record_on_chain_payment, txid None", lambda: K.record_on_chain_payment(n.hash(), None, 0))
    print(f"  the note is now {K.recs[n.hash()].state!r}, paid at {K.recs[n.hash()].payout_at}; audit: {K.audit()}")


def the_software():
    print("The keeper's software (driver.py), by the two requests anyone may make (rule D6):")
    chain = Chain()
    key = Key("probe-keeper-2")
    K = Keeper(key, 12, 1500)
    net = Lightning(lambda: chain.height)
    coins = Coins(key, [chain.faucet(p2wsh(single_key_script(key.pub)), 1_000_000)])
    chain.mine(12)
    D = Driver(K, net.node("keeper"), chain, coins)
    user = Key("probe-user-2")
    attempt("deposit, release a list", lambda: D.deposit(user.pub, 5000, [1, 2, 3], "x"))
    attempt("deposit, release an object", lambda: D.deposit(user.pub, 5000, {"a": 1}, "x"))
    attempt("deposit, release text", lambda: D.deposit(user.pub, 5000, "aa" * 32, "x"))
    attempt("tell, text of 32", lambda: D.tell("x" * 32))
    attempt("tell, a list of 32", lambda: D.tell([0] * 32))
    attempt("tell, None", lambda: D.tell(None))
    D.step()
    print(f"  the books after: {len(K.recs)} notes, {len(K.secrets)} secrets; the log: {D.log}")
    assert not K.recs and not K.secrets
    chain.engine.p.stdin.close()


if __name__ == "__main__":
    the_books()
    the_software()
    print(f"{COUNT['crash']} crashes, {COUNT['refused']} refusals, {COUNT['accepted']} accepted")

"""Attacks that were tried and did not work. Each prints HELD or BROKE.

    cd attacks && python3 held_checks.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))

from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256, sign_input, single_key_script  # noqa: E402
from chain import Chain  # noqa: E402
from keeper import DEAD, Keeper  # noqa: E402
from receipts import (FALSE, FEE, Note, answer_with_payment, answer_with_ref, answer_with_secret, build_default,  # noqa: E402
                      build_demand, marker_script)
from watcher import Watcher  # noqa: E402

results = []


def report(name, held, detail=""):
    results.append(held)
    print(f"  {'HELD ' if held else 'BROKE'}  {name}{': ' + detail if detail else ''}")


class NoChain:
    """As tests.NoChain: a chain with no payments on it."""

    def outputs_to(self, spk):
        return []

    def get_tx(self, txid):
        return None


def demand_for(n, secret):
    """As tests.demand_for: the outputs of a demand on note n."""
    from receipts import tag_output
    return Tx(vin=[TxIn("dd" * 32, 0)], vout=[TxOut(n.marker_min, p2wsh(marker_script(n))), tag_output(secret)])


def act(K, chain, n, tag, d, kk, ks):
    """The keeper does what its books plan for one demand, on the chain model. Returns the plan."""
    plan = K.plan_answer(n.hash(), tag, chain, d)
    m = (d.txid, 0, d.vout[0].value)
    if plan[0] == "pay":
        coin = chain.faucet(p2wsh(ks), 1_000_000)
        tx = answer_with_payment(n, kk, m, coin, ks, p2wsh(ks))
        assert chain.submit(tx).ok
        K.record_on_chain_payment(n.hash(), tx.txid, 0)
    elif plan[0] == "ref":
        assert chain.submit(answer_with_ref(n, kk, m, plan[1], plan[2], p2wsh(ks))).ok
    elif plan[0] == "secret":
        assert chain.submit(answer_with_secret(n, kk, m, plan[1], p2wsh(ks))).ok
    return plan[0]


def parent_and_child_demanded_together():
    """The user holds an old note turned into a new one, and demands both at once, in either order."""
    for child_first in (False, True):
        chain, kk = Chain(), Key("hc-keeper")
        K = Keeper(kk, 6, 1500)
        ks = single_key_script(kk.pub)
        purse = Key("hc-purse")
        ps = single_key_script(purse.pub)
        user, old_secret = Key("hc-user"), b"\x81" * 32
        p, psig = K.new_deposit(user.pub, 80_000, sha256(old_secret), "old")
        K.deposit_collected(p.hash())
        k = K.deposit_secret(p.hash())
        [(c, csig)] = K.reissue(p.hash(), [{"user": user.pub, "amount": 80_000, "release": sha256(b"\x82" * 32)}])
        dp = build_demand(p, k, chain.faucet(p2wsh(ps), 100_000), purse, ps, p2wsh(ps))
        dc = build_demand(c, old_secret, chain.faucet(p2wsh(ps), 100_000), purse, ps, p2wsh(ps))
        assert chain.submit(dp).ok and chain.submit(dc).ok
        order = [(c, old_secret, dc), (p, k, dp)] if child_first else [(p, k, dp), (c, old_secret, dc)]
        plans = [act(K, chain, n, t, d, kk, ks) for n, t, d in order]
        for _ in range(3):  # anything that waited
            plans += [act(K, chain, n, t, d, kk, ks) for n, t, d in order if chain.spender(d.txid, 0) is None]
        paid = sum(o[2] for spk in (p.pay_spk(), c.pay_spk()) for o in chain.outputs_to(spk))
        v = {r["demand_txid"]: r["outcome"] for r in Watcher(chain, {dp.txid: (p, psig), dc.txid: (c, csig)}).scan()}
        ok = paid == 80_000 and all(x not in ("DEFAULT", "DEFAULT (BAD ANSWER)", "OVERDUE") for x in v.values())
        report(f"old and new note demanded together, {'new' if child_first else 'old'} first", ok,
               f"plans {plans}, paid {paid}, verdicts {sorted(v.values())}")
        chain.engine.p.stdin.close()


def take_back_that_is_not_a_take_back():
    """proof.py calls a spend the keeper's when it states no wait. Can the user's take-back ever look like that?"""
    chain, coins = Chain(), Key("tb-coins")
    cs = single_key_script(coins.pub)
    user = Key("tb-user")
    k = b"\x83" * 32
    n = Note(keeper=Key("tb-keeper").pub, user=user.pub, amount=50_000, activate=sha256(k), release=sha256(b"r"),
             window=6, marker_min=1500, nonce=b"\x83" * 16)
    d = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(d).ok
    chain.mine(n.window + 2)
    tries = {"version 1": dict(version=1), "wait switched off": dict(sequence=n.window | (1 << 31)),
             "wait in time units": dict(sequence=n.window | (1 << 22)), "wait one short": dict(sequence=n.window - 1)}
    taken = [w for w, kw in tries.items() if chain.submit(build_default(n, user, (d.txid, 0, 1500), p2wsh(cs), **kw)).ok]
    report("a user's take-back that states no wait, so a proof would blame the keeper", not taken,
           f"accepted: {taken or 'none'} of {list(tries)}")
    chain.engine.p.stdin.close()


def release_told_while_withdrawal_in_flight():
    """A user tells the keeper its release secret while a Lightning withdrawal of the same note is in flight."""
    K = Keeper(Key("rt-keeper"), 6, 1500)
    s = b"\x84" * 32
    n, _ = K.new_deposit(Key("rt-user").pub, 50_000, sha256(s), "rt")
    K.deposit_collected(n.hash())
    K.pay_guard(K.begin_withdrawal(n.hash()))
    K.learn(s)
    after_learn = K.recs[n.hash()].state
    K.payment_failed(n.hash())  # the user's node refuses the payment after all
    state = K.recs[n.hash()].state
    plan = K.plan_answer(n.hash(), K.deposit_secret(n.hash()), NoChain(), demand_for(n, K.deposit_secret(n.hash())))
    report("release told mid-withdrawal, then the payment fails: is the note paid again?",
           after_learn == DEAD and state == DEAD and plan[0] == "secret" and K.audit() == [],
           f"state {after_learn!r} then {state!r}, plan {plan[0]!r}")


def odd_note_bytes():
    """Note.decode against bytes that are not the one canonical form."""
    n = Note(keeper=Key("ob-k").pub, user=Key("ob-u").pub, amount=5000, activate=sha256(b"a"), release=sha256(b"b"),
             window=6, marker_min=1500, nonce=b"\x01" * 16)
    raw = n.encode()
    variants = {
        "duplicate amount key": raw.replace(b'"amount_sats":5000', b'"amount_sats":1,"amount_sats":5000'),
        "amount as 5000.0": raw.replace(b'"amount_sats":5000', b'"amount_sats":5000.0'),
        "amount as 5e3": raw.replace(b'"amount_sats":5000', b'"amount_sats":5e3'),
        "upper-case hex key": raw.replace(n.user.hex().encode(), n.user.hex().upper().encode()),
        "escaped letter in label": raw.replace(b'"label":""', b'"label":""').replace(b'"chain":"regtest"', b'"chain":"\\u0072egtest"'),
    }
    taken = []
    for what, b in variants.items():
        if b == raw:
            continue
        try:
            Note.decode(b)
            taken.append(what)
        except ValueError:
            pass
    report("a second byte form of the same note (it would hash, and so mark, differently)", not taken,
           f"accepted: {taken or 'none'} of {list(variants)}")


if __name__ == "__main__":
    parent_and_child_demanded_together()
    take_back_that_is_not_a_take_back()
    release_told_while_withdrawal_in_flight()
    odd_note_bytes()
    print(f"{results.count(True)} held, {results.count(False)} broke")

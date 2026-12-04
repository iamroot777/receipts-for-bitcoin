"""audit_false_positive.py: can an outsider make honest books fail their own audit?

SPEC section 10 says a keeper can stop paying the moment Keeper.audit reports anything. An outsider who
could make honest books report something would stop a careful keeper, and then demand. This tries the
things an outsider can do to the books: show any secret it knows (Driver.tell), and post demands,
valid or not, that put secrets on the chain (plan_answer learns the tag first). It tries them on a
note in every state the books have, in many orders, and checks the audit after every step.

Run from anywhere:  python3 attacks/audit_false_positive.py
"""
import itertools
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import world  # noqa: E402,F401

from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256  # noqa: E402
from keeper import Keeper, Refused  # noqa: E402
from receipts import marker_script, tag_output  # noqa: E402


class NoChain:
    height = 100

    def outputs_to(self, spk):
        return []

    def get_tx(self, txid):
        return None


def demand(n, secret, marker_value=None, marker_spk=None):
    return Tx(vin=[TxIn("dd" * 32, 0)], vout=[TxOut(n.marker_min if marker_value is None else marker_value,
                                                    marker_spk or p2wsh(marker_script(n))), tag_output(secret)])


def scenario(rng):
    K = Keeper(Key("audit-keeper"), 6, 1500)
    secrets = {}  # what an outsider may come to know: every user secret, and every secret made public
    notes = []

    def deposit(i, amount=50_000, collect=True):
        s = sha256(b"rel %d %d" % (i, rng.randrange(10 ** 9)))
        n, _ = K.new_deposit(Key(f"u{i}").pub, amount, sha256(s), f"d{i}")
        secrets[n.release] = s
        if collect:
            K.deposit_collected(n.hash())
            secrets[n.activate] = K.deposit_secret(n.hash())
        notes.append(n)
        return n

    a, b = deposit(1), deposit(2)
    dormant = deposit(3, collect=False)
    kids = K.reissue(a.hash(), [{"user": Key("k1").pub, "amount": 30_000, "release": sha256(b"k1" + a.release)},
                                {"user": Key("k2").pub, "amount": 20_000, "release": sha256(b"k2" + a.release)}])
    for c, _ in kids:
        secrets[c.release] = b"k1" + a.release if c.amount == 30_000 else b"k2" + a.release
        notes.append(c)
    # these "secrets" are not 32 bytes; keep only 32-byte ones as secrets, the rest as junk
    secrets = {h: s for h, s in secrets.items() if len(s) == 32}
    pay_hash_secret = sha256(b"outside invoice")
    c2 = deposit(4)
    [(p, _)] = K.reissue(c2.hash(), [{"user": Key("p").pub, "amount": 50_000, "release": sha256(b"prel" * 8),
                                      "payout": sha256(pay_hash_secret)}])
    secrets[p.release], secrets[p.payout] = b"prel" * 8, pay_hash_secret
    notes.append(p)
    K.begin_withdrawal(b.hash())  # b is PAYING
    K.pay_guard(b.release)
    actions = []
    for n in notes:
        for h in (n.release, n.payout, n.activate):
            if h in secrets:
                actions.append(("tell", secrets[h]))
                actions.append(("demand", n, secrets[h], None))
                actions.append(("demand", n, secrets[h], 1))  # too small a marker: invalid, but the tag is public
        actions.append(("pay on chain", n))
        actions.append(("abandon", n))
        actions.append(("failed", n))
    rng.shuffle(actions)
    for act in actions[:rng.randint(5, len(actions))]:
        try:
            if act[0] == "tell":
                K.learn(act[1])
            elif act[0] == "demand":
                n, s, mv = act[1], act[2], act[3]
                K.plan_answer(n.hash(), s, NoChain(), demand(n, s, mv))
            elif act[0] == "pay on chain":
                K.record_on_chain_payment(act[1].hash(), sha256(b"tx" + act[1].hash()).hex(), 0)
            elif act[0] == "abandon":
                pass  # only a keeper that knows its payout can never confirm may say so; an outsider cannot
            elif act[0] == "failed":
                pass  # likewise: an outsider cannot make the keeper's node say a payment failed
        except Refused:
            pass
        bad = K.audit()
        assert not bad, f"audit failed after {act[0]}: {bad}"
    return len(actions)


if __name__ == "__main__":
    rng = random.Random(77)
    total = 0
    for _ in range(3000):
        total += scenario(rng)
    print(f"3000 runs, {total} possible actions offered: the honest books' audit never reported anything")

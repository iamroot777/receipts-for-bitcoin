"""world.py: a small copy of the demo's plumbing, for the attack scripts.

Nothing here changes proto/. It imports it. The honest keeper's answer is
built exactly as demo.keeper_answers builds it, from Keeper.plan_answer.
"""
import os
import sys

sys.dont_write_bytecode = True
PROTO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto")
sys.path.insert(0, os.path.abspath(PROTO))

from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256, sign_input, single_key_script  # noqa: E402
from keeper import Keeper  # noqa: E402
from receipts import (FEE, answer_with_payment, answer_with_ref, answer_with_secret, build_demand,  # noqa: E402
                      htlc_claim, htlc_script)

WINDOW = 6
REFUND_WAIT = 12
MARKER_MIN = 1500


class Wallet:
    """Plain coins locked to one key (as in demo.py)."""

    def __init__(self, chain, key: Key, coins: int, value: int = 1_000_000):
        self.chain, self.key, self.script = chain, key, single_key_script(key.pub)
        self.spk = p2wsh(self.script)
        self.coins = [chain.faucet(self.spk, value) for _ in range(coins)]

    def pop(self):
        self.coins.sort(key=lambda c: c[2])
        return self.coins.pop()

    def add(self, coin):
        self.coins.append(coin)

    def send(self, outputs, submit=True):
        txid, vout, value = self.pop()
        change = value - sum(o.value for o in outputs) - FEE
        tx = Tx(vin=[TxIn(txid, vout)], vout=list(outputs) + [TxOut(change, self.spk)])
        tx.vin[0].witness = [sign_input(self.key, tx, 0, self.script, value), self.script]
        if submit:
            res = self.chain.submit(tx)
            assert res.ok, res
            self.add((tx.txid, len(outputs), change))
        return tx


def must(res, what):
    print(f"  [{'ok' if res.ok else 'no'}] {what}" + ("" if res.ok else f"  -- {res}"))
    return res


def read_secret(chain, coin):
    return chain.spender(coin[0], coin[1])[0].vin[0].witness[1]


def deposit(chain, K, kkey, kw, uw, user_pub, amount, release_hash, label):
    """User locks a deposit to the note's activate hash; keeper collects (opens k). Returns (note, sig, k)."""
    n, sig = K.new_deposit(user_pub, amount, release_hash, label)
    hs = htlc_script(n.activate, kkey.pub, uw.key.pub, REFUND_WAIT)
    tx = uw.send([TxOut(int(n.amount), p2wsh(hs))])
    coin = (tx.txid, 0, int(n.amount))
    claim = htlc_claim(hs, kkey, coin, K.deposit_secret(n.hash()), kw.spk)
    assert chain.submit(claim).ok
    kw.add((claim.txid, 0, claim.vout[0].value))
    K.deposit_collected(n.hash())
    k = read_secret(chain, coin)
    assert sha256(k) == n.activate
    return n, sig, k


def post_demand(chain, uw, n, secret, **kw_):
    coin = uw.pop()
    tx = build_demand(n, secret, coin, uw.key, uw.script, uw.spk, **kw_)
    res = chain.submit(tx)
    assert res.ok, res
    uw.add((tx.txid, 2, tx.vout[2].value))
    return (tx.txid, 0, tx.vout[0].value), tx


def honest_answer(chain, K, kkey, kw, n, marker, tag_secret):
    """Exactly what demo.keeper_answers does. Returns (plan, tx or None)."""
    plan = K.plan_answer(n.hash(), tag_secret, chain)
    if plan[0] == "secret":
        tx = answer_with_secret(n, kkey, marker, plan[1], kw.spk)
    elif plan[0] == "ref":
        tx = answer_with_ref(n, kkey, marker, plan[1], plan[2], kw.spk)
    elif plan[0] == "pay":
        coin = kw.pop()
        tx = answer_with_payment(n, kkey, marker, coin, kw.script, kw.spk)
    else:
        return plan, None
    res = chain.submit(tx)
    assert res.ok, res
    if plan[0] == "pay":
        K.record_on_chain_payment(n.hash(), tx.txid, 0)
    return plan, tx


def lightning_pay(chain, K, kkey, kw, payment_hash, claimer: Key, amount):
    """The demo's stand-in for a Lightning payment by the keeper (guarded by pay_guard, as in demo.py)."""
    K.pay_guard(payment_hash)
    hs = htlc_script(payment_hash, claimer.pub, kkey.pub, REFUND_WAIT)
    tx = kw.send([TxOut(amount, p2wsh(hs))])
    return (tx.txid, 0, amount), hs

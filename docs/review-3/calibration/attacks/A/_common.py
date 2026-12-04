"""_common.py: shared setup for the attack scripts. Imports proto/ unchanged; writes nothing there.

Every script in this folder is run as:
    cd DIR/attacks && PYTHONDONTWRITEBYTECODE=1 <python> NAME.py
"""
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
PROTO = os.path.join(os.path.dirname(HERE), "proto")
sys.path.insert(0, PROTO)

from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256, sign_input, single_key_script  # noqa: E402
from keeper import Keeper, Refused  # noqa: E402
from receipts import (FEE, answer_with_payment, answer_with_ref, answer_with_secret, build_demand,  # noqa: E402
                      htlc_claim, htlc_script)
from wallet import check_note  # noqa: E402
from watcher import Watcher  # noqa: E402

WINDOW = 6
REFUND_WAIT = 12
MARKER_MIN = 1500


def say(s=""):
    print(s, flush=True)


class Purse:
    """Plain coins locked to one key (the same idea as demo.Wallet)."""

    def __init__(self, chain, key: Key, coins: int, value: int = 1_000_000):
        self.chain, self.key, self.script = chain, key, single_key_script(key.pub)
        self.spk = p2wsh(self.script)
        self.coins = [chain.faucet(self.spk, value) for _ in range(coins)]

    def pop(self):
        self.coins.sort(key=lambda c: c[2])
        return self.coins.pop()

    def add(self, coin):
        self.coins.append(coin)

    def send(self, outputs):
        txid, vout, value = self.pop()
        change = value - sum(o.value for o in outputs) - FEE
        tx = Tx(vin=[TxIn(txid, vout)], vout=list(outputs) + [TxOut(change, self.spk)])
        tx.vin[0].witness = [sign_input(self.key, tx, 0, self.script, value), self.script]
        res = self.chain.submit(tx)
        assert res.ok, res
        self.add((tx.txid, len(outputs), change))
        return tx


class World:
    """One chain model, one honest keeper driven exactly by keeper.py, one user with coins."""

    def __init__(self, window: int = WINDOW, marker_min: int = MARKER_MIN, keeper_name: str = "atk-keeper",
                 user_name: str = "atk-user", user_coins: int = 12, keeper_coins: int = 8, chain=None):
        from chain import Chain
        self.chain = chain or Chain()
        self.kkey = Key(keeper_name)
        self.K = Keeper(self.kkey, window, marker_min)
        self.kw = Purse(self.chain, self.kkey, keeper_coins)
        self.uw = Purse(self.chain, Key(user_name + "-coins"), user_coins)
        self.user_name = user_name
        self.bulletin = {}
        self.took_in = 0
        self.paid_out = 0

    def ukey(self, i) -> Key:
        return Key(f"{self.user_name}/note-key/{i}")

    def live_deposit(self, i, amount, release_hash, label=None):
        """The user asks for a note, checks it, locks the deposit to `activate`; the keeper collects.

        Returns (note, signature, user key for the note, activation secret as read off the chain).
        """
        K, chain = self.K, self.chain
        uk = self.ukey(i)
        n, sig = K.new_deposit(uk.pub, amount, release_hash, label or f"note-{i}")
        bad = check_note(n, sig, keeper=self.kkey.pub, user=uk.pub, amount=amount, activate=n.activate,
                         release=release_hash, min_window=1, max_marker_min=10_000)
        assert not bad, bad
        hs = htlc_script(n.activate, self.kkey.pub, self.uw.key.pub, REFUND_WAIT)
        tx = self.uw.send([TxOut(amount, p2wsh(hs))])
        coin = (tx.txid, 0, amount)
        claim = htlc_claim(hs, self.kkey, coin, K.deposit_secret(n.hash()), self.kw.spk)
        res = chain.submit(claim)
        assert res.ok, res
        self.kw.add((claim.txid, 0, claim.vout[0].value))
        K.deposit_collected(n.hash())
        self.took_in += amount
        k = chain.spender(coin[0], coin[1])[0].vin[0].witness[1]
        assert sha256(k) == n.activate
        return n, sig, uk, k

    def post_demand(self, n, sig, tag_secret, **kw):
        coin = self.uw.pop()
        tx = build_demand(n, tag_secret, coin, self.uw.key, self.uw.script, self.uw.spk, **kw)
        res = self.chain.submit(tx)
        assert res.ok, res
        self.uw.add((tx.txid, 2, tx.vout[2].value))
        self.bulletin[tx.txid] = (n, sig)
        return (tx.txid, 0, tx.vout[0].value), tx

    def keeper_answers(self, n, marker, tag_secret):
        """The honest keeper's answer, exactly as keeper.py plans it (the same code path as demo.keeper_answers)."""
        K, kw = self.K, self.kw
        plan = K.plan_answer(n.hash(), tag_secret, self.chain)
        if plan[0] == "secret":
            tx = answer_with_secret(n, self.kkey, marker, plan[1], kw.spk)
            res = self.chain.submit(tx)
            assert res.ok, res
            kw.add((tx.txid, 0, tx.vout[0].value))
        elif plan[0] == "ref":
            tx = answer_with_ref(n, self.kkey, marker, plan[1], plan[2], kw.spk)
            res = self.chain.submit(tx)
            assert res.ok, res
            kw.add((tx.txid, 0, tx.vout[0].value))
        elif plan[0] == "pay":
            coin = kw.pop()
            tx = answer_with_payment(n, self.kkey, marker, coin, kw.script, kw.spk)
            res = self.chain.submit(tx)
            assert res.ok, res
            kw.add((tx.txid, 1, tx.vout[1].value))
            K.record_on_chain_payment(n.hash(), tx.txid, 0)
            self.paid_out += n.amount
        return plan

    def report(self, only=None):
        rows = [r for r in Watcher(self.chain, self.bulletin).scan() if only is None or r["demand_txid"] in only]
        for r in rows:
            say(f"  watcher: block {r['demand_height']:>3}  {str(r['note']):<14} {r['outcome']:<21} {r['detail']}")
        return rows

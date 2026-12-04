"""_world.py: what the attack scripts share. Nothing in proto/ is changed: it is imported.

`World` is copied from proto/driver_tests.py (importing that file would run all its tests).
One keeper with its driver, the chain model, the Lightning stand-in, and a purse for demands.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "proto"))

from btc import Key, p2wsh, sha256, single_key_script  # noqa: E402
from chain import Chain  # noqa: E402
from driver import Coins, Driver, invoice_details, request_message, spec_details  # noqa: E402,F401
from keeper import Keeper  # noqa: E402
from lightning import SUCCEEDED, Lightning  # noqa: E402
from receipts import build_default, build_demand  # noqa: E402
from watcher import Watcher  # noqa: E402


class World:
    def __init__(self, window=30, answer_margin=2, settle_margin=0, tag="w", coins=8, coin_value=1_000_000):
        self.chain = Chain()
        self.net = Lightning(lambda: self.chain.height)
        self.keeper_key = Key(tag + "-keeper")
        self.K = Keeper(self.keeper_key, window, 1500)
        ks = single_key_script(self.keeper_key.pub)
        c = Coins(self.keeper_key, [self.chain.faucet(p2wsh(ks), coin_value) for _ in range(coins)])
        self.D = Driver(self.K, self.net.node("keeper"), self.chain, c, answer_margin, settle_margin)
        self.purse = Key(tag + "-purse")
        self.purse_script = single_key_script(self.purse.pub)
        self.bulletin = {}
        self.n = 0

    def tick(self):
        """The keeper is awake: its node and its driver look again, until nothing changes."""
        seen = None
        while seen != self.chain.height:
            seen = self.chain.height
            self.net.on_block()
            self.D.step()

    def blocks(self, n=1):
        for _ in range(n):
            self.chain.mine(1)
            self.tick()

    def user(self, name):
        self.n += 1
        return Key(f"{name}-{self.n}")

    def live_note(self, amount=50_000):
        """A deposit paid for over Lightning: (note, signature, user key, release secret, activation secret)."""
        key = self.user("user")
        s = sha256(b"release" + key.pub)
        n, sig, inv = self.D.deposit(key.pub, amount, sha256(s), f"note-{self.n}")
        p = self.net.node(f"wallet-{self.n}").pay(inv)
        assert p.state == SUCCEEDED and sha256(p.secret) == n.activate, p
        self.tick()
        assert self.K.recs[n.hash()].state == "live"
        return n, sig, key, s, p.secret

    def demand(self, n, sig, tag_secret):
        coin = self.chain.faucet(p2wsh(self.purse_script), 100_000)
        tx = build_demand(n, tag_secret, coin, self.purse, self.purse_script, p2wsh(self.purse_script))
        assert self.chain.submit(tx).ok, "a demand was not accepted by the chain"
        self.bulletin[tx.txid] = (n, sig)
        return tx

    def take_back(self, n, user_key, demand_tx):
        tx = build_default(n, user_key, (demand_tx.txid, 0, demand_tx.vout[0].value), p2wsh(self.purse_script))
        return self.chain.submit(tx).ok

    def row(self, demand_tx):
        rows = [r for r in Watcher(self.chain, self.bulletin).scan() if r["demand_txid"] == demand_tx.txid]
        assert len(rows) == 1, rows
        return rows[0]

    def verdict(self, demand_tx):
        return self.row(demand_tx)["outcome"]


def signed(key, verb, note, details):
    return key.sign_msg(request_message(verb, note.hash(), details))

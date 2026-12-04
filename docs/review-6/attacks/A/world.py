"""world.py: the test world of proto/driver_tests.py, copied so that an attack can use it without running
every test of that file (importing driver_tests.py runs them). Only the chain model: no node.

Copied from proto/driver_tests.py, class World and `signed`, with NODE taken out. Nothing in proto/ is changed.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))

from btc import Key, p2wsh, sha256, single_key_script  # noqa: E402
from chain import Chain  # noqa: E402
from driver import Coins, Driver, request_message  # noqa: E402
from keeper import LIVE, Keeper  # noqa: E402
from lightning import SUCCEEDED, Lightning  # noqa: E402
from receipts import build_default, build_demand  # noqa: E402
from watcher import Watcher  # noqa: E402


class World:
    """One keeper with its driver, a chain, a Lightning stand-in, and whoever else turns up."""

    def __init__(self, window=30, answer_margin=3, settle_margin=0, tag="w", marker_min=1500, coin=1_000_000, coins=8,
                 reorg_depth=3):
        self.chain = Chain()
        self.tag = tag
        self.born = self.chain.height
        self.net = Lightning(lambda: self.chain.height)
        self.keeper_key = Key(self.tag + "-keeper")
        self.K = Keeper(self.keeper_key, window, marker_min)
        ks = single_key_script(self.keeper_key.pub)
        coins = Coins(self.keeper_key, [self.chain.faucet(p2wsh(ks), coin) for _ in range(coins)])
        self.chain.mine(window)
        self.D = Driver(self.K, self.net.node("keeper"), self.chain.keepers_node(), coins, answer_margin, settle_margin,
                        reorg_depth)
        self.purse = Key(self.tag + "-purse")
        self.purse_script = single_key_script(self.purse.pub)
        self.bulletin = {}
        self.n = 0

    def close(self):
        self.chain.engine.p.stdin.close()
        self.chain.engine.p.wait(timeout=10)

    def look(self):
        with self.chain.look():
            self.D.step()

    def tick(self):
        seen = None
        while seen != self.chain.height:
            seen = self.chain.height
            self.net.on_block()
            self.look()

    def blocks(self, n=1):
        for _ in range(n):
            self.chain.mine(1)
            self.tick()

    def user(self, name):
        self.n += 1
        return Key(f"{self.tag}-{name}-{self.n}")

    def live_note(self, amount=50_000, own_software=False):
        key = self.user("user")
        s = sha256(b"release" + key.pub)
        n, sig, inv = self.D.deposit(key.pub, amount, sha256(s), f"note-{self.n}")
        p = self.net.node(f"wallet-{self.n}", own_software).pay(inv)
        assert p.state == SUCCEEDED and sha256(p.secret) == n.activate, p
        self.tick()
        assert self.K.recs[n.hash()].state == LIVE
        return n, sig, key, s, p.secret

    def give_the_keeper(self, sats, coins=1):
        ks = single_key_script(self.keeper_key.pub)
        for _ in range(coins):
            self.D.coins.add(self.chain.faucet(p2wsh(ks), sats))

    def demand(self, n, sig, tag_secret, marker_value=None, coin=None):
        coin = coin or self.chain.faucet(p2wsh(self.purse_script), 100_000)
        tx = build_demand(n, tag_secret, coin, self.purse, self.purse_script, p2wsh(self.purse_script),
                          marker_value=marker_value)
        assert self.chain.submit(tx).ok, "a demand was not accepted by the chain"
        self.bulletin[tx.txid] = (n, sig)
        return tx

    def take_back(self, n, user_key, demand_tx):
        import receipts
        usual, receipts.FEE = receipts.FEE, min(receipts.FEE, demand_tx.vout[0].value // 2)
        try:
            return self.chain.submit(build_default(n, user_key, (demand_tx.txid, 0, demand_tx.vout[0].value),
                                                   p2wsh(self.purse_script))).ok
        finally:
            receipts.FEE = usual

    def row(self, demand_tx):
        rows = [r for r in Watcher(self.chain, self.bulletin).scan(self.born) if r["demand_txid"] == demand_tx.txid]
        assert len(rows) == 1, rows
        return rows[0]

    def verdict(self, demand_tx):
        return self.row(demand_tx)["outcome"]

    def paid_to(self, n):
        return sum(value for _txid, _vout, value, _height in self.chain.outputs_to(n.pay_spk()))


def signed(key, verb, note, details):
    return key.sign_msg(request_message(verb, note.hash(), details))

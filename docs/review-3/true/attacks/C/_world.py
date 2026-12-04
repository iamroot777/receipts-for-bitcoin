"""Shared harness for the attack scripts: a copy of driver_tests.World, plus a chain that can reorganise.

ReorgChain mimics what node_chain.NodeChain._sync/_forget_after does after a reorg: blocks above the fork
point are dropped and every index is rebuilt from the blocks that stay. The driver sees it through the same
interface it uses for the plain model.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "proto"))

from btc import Key, p2wsh, sha256, single_key_script  # noqa: E402
from chain import Chain  # noqa: E402
from driver import Coins, Driver  # noqa: E402
from keeper import LIVE, Keeper  # noqa: E402
from lightning import SUCCEEDED, Lightning  # noqa: E402
from receipts import build_default, build_demand  # noqa: E402
from watcher import Watcher  # noqa: E402


class ReorgChain(Chain):
    def reorg_to(self, keep: int):
        dropped = [t for blk in self.blocks[keep + 1:] for t in blk]
        self.blocks = self.blocks[:keep + 1]
        self.utxo, self._spent_by, self._where, self._paid_to = {}, {}, {}, {}
        for h, blk in enumerate(self.blocks):
            for idx, tx in enumerate(blk):
                for n, i in enumerate(tx.vin):
                    self.utxo.pop((i.txid, i.vout), None)
                    self._spent_by[(i.txid, i.vout)] = (tx, n, h)
                self._where[tx.txid] = (h, idx)
                for v, o in enumerate(tx.vout):
                    self.utxo[(tx.txid, v)] = {"value": o.value, "spk": o.spk, "height": h}
                    self._paid_to.setdefault(o.spk, []).append((tx.txid, v, o.value, h))
        return dropped


class World:
    def __init__(self, window=30, answer_margin=2, settle_margin=0, tag="w", marker_min=1500, chain_cls=Chain,
                 n_coins=8, coin_value=1_000_000, min_note=1000):
        self.chain = chain_cls()
        self.net = Lightning(lambda: self.chain.height)
        self.keeper_key = Key(tag + "-keeper")
        self.K = Keeper(self.keeper_key, window, marker_min, min_note=min_note)
        ks = single_key_script(self.keeper_key.pub)
        coins = Coins(self.keeper_key, [self.chain.faucet(p2wsh(ks), coin_value) for _ in range(n_coins)])
        self.D = Driver(self.K, self.net.node("keeper"), self.chain, coins, answer_margin, settle_margin)
        self.purse = Key(tag + "-purse")
        self.purse_script = single_key_script(self.purse.pub)
        self.bulletin = {}
        self.n = 0

    def close(self):
        self.chain.engine.p.stdin.close()
        self.chain.engine.p.wait(timeout=10)

    def tick(self):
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
        key = self.user("user")
        s = sha256(b"release" + key.pub)
        n, sig, inv = self.D.deposit(key.pub, amount, sha256(s), f"note-{self.n}")
        p = self.net.node(f"wallet-{self.n}").pay(inv)
        assert p.state == SUCCEEDED and sha256(p.secret) == n.activate, p
        self.tick()
        assert self.K.recs[n.hash()].state == LIVE
        return n, sig, key, s, p.secret

    def purse_coin(self, value=100_000):
        return self.chain.faucet(p2wsh(self.purse_script), value)

    def demand_tx(self, n, tag_secret, coin, marker_value=None):
        return build_demand(n, tag_secret, coin, self.purse, self.purse_script, p2wsh(self.purse_script),
                            marker_value=marker_value)

    def demand(self, n, sig, tag_secret, marker_value=None):
        tx = self.demand_tx(n, tag_secret, self.purse_coin(), marker_value)
        assert self.chain.submit(tx).ok, "a demand was not accepted by the chain"
        self.bulletin[tx.txid] = (n, sig)
        return tx

    def take_back(self, n, user_key, demand_tx):
        tx = build_default(n, user_key, (demand_tx.txid, 0, demand_tx.vout[0].value), p2wsh(self.purse_script))
        return self.chain.submit(tx)

    def verdict(self, demand_tx):
        rows = [r for r in Watcher(self.chain, self.bulletin).scan() if r["demand_txid"] == demand_tx.txid]
        assert len(rows) == 1, rows
        return rows[0]["outcome"], rows[0]["detail"]

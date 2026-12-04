"""Shared set-up for the attack scripts: a copy of the World helper of proto/driver_tests.py (nothing in proto/ is changed)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))
from btc import Key, p2wsh, sha256, single_key_script
from chain import Chain
from driver import Coins, Driver, consent_message, invoice_details, request_message, spec_details
from keeper import DEAD, DORMANT, LIVE, ON_CHAIN, PAYING, REISSUED, Keeper, Refused
from lightning import FAILED, IN_FLIGHT, SUCCEEDED, Lightning, LightningError, Invoice
from receipts import (BAD_ANSWER, DEFAULT, OPEN, OVERDUE, PAID, PAID_EARLIER, SETTLED, VOID, build_default, build_demand,
                      invoice_text)
from watcher import Watcher


class World:
    def __init__(self, window=30, answer_margin=2, settle_margin=0, tag="w", marker_min=1500, coin=1_000_000, coins=8,
                 reorg_depth=3):
        self.chain = Chain()
        self.net = Lightning(lambda: self.chain.height)
        self.keeper_key = Key(tag + "-keeper")
        self.K = Keeper(self.keeper_key, window, marker_min)
        ks = single_key_script(self.keeper_key.pub)
        coins = Coins(self.keeper_key, [self.chain.faucet(p2wsh(ks), coin) for _ in range(coins)])
        self.chain.mine(window)
        self.D = Driver(self.K, self.net.node("keeper"), self.chain, coins, answer_margin, settle_margin, reorg_depth)
        self.purse = Key(tag + "-purse")
        self.purse_script = single_key_script(self.purse.pub)
        self.bulletin = {}
        self.n = 0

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

    def live_note(self, amount=50_000, own_software=False):
        key = self.user("user")
        s = sha256(b"release" + key.pub)
        n, sig, inv = self.D.deposit(key.pub, amount, sha256(s), f"note-{self.n}")
        p = self.net.node(f"wallet-{self.n}", own_software).pay(inv)
        assert p.state == SUCCEEDED and sha256(p.secret) == n.activate, p
        self.tick()
        assert self.K.recs[n.hash()].state == LIVE
        return n, sig, key, s, p.secret

    def demand(self, n, sig, tag_secret, marker_value=None, coin=None):
        coin = coin or self.chain.faucet(p2wsh(self.purse_script), 100_000)
        tx = build_demand(n, tag_secret, coin, self.purse, self.purse_script, p2wsh(self.purse_script), marker_value=marker_value)
        assert self.chain.submit(tx).ok, "a demand was not accepted by the chain"
        self.bulletin[tx.txid] = (n, sig)
        return tx

    def take_back(self, n, user_key, demand_tx):
        tx = build_default(n, user_key, (demand_tx.txid, 0, demand_tx.vout[0].value), p2wsh(self.purse_script))
        return self.chain.submit(tx).ok

    def verdict(self, demand_tx):
        rows = [r for r in Watcher(self.chain, self.bulletin).scan() if r["demand_txid"] == demand_tx.txid]
        assert len(rows) == 1, rows
        return rows[0]["outcome"]

    def close(self):
        self.chain.engine.p.stdin.close()
        self.chain.engine.p.wait(timeout=10)


def signed(key, verb, note, details):
    return key.sign_msg(request_message(verb, note.hash(), details))

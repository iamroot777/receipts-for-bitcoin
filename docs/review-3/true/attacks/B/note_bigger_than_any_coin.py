"""A note larger than the keeper's largest single coin, on a keeper that holds far more in total.

driver.py pays a note on the chain from one coin (Coins.pop: the largest). When that coin is
smaller than the note, the paying transaction gets a change output below zero. Nothing checks
for that. What do the books say afterwards, and what does the watcher say about the next demand?

Played: an honest user who deposits 2,000,000 sats over Lightning with a keeper that holds
8 coins of 1,000,000 on the chain, then (a) asks for an on-chain withdrawal, or (b) just demands.

    cd attacks && python3 note_bigger_than_any_coin.py
"""
import os
import sys
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))

from btc import Key, p2wsh, sha256, single_key_script  # noqa: E402
from chain import Chain  # noqa: E402
from driver import Coins, Driver, request_message  # noqa: E402
from keeper import Keeper  # noqa: E402
from lightning import SUCCEEDED, Lightning  # noqa: E402
from receipts import build_default, build_demand  # noqa: E402
from watcher import Watcher  # noqa: E402

WINDOW = 12
NOTE = 2_000_000


class World:
    """The same set-up as driver_tests.World: one keeper, its driver, a chain, a Lightning stand-in."""

    def __init__(self, tag):
        self.chain = Chain()
        self.net = Lightning(lambda: self.chain.height)
        self.kk = Key(tag + "-keeper")
        self.K = Keeper(self.kk, WINDOW, 1500)
        ks = single_key_script(self.kk.pub)
        self.coins = Coins(self.kk, [self.chain.faucet(p2wsh(ks), 1_000_000) for _ in range(8)])
        self.D = Driver(self.K, self.net.node("keeper"), self.chain, self.coins, 2, 0)
        self.purse = Key(tag + "-purse")
        self.ps = single_key_script(self.purse.pub)
        self.bulletin = {}

    def tick(self):
        seen = None
        while seen != self.chain.height:
            seen = self.chain.height
            self.net.on_block()
            self.D.step()

    def live_note(self, amount):
        user = Key("big-user")
        s = sha256(b"big release")
        n, sig, inv = self.D.deposit(user.pub, amount, sha256(s), "big note")
        p = self.net.node("user-wallet").pay(inv)
        assert p.state == SUCCEEDED
        self.tick()
        return n, sig, user, s, p.secret

    def demand(self, n, sig, k):
        tx = build_demand(n, k, self.chain.faucet(p2wsh(self.ps), 100_000), self.purse, self.ps, p2wsh(self.ps))
        assert self.chain.submit(tx).ok
        self.bulletin[tx.txid] = (n, sig)
        return tx

    def verdict(self, d):
        return [r for r in Watcher(self.chain, self.bulletin).scan() if r["demand_txid"] == d.txid][0]

    def close(self):
        self.chain.engine.p.stdin.close()


def case(asks_on_chain_first):
    W = World("big-a" if asks_on_chain_first else "big-b")
    total = sum(c[2] for c in W.coins.coins)
    n, sig, user, s, k = W.live_note(NOTE)
    print(f"  keeper holds {len(W.coins.coins)} coins, {total} sats on the chain; the note is for {n.amount}")
    if asks_on_chain_first:
        try:
            W.D.withdraw_on_chain(n.hash(), user.sign_msg(request_message("withdraw on chain", n.hash(), [])))
            print("  withdraw_on_chain: returned normally")
        except Exception as e:
            print(f"  withdraw_on_chain raised {type(e).__name__}: {e}")
        r = W.K.recs[n.hash()]
        print(f"  books now: state={r.state!r} payout_at={r.payout_at}; audit={W.K.audit()}; coins left {len(W.coins.coins)}")
    d = W.demand(n, sig, k)
    crashes, plans = 0, set()
    for _ in range(WINDOW):
        try:
            W.tick()
        except Exception as e:
            crashes += 1
            last = f"{type(e).__name__}: {e}"
            where = traceback.extract_tb(e.__traceback__)[-1]
        plans.add(W.K.plan_answer(n.hash(), k, W.chain, d)[0])
        if W.chain.spender(d.txid, 0) is not None:
            break
        W.chain.mine(1)
    if crashes:
        print(f"  the keeper's step raised {crashes} time(s): {last} (in {where.name}, {os.path.basename(where.filename)})")
    r = W.K.recs[n.hash()]
    print(f"  books during the window: plans {sorted(plans)}; state={r.state!r} payout_at={r.payout_at}; audit={W.K.audit()}")
    took = W.chain.submit(build_default(n, user, (d.txid, 0, d.vout[0].value), p2wsh(W.ps))).ok
    v = W.verdict(d)
    print(f"  user's take-back accepted: {took}; watcher: {v['outcome']} -- {v['detail']}")
    W.close()


if __name__ == "__main__":
    print("--- (a) the user asks for an on-chain withdrawal, then demands")
    case(True)
    print("--- (b) the user only demands")
    case(False)

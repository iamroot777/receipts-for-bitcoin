import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "proto"))
from btc import *
from chain import Chain
from keeper import Keeper, Refused
from receipts import *
from proof import *
from wallet import *
from watcher import Watcher

WINDOW, MARKER_MIN = 6, 1500
KEEPER_KEY = Key("keeper")

class Env:
    def __init__(self):
        self.chain = Chain()
        self.K = Keeper(KEEPER_KEY, WINDOW, MARKER_MIN)
        self.coins = Key("coins")
        self.cs = single_key_script(self.coins.pub)
        self.kcs = single_key_script(KEEPER_KEY.pub)
        self.bulletin = {}
    def coin(self, v=1_000_000):
        return self.chain.faucet(p2wsh(self.cs), v)
    def kcoin(self, v=1_000_000):
        return self.chain.faucet(p2wsh(self.kcs), v)
    def deposit(self, user, amount, rel, label="n"):
        n, sig = self.K.new_deposit(user.pub, amount, rel, label)
        self.K.deposit_collected(n.hash())
        return n, sig, self.K.deposit_secret(n.hash())
    def demand(self, n, sig, secret):
        d = build_demand(n, secret, self.coin(), self.coins, self.cs, p2wsh(self.cs))
        r = self.chain.submit(d); assert r.ok, r
        self.bulletin[d.txid] = (n, sig)
        return d
    def watcher(self):
        return Watcher(self.chain, self.bulletin)
    def verdict(self, d):
        return self.watcher().judge(d, self.chain.get_tx(d.txid)[1])

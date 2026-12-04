"""Shared harness for the attacks: a World like driver_tests.World, plus the TRANSFER.md v3 proposal patched in.

The proposal is NOT built. Here it is written as the smallest patch that does what TRANSFER.md says:
  - InternalDriver.request_internal_pay: drop the invoice on the node FIRST (as the text orders), then ask the books.
  - Keeper.reissue accepts payout == activate of a dormant deposit of this keeper (rule K5 opened for that case).
  - Keeper.open_deposit_secret: opens k only if the pay note is LIVE, the deposit is DORMANT, amounts equal.
"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "proto"))
from btc import Key, p2wsh, sha256, single_key_script
from chain import Chain
from driver import Coins, Driver, request_message, spec_details
from keeper import DEAD, DORMANT, LIVE, ON_CHAIN, PAYING, REISSUED, Keeper, Refused
from lightning import Lightning, SUCCEEDED
from receipts import build_demand
from watcher import Watcher


class World:
    def __init__(self, window=30, marker_min=1500, coin=1_000_000, ncoins=8, tag="a"):
        self.chain = Chain()
        self.net = Lightning(lambda: self.chain.height)
        self.kk = Key(tag + "-keeper")
        self.K = Keeper(self.kk, window, marker_min)
        ks = single_key_script(self.kk.pub)
        coins = Coins(self.kk, [self.chain.faucet(p2wsh(ks), coin) for _ in range(ncoins)])
        self.D = Driver(self.K, self.net.node("keeper"), self.chain, coins)
        self.purse = Key(tag + "-purse"); self.ps = single_key_script(self.purse.pub)
        self.bulletin = {}; self.n = 0

    def user(self, name):
        self.n += 1
        return Key(f"{name}-{self.n}")

    def tick(self):
        seen = None
        while seen != self.chain.height:
            seen = self.chain.height
            self.net.on_block(); self.D.step()

    def blocks(self, n=1):
        for _ in range(n):
            self.chain.mine(1); self.tick()

    def live_note(self, amount=50_000):
        key = self.user("user"); s = sha256(b"release" + key.pub)
        n, sig, inv = self.D.deposit(key.pub, amount, sha256(s), f"note-{self.n}")
        p = self.net.node(f"wallet-{self.n}").pay(inv)
        assert p.state == SUCCEEDED
        self.tick()
        return n, sig, key, s, p.secret

    def demand(self, n, sig, tag_secret):
        coin = self.chain.faucet(p2wsh(self.ps), 100_000)
        tx = build_demand(n, tag_secret, coin, self.purse, self.ps, p2wsh(self.ps))
        assert self.chain.submit(tx).ok
        self.bulletin[tx.txid] = (n, sig)
        return tx

    def verdict(self, d):
        rows = [r for r in Watcher(self.chain, self.bulletin).scan() if r["demand_txid"] == d.txid]
        return rows[0]["outcome"] if rows else None


def signed(key, verb, note, details):
    return key.sign_msg(request_message(verb, note.hash(), details))


# ---------------- the proposal, as a patch

def request_internal_pay(W, note_hash, spec, sig, *, books_first=False):
    """TRANSFER.md: 'Before the books hear of a note that names an invoice of the keeper's own, the keeper's
    Lightning node is told to drop that invoice ... If the node has already taken a payment for it, or holds
    one, the request is refused.'  Then the books are asked (reissue)."""
    D, K, node = W.D, W.K, W.D.node
    D._asked_by_owner("reissue", note_hash, spec_details, [spec], sig)   # D6 as it is today
    h = spec["payout"]
    if h in D.deposits:
        if h in node.settled or node.held(h):
            raise Refused("node already took or holds a payment for that invoice")
        node.invoices.pop(h, None); node.known.pop(h, None)              # 'drop that invoice'
    # exemption of K5 for the one case, then the ordinary reissue
    B = D.deposits.get(h)
    if B is not None:  # the books' own conditions for the exemption (same amount, still asleep) -- checked AFTER the drop
        rb = K._rec(B)
        if rb.state != DORMANT or rb.note.amount != spec["amount"]:
            raise Refused("books: not the same amount / not asleep")
    K.used.discard(h)
    try:
        return K.reissue(note_hash, [spec])
    finally:
        K.used.add(h)


def open_k(K, p_hash, b_hash):
    """TRANSFER.md: open the deposit's secret only while the pay note is live, B asleep, same amount."""
    P, B = K._rec(p_hash), K._rec(b_hash)
    if P.state != LIVE or B.state != DORMANT or B.note.activate != P.note.payout or B.note.amount != P.note.amount:
        raise Refused("proposal's precondition not met")
    K.learn(B.my_secret)
    return B.my_secret

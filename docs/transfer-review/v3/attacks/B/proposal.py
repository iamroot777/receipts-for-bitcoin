"""proposal.py: the third version of docs/TRANSFER.md, built only as far as an attack needs it.

Nothing in proto/ is changed. This file subclasses the books and the software and adds exactly what
the proposal says:

  books, one rule:   a note may name an invoice of the keeper's own as its `payout`. When the note is
                     signed AND when the secret is opened: the invoice belongs to a deposit note of this
                     keeper that is still asleep and has not ended; the two notes are for the same amount;
                     no other note names that invoice. The keeper opens the deposit's secret only while
                     the pay note is live: awake, not turned into new notes, no payment of it under way
                     over Lightning or on the chain. Opening the secret is the payment.
  software, one rule: before the books hear of a note that names an invoice of the keeper's own, the
                     keeper's node is told to drop that invoice. If the node has already taken a payment
                     for it, or holds one, the request is refused.

Where the proposal says nothing, the choice made here is the one most favourable to the proposal, and
is said in a comment.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "proto"))

from btc import Key, p2wsh, sha256, single_key_script  # noqa: E402
from chain import Chain  # noqa: E402
from driver import Coins, Driver, invoice_details, invoice_problem, request_message, spec_details  # noqa: E402
from keeper import DEAD, DORMANT, LIVE, ON_CHAIN, PAYING, REISSUED, Keeper, Refused  # noqa: E402
from lightning import SUCCEEDED, Lightning  # noqa: E402
from receipts import build_default, build_demand  # noqa: E402
from watcher import Watcher  # noqa: E402


class TKeeper(Keeper):
    """The books with the proposal's one rule."""

    def own_deposit(self, h):
        """The record of this keeper's deposit note whose `activate` is h, or None."""
        for nh, r in self.recs.items():
            if r.my_secret is not None and r.note.activate == h:
                return nh, r
        return None

    def _namers(self, h):
        return [nh for nh, r in self.recs.items() if r.note.payout == h]

    def _deposit_ok(self, h, amount):
        """The three conditions on the invoice. Raises Refused if one fails."""
        got = self.own_deposit(h)
        if got is None:
            raise Refused("not an invoice of a deposit note of mine")
        dh, d = got
        if d.state != DORMANT or any(s in self.secrets for s in d.note.settle_hashes()):
            raise Refused("the deposit note is not asleep, or it has ended (transfer rule)")
        if d.note.amount != amount:
            raise Refused("the pay note and the deposit note are not for the same amount (transfer rule)")
        return dh, d

    def reissue(self, parent_hash, specs):
        own = [s["payout"] for s in specs if isinstance(s, dict) and isinstance(s.get("payout"), bytes)
               and self.own_deposit(s["payout"]) is not None]
        if not own:
            return super().reissue(parent_hash, specs)
        # Rule K5 stays for every other hash and every other role: the exemption is for a payout only.
        for s in specs:
            if s.get("release") in own:
                raise Refused("an invoice of my own may be named only as a payout (rule K5)")
        for h in own:
            spec = next(s for s in specs if s.get("payout") == h)
            self._deposit_ok(h, spec["amount"])
            if self._namers(h):
                raise Refused("another note already names that invoice (transfer rule)")
        for h in own:
            self.used.discard(h)  # let K5 pass for this one hash, as a payout; reissue claims it again
        try:
            return super().reissue(parent_hash, specs)
        except BaseException:
            for h in own:
                self.used.add(h)
            raise

    def open_transfer(self, pay_hash):
        """The payment: open the deposit's secret, while the pay note is live. Returns the secret."""
        p = self._rec(pay_hash)
        if p.note.payout is None or self.own_deposit(p.note.payout) is None:
            raise Refused("this pay note names no invoice of mine")
        if p.state != LIVE or self._parent_collected(p):
            raise Refused(f"the pay note is {p.state}, not live (transfer rule)")
        dh, d = self._deposit_ok(p.note.payout, p.note.amount)
        if self._namers(p.note.payout) != [pay_hash]:
            raise Refused("another note names that invoice (transfer rule)")
        self.learn(d.my_secret)
        return d.my_secret

    def audit(self):
        """Keeper.audit, less the one line the proposal makes untrue: a deposit's `activate` named as one payout."""
        bad = super().audit()
        claimed = {}
        for h, r in self.recs.items():
            n = r.note
            for own in n.settle_hashes() + ([n.activate] if n.parent is None else []):
                claimed.setdefault(own, []).append((h, own == n.activate, own == n.payout))
        dup = [lst for lst in claimed.values() if len(lst) > 1]
        allowed = all(len(lst) == 2 and sum(a for _, a, _ in lst) == 1 and sum(p for _, _, p in lst) == 1 for lst in dup)
        if dup and allowed:
            bad = [b for b in bad if b != "one hash is used by more than one note (rule K5)"]
        return bad


class TDriver(Driver):
    """The software with the proposal's one rule."""

    def drop_invoice(self, h):
        """Tell the node to drop the invoice. Refused if it has taken or holds a payment for it."""
        if h in self.node.settled or self.node.held(h):
            raise Refused("the node has already taken, or holds, a payment for that invoice (transfer rule)")
        self.node.invoices.pop(h, None)

    def reissue(self, note_hash, specs, sig):
        self._asked_by_owner("reissue", note_hash, spec_details, specs, sig)  # D6 first: most favourable order
        for s in specs:
            h = s.get("payout") if isinstance(s, dict) else None
            if isinstance(h, bytes) and self.K.own_deposit(h) is not None:
                self.drop_invoice(h)  # "before the books hear of a note that names an invoice of the keeper's own"
        return self.K.reissue(note_hash, specs)

    def pay(self, note_hash, inv, sig):
        bad = invoice_problem(inv)
        if bad:
            raise Refused(f"{bad} (rule K11)")
        if self.K.own_deposit(inv.payment_hash) is None:
            return super().pay(note_hash, inv, sig)
        self._asked_by_owner("pay", note_hash, invoice_details, inv, sig)
        n = self.K.recs[note_hash].note
        self._fits("pay", note_hash, n, inv)  # D2, D3, D5 as for any invoice
        return self.K.open_transfer(note_hash)


class World:
    """driver_tests.World, with the proposal's books and software."""

    def __init__(self, window=30, answer_margin=2, settle_margin=0, tag="t", marker_min=1500, coin=1_000_000, coins=8):
        self.chain = Chain()
        self.net = Lightning(lambda: self.chain.height)
        self.keeper_key = Key(tag + "-keeper")
        self.K = TKeeper(self.keeper_key, window, marker_min)
        ks = single_key_script(self.keeper_key.pub)
        coins = Coins(self.keeper_key, [self.chain.faucet(p2wsh(ks), coin) for _ in range(coins)])
        self.D = TDriver(self.K, self.net.node("keeper"), self.chain, coins, answer_margin, settle_margin)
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

    def live_note(self, amount=50_000, name="user"):
        key = self.user(name)
        s = sha256(b"release" + key.pub)
        n, sig, inv = self.D.deposit(key.pub, amount, sha256(s), f"{name}-{self.n}")
        p = self.net.node(f"wallet-{self.n}").pay(inv)
        assert p.state == SUCCEEDED
        self.tick()
        assert self.K.recs[n.hash()].state == LIVE
        return n, sig, key, s, p.secret

    def purse_coin(self, sats=100_000):
        return self.chain.faucet(p2wsh(self.purse_script), sats)

    def demand_tx(self, n, tag_secret, coin):
        return build_demand(n, tag_secret, coin, self.purse, self.purse_script, p2wsh(self.purse_script))

    def demand(self, n, sig, tag_secret, coin=None):
        tx = self.demand_tx(n, tag_secret, coin or self.purse_coin())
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

    def paid_to(self, n):
        """Sats confirmed to a note's address."""
        return sum(v for _t, _o, v, _h in self.chain.outputs_to(n.pay_spk()))


def signed(key, verb, note, details):
    return key.sign_msg(request_message(verb, note.hash(), details))


def transfer_setup(W, amount=20_000):
    """Steps 1 to 3 of the proposal. Returns a dict of everything."""
    a_note, a_sig, a_key, a_rel, a_k = W.live_note(50_000, "alice")
    bob = W.user("bob")
    b_rel_secret = sha256(b"bob release" + bob.pub)
    d_note, d_sig, inv = W.D.deposit(bob.pub, amount, sha256(b_rel_secret), "bob-deposit")
    p_rel, c_rel = sha256(b"alice pay release"), sha256(b"alice change release")
    specs = [{"user": a_key.pub, "amount": amount, "release": sha256(p_rel), "payout": inv.payment_hash, "label": "pay"},
             {"user": a_key.pub, "amount": 50_000 - amount, "release": sha256(c_rel), "label": "change"}]
    (p_note, p_sig), (c_note, c_sig) = W.D.reissue(a_note.hash(), specs, signed(a_key, "reissue", a_note, spec_details(specs)))
    return dict(a_note=a_note, a_sig=a_sig, a_key=a_key, a_rel=a_rel, a_k=a_k, bob=bob, b_rel_secret=b_rel_secret,
                d_note=d_note, d_sig=d_sig, inv=inv, p_note=p_note, p_sig=p_sig, p_rel=p_rel, c_note=c_note,
                c_sig=c_sig, c_rel=c_rel)


if __name__ == "__main__":
    # The happy path, so that the model is known to do what the proposal says before it is attacked.
    W = World()
    t = transfer_setup(W)
    assert t["inv"].payment_hash not in W.D.node.invoices, "the software dropped the invoice"
    W.D.tell(t["a_rel"])
    assert W.K.recs[t["p_note"].hash()].state == LIVE
    k = W.D.pay(t["p_note"].hash(), t["inv"], signed(t["a_key"], "pay", t["p_note"], invoice_details(t["inv"])))
    assert W.K.recs[t["p_note"].hash()].state == DEAD and W.K.recs[t["d_note"].hash()].state == LIVE
    assert W.D.activation_secret(t["d_note"].hash()) == k and W.K.audit() == []
    d = W.demand(t["d_note"], t["d_sig"], k)
    W.tick()
    pd = W.demand(t["p_note"], t["p_sig"], t["a_rel"])
    W.tick()
    print("happy path: Bob's demand", W.verdict(d), "| Alice's pay-note demand", W.verdict(pd), "| audit", W.K.audit())
    # The guards the proposal lists, each tried once.
    W2 = World(tag="g")
    t2 = transfer_setup(W2)
    try:
        W2.D.pay(t2["p_note"].hash(), t2["inv"], signed(t2["a_key"], "pay", t2["p_note"], invoice_details(t2["inv"])))
        print("FAIL: opened while the pay note was asleep")
    except Refused as e:
        print("pay note asleep: refused:", e)
    W2.close()
    W.close()

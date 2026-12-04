"""pworld.py: my own short version of the software in docs/PAYOUT.md, on top of proto/ (not changed).

Nothing in proto/ is modified: PD subclasses Driver and overrides what the proposal changes.
Choices where the text of PAYOUT.md leaves room are switches: see PD.__init__.
"""
import os
import sys

PROTO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto")
sys.path.insert(0, PROTO)
with open(os.path.join(PROTO, "driver_tests.py"), encoding="utf-8") as f:
    head = f.read().split("# ------------------------------------------------------------------ the rules of the driver")[0]
exec(compile(head, "the head of driver_tests.py", "exec"), globals())

from btc import Tx, TxIn, TxOut, sign_input  # noqa: E402
from driver import Coins, Driver, MaybeSent  # noqa: E402,F401
from receipts import FEE, answer_with_ref, check_demand, pay_note, _sign_plain  # noqa: E402
from keeper import ON_CHAIN  # noqa: E402

DUST = 330
ALLOW = 1000  # "a small allowance for its answer"


class PCoins(Coins):
    """The keeper's coins. `safe` holds outputs of keeper transactions that spent only safe or buried coins."""

    def __init__(self, key, coins):
        super().__init__(key, coins)
        self.safe = set()

    def take(self, need, one=False, deep=lambda c: True, note=None):
        ready = [c for c in self.coins if deep(c) or c[:2] in self.safe]
        if not ready:
            raise Refused("no coin of the keeper's is buried, or the change of such a payment")
        fits = sorted((c for c in ready if c[2] >= need), key=lambda c: c[2])
        chosen = fits[:1]
        if not chosen and one:
            raise Refused("no one coin large enough")
        if not chosen:
            for c in sorted(ready, key=lambda c: -c[2]):
                chosen.append(c)
                if sum(x[2] for x in chosen) >= need:
                    break
            if sum(x[2] for x in chosen) < need:
                raise Refused("the keeper's coins do not cover this payment")
        for c in chosen:
            self.coins.remove(c)
        return chosen


class PD(Driver):
    def __init__(self, *a, count_paid_demands=True, **k):
        self.count_paid_demands = count_paid_demands  # does a demand whose payment is signed still need cover?
        super().__init__(*a, **k)
        self.min_window = 3 * self.reorg_depth + 4

    def longest_wait_for(self, window):
        return window - self.answer_margin - self.settle_margin - 3 * self.reorg_depth

    # ---------------- coins
    def _safe(self, coin):
        return self._deep(coin) or coin[:2] in self.coins.safe

    def spendable(self):
        return sum(c[2] for c in self.coins.coins if self._safe(c))

    def needs(self, skip=None, demands=True):
        total, seen = 0, set()
        notes = set(self.flights)
        if demands:
            for note, _tag, tx in self.demands.values():
                if self.chain.get_tx(tx.txid) is None or self.chain.spender(tx.txid, 0) is not None:
                    continue
                if check_demand(self.K.recs[note].note, self.K.recs[note].sig, tx, self.K.chain_id) is not None:
                    continue
                if not self.count_paid_demands and self.K.recs[note].state == ON_CHAIN:
                    continue
                notes.add(note)
        for note in notes:
            if note != skip:
                total += self.K.recs[note].note.amount + FEE + ALLOW
        return total

    def _cover_ok(self, note_hash, amount, demands=True):
        self._read_new_blocks()
        return self.spendable() - (amount + FEE) >= self.needs(skip=note_hash, demands=demands)

    # ---------------- the payment
    def _pay_on_chain(self, note_hash):
        """Sign one transaction of the keeper's own that pays the note. 'Signed is sent'."""
        n = self.K.recs[note_hash].note
        coins = self.coins.take(n.amount + FEE + DUST, False, self._safe)
        tx = pay_note(n, coins[0], self.coins.key, self.coins.script, self.coins.spk, more=tuple(coins[1:]))
        self.coins.spend(coins)
        change = (tx.txid, 1, tx.vout[1].value)
        self.coins.add(change)
        self.coins.safe.add(change[:2])
        self.K.record_on_chain_payment(note_hash, tx.txid, 0)
        self.sent[tx.txid] = (tx, note_hash, self.chain.height)
        self.payouts.setdefault(note_hash, {})[tx.txid] = tx
        self._hand_over(tx)  # what the chain says changes nothing
        self.log.append(f"signed a payment of note {n.label!r}: {tx.txid[:8]}")
        return tx

    def withdraw_on_chain(self, note_hash, sig):
        self._asked_by_owner("withdraw on chain", note_hash,
                             lambda _: [h.hex() for h in self.K.recs[note_hash].children], (), sig)
        n = self.K.recs[note_hash].note
        self._read_new_blocks()
        if not self._cover_ok(note_hash, n.amount):
            raise Refused("a request leaves what demands and payments under way need (rule 4)")
        self.K.begin_on_chain_payout(note_hash)
        try:
            tx = self._pay_on_chain(note_hash)
        except BaseException:
            self.K.on_chain_payout_abandoned(note_hash)
            raise
        return tx.txid

    def _pay(self, verb, note_hash, inv, sig):
        from driver import invoice_problem
        bad = invoice_problem(inv)
        if bad:
            raise Refused(f"{bad} (rule K11)")
        self._asked_by_owner(verb, note_hash, invoice_details, inv, sig)
        n = self.K.recs[note_hash].note
        self._fits(verb, note_hash, n, inv)
        if self.spendable() < self.needs(skip=note_hash) + n.amount + FEE + ALLOW:
            raise Refused("a payment over Lightning would leave what others need (rule 4)")
        payment_hash = self.K.begin_withdrawal(note_hash) if verb == "withdraw" else self.K.begin_payment(note_hash)
        try:
            self.K.pay_guard(payment_hash)
        except BaseException:
            self.K.payment_failed(note_hash)
            raise
        self.flights[note_hash] = inv.payment_hash
        try:
            self.node.pay(inv, amount=self._amount(n, inv), longest_wait=self.longest_wait_for(n.window))
        except Exception as why:
            self._look_at_payments()
            raise Refused(f"the payment could not be started: {type(why).__name__}: {why}") from None
        self._look_at_payments()

    def _release_backing(self):
        pass

    # ---------------- each block
    def _look_at_sent(self):
        def in_chain(tx):
            return self.chain.get_tx(tx.txid) is not None
        recent = self.chain.height - 2 * self.K.window
        self.sent = {t: s for t, s in self.sent.items() if s[2] >= recent or not in_chain(s[0])}
        for txid, (tx, note_hash, _h) in list(self.sent.items()):
            if in_chain(tx):
                continue
            if self.chain.submit(tx).ok:
                self.sent[txid] = (tx, note_hash, self.chain.height)
            elif note_hash is None:
                del self.sent[txid]

    def plan(self, note_hash, tag, demand):
        """plan_answer of the proposal: point only at a buried payment, the keeper's or anybody's."""
        K = self.K
        rec = K.recs.get(note_hash)
        n = rec.note
        R = self.reorg_depth
        if not K._is_secret(tag) or sha256(tag) != n.activate:
            return ("ignore", "tag")
        K.learn(tag)
        bad = check_demand(n, rec.sig, demand, K.chain_id)
        if bad:
            return ("ignore", bad)
        for h in n.settle_hashes():
            if h in K.secrets:
                return ("secret", K.secrets[h])
        deep = lambda h: self.chain.height - h >= R
        paid = [(t, v, h) for t, v, val, h in self.chain.outputs_to(n.pay_spk()) if val >= n.amount and v <= 255]
        buried = [(t, v) for t, v, h in paid if deep(h)]
        if buried:
            return ("ref", *buried[0])
        if rec.state == ON_CHAIN:
            return ("wait", "my payment is not buried")
        parent = K.recs.get(n.parent)
        void = [(t, v, h) for spk, vmin in n.voids for t, v, val, h in self.chain.outputs_to(spk)
                if val >= vmin and v <= 255]
        buried = [(t, v) for t, v, h in void if deep(h)]
        if buried:
            return ("ref", *buried[0])
        if K._parent_collected(rec):
            return ("wait", "parent payment not buried")
        if rec.state == PAYING:
            return ("wait", "lightning")
        if rec.state not in (LIVE, REISSUED):
            return ("wait", rec.state)
        K.begin_on_chain_payout(note_hash)
        return ("pay",)

    def _answer(self, marker):
        note_hash, tag, demand = self.demands[marker]
        if self.chain.get_tx(marker[0]) is None or self.chain.spender(*marker) is not None:
            del self.demands[marker]
            return
        n = self.K.recs[note_hash].note
        plan = self.plan(note_hash, tag, demand)
        coin = (marker[0], marker[1], demand.vout[0].value)
        key, script, spk = self.coins.key, self.coins.script, self.coins.spk
        if plan[0] == "ignore":
            del self.demands[marker]
            return
        if plan[0] == "wait":
            return
        if plan[0] == "pay":
            # a payment for a demand leaves what the payments over Lightning under way need
            if self.spendable() - (n.amount + FEE) < self.needs(skip=note_hash, demands=False):
                self.K.on_chain_payout_abandoned(note_hash)
                self.log.append(f"a demand on {n.label!r} waits: it would leave what lightning payments need")
                return
            try:
                self._pay_on_chain(note_hash)
            except Refused as why:
                self.K.on_chain_payout_abandoned(note_hash)
                self.log.append(f"could not pay a demand on note {n.label!r}: {why}")
            return  # the answer comes when the payment is buried
        # secret or pointer
        short = FEE + DUST - coin[2]
        extra = []
        if short > 0:
            cut_need = short
            coins = self.coins.take(cut_need + FEE + DUST, False, self._safe)
            total = sum(c[2] for c in coins)
            c0 = Tx(vin=[TxIn(c[0], c[1]) for c in coins],
                    vout=[TxOut(short, spk), TxOut(total - short - FEE, spk)])
            for i, c in enumerate(coins):
                _sign_plain(c0, i, key, script, c[2])
            self.coins.spend(coins)
            s, ch = (c0.txid, 0, short), (c0.txid, 1, c0.vout[1].value)
            self.coins.add(ch)
            self.coins.safe.add(ch[:2])
            self.sent[c0.txid] = (c0, None, self.chain.height)
            self._hand_over(c0)
            extra = [s]
            self.coins.spend([s])  # one spend of each coin
        from receipts import answer_with_secret
        first, more = (extra[0], tuple(extra[1:])) if extra else (None, ())
        if plan[0] == "secret":
            tx = answer_with_secret(n, key, coin, plan[1], spk, first, script, more)
        else:
            tx = answer_with_ref(n, key, coin, plan[1], plan[2], spk, first, script, more)
        res = self._hand_over(tx)
        self.sent[tx.txid] = (tx, None, self.chain.height)
        self.log.append(f"answered a demand on note {n.label!r}: {plan[0]}")
        del self.demands[marker]


def pworld(window=30, answer_margin=3, settle_margin=0, reorg_depth=3, **kw):
    cpd = kw.pop("count_paid_demands", True)
    W = World(window=window, answer_margin=answer_margin, settle_margin=settle_margin, reorg_depth=reorg_depth,
              **kw)
    old = W.D
    coins = PCoins(old.coins.key, list(old.coins.coins))
    W.D = PD(W.K, W.net.node("keeper"), W.chain, coins, answer_margin, settle_margin, reorg_depth,
             count_paid_demands=cpd)
    return W

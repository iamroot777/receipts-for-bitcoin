"""payout.py: a short version of the software that docs/PAYOUT.md proposes, written by a reviewer in order to attack it.

Nothing in proto/ is changed. This file loads the test world of proto/driver_tests.py (everything above its first
test, as docs/payout-review/found/world.py does) and puts two classes in front of it:

  Keeper2   the books, with rule K7 as the proposal changes it: a pointer names only a payment that is buried,
            the keeper's own or anybody's. While the keeper's own payment is not buried, the demand waits.
  Driver2   the keeper's software as the proposal describes it:
            1. a note is paid by one transaction of the keeper's own, which spends no marker. Signed is sent.
               Whenever it is not in the chain it is handed over again. The books never go back.
            2. the answer is a second transaction, a secret or a pointer at a buried payment.
            3. the keeper spends buried coins, and coins made by a payment (or a cut) of its own. What an answer
               leaves is spent only once it is buried. A small marker gets a small coin, cut off by a transaction
               of the keeper's own.
            4. no payment over Lightning starts, and no note is paid on the chain on request, unless what the keeper
               could spend still covers every note with a payment over Lightning under way or a demand running. A
               payment for a demand leaves what the notes with a payment over Lightning under way need.
            5. a payment over Lightning may stay locked window - 3 - settle_margin - 3R blocks, and the software
               does not start with a window under 3R + 4.

Where the proposal does not say what to do, this file had to choose. Each choice is marked CHOICE.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROTO = os.path.normpath(os.path.join(HERE, "..", "proto"))
sys.path.insert(0, PROTO)
with open(os.path.join(PROTO, "driver_tests.py"), encoding="utf-8") as f:
    SOURCE = f.read()
HEAD = SOURCE.split("# ------------------------------------------------------------------ the rules of the driver")[0]
exec(compile(HEAD, "the head of driver_tests.py", "exec"), globals())  # World, signed, raises, and their imports

from btc import Tx, TxIn, TxOut  # noqa: E402
from driver import DUST, invoice_problem  # noqa: E402
from receipts import (FEE, MAX_POINTER_VOUT, _sign_plain, answer_with_ref, answer_with_secret, check_demand,  # noqa: E402
                      pay_note)


class Keeper2(Keeper):
    """The books, with rule K7 as docs/PAYOUT.md has it. Nothing else is changed."""

    def plan_answer(self, note_hash, activation_secret, chain, demand_tx, buried=0):
        rec = self.recs.get(note_hash)
        if rec is None:
            return ("ignore", "not a note I signed")
        n = rec.note
        if not self._is_secret(activation_secret) or sha256(activation_secret) != n.activate:
            return ("ignore", "the tag does not open the note, so the demand is not valid")
        self.learn(activation_secret)
        bad = check_demand(n, rec.sig, demand_tx, self.chain_id)
        if bad:
            return ("ignore", bad)
        for h in n.settle_hashes():
            if h in self.secrets:
                return ("secret", self.secrets[h])

        def deep(height):
            return buried <= 0 or chain.height - height >= buried

        # A payment that is buried, the keeper's own or anybody's, is pointed at. Nothing else is.
        paid = [(txid, vout) for txid, vout, value, h in chain.outputs_to(n.pay_spk())
                if value >= n.amount and vout <= MAX_POINTER_VOUT and deep(h)]
        if paid:
            return ("ref", *paid[0])
        if rec.state == ON_CHAIN:
            return ("wait", "my payment of this note is not buried yet")
        void = [(txid, vout) for spk, vmin in n.voids for txid, vout, value, h in chain.outputs_to(spk)
                if value >= vmin and vout <= MAX_POINTER_VOUT and deep(h)]
        if void:
            return ("ref", *void[0])
        if self._parent_collected(rec):
            return ("wait", "my payment of the note this one replaced is not buried yet")
        if rec.state == PAYING:
            return ("wait", "a Lightning payment for this note is still in flight")
        if rec.state not in (LIVE, REISSUED):
            return ("wait", f"note is {rec.state}; this needs a human")
        self.begin_on_chain_payout(note_hash)
        return ("pay",)


class Driver2(Driver):
    ALLOWANCE = 2 * FEE + DUST  # CHOICE. "a small allowance for its answer": the fee of a cut, and the small coin

    def __init__(self, books, node, chain, coins, answer_margin=3, settle_margin=0, reorg_depth=3,
                 order="as found", cut="early", least_window=True):
        """order: in which order the work of one look is done. "as found": demand by demand, in the order the
        demands were first seen, as proto/driver.py does today. "payments first": every payment that is due, then
        every answer, each time the demand whose take-back is valid soonest first. CHOICE: the proposal does not say.
        cut: "early" cuts the small coin for a small marker when the demand is first seen, "late" when the answer is
        due. CHOICE: the proposal does not say.
        least_window: False lets the software start with a window under 3R + 4 (for the notes an older keeper signed)."""
        if least_window and books.window < 3 * reorg_depth + 4:
            raise Refused(f"the software does not run with a window under 3R + 4 = {3 * reorg_depth + 4} blocks")
        self.order, self.cut = order, cut
        self.own = {}  # txid -> every transaction of the keeper's own (payments and cuts), in the order they were signed
        self.made = set()  # (txid, vout) of the coins those transactions made: spent at once (section 3)
        self.helper = {}  # marker -> the small coin cut for its answer
        self.payment = {}  # note hash -> the one transaction that pays it
        super().__init__(books, node, chain, coins, answer_margin, settle_margin, reorg_depth)

    def longest_wait_for(self, window):
        return window - self.answer_margin - self.settle_margin - 3 * self.reorg_depth  # section 5

    # ---------------------------------------------------------------- which coins, and how much must be left

    def _can_spend(self, coin):
        """Section 3. Buried, or made by a payment or a cut of the keeper's own."""
        return coin[:2] in self.made or self._deep(coin)

    def _could_spend(self):
        return sum(c[2] for c in self.coins.coins if self._can_spend(c))

    def _needs(self, note_hash):
        return self.K.recs[note_hash].note.amount + FEE + self.ALLOWANCE

    def _under_way(self, flights_only=False):
        """Section 4. Notes with a payment over Lightning under way, and notes with a demand running that are owed."""
        notes = set(self.flights)
        if not flights_only:
            for note, _tag, tx in self.demands.values():
                rec = self.K.recs[note]
                if rec.state in (LIVE, REISSUED, PAYING) and check_demand(rec.note, rec.sig, tx, self.K.chain_id) is None:
                    notes.add(note)
        return notes

    def _must_leave(self, but, flights_only=False):
        return sum(self._needs(h) for h in self._under_way(flights_only) if h != but)

    def _release_backing(self):
        pass  # nothing is set aside and nothing is freed

    # ---------------------------------------------------------------- the keeper's own transactions

    def _sign_own(self, build, need):
        coins = self.coins.take(need, False, self._can_spend)
        try:
            tx = build(coins)
        except BaseException:
            for c in coins:
                self.coins.add(c)
            raise
        self.coins.spend(coins)  # stays: a coin that a transaction of the keeper's has spent never goes into another
        self.own[tx.txid] = tx
        return tx

    def _hand(self, tx):
        try:
            return self.chain.submit(tx)
        except Exception as why:
            self.log.append(f"a transaction was handed to the chain, with no word back: {type(why).__name__}: {why}")
            return None

    def _sign_payment(self, note_hash):
        n = self.K.recs[note_hash].note
        key, script, spk = self.coins.key, self.coins.script, self.coins.spk
        return self._sign_own(lambda coins: pay_note(n, coins[0], key, script, spk, more=tuple(coins[1:])),
                              n.amount + FEE + DUST)

    def _signed(self, note_hash, tx):
        """The one payment of this note is signed. That is "sent" (section 1): the books never go back."""
        self.made.add((tx.txid, 1))
        self.coins.add((tx.txid, 1, tx.vout[1].value))
        self.K.record_on_chain_payment(note_hash, tx.txid, 0)
        self.payment[note_hash] = tx
        self.log.append(f"paid {self.K.recs[note_hash].note.amount} sats to the address of note "
                        f"{self.K.recs[note_hash].note.label!r}")
        self._hand(tx)

    def _look_at_sent(self):
        """Whenever a transaction of the keeper's own is not in the chain, it is handed over again. In the order signed."""
        for txid, tx in list(self.own.items()):
            if self.chain.get_tx(txid) is None:
                res = self._hand(tx)
                if res is not None and res.ok:
                    self.log.append("sent a transaction again after it dropped out of the chain")

    def _cut(self, marker, short):
        small = max(short, DUST)
        key, script, spk = self.coins.key, self.coins.script, self.coins.spk

        def build(coins):
            tx = Tx(vin=[TxIn(c[0], c[1]) for c in coins],
                    vout=[TxOut(small, spk), TxOut(sum(c[2] for c in coins) - small - FEE, spk)])
            for i, c in enumerate(coins):
                _sign_plain(tx, i, key, script, c[2])
            return tx

        try:
            tx = self._sign_own(build, small + FEE + DUST)
        except Refused as why:
            self.log.append(f"could not cut a small coin for an answer: {why}")
            return
        self.made.update({(tx.txid, 0), (tx.txid, 1)})
        self.coins.add((tx.txid, 1, tx.vout[1].value))
        self.helper[marker] = (tx.txid, 0, small)  # kept for this one answer
        self._hand(tx)

    # ---------------------------------------------------------------- requests

    RULE_4 = "it would not leave what the notes with a payment over Lightning under way, or a demand running, need (rule 4 of PAYOUT.md)"

    def withdraw_on_chain(self, note_hash, sig):
        self._asked_by_owner("withdraw on chain", note_hash,
                             lambda _: [h.hex() for h in self.K.recs[note_hash].children], (), sig)
        self.step()  # "worked out ... at the moment of asking, after reading the chain"
        n = self.K.recs[note_hash].note
        self.K.begin_on_chain_payout(note_hash)
        try:
            if self._could_spend() - (n.amount + FEE + DUST) < self._must_leave(note_hash):
                raise Refused(self.RULE_4)
            tx = self._sign_payment(note_hash)
        except BaseException:
            self.K.on_chain_payout_abandoned(note_hash)  # nothing was signed
            raise
        self._signed(note_hash, tx)
        return tx.txid

    def _pay(self, verb, note_hash, inv, sig):
        bad = invoice_problem(inv)
        if bad:
            raise Refused(f"{bad} (rule K11)")
        self._asked_by_owner(verb, note_hash, invoice_details, inv, sig)
        self.step()
        n = self.K.recs[note_hash].note
        self._fits(verb, note_hash, n, inv)
        if self._could_spend() < self._must_leave(note_hash) + self._needs(note_hash):
            raise Refused(self.RULE_4)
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

    # ---------------------------------------------------------------- demands

    def _take_back_at(self, marker):
        note_hash, _tag, _demand = self.demands[marker]
        got = self.chain.get_tx(marker[0])
        return (got[1] if got else 0) + self.K.recs[note_hash].note.window

    def _answer_demands(self):
        if self.order == "payments first":
            passes = (("pay",), ("show",))
        else:
            passes = (("pay", "show"),)
        for allowed in passes:
            markers = list(self.demands)
            if self.order == "payments first":
                markers.sort(key=self._take_back_at)
            for marker in markers:
                if marker not in self.demands:
                    continue
                try:
                    self._answer(marker, allowed)
                except Exception as why:
                    self.log.append(f"broke on a demand on note {self.K.recs[self.demands[marker][0]].note.label!r}: "
                                    f"{type(why).__name__}: {why}")

    def _answer(self, marker, allowed=("pay", "show")):
        note_hash, tag, demand = self.demands[marker]
        if self.chain.get_tx(marker[0]) is None or self.chain.spender(*marker) is not None:
            del self.demands[marker]
            return
        n = self.K.recs[note_hash].note
        plan = self.K.plan_answer(note_hash, tag, self.chain, demand, buried=self.reorg_depth)
        coin = (marker[0], marker[1], demand.vout[0].value)
        if plan[0] == "ignore":
            del self.demands[marker]
            return
        short = FEE + DUST - coin[2]
        if plan[0] == "pay":
            try:
                if "pay" not in allowed:
                    raise Refused("its turn comes later in this look")
                if self._could_spend() < n.amount + FEE + DUST:
                    raise Refused("the coins the keeper may spend do not cover this payment")
                if self._could_spend() - (n.amount + FEE + DUST) < self._must_leave(note_hash, flights_only=True):
                    raise Refused("it would not leave what the notes with a payment over Lightning under way need "
                                  "(rule 4 of PAYOUT.md)")
                tx = self._sign_payment(note_hash)
            except BaseException as why:
                self.K.on_chain_payout_abandoned(note_hash)  # nothing was signed, so the note is owed as before
                if not isinstance(why, Refused):
                    raise
                if "pay" in allowed:
                    self.log.append(f"could not pay a demand on note {n.label!r}: {why}")
                return
            self._signed(note_hash, tx)
        if short > 0 and self.cut == "early" and marker not in self.helper and "pay" in allowed:
            self._cut(marker, short)
        if plan[0] in ("pay", "wait") or "show" not in allowed:
            return  # the demand waits until the payment is buried
        if short > 0 and marker not in self.helper:
            self._cut(marker, short)
        helper = self.helper.get(marker)
        if short > 0 and helper is None:
            self.log.append(f"could not answer a demand on note {n.label!r}: no small coin for its answer")
            return
        key, script, spk = self.coins.key, self.coins.script, self.coins.spk
        if plan[0] == "secret":
            tx = answer_with_secret(n, key, coin, plan[1], spk, helper, script if helper else None)
        else:
            tx = answer_with_ref(n, key, coin, plan[1], plan[2], spk, helper, script if helper else None)
        if helper is not None:
            self.coins.spend([helper])
        res = self._hand(tx)
        if res is not None and not res.ok:
            self.log.append(f"an answer on note {n.label!r} was not accepted: {res}")
            return
        self.coins.add((tx.txid, 0, tx.vout[0].value))  # not in self.made: spent only once it is buried
        self.log.append(f"answered a demand on note {n.label!r}: {plan[0]}")
        del self.demands[marker]


class World2(World):
    """The test world of driver_tests.py, with the proposed books and software in it."""

    def __init__(self, window=30, answer_margin=3, settle_margin=0, tag="w", marker_min=1500, coin=1_000_000, coins=8,
                 reorg_depth=3, **how):
        self.chain = Chain()
        self.net = Lightning(lambda: self.chain.height)
        self.keeper_key = Key(tag + "-keeper")
        self.K = Keeper2(self.keeper_key, window, marker_min)
        ks = single_key_script(self.keeper_key.pub)
        pool = Coins(self.keeper_key, [self.chain.faucet(p2wsh(ks), coin) for _ in range(coins)])
        self.chain.mine(window)
        self.D = Driver2(self.K, self.net.node("keeper"), self.chain, pool, answer_margin, settle_margin, reorg_depth,
                         **how)
        self.purse = Key(tag + "-purse")
        self.purse_script = single_key_script(self.purse.pub)
        self.bulletin = {}
        self.n = 0


def where(W, tx):
    """The height of a transaction, or None."""
    got = W.chain.get_tx(tx.txid)
    return None if got is None else got[1]


def answer_of(W, demand):
    """(height, transaction) of whatever spent the demand's marker, or (None, None)."""
    sp = W.chain.spender(demand.txid, 0)
    return (None, None) if sp is None else (sp[2], sp[0])

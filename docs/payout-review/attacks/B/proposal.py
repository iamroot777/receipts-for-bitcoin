"""proposal.py: a short version of the software that docs/PAYOUT.md proposes, written by the reviewer to attack it.

Nothing in proto/ is changed. This subclasses driver.Driver and replaces what PAYOUT.md replaces:

  1. A note is paid on the chain by one transaction of the keeper's own: coins of the keeper's in,
     output 0 to the note's address, output 1 change. Signed once, never another; "paying on chain"
     for good from the moment it is signed. Every signed transaction is handed to the chain again at
     every look while it is not in a block.
  2. An answer shows a secret, or points at a payment that is buried (R deep): the keeper's or anybody's.
     While the keeper's own payment is not buried, the demand waits.
  3. The keeper spends coins that are buried, and change of its own transactions that spent nothing but
     such coins. Never a coin that an answer made, until it is buried. One spend of each coin, ever.
     A marker too small to pay its answer gets a small coin cut off by a transaction of the keeper's own.
  4. No Lightning payment starts, and no note is paid on the chain on request, unless what the keeper
     can spend at that moment still covers every note with a Lightning payment under way or a demand
     running on it (amount + fee + an allowance for its answer). A payment for a demand leaves what the
     notes with a Lightning payment under way may need.
  5. longest wait = window - 3 - settle - 3R. No window under 3R + 4.

Use `world(...)` to get the test World of driver_tests.py with this driver inside it.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROTO = os.path.join(os.path.dirname(HERE), "proto")
sys.path.insert(0, PROTO)

from typing import Dict, List, Optional, Tuple  # noqa: E402

import driver as _driver  # noqa: E402
from btc import Tx, TxIn, TxOut  # noqa: E402
from driver import DUST, Coins, Driver  # noqa: E402
from keeper import LIVE, ON_CHAIN, PAYING, REISSUED, Refused  # noqa: E402
from receipts import (FEE, MAX_POINTER_VOUT, answer_with_ref, answer_with_secret, check_demand, pay_note,  # noqa: E402
                      _sign_plain)
from btc import sha256  # noqa: E402

Coin = Tuple[str, int, int]
ALLOW = FEE + DUST  # the allowance for one answer: what a marker may need on top of itself


class PCoins(Coins):
    """The keeper's coins under the proposal. `held` stays empty: nothing is set aside."""

    def __init__(self, key, coins):
        super().__init__(key, coins)
        self.clean = set()  # txids of the keeper's own transactions that spent nothing but good coins


class Proposed(Driver):
    """The keeper's software as docs/PAYOUT.md proposes it."""

    ORDER = "deadline"  # the order demands are looked at: "deadline" (earliest take-back first) or "seen"

    def __init__(self, books, node, chain, coins, answer_margin=3, settle_margin=0, reorg_depth=3):
        if not isinstance(coins, PCoins):
            coins = PCoins(coins.key, coins.coins)
        self.signed: List[Tx] = []  # every transaction the keeper ever signed, in order (payments, cuts, answers)
        self.payment_of: Dict[bytes, Tx] = {}  # note hash -> the one payment of it the keeper signed
        self.answer_for: Dict[Tuple[str, int], Tx] = {}  # marker -> the answer the keeper signed for it
        super().__init__(books, node, chain, coins, answer_margin, settle_margin, reorg_depth)
        if books.window < 3 * reorg_depth + 4:
            raise Refused(f"a window of {books.window} blocks is under 3R + 4 (PAYOUT.md, Time)")

    # ------------------------------------------------------------------ time (PAYOUT.md section 5)

    def longest_wait_for(self, window: int) -> int:
        return window - 3 - self.settle_margin - 3 * self.reorg_depth

    # ------------------------------------------------------------------ coins (section 3)

    def _in_chain(self, txid: str) -> bool:
        return self.chain.get_tx(txid) is not None

    def _buried(self, txid: str) -> bool:
        got = self.chain.get_tx(txid)
        return got is not None and self.chain.height - got[1] >= self.reorg_depth

    def _good(self, coin: Coin) -> bool:
        return coin[0] in self.coins.clean or self._buried(coin[0])

    def _spendable(self) -> List[Coin]:
        """Good coins, not spent by any transaction of the keeper's, and in the chain unspent right now."""
        return [c for c in self.coins.coins if c[:2] not in self.coins.spent and self._good(c) and self._on_chain(c)]

    def _have(self) -> int:
        return sum(c[2] for c in self._spendable())

    def _pick(self, need: int) -> List[Coin]:
        ready = self._spendable()
        fits = sorted((c for c in ready if c[2] >= need), key=lambda c: c[2])
        if fits:
            return fits[:1]
        chosen = []
        for c in sorted(ready, key=lambda c: -c[2]):
            chosen.append(c)
            if sum(x[2] for x in chosen) >= need:
                return chosen
        raise Refused("the keeper's good coins do not cover this")

    def _sign_and_send(self, tx: Tx, spends: List[Coin], clean: bool, change: Optional[Tuple[int, int]]):
        """Signed is sent. Its coins are spent for good; its change, if it is clean, is good at once."""
        self.coins.spend(spends)
        if clean:
            self.coins.clean.add(tx.txid)
        if change is not None:
            self.coins.add((tx.txid, change[0], change[1]))
        self.signed.append(tx)
        self._hand_over(tx)

    # ------------------------------------------------------------------ section 4: what a request may take

    def _owed(self, note_hash: bytes) -> int:
        """What this note may still need from the keeper's coins: its amount and fee unless it is paid or
        ended, and an allowance for its answer."""
        rec = self.K.recs[note_hash]
        ended = any(h in self.K.secrets for h in rec.note.settle_hashes())
        paid = note_hash in self.payment_of or rec.state == ON_CHAIN or self.K._parent_collected(rec)
        return (0 if ended or paid else rec.note.amount + FEE + DUST) + ALLOW

    def _running(self) -> set:
        """Notes with a demand running on them that a watcher would count."""
        out = set()
        for note, _tag, tx in self.demands.values():
            rec = self.K.recs.get(note)
            if rec is not None and check_demand(rec.note, rec.sig, tx, self.K.chain_id) is None \
                    and self._in_chain(tx.txid) and self.chain.spender(tx.txid, 0) is None:
                out.add(note)
        return out

    def _covered(self, takes: int, notes: set) -> bool:
        return self._have() - takes >= sum(self._owed(h) for h in notes)

    def _look_before_a_request(self):
        self._look_at_payments()
        self._resend()
        self._read_new_blocks()

    # ------------------------------------------------------------------ requests

    def _pay(self, verb: str, note_hash: bytes, inv, sig: bytes):
        bad = _driver.invoice_problem(inv)
        if bad:
            raise Refused(f"{bad} (rule K11)")
        self._asked_by_owner(verb, note_hash, _driver.invoice_details, inv, sig)
        n = self.K.recs[note_hash].note
        self._fits(verb, note_hash, n, inv)
        self._look_before_a_request()
        if not self._covered(0, set(self.flights) | self._running() | {note_hash}):
            raise Refused("what the keeper can spend would not cover every note with a payment under way or a "
                          "demand running, and this one (PAYOUT.md section 4)")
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

    def withdraw_on_chain(self, note_hash: bytes, sig: bytes) -> str:
        self._asked_by_owner("withdraw on chain", note_hash,
                             lambda _: [h.hex() for h in self.K.recs[note_hash].children], (), sig)
        n = self.K.recs[note_hash].note
        self._look_before_a_request()
        others = (set(self.flights) | self._running()) - {note_hash}
        if not self._covered(n.amount + FEE + DUST, others):
            raise Refused("paying this would leave less than the notes with a payment under way or a demand "
                          "running may need (PAYOUT.md section 4)")
        self.K.begin_on_chain_payout(note_hash)
        try:
            tx = self._payment(note_hash)
        except BaseException:
            self.K.on_chain_payout_abandoned(note_hash)  # nothing was signed
            raise
        return tx.txid

    def _payment(self, note_hash: bytes) -> Tx:
        """Section 1: the one payment of this note. Signed once; the books say "paying on chain" for good."""
        assert note_hash not in self.payment_of, "a second payment of one note"
        n = self.K.recs[note_hash].note
        coins = self._pick(n.amount + FEE + DUST)
        tx = pay_note(n, coins[0], self.coins.key, self.coins.script, self.coins.spk, more=tuple(coins[1:]))
        self.payment_of[note_hash] = tx
        self.K.record_on_chain_payment(note_hash, tx.txid, 0)
        self._sign_and_send(tx, coins, clean=True, change=(1, tx.vout[1].value))
        self.log.append(f"signed the payment of note {n.label!r}")
        return tx

    # ------------------------------------------------------------------ every block

    def step(self):
        for look in (self._look_at_deposits, self._look_at_payments, self._resend, self._read_new_blocks,
                     self._answer_demands):
            try:
                look()
            except Exception as why:
                self.log.append(f"broke in {look.__name__}: {type(why).__name__}: {why}")

    def _look_at_payments(self):
        for note_hash, payment_hash in list(self.flights.items()):
            p = self.node.payment(payment_hash)
            if p is not None and p.state == _driver.SUCCEEDED:
                self.K.learn(p.secret)
                del self.flights[note_hash]
            elif p is None or p.state == _driver.FAILED:
                self.K.payment_failed(note_hash)
                del self.flights[note_hash]

    def _resend(self):
        """Every signed transaction that is not in a block is handed to the chain again, in the order signed."""
        progress = True
        while progress:
            progress = False
            for tx in self.signed:
                if not self._in_chain(tx.txid):
                    res = self._hand_over(tx)
                    if res is not None and res.ok:
                        progress = True

    def _deadline(self, marker) -> int:
        got = self.chain.get_tx(marker[0])
        n = self.K.recs[self.demands[marker][0]].note
        return (got[1] if got else 10 ** 9) + n.window

    def _answer_demands(self):
        markers = list(self.demands)
        if self.ORDER == "deadline":
            markers.sort(key=self._deadline)
        for marker in markers:
            try:
                self._answer(marker)
            except Exception as why:
                self.log.append(f"broke on a demand: {type(why).__name__}: {why}")

    def _plan(self, note_hash: bytes, tag: bytes, demand: Tx) -> tuple:
        """K7 as the proposal has it: a secret, else a pointer at a buried payment, else wait or pay."""
        rec = self.K.recs.get(note_hash)
        if rec is None:
            return ("ignore",)
        n = rec.note
        if not self.K._is_secret(tag) or sha256(tag) != n.activate:
            return ("ignore",)
        self.K.learn(tag)
        if check_demand(n, rec.sig, demand, self.K.chain_id):
            return ("ignore",)
        for h in n.settle_hashes():
            if h in self.K.secrets:
                return ("secret", self.K.secrets[h])
        deep = lambda h: self.chain.height - h >= self.reorg_depth
        paid = [(t, v) for t, v, value, h in self.chain.outputs_to(n.pay_spk())
                if value >= n.amount and v <= MAX_POINTER_VOUT and deep(h)]
        if paid:
            return ("ref", *paid[0])
        if rec.state == ON_CHAIN:
            return ("wait", "my payment is not buried yet")
        void = [(t, v) for spk, vmin in n.voids for t, v, value, h in self.chain.outputs_to(spk)
                if value >= vmin and v <= MAX_POINTER_VOUT and deep(h)]
        if void:
            return ("ref", *void[0])
        if self.K._parent_collected(rec):
            return ("wait", "my payment of the note this one replaced is not buried yet")
        if rec.state == PAYING:
            return ("wait", "a Lightning payment is under way")
        if rec.state not in (LIVE, REISSUED):
            return ("wait", f"note is {rec.state}")
        return ("pay",)

    def _answer(self, marker):
        note_hash, tag, demand = self.demands[marker]
        if not self._in_chain(marker[0]) or self.chain.spender(*marker) is not None:
            del self.demands[marker]
            return
        if marker in self.answer_for:  # signed once: handed over again, never made anew
            res = self._hand_over(self.answer_for[marker])
            if res is not None and res.ok:
                del self.demands[marker]
            return
        n = self.K.recs[note_hash].note
        plan = self._plan(note_hash, tag, demand)
        if plan[0] == "ignore":
            del self.demands[marker]
            return
        if plan[0] == "wait":
            return
        if plan[0] == "pay":
            lightning = set(self.flights) - {note_hash}
            if not self._covered(n.amount + FEE + DUST, lightning):
                self.log.append(f"a payment for a demand on note {n.label!r} waits: what the keeper can spend does not "
                                f"cover it and what notes with a Lightning payment under way may need")
                return
            self.K.begin_on_chain_payout(note_hash)
            try:
                self._payment(note_hash)
            except Refused as why:
                self.K.on_chain_payout_abandoned(note_hash)
                self.log.append(f"could not pay a demand on note {n.label!r}: {why}")
            return
        coin = (marker[0], marker[1], demand.vout[0].value)
        key, script, spk = self.coins.key, self.coins.script, self.coins.spk
        short = FEE + DUST - coin[2]
        extra: List[Coin] = []
        if short > 0:  # section 3: cut a small coin off with a transaction of the keeper's own, and add only that
            small = max(short, DUST)
            src = self._pick(small + FEE + DUST)
            cut = Tx(vin=[TxIn(c[0], c[1]) for c in src],
                     vout=[TxOut(small, spk), TxOut(sum(c[2] for c in src) - small - FEE, spk)])
            for i, c in enumerate(src):
                _sign_plain(cut, i, key, script, c[2])
            self._sign_and_send(cut, src, clean=True, change=(1, cut.vout[1].value))
            extra = [(cut.txid, 0, small)]
            self.coins.spend(extra)  # it is for this answer and nothing else
        first, more = (extra[0], ()) if extra else (None, ())
        if plan[0] == "secret":
            tx = answer_with_secret(n, key, coin, plan[1], spk, first, script, more)
        else:
            tx = answer_with_ref(n, key, coin, plan[1], plan[2], spk, first, script, more)
        self.answer_for[marker] = tx
        self._sign_and_send(tx, extra, clean=False, change=(0, tx.vout[0].value))  # its coin is good once buried
        self.log.append(f"answered a demand on note {n.label!r}: {plan[0]}")
        if self._in_chain(tx.txid):
            del self.demands[marker]


def world(**kw):
    """The World of driver_tests.py, with the proposed driver in it."""
    g = {"__name__": "world_of_driver_tests"}
    with open(os.path.join(PROTO, "driver_tests.py"), encoding="utf-8") as f:
        head = f.read().split("# ------------------------------------------------------------------ the rules of the driver")[0]
    exec(compile(head, "the head of driver_tests.py", "exec"), g)
    g["Driver"] = Proposed
    kw.setdefault("answer_margin", 3)
    return g["World"](**kw), g


def today_world(**kw):
    """The same World with today's driver."""
    g = {"__name__": "world_of_driver_tests"}
    with open(os.path.join(PROTO, "driver_tests.py"), encoding="utf-8") as f:
        head = f.read().split("# ------------------------------------------------------------------ the rules of the driver")[0]
    exec(compile(head, "the head of driver_tests.py", "exec"), g)
    return g["World"](**kw), g

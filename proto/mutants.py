"""mutants.py: do the tests have teeth?

    python3 mutants.py

A test that passes proves little until you have seen it fail. This file
breaks one rule at a time and checks that something notices each time.

For the keeper's bookkeeping the one who must notice is the random attacker
in tests.py. For a rule of the note format, the judge or the wallet it is
the test written for that rule. For the keeper's software (driver.py) it is
the random attacker in driver_tests.py, or the test written for the rule.
Run this after any change to a rule, to an attacker, or to a test named
below.

A mutant that makes a test crash instead of fail proves nothing either way.
It is reported as INVALID and counts as a failure of this file.
"""
import contextlib
import inspect
import io
import random
import re
import sys

with contextlib.redirect_stdout(io.StringIO()):
    import driver_tests
    import tests
import chain
import driver
import keeper
import lightning
import ln_tests
import lnd_node
import node_chain
import proof
import receipts
import wallet
import watcher
from btc import (OP_CHECKSIG, OP_CSV, OP_DROP, OP_ELSE, OP_ENDIF, OP_EQUALVERIFY, OP_IF, OP_SHA256, Tx, push, push_num,
                 script, sha256)
from keeper import DORMANT, LIVE, ON_CHAIN, PAYING, REISSUED, Keeper, Refused
from receipts import Note

SAVED = []


def patch(obj, name, value):
    """Replace one attribute, and remember exactly what was there (a static method stays a static method)."""
    SAVED.append((obj, name, inspect.getattr_static(obj, name)))
    setattr(obj, name, value)


def restore():
    while SAVED:
        obj, name, value = SAVED.pop()
        setattr(obj, name, value)


# ------------------------------------------------------------------ who has to notice


def attacker() -> bool:
    """True if the random attacker catches the keeper paying too much or planning an answer it cannot give."""
    rng = random.Random(7)
    try:
        for _ in range(3000):
            tests.attack_once(rng, rng.randint(5, 60))
    except AssertionError:
        return True
    return False


def the_test(name: str, where=tests):
    """True if the named test fails. It is looked for in tests.py unless another file is given."""

    def run() -> bool:
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                getattr(where, name)()
        except AssertionError:
            return True
        return False

    run.__name__ = name
    return run


def driver_attacker() -> bool:
    """True if the random attacker in driver_tests.py catches the keeper's software doing wrong."""
    rng = random.Random(11)
    try:
        for _ in range(1000):  # as many as the test itself runs: with fewer, a rule that is seldom tried slips by
            driver_tests.attack_the_driver_once(rng, rng.randint(10, 70))
    except AssertionError:
        return True
    return False


def driver_attacker_with_a_miner_that_leaves_out() -> bool:
    """The same, with a miner that leaves out of a new fork whatever it likes. That miner can make the keeper late,
    so a default is not what this one looks for: a note paid twice, a false answer, books that do not check."""
    rng = random.Random(12)
    try:
        for _ in range(500):
            driver_tests.attack_the_driver_once(rng, rng.randint(10, 70), miner_leaves_out=True)
    except AssertionError:
        return True
    return False


def driver_attacker_on_a_keeper_that_holds_little() -> bool:
    """The same, on a keeper that is always nearly short, for rule D12. With more runs it notices more: the help for an
    answer reckoned once for a note, for example, after some five hundred."""
    rng = random.Random(13)
    try:
        for _ in range(300):
            driver_tests.attack_the_driver_once(rng, rng.randint(10, 70), keeper_is_poor=True)
    except AssertionError:
        return True
    return False


# ------------------------------------------------------------------ the keeper's rules, broken one at a time


def k8_off():
    patch(Keeper, "_parent_collected", lambda self, rec: False)


def k4_off():
    def begin_withdrawal(self, h):
        rec = self.recs.get(h)
        if rec is None or rec.state not in (LIVE, REISSUED):
            raise Refused("x")
        rec.state, rec.paying, rec.guarded = PAYING, rec.note.release, False
        return rec.note.release
    patch(Keeper, "begin_withdrawal", begin_withdrawal)


def k3_off():
    original = Keeper.reissue

    def reissue(self, parent_hash, specs):
        rec = self.recs.get(parent_hash)
        if rec is not None and rec.state == LIVE:
            real, rec.note.amount = rec.note.amount, 10 ** 12
            try:
                return original(self, parent_hash, specs)
            finally:
                rec.note.amount = real
        return original(self, parent_hash, specs)
    patch(Keeper, "reissue", reissue)


def k2_off():
    original = Keeper.reissue

    def reissue(self, parent_hash, specs):
        rec = self.recs.get(parent_hash)
        if rec is not None and rec.state == REISSUED:
            rec.state = LIVE
        return original(self, parent_hash, specs)
    patch(Keeper, "reissue", reissue)


def k9_off():
    original = Keeper.plan_answer

    def plan_answer(self, h, secret, chain, demand_tx, **kw):
        rec = self.recs.get(h)
        if (rec is not None and rec.state == ON_CHAIN and sha256(secret) == rec.note.activate
                and not chain.outputs_to(rec.note.pay_spk())):
            return ("pay",)
        return original(self, h, secret, chain, demand_tx, **kw)
    patch(Keeper, "plan_answer", plan_answer)


def payout_guard_off():
    def begin_on_chain_payout(self, h):
        rec = self.recs.get(h)
        if rec is None:
            raise Refused("x")
        rec.state = ON_CHAIN
    patch(Keeper, "begin_on_chain_payout", begin_on_chain_payout)


def secrets_end_nothing():
    def learn(self, secret):
        h = sha256(secret)
        self.secrets[h] = secret
        for rec in self.recs.values():
            if rec.note.activate == h and rec.state == DORMANT and not self._parent_collected(rec):
                rec.state = LIVE
    patch(Keeper, "learn", learn)


def lightning_wait_off():
    original = Keeper.plan_answer

    def plan_answer(self, h, secret, chain, demand_tx, **kw):
        rec = self.recs.get(h)
        if rec is not None and rec.state == PAYING and sha256(secret) == rec.note.activate:
            rec.state = LIVE
        return original(self, h, secret, chain, demand_tx, **kw)
    patch(Keeper, "plan_answer", plan_answer)


def k6_once_off():
    def pay_guard(self, payment_hash):
        owners = [h for h, r in self.recs.items() if r.state == PAYING and payment_hash in r.note.settle_hashes()]
        if len(owners) != 1:
            raise Refused("x")
        if [h for h, r in self.recs.items() if r.note.activate == payment_hash and r.state == DORMANT]:
            raise Refused("x")
        return owners[0]
    patch(Keeper, "pay_guard", pay_guard)


def k7_range_off():
    patch(keeper, "MAX_POINTER_VOUT", 10 ** 9)


def k12_off():
    patch(Keeper, "_is_secret", lambda self, secret: True)


def k5_known_secret_off():
    """The books sign a note on a hash whose secret they already know."""
    def check_unused(self, *hashes):
        for h in hashes:
            if h is not None and h in self.used:
                raise Refused("x (rule K5)")
    patch(Keeper, "_check_unused", check_unused)


def secrets_from_what_is_public():
    """The keeper makes its secrets from its public key and a count, as the prototype first did."""
    def rand(self, what):
        self._n += 1
        return sha256(b"keeper-rng:" + self.key.pub + what + self._n.to_bytes(8, "big"))
    patch(Keeper, "_rand", rand)


def k14_any_amount():
    """A note may name an invoice of the keeper's own for any amount: one secret ends a small note and wakes a large one."""
    def may_name(self, payout, amount):
        d = self.recs.get(self.own_invoice(payout))
        return not (d is None or d.state != DORMANT or payout in self.named)
    patch(Keeper, "_may_name", may_name)


def k14_two_notes_name_one_invoice():
    def may_name(self, payout, amount):
        d = self.recs.get(self.own_invoice(payout))
        if d is None or d.state != DORMANT:
            return False
        if d.note.amount != amount:
            raise Refused("x (rule K14)")
        return True
    patch(Keeper, "_may_name", may_name)


def k14_pays_while_the_note_is_not_live():
    """The keeper opens the secret of its own invoice whatever state the paying note is in."""
    def pay_own_invoice(self, note_hash):
        rec = self._rec(note_hash)
        if self.named.get(rec.note.payout) != note_hash:
            raise Refused("x (rule K14)")
        d = self.recs[self.own_invoice(rec.note.payout)]
        if d.state != DORMANT:
            raise Refused("x (rule K14)")
        self.learn(d.my_secret)
        return d.my_secret
    patch(Keeper, "pay_own_invoice", pay_own_invoice)


def k14_pays_for_a_note_that_is_not_asleep():
    def pay_own_invoice(self, note_hash):
        rec = self._rec(note_hash)
        if self.named.get(rec.note.payout) != note_hash:
            raise Refused("x (rule K14)")
        if rec.state != LIVE:
            raise Refused("x (rule K14)")
        d = self.recs[self.own_invoice(rec.note.payout)]
        self.learn(d.my_secret)
        return d.my_secret
    patch(Keeper, "pay_own_invoice", pay_own_invoice)


def k14_collected_from_outside_as_well():
    """A deposit that a note of the keeper's is to pay is called collected from outside, and the books take it."""
    def deposit_collected(self, note_hash):
        rec = self._rec(note_hash)
        if rec.my_secret is None:
            raise Refused("x (rule K13)")
        self.learn(rec.my_secret)
    patch(Keeper, "deposit_collected", deposit_collected)


def k14_paid_over_lightning_as_well():
    def begin_payment(self, note_hash):
        rec = self._rec(note_hash)
        if rec.note.payout is None:
            raise Refused("not a note made to pay an invoice")
        if rec.state != LIVE:
            raise Refused(f"this note is {rec.state}, not live")
        rec.state, rec.paying, rec.guarded = PAYING, rec.note.payout, False
        return rec.note.payout
    patch(Keeper, "begin_payment", begin_payment)


def d6_no_consent_needed():
    """Any note holder may name any invoice of the keeper's own, as the proposal first had it."""
    patch(Driver, "_payees_agree", lambda self, specs, invoices: None)


def d10_the_invoice_is_not_dropped():
    patch(lightning.Node, "drop", lambda self, payment_hash: None)


def d10_dropped_before_the_books_have_checked():
    """The keeper's software drops an invoice for any request that names it, and asks the books afterwards."""
    original = Driver.reissue

    def reissue(self, note_hash, specs, sig):
        for s in specs if isinstance(specs, list) else []:
            if isinstance(s, dict) and s.get("payout") in self.deposits:
                self.node.drop(s["payout"])
        return original(self, note_hash, specs, sig)
    patch(Driver, "reissue", reissue)


def d10_a_node_that_will_not_drop_is_ignored():
    def reissue(self, note_hash, specs, sig):
        self._asked_by_owner("reissue", note_hash, driver.spec_details, specs, sig)
        self._look_at_deposits()
        for payment_hash in self.K.check_reissue(note_hash, specs):
            try:
                self.node.drop(payment_hash)
            except Exception:
                pass
            self.deposits.pop(payment_hash, None)
        return self.K.reissue(note_hash, specs)
    patch(Driver, "reissue", reissue)


def k13_off():
    """Hole 15 as it was: told that a deposit was collected, the books wake a note that is no deposit."""
    def deposit_collected(self, h):
        rec = self._rec(h)
        if rec.my_secret is not None:
            return self.learn(rec.my_secret)
        if rec.state == DORMANT:
            rec.state = LIVE
    patch(Keeper, "deposit_collected", deposit_collected)


def k13_off_and_no_audit():
    """The same, with the books' own audit switched off: what is left to notice is the money."""
    k13_off()
    patch(Keeper, "audit", lambda self: [])


def k1_none_off():
    original = Keeper.reissue

    def reissue(self, parent_hash, specs):
        rec = self.recs.get(parent_hash)
        if specs == [] and rec is not None and rec.state == LIVE:
            rec.state = REISSUED
            return []
        return original(self, parent_hash, specs)
    patch(Keeper, "reissue", reissue)


def unknown_note_breaks_the_books():
    patch(Keeper, "_rec", lambda self, h: self.recs[h])


def audit_sees_nothing():
    patch(Keeper, "audit", lambda self: [])


# ------------------------------------------------------------------ the rules of the keeper's software, broken one at a time

Driver = driver.Driver


def d1_no_amount():
    def deposit(self, user_pub, amount, release, label=""):
        n, sig = self.K.new_deposit(user_pub, amount, release, label)
        inv = self.node.invoice(None, secret=self.K.deposit_secret(n.hash()), description=receipts.invoice_text(n))
        self.deposits[inv.payment_hash] = n.hash()
        return n, sig, inv
    patch(Driver, "deposit", deposit)


def d1_collected_unseen():
    def look(self, _only=None):
        for payment_hash, note_hash in list(self.deposits.items()):
            self.K.deposit_collected(note_hash)
            del self.deposits[payment_hash]
    patch(Driver, "_look_at_deposits", look)


def _fits_with(check_hash=True, check_amount=True, check_wait=True, check_demand=True, only_valid=True):
    """Driver._fits as it stands, with one of its checks left out."""
    def _fits(self, verb, note_hash, n, inv):
        named = n.release if verb == "withdraw" else n.payout
        if named is None:
            raise Refused("x")
        if check_hash and inv.payment_hash != named:
            raise Refused("x")
        if check_amount and inv.amount is not None and inv.amount != n.amount:
            raise Refused("x")
        if check_wait and inv.final_wait > self.longest_wait_for(n.window):
            raise Refused("x")
        self._read_if_new()
        waiting = self._demanded() if only_valid else {demand.note for demand in self.demands.values()}
        if check_demand and note_hash in waiting:
            raise Refused("x")
    patch(Driver, "_fits", _fits)


def d5_any_demand_holds_payments():
    """A transaction shaped like a demand holds a note's payments, whether or not a watcher would count it."""
    _fits_with(only_valid=False)


def no_help_for_a_small_marker():
    """An answer pays for itself out of its marker, however small the marker is."""
    patch(Driver, "_needs_help", lambda self, marker: False)


def payments_leave_any_change():
    """A payment of the keeper's may leave a change too small for a node to pass on."""
    def sign_own(self, outputs):
        coins = self.coins.take(lambda n: sum(sats for _spk, sats in outputs) + receipts.payment_fee(len(outputs), n), self._ready)
        return driver.pay_plain(outputs, coins[0], self.coins.key, self.coins.script, self.coins.spk,
                                more=tuple(coins[1:])), coins
    patch(Driver, "_sign_own", sign_own)


def d7_a_payment_for_each_note():
    """Every note that is due is paid with a transaction of its own, one after another."""
    original = Driver._pay_on_chain

    def pay(self, notes):
        for note_hash in notes:
            tx = original(self, [note_hash])
        return tx
    patch(Driver, "_pay_on_chain", pay)


def d7_one_payment_a_look():
    """Hole 40 as it was: one payment is made at a look. What it cannot pay, by its notes or by the coins it would
    spend, waits for the next block."""
    def pay_what_is_due(self, plans):
        try:
            paying, small, _left, _why = self._share_out(self._what_is_due(plans))
            if paying:
                self._pay_on_chain(paying)
            if small:
                self._cut_small_coins(small)
        finally:
            for marker, plan in plans:
                if plan[0] == "pay" and self.K.recs[self.demands[marker].note].payout_at is None:
                    self.K.on_chain_payout_abandoned(self.demands[marker].note)
    patch(Driver, "_pay_what_is_due", pay_what_is_due)


def d7_a_payment_spends_any_number_of_coins():
    """Hole 43 as it was: what the keeper can spend is all that it holds, in however many coins."""
    def can_spend(self):
        worth = [c[2] - driver.COIN_FEE for c in self.coins.coins if c[2] > driver.COIN_FEE and self._ready(c)]
        return sum(worth) + driver.COIN_FEE if worth else 0
    patch(Driver, "_can_spend", can_spend)


def d7_requests_fill_the_row():
    """Hole 49 as it was: any number of notes is paid on request between two looks."""
    original = Driver.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.most_asked = 10 ** 9
    patch(Driver, "__init__", init)


def d7_reads_back_the_window_of_today():
    """Hole 50 as it was: as many blocks are read again as the window the keeper signs its notes with today."""
    original = Driver._read_new_blocks

    def read(self):
        self.longest_window = 0  # `_read_new_blocks` raises it to the window of today
        original(self)
    patch(Driver, "_read_new_blocks", read)


def d8_a_payment_counts_as_sent_afterwards():
    """Hole 48 as it was: a payment counts as sent once the node has taken it and has said how high the chain is."""
    def send_own(self, tx, coins, notes=(), small=0):
        res = self._hand_over(tx)
        if res is not None and not res.ok:
            raise Refused("x")
        self.coins.spend(coins)
        self.coins.add((tx.txid, len(tx.vout) - 1, tx.vout[-1].value), own=True)
        self.coins.own.update((tx.txid, vout) for vout in range(small))
        self.coins.small += [(tx.txid, vout, driver.HELP) for vout in range(small)]
        self.sent[tx.txid] = (tx, True, self.chain.height)
        for vout, note_hash in enumerate(notes):
            self.K.record_on_chain_payment(note_hash, tx.txid, vout)
    patch(Driver, "_send_own", send_own)


def d7_pays_in_the_order_read():
    """Demands are handled in the order in which the keeper read them, and not in the order in which their windows end."""
    patch(Driver, "_window_ends", lambda self, marker: 0)


def d8_every_demand_is_checked_for_every_note():
    """Hole 41 as it was: for every note that is due, every demand that waits is gone over and its signature checked."""
    original = Driver._needs_help

    def demanded(self):
        waiting = {}
        for marker, d in self.demands.items():
            rec = self.K.recs[d.note]
            if (self.chain.get_tx(marker[0]) is not None and self.chain.spender(*marker) is None
                    and driver.check_demand(rec.note, rec.sig, d.tx, self.K.chain_id) is None):
                waiting.setdefault(d.note, []).append(marker)
        return waiting
    patch(Driver, "_demanded", demanded)
    patch(Driver, "_needs_help", lambda self, marker: (self._demanded(), original(self, marker))[1])


def d8_the_node_is_asked_for_every_deposit():
    """Hole 42 as it was: for every deposit nobody has paid, the node is asked which of its invoices were paid."""
    def look(self, _only=None):
        for payment_hash, note_hash in list(self.deposits.items()):
            if payment_hash in self.node.settled:
                self.K.deposit_collected(note_hash)
                del self.deposits[payment_hash]
    patch(Driver, "_look_at_deposits", look)


def d8_the_node_is_asked_for_every_payment():
    """The same for payments: for every one under way, the node is asked how it stands."""
    def look(self, _only=None):
        for note_hash, payment_hash in list(self.flights.items()):
            p = self.node.payment(payment_hash)
            if p is not None and p.state == lightning.IN_FLIGHT:
                continue
            if p is not None and p.state == lightning.SUCCEEDED:
                self.K.learn(p.secret)
            else:
                self.K.payment_failed(note_hash)
            del self.flights[note_hash]
    patch(Driver, "_look_at_payments", look)


def d9_a_small_coin_is_cut_every_time():
    """Small coins are cut for the answers at every look, though some lie there from the time before."""
    original = Driver._what_is_due

    def what_is_due(self, plans):
        lying, self.coins.small = self.coins.small, []
        try:
            return original(self, plans)
        finally:
            self.coins.small = lying
    patch(Driver, "_what_is_due", what_is_due)


def d9_a_payment_under_way_holds_up_every_answer():
    """No small coin is cut for a note while a payment over Lightning for it is under way, though it can be answered."""
    original = Driver._what_is_due
    patch(Driver, "_what_is_due", lambda self, plans: original(self, [
        (marker, ("wait", "x") if marker in self.demands and self.demands[marker].note in self.flights else plan) for marker, plan in plans]))


def d9_small_coins_are_cut_one_by_one():
    """Hole 44 as it was: a small coin is cut when its answer goes out, each from the change of the one before."""
    due, helper = Driver._what_is_due, Driver._helper

    def cut_now(self):
        if helper(self) is None:
            self._cut_small_coins(1)
        return helper(self)
    patch(Driver, "_what_is_due", lambda self, plans: [row for row in due(self, plans) if row[0] != "help"])
    patch(Driver, "_helper", cut_now)


def d7_one_note_that_cannot_be_paid_holds_up_the_rest():
    """What is due is paid in order as far as the money goes, and whatever comes after the first that it does not
    reach waits with that one."""
    original = Driver._share_out

    def share_out(self, due):
        paying, small, left, why = original(self, due)
        stop = next((i for i, row in enumerate(due) if row in left and row[0] != "keep"), len(due))
        if stop == len(due):
            return paying, small, left, why
        paying, small, left, _why = original(self, due[:stop])
        return paying, small, left + due[stop:], why
    patch(Driver, "_share_out", share_out)


def d7_answers_go_before_payments():
    """In one look the answers that can be given go out first, and the notes that are due are paid after them."""
    original = Driver._pay_what_is_due

    def answer_demands(self):
        plans = [(marker, self._plan(marker)) for marker in sorted(self.demands, key=self._window_ends)]
        small = [row for row in self._what_is_due(plans) if row[0] == "help"]
        if small:
            self._cut_small_coins(len(small))
        for marker, plan in plans:
            if plan[0] in ("secret", "ref"):
                self._show(marker, plan)
        original(self, [(marker, plan) for marker, plan in plans if marker in self.demands])
    patch(Driver, "_answer_demands", answer_demands)


def d12_a_small_coin_takes_what_payments_need():
    """Small coins for answers are cut whatever that leaves for a note that is due before and cannot be paid yet."""
    original = Driver._what_is_due
    patch(Driver, "_what_is_due", lambda self, plans: sorted(original(self, plans), key=lambda row: row[0] != "help"))


def d12_help_is_reckoned_once_for_a_note():
    """The help an answer may need is reckoned once for a note, however many demands with small markers wait on it."""
    original = Driver._may_need
    patch(Driver, "_may_need", lambda self, note_hash, paid=False, markers=(): original(self, note_hash, paid, ()))


def d5_says_nothing_of_a_window_too_short():
    """The software starts over books that hold a note with a window too short for its reorg depth, and says nothing."""
    original = Driver.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.log.clear()
    patch(Driver, "__init__", init)


def the_chain_model_takes_a_row_of_any_length():
    """The keeper's node in the chain model has no limit on transactions that hang together (docs/BLOCKS.md)."""
    patch(chain, "MAX_CONNECTED", 10 ** 9)


def the_chain_model_takes_any_fee():
    """The keeper's node in the chain model takes a transaction however little it pays for its size."""
    patch(chain, "RELAY_FLOOR", 0)


def the_chain_model_takes_any_size():
    """The keeper's node in the chain model takes a transaction of any size."""
    patch(chain, "MAX_SIZE", 10 ** 9)


def the_chain_model_takes_any_size_together():
    """The keeper's node in the chain model has no limit on the size of what hangs together."""
    patch(chain, "MAX_CONNECTED_SIZE", 10 ** 9)


def the_chain_model_takes_dust():
    """The keeper's node in the chain model takes a transaction with an output of any size."""
    patch(chain, "DUST", 0)


def d7_a_payment_pays_a_flat_fee():
    """Hole 39 as it was: a payment pays one fee, however many notes it pays."""
    patch(receipts, "NOTE_FEE", 0)


def d7_further_coins_cost_nothing():
    """A payment pays one fee, however many coins it spends."""
    patch(receipts, "COIN_FEE", 0)
    patch(driver, "COIN_FEE", 0)


def k7_a_payment_pays_any_number_of_notes():
    """One transaction of the keeper's pays as many notes as are due, also at outputs no pointer can name."""
    patch(driver, "MAX_POINTER_VOUT", 10 ** 9)


def d2_off():
    _fits_with(check_hash=False)


def d3_off():
    """The keeper pays what the invoice asks, not what the note is for."""
    _fits_with(check_amount=False)
    patch(Driver, "_amount", lambda self, n, inv: inv.amount or n.amount)


def d5_off():
    _fits_with(check_wait=False)
    patch(Driver, "longest_wait_for", lambda self, window: 10 ** 6)  # nor does the node hold a payment to any limit


def d5_the_keepers_window():
    """A note's payments are allowed the keeper's window of today, not the window the note was signed with."""
    original = Driver.longest_wait_for
    patch(Driver, "longest_wait_for", lambda self, window: original(self, self.K.window))


def d6_on_chain_request_names_nothing():
    """A request to pay a note on the chain covers the note alone, so one signed before it was turned into new ones fits."""
    original = Driver._asked_by_owner

    def asked(self, verb, note_hash, details_of, thing, sig):
        return original(self, verb, note_hash, list if verb == "withdraw on chain" else details_of, thing, sig)
    patch(Driver, "_asked_by_owner", asked)


def d5_demand_off():
    _fits_with(check_demand=False)


def d7_reads_each_height_once():
    def read(self):
        for h, block in self.chain.blocks_from(self.read_to + 1):
            for tx in block:
                if len(tx.vout) < 2:
                    continue
                note_hash, tag = self.K.note_for_marker(tx.vout[0].spk), receipts.parse_tag(tx.vout[1].spk)
                if note_hash is not None and tag is not None:
                    self.demands[(tx.txid, 0)] = driver.Demand(note_hash, tag, tx, True)
            self.read_to = h
    patch(Driver, "_read_new_blocks", read)


def d7_never_sends_again():
    patch(Driver, "_look_at_sent", lambda self: None)


def d7_calls_a_dropped_payment_gone():
    """Hole 20 as it was: a payment of the keeper's that is not in the chain is called gone, and the note is owed again."""
    original = Driver._look_at_sent

    def look(self):
        for txid, (tx, own, _height) in list(self.sent.items()):
            if own and self.chain.get_tx(txid) is None:
                for h, r in self.K.recs.items():
                    if r.payout_at is not None and r.payout_at[0] == txid:
                        self.K.on_chain_payout_abandoned(h)
                        del self.sent[txid]
        original(self)
    patch(Driver, "_look_at_sent", look)


def d9_off():
    """The keeper pays with any coin of its own that is in the chain, however new and whoever made it."""
    def ready(self, coin):
        return self.chain.get_tx(coin[0]) is not None and self.chain.spender(coin[0], coin[1]) is None
    patch(Driver, "_ready", ready)


def d9_what_an_answer_leaves_is_spent_at_once():
    """What an answer leaves the keeper counts as a coin of the keeper's own making, though it rests on a marker."""
    original = driver.Coins.add
    patch(driver.Coins, "add", lambda self, coin, own=False: original(self, coin, True))


def d9_an_answer_takes_a_whole_coin():
    """An answer whose marker is too small is helped by whichever coin of the keeper's is at hand, with nothing cut off."""
    patch(Driver, "_helper", lambda self: self.coins.take(lambda n: driver.HELP, self._ready)[0])


def d5_no_reorg_margin():
    """Hole 22 as it was: a payment's longest wait keeps nothing back for a reorg."""
    original = Driver.longest_wait_for
    patch(Driver, "longest_wait_for", lambda self, window: original(self, window) + 3 * self.reorg_depth)


def d5_answer_not_buried():
    """The longest wait keeps the reorg depth back twice and not a third time: the answer is not buried in time."""
    original = Driver.longest_wait_for
    patch(Driver, "longest_wait_for", lambda self, window: original(self, window) + self.reorg_depth)


def d12_off():
    """Nothing is left for the notes with a payment under way or a demand running: whatever asks first is paid."""
    patch(Driver, "_must_keep", lambda self, paying: 0)


def d12_an_answer_takes_what_payments_need():
    """A payment that answers a demand leaves nothing for a note that is due before and cannot be paid yet."""
    original = Driver._what_is_due
    patch(Driver, "_what_is_due", lambda self, plans: [row for row in original(self, plans) if row[0] != "keep"])


def d12_every_payment_under_way_holds_demands_back():
    """Hole 46 as it was: a payment that answers a demand leaves what every note with a payment over Lightning under way
    may need, whether anybody has demanded it, and however long its window still is."""
    original = Driver._what_is_due

    def what_is_due(self, plans):
        due = original(self, plans)
        kept = {note_hash for what, note_hash, _sats in due if what == "keep"}
        return ([("keep", h, self._may_need(h)) for h in self.flights if h not in kept]
                + [row for row in due if row[0] == "keep"] + [row for row in due if row[0] != "keep"])
    patch(Driver, "_what_is_due", what_is_due)


def d12_a_demand_wakes_its_note_at_the_look():
    """Hole 45 as it was: the books hear of a demand's secret when they plan its answer, and not when it is read."""
    original = Driver._read_new_blocks

    def read(self):
        learn, self.K.learn = self.K.learn, lambda secret: None
        try:
            original(self)
        finally:
            self.K.learn = learn
    patch(Driver, "_read_new_blocks", read)


def d12_every_request_reads_the_window_again():
    """Hole 55 as it was: a request, refused and sent again as often as its sender likes, has the whole window read each time."""
    patch(Driver, "_read_if_new", lambda self: self._read_new_blocks())


def d12_a_request_looks_at_the_height_alone():
    """A request takes the chain for the one that was read if it is as high, though a reorg has put another block there."""
    patch(Driver, "_read_if_new", lambda self: self._read_new_blocks() if self.chain.height != self.read_to else None)


def d12_a_block_that_comes_meanwhile_counts_as_read():
    """The newest block is asked for after the reading, and not before it."""
    original = Driver._read_new_blocks

    def read(self):
        original(self)
        self.read_tip = self.chain.tip
    patch(Driver, "_read_new_blocks", read)


def d8_a_payment_asks_about_every_payment():
    """Hole 55, for Lightning: each payment has the node asked about every payment under way."""
    original = Driver._look_at_payments
    patch(Driver, "_look_at_payments", lambda self, notes=None: original(self))


def d8_new_notes_ask_about_every_deposit():
    """Hole 55, for the deposits: each request for new notes has the node asked about every deposit that waits."""
    original = Driver.reissue
    patch(Driver, "reissue", lambda self, note_hash, specs, sig: (self._look_at_deposits(), original(self, note_hash, specs, sig))[1])


def the_books_go_over_every_note():
    """Hole 47 as it was: to find the notes that name a hash, the books go over every note they ever signed."""
    patch(Keeper, "_naming", lambda self, payment_hash: list(self.recs.items()))


def every_secret_is_learned_again():
    """Hole 47, its other half: after a payment that was not made the books learn every secret they hold again."""
    original = Keeper.on_chain_payout_abandoned

    def abandoned(self, note_hash):
        was = self.recs[note_hash].state
        original(self, note_hash)
        if was == ON_CHAIN:
            for secret in list(self.secrets.values()):
                self.learn(secret)
    patch(Keeper, "on_chain_payout_abandoned", abandoned)


def the_audit_judges_old_notes_by_todays_setting():
    """The books' own check calls a note a contradiction if the keeper would not sign one so small today."""
    patch(Keeper, "audit", (lambda original: lambda self: (setattr(self, "least", self.min_note), original(self))[1])(Keeper.audit))


def d1_an_invoice_that_is_over_is_asked_about_for_ever():
    """A deposit whose invoice nobody can pay any more is asked about at every look."""
    def look(self, _only=None):
        over = self.node.invoices_over(set(self.deposits)) if self.deposits else {}
        for payment_hash, paid in over.items():
            if paid:
                self.K.deposit_collected(self.deposits.pop(payment_hash))
    patch(Driver, "_look_at_deposits", look)


def the_node_adapter_takes_any_block():
    """Hole 51 as it was: a block is kept that does not name the one before it."""
    def sync(self):
        tip = self.rpc("getblockcount")
        keep = min(self._synced, tip)
        while keep >= 0 and self._hashes[keep] != self.rpc("getblockhash", keep):
            keep -= 1
        if keep < self._synced:
            self._forget_after(keep)
        while self._synced < tip:
            h = self._synced + 1
            block_hash = self.rpc("getblockhash", h)
            r = node_chain.Reader(bytes.fromhex(self.rpc("getblock", block_hash, 0)))
            header = r.take(80)
            txs = [node_chain.parse_tx(r) for _ in range(r.cs())]
            self._blocks.append(txs)
            self._hashes.append(block_hash)
            self._roots.append(header[36:68])
            self._index(h, txs)
            self._synced = h
    patch(node_chain.NodeChain, "_sync", sync)


def lnd_is_asked_for_a_million():
    """Hole 52 as it was: LND is asked once for a great many rows from the start of its list. Here for ten."""
    patch(lnd_node.LndNode, "_list", lambda self, path, rows, most, after, **params: iter(
        self.rest.call("GET", path, params={**params, "index_offset": 0, most: 10}).get(rows, [])))


def lnd_may_pay_a_fee_on_top():
    """Hole 53 as it was: the keeper's LND node pays up to 100 sats of fee on top of every note."""
    patch(lnd_node, "FEE_LIMIT", 100)


def the_wallet_remembers_what_it_gave_out():
    """Hole 54 as it was: the wallet's list of its own hashes is what it remembers having given out."""
    def init(self, seed):
        self.seed, self.hashes = seed.encode(), set()

    def release_hash(self, i):
        h = sha256(self.secret("release", i))
        self.hashes.add(h)
        return h
    patch(wallet.UserSecrets, "__init__", init)
    patch(wallet.UserSecrets, "release_hash", release_hash)


def d12_a_request_leaves_nothing_for_demands():
    """A request leaves what notes with a payment under way need, and nothing for notes a demand is running on."""
    patch(Driver, "_must_keep", lambda self, paying: sum(self._may_need(h, h in paying) for h in self.flights))


def d12_a_paid_note_needs_nothing_more():
    """A note counts for nothing once it is paid on the chain, though the answer to a demand on it is still to come."""
    original = Driver._may_need

    def may_need(self, note_hash, paid=False, markers=()):
        return 0 if paid or self.K.recs[note_hash].state == ON_CHAIN else original(self, note_hash, paid, markers)
    patch(Driver, "_may_need", may_need)


def d7_a_spent_coin_stays_among_the_coins():
    """Hole 24 as it was: a coin that a transaction of the keeper's has spent stays among the coins it may pay with."""
    patch(driver.Coins, "spend", lambda self, coins: None)


def k7_unburied_payment_counts():
    """A payment is pointed at however newly it was made, the keeper's own or anybody's."""
    original = Keeper.plan_answer

    def plan(self, note_hash, secret, chain, demand_tx, buried=0):
        return original(self, note_hash, secret, chain, demand_tx, buried=0)
    patch(Keeper, "plan_answer", plan)


def answer_leaves_dust():
    """An answer pays for itself out of a marker however little is left over for the keeper."""
    patch(driver, "HELP", receipts.FEE + 1)


def d8_one_break_stops_the_rest():
    def answer_demands(self):
        plans = [(marker, self._plan(marker)) for marker in sorted(self.demands, key=self._window_ends)]
        self._pay_what_is_due(plans)
        for marker, plan in plans:
            if plan[0] in ("secret", "ref"):
                self._show(marker, plan)
    patch(Driver, "_answer_demands", answer_demands)


def d8_no_word_back_breaks_the_software():
    """A transaction that is handed to the chain with no word back is an error like any other, as it once was."""
    patch(Driver, "_hand_over", lambda self, tx: self.chain.submit(tx))


def d8_a_plain_no_counts_as_sent():
    """A transaction the chain refused outright is kept and counted as sent, like one with no word back."""
    def hand_over(self, tx):
        res = self.chain.submit(tx)
        return res if res.ok else None
    patch(Driver, "_hand_over", hand_over)


def d7_coin_listed_twice():
    """The keeper lists a coin each time it is made, even one it lists already or one its own transaction spent."""
    patch(driver.Coins, "add", lambda self, coin, own=False: (self.own.add(coin[:2]) if own else None,
                                                                self.coins.append(coin))[1])


def k12_any_object_is_a_secret():
    """The books take anything 32 long for a secret and hash it: text, or a list, too."""
    patch(Keeper, "_is_secret", lambda self, secret: len(secret) == 32)


def d8_only_a_refusal_is_undone():
    """What breaks after the books were told a note is being paid is left as it is, unless it was a refusal."""
    original = keeper.Keeper.on_chain_payout_abandoned

    def abandoned(self, note_hash):
        import sys
        why = sys.exc_info()[1]
        if why is None or isinstance(why, Refused):
            original(self, note_hash)
    patch(keeper.Keeper, "on_chain_payout_abandoned", abandoned)


def k11_invoice_off():
    patch(driver, "invoice_problem", lambda inv: None)


def k7_record_off():
    def record(self, note_hash, txid, vout):
        rec = self._rec(note_hash)
        if rec.state != ON_CHAIN:
            self.begin_on_chain_payout(note_hash)
        rec.payout_at = (txid, vout)
    patch(Keeper, "record_on_chain_payment", record)


def d4_failed_too_soon():
    def look(self, _only=None):
        for note_hash, payment_hash in list(self.flights.items()):
            p = self.node.payment(payment_hash)
            if p.state == lightning.SUCCEEDED:
                self.K.learn(p.secret)
            else:
                self.K.payment_failed(note_hash)
            del self.flights[note_hash]
    patch(Driver, "_look_at_payments", look)


def d4_success_without_the_secret():
    def look(self, _only=None):
        for note_hash, payment_hash in list(self.flights.items()):
            p = self.node.payment(payment_hash)
            if p.state == lightning.FAILED:
                self.K.payment_failed(note_hash)
            if p.state != lightning.IN_FLIGHT:
                del self.flights[note_hash]
    patch(Driver, "_look_at_payments", look)


def d6_off():
    patch(Driver, "_asked_by_owner", lambda self, verb, note_hash, details_of, thing, sig: None)


def d7_off():
    patch(Driver, "_read_new_blocks", lambda self: None)


def a_wallet_node_takes_too_little():
    """Not a rule of the keeper: BOLT 4's rule for a payee's node, which rule D1 leans on."""
    original = lightning.Lightning._arrive

    def _arrive(self, p):
        payee = self.nodes.get(p.payee)
        if payee and not payee.own_software and p.payment_hash in payee.known and p.payment_hash not in payee.settled:
            return self._take(p, payee.known[p.payment_hash])
        return original(self, p)
    patch(lightning.Lightning, "_arrive", _arrive)


# ------------------------------------------------------------------ other rules, broken one at a time


def k11_off_in(module):
    """The rule about what Bitcoin can carry out, switched off in one of the three places that must enforce it."""
    return lambda: patch(module, "note_problem", lambda n: None)


def a_label_is_whatever_this_python_prints():
    """Hole 56: the rule as it was, which asks the Unicode tables of the machine."""
    patch(receipts, "is_plain", lambda text, longest: isinstance(text, str) and text.isprintable() and len(text) <= longest)


def judge_reads_plain_no_only():
    patch(receipts, "_reads_as_true", lambda item: item != b"")


def address_without_wait():
    patch(Note, "pay_script", lambda self: script(push(self.hash()), OP_DROP, push(self.user), OP_CHECKSIG))


def hash_lock_of_any_length():
    def htlc_script(h, claimer, refunder, wait):
        return script(OP_IF, OP_SHA256, push(h), OP_EQUALVERIFY, push(claimer), OP_CHECKSIG,
                      OP_ELSE, push_num(wait), OP_CSV, OP_DROP, push(refunder), OP_CHECKSIG, OP_ENDIF)
    for module in (receipts, tests):
        patch(module, "htlc_script", htlc_script)


def coinbase_counts_as_a_demand():
    patch(Tx, "is_coinbase", property(lambda self: False))


def watcher_takes_the_first_note_filed():
    first = staticmethod(lambda filed, demand_tx: ((filed if isinstance(filed, list) else [filed]) or [None])[0])
    patch(watcher.Watcher, "_named_by_marker", first)


def keeper_plans_without_looking_at_the_demand():
    original = Keeper.plan_answer

    def plan_answer(self, h, secret, chain, demand_tx, **kw):
        rec = self.recs.get(h)
        if rec is not None and len(secret) == 32:  # as if whatever carries the secret were a demand
            demand_tx = tests.demand_for(rec.note, secret)
        return original(self, h, secret, chain, demand_tx, **kw)
    patch(Keeper, "plan_answer", plan_answer)


def proof_believes_the_witness():
    def read_evidence(n, spend, lookup):
        w = spend.vin[0].witness
        if len(w) == 3 and not receipts._reads_as_true(w[1]):
            return None  # "the file says this was the user's take-back, so it shows nothing"
        return receipts.read_evidence(n, spend, lookup)
    patch(proof, "read_evidence", read_evidence)


def proof_counts_characters():
    """Hole 57: the rule as it was. An entry of a branch was anything that is 64 characters long."""
    patch(proof, "HASH", re.compile("(?s).{64}"))


def proof_takes_any_shape():
    patch(proof, "proof_problem", lambda p: None)


def _wallet_ignoring(**forced):
    original = tests.check_note
    patch(tests, "check_note", lambda n, sig, **kw: original(n, sig, **{**kw, **forced}))


class _Everything:
    def __contains__(self, item):
        return True


def u4_own_hash_off():
    _wallet_ignoring(my_hashes=())


def u5_my_address_off():
    _wallet_ignoring(my_addresses=_Everything())


def u6_max_window_off():
    _wallet_ignoring(max_window=10 ** 12)


def d11_off():
    """The keeper's LND node pays an invoice's text without reading it, though the rules looked only at its fields."""
    patch(lnd_node.LndNode, "_says", lambda self, inv: None)


def d11_part_of_a_sat():
    """The keeper's LND node reads an invoice's amount in whole sats, and misses that its text asks for a part of one more."""
    original = lnd_node.LndNode.decode

    def decode(self, payment_request):
        call = self.rest.call
        self.rest.call = lambda *a, **kw: {k: v for k, v in call(*a, **kw).items() if k != "num_msat"}
        try:
            return original(self, payment_request)
        finally:
            del self.rest.call
    patch(lnd_node.LndNode, "decode", decode)


def u4_u6_given_nothing():
    """The wallet's check runs when it is given nothing for the two things only the wallet knows, and checks neither."""
    original = tests.check_note
    patch(tests, "check_note", lambda n, sig, *, min_window=1, my_hashes=(), **kw:
          original(n, sig, min_window=min_window, my_hashes=my_hashes, **kw))


def u10_off():
    """The wallet calls any invoice that comes with a signed note a promise, whatever the invoice says."""
    def promise_or_gift(n, sig, *, invoice_hash, invoice_amount, invoice_text, **agreed):
        if n is None or sig is None:
            return ["U10: no note"]
        return wallet.check_note(n, sig, activate=n.activate, amount=n.amount, **agreed)
    patch(tests, "promise_or_gift", promise_or_gift)


MUTANTS = [
    ("K2 off: a note can be turned into new notes twice", k2_off, attacker),
    ("K3 off: new notes may add up to more than the old one", k3_off, attacker),
    ("K4 off: a release secret is paid out and also wakes new notes", k4_off, attacker),
    ("K6 off: an invoice is paid again while a payment for the note is in flight", k6_once_off, attacker),
    ("K7 off: the keeper plans a pointer at an output number it cannot write", k7_range_off, attacker),
    ("K12 off: the keeper takes something that is not 32 bytes for a secret", k12_off, attacker),
    ("K12 weak: the books take anything 32 long for a secret, and break on text", k12_any_object_is_a_secret,
     the_test("odd_secrets_hashes_and_payout_names_are_refused_not_crashes")),
    ("K13 weak: anybody can work out the secret that wakes a deposit", secrets_from_what_is_public,
     the_test("a_deposits_secret_cannot_be_worked_out_from_what_is_public")),
    ("K5 off: a note is signed on a hash whose secret the keeper already knows", k5_known_secret_off, attacker),
    ("K5 off: a note is signed on a hash whose secret the keeper already knows", k5_known_secret_off, driver_attacker),
    ("K5 off: a note is signed on a hash whose secret the keeper already knows", k5_known_secret_off,
     the_test("no_note_is_born_ended")),
    ("K13 off: a note that is no deposit is woken as if its deposit had been collected", k13_off, attacker),
    ("K13 off, and the books' audit blind: the money alone shows it", k13_off_and_no_audit, attacker),
    ("K1 off: a note is turned into no notes at all", k1_none_off, attacker),
    ("a call about a note the keeper never signed breaks the books", unknown_note_breaks_the_books, attacker),
    ("K13 off: a note that is no deposit is woken as if its deposit had been collected", k13_off,
     the_test("only_its_activation_secret_wakes_a_note")),
    ("the books' audit sees nothing", audit_sees_nothing, the_test("the_books_can_check_themselves")),
    ("K8 off: notes made from a collected note still wake", k8_off, attacker),
    ("K9 off: a second demand is paid before the first payout confirms", k9_off, attacker),
    ("K9 off: a demand is paid on the chain while Lightning is in flight", lightning_wait_off, attacker),
    ("payout guard off: any note can be paid on the chain, whatever its state", payout_guard_off, attacker),
    ("secrets wake notes but end none", secrets_end_nothing, attacker),
    ("D1 off: a deposit's invoice states no amount", d1_no_amount, driver_attacker),
    ("D1 off: a deposit is called collected before the node was paid", d1_collected_unseen, driver_attacker),
    ("D1's ground gone: the keeper's node takes a payment for less than its invoice asks", a_wallet_node_takes_too_little,
     driver_attacker),
    ("D2 off: the keeper pays an invoice for another hash", d2_off, driver_attacker),
    ("D3 off: the keeper pays what the invoice asks, not what the note is for", d3_off, driver_attacker),
    ("D3 off: the keeper pays what the invoice asks, not what the note is for", d3_off,
     the_test("the_keeper_pays_exactly_the_note", driver_tests)),
    ("D4 off: a payment still in flight is called failed", d4_failed_too_soon, driver_attacker),
    ("D4 off: a payment that went through is never told to the books", d4_success_without_the_secret, driver_attacker),
    ("D5 off: no limit on how long a payment may stay locked", d5_off, driver_attacker),
    ("D5 off: no limit on how long a payment may stay locked", d5_off,
     the_test("no_payment_can_outlast_the_window", driver_tests)),
    ("D5 off: a payment starts while a demand on the note is waiting", d5_demand_off,
     the_test("no_payment_starts_while_a_demand_on_the_note_is_running", driver_tests)),
    ("D7 off: the keeper reads each height once, whatever a reorg puts there later", d7_reads_each_height_once,
     the_test("the_keeper_reads_a_chain_that_was_rewound", driver_tests)),
    ("D7 off: an answer that dropped out of the chain is not sent again", d7_never_sends_again,
     the_test("the_keeper_reads_a_chain_that_was_rewound", driver_tests)),
    ("D7 off: a payment that is not in the chain is called gone, and the note is owed again",
     d7_calls_a_dropped_payment_gone, the_test("a_payment_that_dropped_out_is_never_called_gone", driver_tests)),
    ("K7 weak: a payment is pointed at before it is buried", k7_unburied_payment_counts,
     the_test("an_answer_points_only_at_a_payment_that_is_buried", driver_tests)),
    ("K7 weak: a payment is pointed at before it is buried", k7_unburied_payment_counts,
     the_test("no_pointer_at_a_payment_the_user_can_take_away", driver_tests)),
    ("K7 weak: a payment is pointed at before it is buried", k7_unburied_payment_counts,
     the_test("a_payment_by_somebody_else_counts_once_it_is_buried", driver_tests)),
    ("D5 off: a payment's longest wait keeps nothing back for a reorg", d5_no_reorg_margin,
     the_test("a_reorg_cannot_shorten_the_time_a_payment_was_given", driver_tests)),
    ("D5 weak: the longest wait keeps nothing back for the answer to be buried before the take-back is valid",
     d5_answer_not_buried, the_test("an_answer_is_buried_before_the_take_back_is_valid", driver_tests)),
    ("D7 weak: a coin that a transaction of the keeper's spent stays among the coins it pays with",
     d7_a_spent_coin_stays_among_the_coins,
     the_test("a_coin_a_transaction_of_the_keeper_spent_is_never_spent_again", driver_tests)),
    ("D7 weak: a payment leaves a change too small for a node to pass on", payments_leave_any_change,
     the_test("a_small_marker_is_helped_by_a_small_coin", driver_tests)),
    ("D9 weak: an answer whose marker is too small takes a whole coin of the keeper's", d9_an_answer_takes_a_whole_coin,
     the_test("a_small_marker_is_helped_by_a_small_coin", driver_tests)),
    ("an answer whose marker is too small gets no help", no_help_for_a_small_marker,
     the_test("one_demand_that_cannot_be_handled_does_not_stop_the_next", driver_tests)),
    ("an answer leaves the keeper a coin too small for a node to pass on", answer_leaves_dust,
     the_test("an_answer_never_leaves_the_keeper_dust", driver_tests)),
    ("D5 weak: a transaction no watcher counts as a demand holds a note's payments", d5_any_demand_holds_payments,
     the_test("only_a_demand_the_watcher_counts_holds_a_payment_back", driver_tests)),
    ("D9 off: the keeper pays with a coin that a reorg can take away", d9_off,
     the_test("the_keeper_spends_only_coins_that_no_reorg_can_take_away", driver_tests)),
    ("D9 weak: what an answer leaves the keeper is spent before it is buried", d9_what_an_answer_leaves_is_spent_at_once,
     the_test("the_keeper_spends_only_coins_that_no_reorg_can_take_away", driver_tests)),
    ("D8 off: a transaction handed over with no word back breaks the software", d8_no_word_back_breaks_the_software,
     the_test("a_transaction_handed_over_with_no_word_back_counts_as_sent", driver_tests)),
    ("D8 weak: a transaction the chain refused outright counts as sent", d8_a_plain_no_counts_as_sent,
     the_test("one_demand_that_cannot_be_handled_does_not_stop_the_next", driver_tests)),
    ("D7 weak: every note that is due is paid with a transaction of its own", d7_a_payment_for_each_note,
     the_test("notes_due_at_one_look_are_paid_with_one_transaction", driver_tests)),
    ("D7 weak: a note that cannot be paid now holds up the notes after it", d7_one_note_that_cannot_be_paid_holds_up_the_rest,
     the_test("a_note_that_cannot_be_paid_now_does_not_keep_the_next_from_being_paid", driver_tests)),
    ("K7 off: one payment of the keeper's pays notes at outputs no pointer can name", k7_a_payment_pays_any_number_of_notes,
     the_test("one_payment_pays_at_most_256_notes", driver_tests)),
    ("D7 weak: in one look the answers go out before the notes that are due are paid", d7_answers_go_before_payments,
     the_test("at_the_limit_of_a_row_the_payment_goes_first", driver_tests)),
    ("the chain model takes a row of any length into one block, where a node takes 64",
     the_chain_model_takes_a_row_of_any_length,
     the_test("a_block_held_open_takes_what_is_handed_over_together", driver_tests)),
    ("the chain model takes a row of any length into one block, where a node takes 64",
     the_chain_model_takes_a_row_of_any_length,
     the_test("a_row_longer_than_a_node_takes_waits_for_a_block", driver_tests)),
    ("the chain model's node takes a transaction that pays less than a node's floor for its size",
     the_chain_model_takes_any_fee, the_test("a_block_held_open_takes_what_is_handed_over_together", driver_tests)),
    ("the chain model's node takes a transaction with an output that is dust",
     the_chain_model_takes_dust, the_test("a_block_held_open_takes_what_is_handed_over_together", driver_tests)),
    ("the chain model's node takes a transaction of any size",
     the_chain_model_takes_any_size, the_test("a_block_held_open_takes_what_is_handed_over_together", driver_tests)),
    ("the chain model's node takes any size of what hangs together in no block yet",
     the_chain_model_takes_any_size_together, the_test("a_block_held_open_takes_what_is_handed_over_together", driver_tests)),
    ("D7 off: a payment spends any number of coins, and no node passes it on", d7_a_payment_spends_any_number_of_coins,
     the_test("a_payment_spends_no_more_coins_than_a_node_passes_on", driver_tests)),
    ("D7 weak: what the coins of one payment do not cover waits for the next block", d7_one_payment_a_look,
     the_test("a_payment_spends_no_more_coins_than_a_node_passes_on", driver_tests)),
    ("D9 weak: small coins are cut one by one, each from the change of the one before", d9_small_coins_are_cut_one_by_one,
     the_test("many_demands_with_small_markers_do_not_hold_up_an_honest_one", driver_tests)),
    ("D9 weak: a payment under way holds up an answer that could be given", d9_a_payment_under_way_holds_up_every_answer,
     the_test("a_note_that_can_be_answered_is_not_held_up_by_a_payment_under_way", driver_tests)),
    ("D7 off: any number of notes is paid on request between two looks, and they fill the row", d7_requests_fill_the_row,
     the_test("requests_do_not_take_the_row_that_a_demand_needs", driver_tests)),
    ("D7 weak: as many blocks are read again as the window of today", d7_reads_back_the_window_of_today,
     the_test("a_demand_on_an_older_note_with_a_longer_window_is_read_again", driver_tests)),
    ("D8 weak: a payment counts as sent once the node has answered, and not before", d8_a_payment_counts_as_sent_afterwards,
     the_test("nothing_is_paid_twice_whichever_question_gets_no_reply", driver_tests)),
    ("D12 weak: a demand that wakes its note counts only from the look", d12_a_demand_wakes_its_note_at_the_look,
     the_test("a_demand_that_wakes_its_note_counts_from_the_block_it_is_in", driver_tests)),
    ("D12 wrong: every payment under way holds demands back", d12_every_payment_under_way_holds_demands_back,
     the_test("a_payment_under_way_does_not_hold_back_a_demand_that_is_due_first", driver_tests)),
    ("D12 slow: every request has the whole window read again", d12_every_request_reads_the_window_again,
     the_test("a_request_reads_what_is_new_and_asks_about_itself", driver_tests)),
    ("D12 weak: a request looks at the height of the chain and not at its newest block", d12_a_request_looks_at_the_height_alone,
     the_test("a_request_sees_every_block_that_is_new", driver_tests)),
    ("D12 weak: a block that comes while others are read counts as read", d12_a_block_that_comes_meanwhile_counts_as_read,
     the_test("a_request_sees_every_block_that_is_new", driver_tests)),
    ("D8 slow: each payment has the node asked about every payment", d8_a_payment_asks_about_every_payment,
     the_test("a_request_reads_what_is_new_and_asks_about_itself", driver_tests)),
    ("D8 slow: each request for new notes has the node asked about every deposit", d8_new_notes_ask_about_every_deposit,
     the_test("a_request_reads_what_is_new_and_asks_about_itself", driver_tests)),
    ("the books go over every note to find those that name a hash", the_books_go_over_every_note,
     the_test("what_one_request_costs_does_not_grow_with_what_strangers_left", driver_tests)),
    ("the books learn every secret again after a payment that was not made", every_secret_is_learned_again,
     the_test("what_one_request_costs_does_not_grow_with_what_strangers_left", driver_tests)),
    ("the books' own check judges old notes by today's setting", the_audit_judges_old_notes_by_todays_setting,
     the_test("the_books_can_check_themselves")),
    ("D1 weak: an invoice that nobody can pay any more is asked about for ever", d1_an_invoice_that_is_over_is_asked_about_for_ever,
     the_test("a_look_asks_the_node_once_and_not_for_every_note", driver_tests)),
    ("the node adapter keeps a block that does not name the one before it", the_node_adapter_takes_any_block,
     the_test("a_reorg_while_the_chain_is_read_leaves_nothing_of_the_old_fork")),
    ("D4 weak: LND is asked once for many rows from the start of its list", lnd_is_asked_for_a_million, the_test("plumbing", ln_tests)),
    ("D3 weak: LND may pay a fee on top of the note's amount", lnd_may_pay_a_fee_on_top, the_test("plumbing", ln_tests)),
    ("U4 weak: a wallet knows only the hashes it remembers having given out", the_wallet_remembers_what_it_gave_out,
     the_test("a_wallet_made_again_from_its_seed_knows_its_own_hashes")),
    ("D7 weak: one payment is made at a look, and what it cannot pay waits for the next block", d7_one_payment_a_look,
     the_test("many_small_notes_do_not_hold_up_an_honest_one", driver_tests)),
    ("D7 weak: demands are handled in the order they were read, not the order their windows end",
     d7_pays_in_the_order_read,
     the_test("a_keeper_that_is_short_pays_the_demand_whose_window_ends_first", driver_tests)),
    ("D8 weak: every demand that waits is checked again for every note that is due",
     d8_every_demand_is_checked_for_every_note, the_test("a_look_costs_no_more_than_its_demands", driver_tests)),
    ("D8 weak: the keeper's node is asked for all its paid invoices once for every deposit that nobody has paid",
     d8_the_node_is_asked_for_every_deposit, the_test("a_look_asks_the_node_once_and_not_for_every_note", driver_tests)),
    ("D8 weak: the keeper's node is asked for every payment under way how it stands",
     d8_the_node_is_asked_for_every_payment, the_test("a_look_asks_the_node_once_and_not_for_every_note", driver_tests)),
    ("D9 weak: a small coin is cut for an answer each time it is tried", d9_a_small_coin_is_cut_every_time,
     the_test("a_small_coin_that_was_not_used_is_used_next_time", driver_tests)),
    ("D7 weak: a payment pays the same fee however many notes it pays", d7_a_payment_pays_a_flat_fee,
     the_test("a_payment_for_many_notes_pays_for_its_size", driver_tests)),
    ("D7 weak: a payment pays the same fee however many coins it spends", d7_further_coins_cost_nothing,
     the_test("a_payment_for_many_notes_pays_for_its_size", driver_tests)),
    ("D12 weak: a small coin for an answer takes what notes with a payment under way may need",
     d12_a_small_coin_takes_what_payments_need,
     the_test("a_small_coin_leaves_what_payments_under_way_need", driver_tests)),
    ("D12 weak: the help an answer may need is reckoned once for a note, not for each demand that waits",
     d12_help_is_reckoned_once_for_a_note,
     the_test("a_request_leaves_help_for_every_answer_that_waits", driver_tests)),
    ("D5 weak: the software says nothing of a note whose window is too short for its reorg depth",
     d5_says_nothing_of_a_window_too_short,
     the_test("a_window_too_short_for_the_reorg_depth_costs_a_default", driver_tests)),
    ("D7 weak: a coin is listed again when the same transaction is made again", d7_coin_listed_twice,
     the_test("a_coin_is_listed_once", driver_tests)),
    ("D8 off: one demand that breaks the software stops every demand behind it", d8_one_break_stops_the_rest,
     the_test("one_demand_that_cannot_be_handled_does_not_stop_the_next", driver_tests)),
    ("D8 off: what breaks after the books were told is not undone", d8_only_a_refusal_is_undone,
     the_test("one_demand_that_cannot_be_handled_does_not_stop_the_next", driver_tests)),
    ("K11 off: the keeper's software acts on an invoice it cannot read", k11_invoice_off,
     the_test("a_request_that_cannot_be_read_changes_nothing", driver_tests)),
    ("K7 off: the books take note of a payout they could never show", k7_record_off,
     the_test("a_payment_the_keeper_cannot_point_at_does_not_count")),
    ("D6 off: anyone may ask about any note", d6_off, the_test("only_the_holder_of_a_note_may_ask", driver_tests)),
    ("D6 weak: a request to pay a note on the chain still fits after the note was turned into new ones",
     d6_on_chain_request_names_nothing, the_test("a_request_to_pay_on_the_chain_names_what_it_voids", driver_tests)),
    ("D5 weak: a note's payments are allowed the keeper's window of today, not the note's own", d5_the_keepers_window,
     the_test("a_note_keeps_the_window_it_was_signed_with", driver_tests)),
    ("D5 weak: the longest wait keeps nothing back for the answer to be buried before the take-back is valid",
     d5_answer_not_buried, the_test("an_answer_is_buried_before_the_take_back_is_valid", driver_tests)),
    ("D12 off: a request takes what notes with a payment under way, or a demand running, may need", d12_off,
     the_test("a_request_never_takes_what_a_demand_may_need", driver_tests)),
    ("D12 off: a request takes what notes with a payment under way, or a demand running, may need", d12_off,
     the_test("no_payment_starts_that_the_keeper_could_not_pay_for_on_the_chain", driver_tests)),
    ("D12 off: a request takes what notes with a payment under way, or a demand running, may need", d12_off,
     driver_attacker_on_a_keeper_that_holds_little),
    ("D12 weak: a request leaves nothing for a note that a demand is running on", d12_a_request_leaves_nothing_for_demands,
     driver_attacker_on_a_keeper_that_holds_little),
    ("D9 weak: an answer whose marker is too small takes a whole coin of the keeper's", d9_an_answer_takes_a_whole_coin,
     driver_attacker_on_a_keeper_that_holds_little),
    ("D12 weak: a payment that answers a demand takes what notes with a payment under way may need",
     d12_an_answer_takes_what_payments_need,
     the_test("an_answer_on_one_note_leaves_what_payments_under_way_need", driver_tests)),
    ("D12 weak: a request leaves nothing for a note that a demand is running on", d12_a_request_leaves_nothing_for_demands,
     the_test("no_payment_starts_that_the_keeper_could_not_pay_for_on_the_chain", driver_tests)),
    ("D12 weak: a note that is paid counts for nothing, though its answer is still to come",
     d12_a_paid_note_needs_nothing_more, the_test("a_note_that_is_paid_still_needs_its_answer", driver_tests)),
    ("D11 off: the keeper's LND node pays an invoice's text that says something else than its fields", d11_off,
     the_test("plumbing", ln_tests)),
    ("D11 weak: the keeper's LND node misses that an invoice's text asks for a part of a sat more", d11_part_of_a_sat,
     the_test("plumbing", ln_tests)),
    ("D7 off: the keeper never reads the chain for demands", d7_off, driver_attacker),
    ("D7 off: the keeper reads each height once, whatever a reorg puts there later", d7_reads_each_height_once,
     driver_attacker),
    ("D5 off: a payment's longest wait keeps nothing back for a reorg", d5_no_reorg_margin, driver_attacker),
    ("D5 weak: the longest wait keeps nothing back for the answer to be buried before the take-back is valid",
     d5_answer_not_buried, driver_attacker),
    ("K7 weak: a payment is pointed at before it is buried", k7_unburied_payment_counts, driver_attacker),
    ("D7 off: an answer that dropped out of the chain is not sent again", d7_never_sends_again,
     driver_attacker_with_a_miner_that_leaves_out),
    ("D7 off: a payment that is not in the chain is called gone, and the note is owed again",
     d7_calls_a_dropped_payment_gone, driver_attacker_with_a_miner_that_leaves_out),
    ("K7 weak: a payment is pointed at before it is buried", k7_unburied_payment_counts,
     driver_attacker_with_a_miner_that_leaves_out),
    ("D7 off: the keeper never reads the chain for demands", d7_off,
     the_test("every_kind_of_demand_is_answered_in_time", driver_tests)),
    ("K11 off: the keeper signs a window Bitcoin cannot enforce", k11_off_in(keeper),
     the_test("a_note_bitcoin_cannot_carry_out_is_refused")),
    ("the wallet takes a note Bitcoin cannot carry out", k11_off_in(wallet),
     the_test("a_note_bitcoin_cannot_carry_out_is_refused")),
    ("the watcher judges a note Bitcoin cannot carry out", k11_off_in(receipts),
     the_test("a_note_bitcoin_cannot_carry_out_is_refused")),
    ("the judge asks the machine it runs on which characters a label may have", a_label_is_whatever_this_python_prints,
     the_test("a_note_bitcoin_cannot_carry_out_is_refused")),
    ("the note's address has no wait, so a payment can be moved unconfirmed", address_without_wait,
     the_test("a_note_address_demands_a_one_block_wait")),
    ("the judge takes a take-back with an odd form of no for an answer", judge_reads_plain_no_only,
     the_test("judge_reads_the_branch_the_script_took")),
    ("a hash-locked coin opens to a secret of any length", hash_lock_of_any_length,
     the_test("a_hash_lock_opens_only_to_32_bytes")),
    ("a miner's coinbase counts as a demand", coinbase_counts_as_a_demand,
     the_test("a_coinbase_cannot_be_a_demand")),
    ("K7 off: the keeper sets out to pay something that is not a demand", keeper_plans_without_looking_at_the_demand,
     the_test("a_coinbase_cannot_be_a_demand")),
    ("the watcher judges by whichever note was filed first", watcher_takes_the_first_note_filed,
     the_test("a_wrong_note_filed_under_a_demand_hides_nothing")),
    ("the proof checker believes the witness in the file", proof_believes_the_witness,
     the_test("a_default_proof_cannot_be_forged_or_bent")),
    ("the proof checker takes a height counted from the end", proof_takes_any_shape,
     the_test("a_default_proof_cannot_be_forged_or_bent")),
    ("the proof checker counts the characters of a branch's entry, and not its bytes", proof_counts_characters,
     the_test("a_default_proof_cannot_be_forged_or_bent")),
    ("U4 off: the wallet does not look for its own hashes in an invoice", u4_own_hash_off,
     the_test("an_invoice_locked_to_my_own_hash_is_refused")),
    ("U5 off: the wallet takes a note that somebody else can void", u5_my_address_off,
     the_test("whoever_holds_the_old_address_can_void_the_new_notes")),
    ("U6 off: the wallet takes a window of any length", u6_max_window_off,
     the_test("user_rules_catch_every_changed_field")),
    ("U4 and U6 weak: the wallet's check runs when it is given nothing for what only the wallet knows",
     u4_u6_given_nothing, the_test("the_wallet_check_cannot_leave_out_what_only_the_wallet_knows")),
    ("U10 off: the wallet calls an invoice a promise without reading the invoice", u10_off,
     the_test("a_wallet_can_tell_a_promise_from_a_gift")),
    ("U10 off: whoever is to be paid hands out an invoice without reading it", u10_off,
     the_test("whoever_is_to_be_paid_reads_the_invoice_first")),
    ("K14 off: a note names an invoice of the keeper's own for another amount", k14_any_amount, attacker),
    ("K14 off: a note names an invoice of the keeper's own for another amount", k14_any_amount,
     the_test("one_user_of_a_keeper_pays_another")),
    ("K14 off: two notes name one invoice of the keeper's own", k14_two_notes_name_one_invoice,
     the_test("one_user_of_a_keeper_pays_another")),
    ("K14 off: the keeper opens its invoice's secret while the paying note is not live",
     k14_pays_while_the_note_is_not_live, attacker),
    ("K14 off: the keeper opens its invoice's secret while the paying note is not live",
     k14_pays_while_the_note_is_not_live, driver_attacker),
    ("K14 off: the keeper opens its invoice's secret while the paying note is not live",
     k14_pays_while_the_note_is_not_live, the_test("one_user_of_a_keeper_pays_another")),
    ("K14 off: the keeper opens its invoice's secret for a note that has ended", k14_pays_for_a_note_that_is_not_asleep,
     the_test("one_user_of_a_keeper_pays_another")),
    ("K14 off: a deposit that a note is to pay is collected from outside as well", k14_collected_from_outside_as_well,
     attacker),
    ("K14 off: a deposit that a note is to pay is collected from outside as well", k14_collected_from_outside_as_well,
     the_test("one_user_of_a_keeper_pays_another")),
    ("K14 off: an invoice of the keeper's own is paid over Lightning", k14_paid_over_lightning_as_well,
     the_test("one_user_of_a_keeper_pays_another")),
    ("D10 off: an invoice that a note is to pay stays open at the keeper's node", d10_the_invoice_is_not_dropped,
     the_test("an_invoice_the_keeper_has_paid_inside_stays_out_of_reach", driver_tests)),
    ("D6 off: anybody who has seen an invoice of the keeper's own can name it, without its owner's consent",
     d6_no_consent_needed, the_test("one_user_pays_another_through_the_keepers_own_invoice", driver_tests)),
    ("D10 off: an invoice that a note is to pay stays open at the keeper's node", d10_the_invoice_is_not_dropped,
     driver_attacker),
    ("D10 weak: the invoice is dropped before the books have checked the request",
     d10_dropped_before_the_books_have_checked, the_test("one_user_pays_another_through_the_keepers_own_invoice", driver_tests)),
    ("D10 weak: a node that will not drop the invoice is ignored", d10_a_node_that_will_not_drop_is_ignored,
     the_test("an_invoice_the_keeper_has_paid_inside_stays_out_of_reach", driver_tests)),
]

if __name__ == "__main__":
    detectors = {}
    for _name, _breaker, detector in MUTANTS:
        detectors.setdefault(detector.__name__, detector)
    for name, detector in detectors.items():
        assert not detector(), f"with no rule broken, {name} must find nothing"
    attackers = sum("attacker" in name for name in detectors)
    print(f"  ok  with no rule broken, the {attackers} attackers and the {len(detectors) - attackers} rule tests find nothing")
    missed = 0
    for name, breaker, detector in MUTANTS:
        breaker()
        try:
            caught = detector()
        except Exception as e:  # the mutant broke the test instead of failing it
            caught = None
            why = f"{type(e).__name__}: {e}"
        restore()
        if caught is None:
            print(f"  INVALID {name}  ({why})")
        else:
            print(f"  {'ok ' if caught else 'MISSED'} {name}")
        missed += not caught
    # A break that more than one test or attacker has to notice is in the list once for each of them. So the list
    # is longer than the number of ways in which a rule is broken, and the last line says both.
    ways = len({id(breaker) for _name, breaker, _detector in MUTANTS})
    print(f"\n{ways} ways of breaking a rule, each held against every test or attacker that has to notice it: "
          f"{len(MUTANTS) - missed} of {len(MUTANTS)} caught")
    sys.exit(1 if missed else 0)

"""group_keeper.py: the keeper's software of proto/driver.py, taught to answer a group, as "What the keeper's software would do" has it. The reviewer's.

    "It treats the group as a demand on each note in it. What is owed is paid in the next block, 256 notes to a transaction, as it does now. It answers
    when it has something to show for every note that counts. If that does not happen in time, it answers at the last safe block with what it has."

Nothing in proto/ is changed. Each note of a group is given to the software as a demand of its own (a key that looks like the group's marker and knows
its note), so the books, the payments, the order in which things are paid and the rules about requests are the project's. New here are three things: the
reading of lists, the one answer for all, and the last safe block.

The last safe block: an answer in block A is buried R deep when the tip is A + R, and the first take-back is valid in block D + window. So A + R < D +
window, and A = D + window - R - 1 is the last.
"""
import sys

sys.argv = [sys.argv[0], "--attacks", "0", "0"]  # driver_tests runs its tests when it is imported, unless it is asked for attacks only
from group_judge import *  # noqa: E402

import keeper as keeper_module  # noqa: E402

keeper_module.Note = GroupNote  # the books sign notes with the two new terms

import driver as driver_module  # noqa: E402
import driver_tests  # noqa: E402
from btc import OP_CHECKSIG, Key, script, push, sign_input, single_key_script  # noqa: E402
from driver import DUST, HELP, Demand, Driver  # noqa: E402
from driver_tests import World, signed  # noqa: E402
from keeper import DEAD, DORMANT, LIVE, ON_CHAIN, PAYING, REISSUED, Refused  # noqa: E402
from receipts import FEE, build_demand, marker_script, payment_fee, tag_output  # noqa: E402

RATE = 600 / 165  # sats per vbyte that the prototype pays: 600 sats for a plain payment of one note
GOOD = (PAID, PAID_EARLIER, SETTLED, VOID)


class Of(tuple):
    """(txid, 0) of a group's marker, for one note of the group."""

    def __new__(cls, txid, note):
        self = super().__new__(cls, (txid, 0))
        self.note = note
        return self

    def __eq__(self, other):
        return isinstance(other, Of) and tuple(self) == tuple(other) and self.note == other.note

    def __ne__(self, other):
        return not self == other

    def __hash__(self):
        return hash((self[0], self.note))


class GroupDriver(Driver):
    pay_late_ones_together = False  # a fix that a5 tries
    wait_for_what_is_paid = False  # a fix that a15 tries: at the last safe block, do not give up a note whose payment is in the chain and not buried yet
    rows_of_their_own = False  # a fix that a14 tries: pay from whole coins that hang on nothing before the change of a payment made in the same look
    no_request_while_demanded = False  # a fix that a19 tries: a note that a demand at hand names is not paid on request
    half_will_do = False  # a fault put in on purpose, for a9
    grace = GRACE

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.groups = {}  # txid of a group's demand -> (its transaction, window, poster, payload, {note hash: secret} for the notes that count)
        self.ready = {}
        self.fees = 0  # what groups' answers paid

    # -------------------------------------------------------- reading

    def _read_new_blocks(self):
        longest = max([self.longest_window, self.K.window] + [g[1] for g in self.groups.values()])
        start = max(0, min(self.read_to, self.chain.height) - longest + 1)
        super()._read_new_blocks()
        for _h, block in self.chain.blocks_from(start):
            for tx in block:
                if len(tx.vout) < 2 or tx.txid in self.groups or self.chain.spender(tx.txid, 0) is not None:
                    continue
                payload = one_push(tx.vout[1].spk)
                listed = read_list(payload)
                if listed is None or tx.vout[0].spk != p2wsh(group_script(self.K.key.pub, listed[1], listed[0], self.grace, payload)):
                    continue
                for e in listed[2]:
                    self.K.learn(e[:32])  # public now, whatever counts
                due = {}
                for e in listed[2]:
                    for h, rec in self.K._naming(sha256(e[:32])):
                        if rec.note.activate == sha256(e[:32]) and h[:NAME] == e[32:] and why_it_does_not_count(rec.note, rec.sig, tx, self.grace) is None:
                            due[h] = e[:32]
                self.groups[tx.txid] = (tx, listed[0], listed[1], payload, due)
                for h, secret in due.items():
                    n = self.K.recs[h].note
                    alone = Tx(vin=tx.vin, vout=[TxOut(max(n.marker_min, HELP), p2wsh(marker_script(n))), tag_output(secret)])
                    self.demands[Of(tx.txid, h)] = Demand(h, secret, alone, True)

    def withdraw_on_chain(self, note_hash, sig):
        if self.no_request_while_demanded:
            self._read_if_new()
            if note_hash in self._demanded():
                raise Refused("a demand on this note is waiting for its answer; it is not paid on request meanwhile")
        return super().withdraw_on_chain(note_hash, sig)

    def _window_ends(self, marker):
        if not isinstance(marker, Of):
            return super()._window_ends(marker)
        got = self.chain.get_tx(marker[0])
        return (0 if got is None else got[1]) + self.groups[marker[0]][1]

    # -------------------------------------------------------- answering

    def _plan(self, marker):
        if isinstance(marker, Of) and self.pay_late_ones_together and marker in self.demands and self.chain.get_tx(marker[0]) is not None:
            g, got = self.groups[marker[0]], self.chain.get_tx(marker[0])
            flying = [h for h in g[4] if self.K.recs[h].state == PAYING]
            rec = self.K.recs[marker.note]
            last_to_pay = got[1] + g[1] - 2 * self.reorg_depth - 3  # paid then, buried R later, answered in the block after, buried R, and one to spare
            first_look = self.chain.height <= got[1]
            alone = any(d.note == marker.note for m, d in self.demands.items() if not isinstance(m, Of))
            if rec.state in (LIVE, REISSUED) and flying and not first_look and not alone and self.chain.height + 1 < last_to_pay:
                return ("wait", "to be paid with the others of its group")
        return super()._plan(marker)

    def _show(self, marker, plan):
        if isinstance(marker, Of):
            self.ready.setdefault(marker[0], {})[marker.note] = plan
        else:
            super()._show(marker, plan)

    def _answer_demands(self):
        self.ready = {}
        super()._answer_demands()
        for txid, (tx, window, poster, payload, due) in list(self.groups.items()):
            got = self.chain.get_tx(txid)
            if got is None or self.chain.spender(txid, 0) is not None:
                self._forget(txid)
                continue
            ready = self.ready.get(txid, {})
            last_safe = got[1] + window - self.reorg_depth - 1
            if self.wait_for_what_is_paid and any(self._paid_and_not_buried(h) for h in due if h not in ready):
                last_safe = got[1] + window - 1  # the last block before the first take-back
            if due and (len(ready) == len(due) or self.chain.height + 1 >= last_safe or self.half_will_do and 2 * len(ready) >= len(due)):
                self._answer_group(txid, tx, window, poster, payload, ready)

    def _paid_and_not_buried(self, h):
        at = self.K.recs[h].payout_at
        return at is not None and self.chain.get_tx(at[0]) is not None

    def _sign_own(self, outputs):
        """With the fix of a14: of the coins that will do, take one whose row of transactions that are in no block yet is the shortest."""
        if self.rows_of_their_own:
            need, together = sum(sats for _spk, sats in outputs) + payment_fee(len(outputs), 1) + DUST, self.chain._together
            will_do = [c for c in self.coins.coins if c[2] >= need and self._ready(c)]
            if will_do:
                best = min(will_do, key=lambda c: (len(together.get(c[0], ())), c[2]))
                self._ready = lambda coin: coin[:2] == best[:2]
                try:
                    return super()._sign_own(outputs)
                finally:
                    del self._ready
        return super()._sign_own(outputs)

    def _forget(self, txid):
        self.groups.pop(txid, None)
        for marker in [m for m in self.demands if isinstance(m, Of) and m[0] == txid]:
            del self.demands[marker]

    def _answer_group(self, txid, tx, window, poster, payload, ready):
        secrets = sorted({p[1] for p in ready.values() if p[0] == "secret"})
        payments = sorted({p[1] for p in ready.values() if p[0] == "ref"})
        shown = data_output(SHOWN + evidence_for_each(secrets) + b"".join(evidence_one_payment(t) for t in payments))
        ms, value = group_script(self.K.key.pub, poster, window, self.grace, payload), tx.vout[0].value
        a = Tx(vin=[TxIn(txid, 0)], vout=[TxOut(value, self.coins.spk), shown])
        a.vin[0].witness = [sign_input(self.K.key, a, 0, ms, value), b"\x01", ms]
        fee = max(FEE, round(a.vsize * RATE))
        if value - fee < 330:
            self.log.append(f"a group's marker of {value} sats does not pay for an answer of {a.vsize} vbytes")
            return
        a.vout[0].value = value - fee
        a.vin[0].witness = [sign_input(self.K.key, a, 0, ms, value), b"\x01", ms]
        height, res = self.chain.height, self._hand_over(a)
        if res is not None and not res.ok:
            self.log.append(f"an answer to a group was not accepted: {res}")
            return
        self.fees += fee
        self.coins.add((a.txid, 0, value - fee))
        self.sent[a.txid] = (a, False, height)
        self.log.append(f"answered a group's demand: {len(secrets)} secrets and {len(payments)} payments shown, for {len(ready)} of "
                        f"{len(self.groups[txid][4])} notes, {a.vsize} vbytes")
        self._forget(txid)


driver_tests.Driver = GroupDriver


class GroupWorld(World):
    """The project's test world, with lists. A note here is (note, signature, user's key, release secret, activation secret), as `live_note` gives it."""

    def build_group(self, notes, window=None, marker=None, coin=None, poster=None, more_entries=(), grace=GRACE):
        poster = poster or self.purse
        entries = [(x[4], x[0].hash()) for x in notes] + list(more_entries)
        window = window or max(x[0].window for x in notes)
        marker = marker or max(x[0].marker_min + x[0].more * (len(entries) - 1) for x in notes)
        g = Group(self.keeper_key, poster, window, grace, entries, marker)
        size = 160 + len(g.listed)
        coin = coin or self.chain.faucet(p2wsh(self.purse_script), marker + 2 * round(size * RATE) + 10_000)
        d = g.demand(coin, self.purse, self.purse_script, p2wsh(self.purse_script), round(size * RATE))
        return g, d

    def group(self, notes, **kw):
        g, d = self.build_group(notes, **kw)
        assert self.chain.submit(d).ok, "a group's demand was not accepted by the chain"
        return g, d

    def verdicts(self, notes, d):
        w = GroupWatcher(self.chain)
        return [w.verdict(x[0], x[1], d)[0] for x in notes]

    def fees_of_payments(self, since):
        """Sats in fees, and transactions, that the keeper's own payments cost since a height."""
        total, count = 0, 0
        for _h, block in self.chain.blocks_from(since):
            for tx in block:
                ins = [self.chain.get_tx(i.txid)[0].vout[i.vout] for i in tx.vin if self.chain.get_tx(i.txid) is not None]
                if ins and len(ins) == len(tx.vin) and all(o.spk == self.D.coins.spk for o in ins):
                    total, count = total + sum(o.value for o in ins) - sum(o.value for o in tx.vout), count + 1
        return total, count

"""driver.py: the keeper's software. It stands between the keeper's books, its Lightning node and the chain.

keeper.py holds the rules and cannot see the world. It takes the keeper's word that a deposit was
collected, that a payment failed, that a payout was sent. This file is the part that looks before
it says so. It also decides who may ask the books for what.

Everything a user can ask for is a method named after the request. `step` is what the keeper does
on its own whenever a block arrives: read what its node and the chain say, tell the books, and
answer demands.

The driver's rules. Each comes from an attack, and has a test in driver_tests.py:

  D1  A deposit's invoice states the note's amount, names the note, and its secret is the
      note's activation secret. The books are told a deposit was collected only when the node
      says that invoice was paid. One whose time is up is asked about no longer.
  D2  Pay only the invoice whose payment hash is the one the books name for the note: its
      release hash for a withdrawal, its payout hash for a payment to somebody else. Paying any
      other invoice leaves the keeper with a secret that ends nothing.
  D3  Pay exactly the note's amount. An invoice that asks for another amount is refused. An
      invoice that states no amount is paid the note's amount. Nothing is paid on top for the
      route: the invoice's owner chooses its last hops, and may own one that charges (lnd_node.py).
  D4  Tell the books a payment succeeded only with its secret in hand, and that it failed only
      when the node says it is over for good, or knows of no such payment at all.
  D5  Never start a payment that could still be open when an answer is due. A payment for a note
      may stay locked for at most that note's window less the blocks the keeper needs to see the
      payment end, to get its own payment and then its answer into the chain (rule K9, SPEC section
      10), and less the depth of the deepest reorg it is built to survive, three times. Once
      because a reorg can put a demand into a block below the height at which the payment started,
      and Lightning is not reorged. Once because the keeper's payment must be buried that deep
      before an answer points at it (rule K7). And once because the answer must be buried that deep
      before the user's take-back is valid, or a reorg can take the answer out and put the
      take-back in. The note's own window, because that is the one the judge reads: a keeper may
      sign its later notes with another.
      And no payment starts for a note while a demand on it is waiting for its answer: that
      demand's window has been running for some time already.
      A note keeps the window it was signed with. When the software starts, it says in its log
      which of the notes it still owes have a window too short for the reorgs it is built for.
  D6  A request about a note carries a signature by the key in the note. Anyone may ask for a
      deposit, and anyone may show the keeper a secret. A request that names an invoice of the
      keeper's own (rule K14) also carries the consent of the note that invoice pays for: a
      signature by that note's key, which its owner hands out with the invoice. A request to pay
      a note on the chain names, by their hashes, the notes made from it, which that payment
      voids (rule K8): a request signed before they were made does not fit after.
  D7  At every block, look for demands on the keeper's own markers and act on what the books
      plan. A plan of "wait" is asked for again at every block until it is something else. The
      last blocks are read again each time, as many as the longest window of any note the keeper
      has signed, because a reorg can put a demand, or take away an answer, at a height that was
      read before.
      The keeper pays a note on the chain with a transaction that spends coins of the keeper's
      own and nothing else. Everything that is due at one look is paid in that look, up to 256
      notes with one such transaction, and the note whose window ends first before the others.
      The fee grows with the notes it pays and the coins it spends, and it spends at most 1,200
      coins, or nodes would not pass it on. It spends no marker, so nothing a user does can make
      it invalid: whenever it is not in the chain, it is handed to the chain again. The keeper
      makes no second payment of a note. Only so many notes are paid on request between two looks:
      a request can wait, and each payment hangs on the one before until a block takes them.
      The answer to a demand is another transaction: it shows a secret, or it points at a payment
      that is buried (rule K7), and so it is true wherever it turns up again. In one look the
      keeper hands over its payment first and its answers after. A coin that any transaction of
      the keeper's has spent is never put into another one, and a coin is listed once.
  D8  Look first, then tell the books. A request is checked in full before the books hear of
      it. Whatever fails after they were told is told to them as not having happened. A request
      or a demand that cannot be handled is written in the log, and the next one is handled.
      What a request costs does not grow with what others have asked for: it asks the Lightning
      node about its own payment, or about the invoices it names, and about no other.
      A transaction counts as sent from before it is handed to the chain: the books hold where it
      pays each note, its coins are spent, and it is looked for at every block and handed over
      again until it is there. Only a plain no from the chain takes that back: the transaction has
      then never left the keeper, and nothing of it is kept. So nothing that breaks from then on, a
      reply that is lost or the next question to the node, can have a note paid twice.
  D9  Spend only coins that no reorg the keeper is built to survive can take away for good: coins
      buried at least `reorg_depth` blocks deep, and coins made by a transaction of the keeper's
      own that spent nothing but such coins, which the keeper can put back. What an answer
      leaves the keeper is not such a coin until it is buried: an answer spends a marker, and a
      marker can go for good. So an answer whose marker is too small is helped by a small coin and
      by nothing larger. The small coins that the demands at hand will need are cut off together,
      by one transaction of the keeper's own, when the demands are read. By the time most answers
      are due their small coins are in a block, and the answers hang together with nothing.
  D10 An invoice of the keeper's own that a note is to pay (rule K14) is dropped at the keeper's
      node before the note is signed, so that nobody can pay it from outside as well. First the
      books check the whole request, then the node drops the invoice, then the books sign. If
      the node has taken a payment for it, the request is refused. The invoice is then paid by
      the books opening its secret, and nothing is sent over Lightning.
  D11 The invoice the rules look at is the invoice the node pays. A node that pays an invoice's
      text, as LND does, reads the text itself and pays it only if it says what the fields that
      the rules and the owner's signature looked at say: the payee, the payment hash, the amount
      to the thousandth of a sat, and the wait (lnd_node.py). The stand-in's invoices are their
      fields, with no text.
  D12 A request never takes what a demand the keeper has seen may need. A request has no
      deadline, and a demand has one. So no payment over Lightning starts, and no note is paid
      on the chain on request, unless what the keeper could spend at that moment still covers
      every note with a payment over Lightning under way or a demand running on it: its amount
      and a fee while it is not paid on the chain, and the help that the answer to each demand
      on it may need until it is answered. A demand counts from the block it is in, also one that
      wakes its note: the books learn its secret when it is read. A request has the chain read
      again only if its newest block is another one than at the last reading.
      Demands have deadlines, and what they need is gone through in the order in which their
      windows end: payments, the small coins that answers may need (rule D9), and what is kept for
      a demanded note whose payment over Lightning is still under way. Each takes its sats if there
      are enough left, and one that cannot be had does not keep the next from its own. A note that
      nobody has demanded has no window running, and holds no demand back. Nothing is set aside:
      what must be left is worked out, from what is under way, each time something asks.

What this file does not do: fees that move, a transaction that waits longer than one block, a
keeper that was switched off, or a keeper that lost its records. It is run on the chain model and
on Bitcoin Core (driver_tests.py). In both, the next block takes what it hands over. `chain` is
the chain as the keeper's own node shows it: the blocks, and this software's own transactions
that wait for the next one. How the software came to pay on the chain as it does is in
docs/PAYOUT.md.
"""
import json
from typing import Callable, Dict, List, NamedTuple, Optional, Set, Tuple

from btc import Key, Tx, p2wsh, single_key_script, verify_msg
from keeper import DEAD, LIVE, PAYING, REISSUED, Keeper, Refused
from lightning import FAILED, SUCCEEDED, Invoice, Node
from receipts import (COIN_FEE, FEE, MAX_POINTER_VOUT, NOTE_FEE, Note, answer_with_ref, answer_with_secret, check_demand,
                      invoice_text, parse_tag, pay_plain, payment_fee)

Coin = Tuple[str, int, int]  # (txid, vout, value)
DUST = 330  # the smallest coin to the keeper's kind of script that Bitcoin Core passes on by default (node_tests.py section 7)
HELP = FEE + DUST  # a small coin: with it any marker carries its answer, and leaves the keeper a coin that nodes pass on
MOST_HELP = 1000  # small coins cut by one transaction, which is then about 43,000 vbytes
ROW = 64  # transactions that hang together and are in no block yet, as many as Bitcoin Core takes (node_tests.py section 10)
MOST_COINS = 1200  # what one payment spends at most: with 256 notes in it as well, Bitcoin Core still passes it on (node_tests.py section 13)


def request_message(verb: str, note_hash: bytes, details) -> bytes:
    """The bytes a user signs to ask for something about a note. One form, so one signature fits one request."""
    return b"receipts request v1:" + json.dumps([verb, note_hash.hex(), details], sort_keys=True,
                                               separators=(",", ":")).encode()


def consent_message(note_hash: bytes) -> bytes:
    """The bytes a user signs, with the key of a deposit note, to let a note of the keeper's pay that note's invoice."""
    return request_message("be paid by a note", note_hash, [])


def invoice_details(inv: Invoice) -> list:
    return [inv.payee, inv.payment_hash.hex(), inv.amount, inv.final_wait]


def spec_details(specs: List[dict]) -> list:
    return [[s["user"].hex(), s["amount"], s["release"].hex(), s["payout"].hex() if s.get("payout") else None,
             s.get("label", "")] for s in specs]


def invoice_problem(inv) -> Optional[str]:
    """None if this is an invoice the keeper's software can act on. Otherwise what is wrong with it.

    An invoice reaches the keeper as text from a stranger. Every field is looked at before any
    of them is used.
    """
    if not isinstance(inv, Invoice):
        return "this is not an invoice"
    if not isinstance(inv.payee, str) or not inv.payee:
        return "the invoice names no payee"
    if not isinstance(inv.payment_hash, bytes) or len(inv.payment_hash) != 32:
        return "the invoice's payment hash is not 32 bytes"
    if inv.amount is not None and (type(inv.amount) is not int or inv.amount < 1):
        return "the invoice's amount is not a whole number of sats"
    if type(inv.final_wait) is not int or inv.final_wait < 1:
        return "the invoice's wait is not a whole number of blocks"
    return None


class Coins:
    """The keeper's plain coins on the chain, each locked to its one key."""

    def __init__(self, key: Key, coins: List[Coin]):
        self.key, self.script = key, single_key_script(key.pub)
        self.spk = p2wsh(self.script)
        self.coins = list(coins)
        self.spent: Set[Tuple[str, int]] = set()  # every coin that a transaction of the keeper's has spent (rule D7)
        self.own: Set[Tuple[str, int]] = set()  # coins made by transactions that spent only the keeper's coins (rule D9)
        self.small: List[Coin] = []  # coins of HELP sats, cut off for answers whose markers are too small, and for nothing else

    def take(self, need: Callable[[int], int], ready: Callable[[Coin], bool]) -> List[Coin]:
        """The smallest coin that will do, or else the fewest large ones. What a node passes on is for `_can_spend` to say.

        `need(n)` is how many sats it takes with n coins: each further coin costs a fee of its own.
        `ready` says which coins may be spent now (rule D9). Nothing is taken out of the list here:
        `spend` does that, once a transaction that spends them is signed.
        """
        usable = [c for c in self.coins if ready(c)]
        fits = sorted((c for c in usable if c[2] >= need(1)), key=lambda c: c[2])
        if fits:
            return fits[:1]
        chosen = []
        for c in sorted(usable, key=lambda c: -c[2]):
            chosen.append(c)
            if sum(x[2] for x in chosen) >= need(len(chosen)):
                return chosen
        raise Refused("the coins the keeper may spend now do not cover this (rule D9)")

    def add(self, coin: Coin, own: bool = False):
        """A coin of the keeper's. Listed once, and never again once a transaction of the keeper's has spent it (D7).

        `own`: it was made by a transaction that spent nothing but the keeper's coins (rule D9).
        """
        if own:
            self.own.add(coin[:2])
        if coin[:2] not in self.spent and all(c[:2] != coin[:2] for c in self.coins):
            self.coins.append(coin)

    def spend(self, coins: List[Coin]):
        """Rule D7. These coins went into a transaction that the keeper signed. They never come back."""
        for coin in coins:
            self.spent.add(coin[:2])
        self.coins = [c for c in self.coins if c[:2] not in self.spent]
        self.small = [c for c in self.small if c[:2] not in self.spent]

    def put_back(self, coins: List[Coin], made: List[Coin]):
        """Rule D8. The transaction of the keeper's own that was to spend these coins, and to make those, never left the keeper."""
        gone = {c[:2] for c in made}
        self.spent -= {c[:2] for c in coins}
        self.own -= gone
        self.coins = [c for c in self.coins if c[:2] not in gone] + list(coins)
        self.small = [c for c in self.small if c[:2] not in gone]


class Demand(NamedTuple):
    """A transaction shaped like a demand on a note of the keeper's, as the keeper's software remembers it."""
    note: bytes  # the note's hash
    tag: bytes
    tx: Tx
    counts: bool  # would a watcher count it (SPEC section 8)? That never changes, and it takes a signature check


class Driver:
    def __init__(self, books: Keeper, node: Node, chain, coins: Coins, answer_margin: int = 3, settle_margin: int = 0,
                 reorg_depth: int = 3):
        """answer_margin: blocks kept back to get a payment and then its answer into the chain, and one to spare.
        settle_margin: blocks kept back for a payment to be truly over after its height.
        reorg_depth: the deepest reorg the keeper's software is built to survive (rules D5, D7 and D9)."""
        self.K, self.node, self.chain, self.coins = books, node, chain, coins
        self.reorg_depth, self.answer_margin, self.settle_margin = reorg_depth, answer_margin, settle_margin
        self.longest_wait = self.longest_wait_for(books.window)  # rule D5, for the notes the keeper signs now
        if self.longest_wait < 1:
            raise Refused(f"a window of {books.window} blocks leaves no time for any Lightning payment (rule D5)")
        self.deposits: Dict[bytes, bytes] = {}  # payment hash of a deposit's invoice -> note hash, until collected
        self.flights: Dict[bytes, bytes] = {}  # note hash -> payment hash of its Lightning payment under way
        self.demands: Dict[Tuple[str, int], Demand] = {}  # marker -> the demand that waits for its answer
        self.sent: Dict[str, Tuple[Tx, bool, int]] = {}  # txid -> (transaction, does it spend only my coins, height)
        self.read_to = chain.height  # blocks up to this height have been read for demands
        self.read_tip = None  # the newest block when they were last read
        self.longest_window = max([books.window] + [rec.note.window for rec in books.recs.values()])
        self.asked = 0  # notes paid on request since the last look
        self.most_asked = max(1, ROW // max(1, reorg_depth) - 5)  # rule D7: what a reorg takes out goes back into one block
        self.log: List[str] = []  # what the keeper did, in words, for the tests and for a person
        for rec in books.recs.values():  # a note keeps the window it was signed with, and the software cannot lengthen it
            if rec.state != DEAD and rec.note.window < 3 * reorg_depth + 3:  # seen, paid, buried, answered, buried
                self.log.append(f"note {rec.note.label!r} was signed with a window of {rec.note.window} blocks. That is too "
                                f"short for reorgs of {reorg_depth} blocks: a demand on it may not be answered in time (rule D5)")

    def longest_wait_for(self, window: int) -> int:
        """Rule D5. The most blocks a payment may stay locked, for a note with this window.

        The reorg depth comes off three times: for a demand that a reorg puts below the payment's
        start, for the keeper's payment, which must be buried that deep before an answer points at
        it, and for the answer, which must be buried that deep before the take-back is valid.
        """
        return window - self.answer_margin - self.settle_margin - 3 * self.reorg_depth

    # ---------------------------------------------------------------- who may ask

    def _asked_by_owner(self, verb: str, note_hash: bytes, details_of: Callable, thing, sig: bytes):
        """Rule D6. The books act on a note only for whoever holds the key the note names.

        `details_of(thing)` is what the signature has to cover. A request that cannot even be
        read is refused like any other: it is text from a stranger.
        """
        rec = self.K.recs.get(note_hash)
        if rec is None:
            raise Refused("not a note I signed")
        try:
            details = details_of(thing)
        except Exception:
            raise Refused("this request cannot be read (rule K11)") from None
        if not isinstance(sig, bytes) or not verify_msg(rec.note.user, sig, request_message(verb, note_hash, details)):
            raise Refused("this request is not signed by the key the note names (rule D6)")

    # ---------------------------------------------------------------- what a user can ask for

    def deposit(self, user_pub: bytes, amount: int, release: bytes, label: str = "") -> Tuple[Note, bytes, Invoice]:
        """A note for a deposit, and the invoice that pays for it. Rule D1."""
        n, sig = self.K.new_deposit(user_pub, amount, release, label)
        inv = self.node.invoice(amount, secret=self.K.deposit_secret(n.hash()), description=invoice_text(n))
        self.deposits[inv.payment_hash] = n.hash()
        return n, sig, inv

    def reissue(self, note_hash: bytes, specs: List[dict], sig: bytes) -> List[Tuple[Note, bytes]]:
        """New notes in place of this one. Rule D10 for any of them that is to pay an invoice of the keeper's own."""
        self._asked_by_owner("reissue", note_hash, spec_details, specs, sig)
        invoices = self.K.check_reissue(note_hash, specs)  # rule D8: every refusal comes before any change
        self._payees_agree(specs, invoices)
        if invoices:  # a payment the node has taken for one of them is booked first, and the books look again
            self._look_at_deposits(invoices)
            self.K.check_reissue(note_hash, specs)
        for payment_hash in invoices:
            try:
                self.node.drop(payment_hash)
            except Exception as why:
                raise Refused(f"the keeper's node will not drop that invoice of its own: {why} (rule D10)") from None
            self.deposits.pop(payment_hash, None)
        return self.K.reissue(note_hash, specs)

    def _payees_agree(self, specs: List[dict], invoices: List[bytes]):
        """Rule D6, for the payee. An invoice of the keeper's own is named only with the consent of the note it pays for.

        Without it, anybody who had seen the invoice's hash, as every node on a Lightning route sees
        it, could name it in a note of the same size and go no further. The keeper's node drops the
        invoice (rule D10), and its owner could be kept from ever being paid.
        """
        for payment_hash in invoices:
            payee = self.K.recs[self.K.own_invoice(payment_hash)].note
            consent = next((s.get("consent") for s in specs if s.get("payout") == payment_hash), None)
            if not isinstance(consent, bytes) or not verify_msg(payee.user, consent, consent_message(payee.hash())):
                raise Refused("a note may name an invoice of the keeper's own only with the consent of the note it "
                              "pays for, signed by that note's key (rule D6)")

    def withdraw(self, note_hash: bytes, inv: Invoice, sig: bytes):
        """Pay this whole note to the user's own invoice."""
        self._pay("withdraw", note_hash, inv, sig)

    def pay(self, note_hash: bytes, inv: Invoice, sig: bytes):
        """Pay the invoice this note was made for."""
        rec = self.K.recs.get(note_hash)
        if rec is None or rec.note.payout not in self.K.named:
            return self._pay("pay", note_hash, inv, sig)
        # Rules K14 and D10. The invoice is the keeper's own: the books open its secret, and nothing is sent.
        bad = invoice_problem(inv)
        if bad:
            raise Refused(f"{bad} (rule K11)")
        self._asked_by_owner("pay", note_hash, invoice_details, inv, sig)
        n = rec.note
        if inv.payment_hash != n.payout:
            raise Refused("the invoice is for another hash; its secret would end nothing (rule D2)")
        if inv.amount is not None and inv.amount != n.amount:
            raise Refused(f"the invoice asks for {inv.amount} sats and the note is for {n.amount} (rule D3)")
        self.K.pay_own_invoice(note_hash)
        self.log.append(f"paid an invoice of the keeper's own from note {n.label!r}, by opening its secret")

    def proof_of_payment(self, note_hash: bytes) -> Optional[bytes]:
        """The secret of the invoice that this note was to pay, once the keeper holds it. An honest keeper tells."""
        rec = self.K.recs.get(note_hash)
        return None if rec is None or rec.note.payout is None else self.K.secrets.get(rec.note.payout)

    def withdraw_on_chain(self, note_hash: bytes, sig: bytes) -> str:
        """Pay this whole note to its own address. Returns the id of the paying transaction.

        The request names the notes made from this one, which the payment voids (rules D6 and K8).
        """
        self._asked_by_owner("withdraw on chain", note_hash,
                             lambda _: [h.hex() for h in self.K.recs[note_hash].children], (), sig)
        if self.asked >= self.most_asked:
            raise Refused(f"{self.asked} notes were paid on request since the last block; ask again after the next block (rule D7)")
        self._read_if_new()  # rule D12 is reckoned from the chain as it is now
        self.K.begin_on_chain_payout(note_hash)
        try:
            why = self._cannot_pay(self.K.recs[note_hash].note.amount, self._can_spend(), self._must_keep([note_hash]))
            if why is not None:
                raise Refused(why)
            txid = self._pay_on_chain([note_hash]).txid
            self.asked += 1
            return txid
        except BaseException:
            if self.K.recs[note_hash].payout_at is None:
                self.K.on_chain_payout_abandoned(note_hash)  # rule D8: nothing was sent
            raise

    def tell(self, secret: bytes):
        """Anyone may show the keeper a secret. It is what it hashes to, whoever brings it."""
        self.K.learn(secret)

    def activation_secret(self, note_hash: bytes) -> Optional[bytes]:
        """An honest keeper tells a user the secret that woke the user's note, once it is public."""
        rec = self.K.recs.get(note_hash)
        return None if rec is None else self.K.secrets.get(rec.note.activate)

    # ---------------------------------------------------------------- paying over Lightning

    def _pay(self, verb: str, note_hash: bytes, inv: Invoice, sig: bytes):
        """A withdrawal or a payment. Rule D8: every check comes before the books hear of it."""
        bad = invoice_problem(inv)
        if bad:
            raise Refused(f"{bad} (rule K11)")
        self._asked_by_owner(verb, note_hash, invoice_details, inv, sig)
        n = self.K.recs[note_hash].note
        self._fits(verb, note_hash, n, inv)
        if self._can_spend() - self._may_need(note_hash) < self._must_keep([note_hash]):
            raise Refused("if this payment failed, the keeper could not pay the note on the chain and still pay "
                          "every note with a payment under way or a demand running, so it does not start (rule D12)")
        # Only now are the books told.
        payment_hash = self.K.begin_withdrawal(note_hash) if verb == "withdraw" else self.K.begin_payment(note_hash)
        try:
            self.K.pay_guard(payment_hash)
        except BaseException:
            self.K.payment_failed(note_hash)  # nothing was sent, so the note is owed again
            raise
        self.flights[note_hash] = inv.payment_hash  # watched from before it is sent, so it cannot be lost sight of
        try:
            self.node.pay(inv, amount=self._amount(n, inv), longest_wait=self.longest_wait_for(n.window))
        except Exception as why:
            self._look_at_payments([note_hash])  # rule D4: the node says whether anything went out
            raise Refused(f"the payment could not be started: {type(why).__name__}: {why}") from None
        self._look_at_payments([note_hash])

    def _fits(self, verb: str, note_hash: bytes, n: Note, inv: Invoice):
        """Rules D2, D3 and D5: is this the invoice to pay for this note, and can it be paid in time? Refused if not."""
        named = n.release if verb == "withdraw" else n.payout
        if named is None:
            raise Refused("not a note made to pay an invoice")
        if inv.payment_hash != named:
            raise Refused("the invoice is for another hash; its secret would end nothing (rule D2)")
        if inv.amount is not None and inv.amount != n.amount:
            raise Refused(f"the invoice asks for {inv.amount} sats and the note is for {n.amount} (rule D3)")
        wait = self.longest_wait_for(n.window)  # the note's own window: it is the one the judge reads
        if inv.final_wait > wait:
            raise Refused(f"that payment could stay locked for {inv.final_wait} blocks; an answer could be due "
                          f"before it is over, so at most {wait} (rule D5)")
        self._read_if_new()
        if note_hash in self._demanded():
            raise Refused("a demand on this note is waiting for its answer; no payment starts until it has one (rule D5)")

    def _amount(self, n: Note, inv: Invoice) -> int:
        """Rule D3: what is paid is the note's amount, whatever the invoice says."""
        return n.amount

    def _demanded(self) -> Dict[bytes, List[Tuple[str, int]]]:
        """The notes with a demand that is in the chain, has no answer yet, and that a watcher would count (SPEC
        section 8), each with the markers of those demands. A transaction merely shaped like a demand holds
        nothing back, nor does one a reorg took away."""
        waiting: Dict[bytes, List[Tuple[str, int]]] = {}
        for marker, demand in self.demands.items():
            if demand.counts and self.chain.get_tx(marker[0]) is not None and self.chain.spender(*marker) is None:
                waiting.setdefault(demand.note, []).append(marker)
        return waiting

    # ---------------------------------------------------------------- paying on the chain

    def _ready(self, coin: Coin) -> bool:
        """Rule D9. May this coin be spent now?

        Only if it is in the chain and unspent, and no reorg the keeper is built to survive can take
        it away for good: it is buried, or a transaction of the keeper's own made it, which spent
        nothing but such coins and can be put back.
        """
        got = self.chain.get_tx(coin[0])
        if got is None or self.chain.spender(coin[0], coin[1]) is not None:
            return False
        return coin[:2] in self.coins.own or self.chain.height - got[1] >= self.reorg_depth

    def _can_spend(self) -> int:
        """The sats the keeper could spend on the chain at this moment (rule D9), all of it in one payment: every coin
        after the first costs a fee, a coin that is not worth its own is left out, and a payment takes only so many (D7)."""
        worth = sorted((c[2] - COIN_FEE for c in self.coins.coins if c[2] > COIN_FEE and self._ready(c)), reverse=True)
        return sum(worth[:MOST_COINS]) + COIN_FEE if worth else 0

    def _may_need(self, note_hash: bytes, paid: bool = False, markers: Tuple[Tuple[str, int], ...] = ()) -> int:
        """Rule D12. What this note may still take from the keeper's coins: its payment, and help for its answers.

        A payment takes the note's amount and a fee, and leaves a change that nodes pass on. A note
        that is paid on the chain already, or is `paid` by what is being reckoned, or has ended,
        takes no payment. An answer takes something only where its marker is too small to carry it
        (SPEC 12.14): then a small coin is cut for it, which costs at most a fee, the coin and a change.
        `markers` are those of the demands that wait on the note: each one that is too small needs
        that help. A note whose markers may be that small counts for one at least, for a demand that
        has not come yet.
        """
        rec = self.K.recs[note_hash]
        payment = rec.note.amount + FEE + DUST if rec.state in (LIVE, REISSUED, PAYING) and not paid else 0
        helped = max(sum(1 for m in markers if self._needs_help(m)), 1 if rec.note.marker_min < HELP else 0)
        return payment + helped * (FEE + HELP + DUST)

    def _must_keep(self, paying: List[bytes]) -> int:
        """Rule D12, for a request, which has no deadline. The sats that must be left when the notes in `paying` have
        been paid for: what every note with a payment over Lightning under way, or a demand running, may still need."""
        waiting = self._demanded()
        return sum(self._may_need(h, h in paying, tuple(waiting.get(h, ()))) for h in set(self.flights) | set(waiting))

    def _sign_own(self, outputs: List[Tuple[bytes, int]]) -> Tuple[Tx, List[Coin]]:
        """Rules D7 and D9. A transaction that spends nothing but coins of the keeper's. Returns it, and those coins.

        One output for each (script, sats), and then the keeper's change, which is one a node
        passes on. Refused if the coins the keeper may spend now do not cover it. Nothing has
        changed when this returns: `_send_own` is the next step.
        """
        coins = self.coins.take(lambda n: sum(sats for _spk, sats in outputs) + payment_fee(len(outputs), n) + DUST,
                                self._ready)
        return pay_plain(outputs, coins[0], self.coins.key, self.coins.script, self.coins.spk, more=tuple(coins[1:])), coins

    def _send_own(self, tx: Tx, coins: List[Coin], notes: Tuple[bytes, ...] = (), small: int = 0):
        """Rules D7 and D8. Hand a transaction of the keeper's own to the chain. Its first outputs pay `notes`, or are
        `small` coins for answers, and the last is the keeper's change.

        It counts as sent from before it is handed over. The books hold where it pays each note, its coins
        are spent for good, what it makes for the keeper is the keeper's, and it is handed to the chain
        again at every block until it is there. So whatever breaks from then on, no note in it is paid a
        second time. Only a plain no takes all that back, and is raised as Refused: the transaction has
        then never left the keeper.
        """
        height = self.chain.height  # the last question that may go unanswered with nothing sent
        change = (tx.txid, len(tx.vout) - 1, tx.vout[-1].value)
        helps = [(tx.txid, vout, HELP) for vout in range(small)]
        for vout, note_hash in enumerate(notes):
            self.K.record_on_chain_payment(note_hash, tx.txid, vout)
        self.coins.spend(coins)
        self.coins.add(change, own=True)
        self.coins.own.update(c[:2] for c in helps)
        self.coins.small += helps
        self.sent[tx.txid] = (tx, True, height)
        res = self._hand_over(tx)
        if res is not None and not res.ok:
            del self.sent[tx.txid]
            self.coins.put_back(coins, [change] + helps)
            for note_hash in notes:
                self.K.on_chain_payout_abandoned(note_hash)
            raise Refused(f"the chain did not take a transaction of the keeper's own: {res}")

    def _cannot_pay(self, sats: int, have: int, keep: int) -> Optional[str]:
        """Why the keeper cannot make a transaction now with one output of so many sats, or None if it can.

        `have`: what the keeper can spend now (`_can_spend`). `keep`: what has to be left for other notes
        (rule D12). The change has to be one that nodes pass on.
        """
        if keep and have - sats - FEE < keep:
            return "paying this now would take what notes with a payment under way, or a demand running, may need (rule D12)"
        if have < sats + FEE + DUST:
            return f"the coins the keeper may spend now, {MOST_COINS:,} at most in one payment, do not cover this (rules D7 and D9)"
        return None

    def _pay_on_chain(self, notes: List[bytes]) -> Tx:
        """Rule D7. Pay these notes, 256 at most (rule K7), with one transaction of the keeper's own: all of them, or none.

        The books were told that each is being paid. Refused, with nothing sent, if the keeper's
        coins do not cover it or if the chain says no. Otherwise the books hold where each note was
        paid, and never go back.
        """
        paid = [self.K.recs[h].note for h in notes]
        tx, coins = self._sign_own([(n.pay_spk(), n.amount) for n in paid])
        self._send_own(tx, coins, notes=tuple(notes))
        self.log += [f"paid {n.amount} sats to the address of note {n.label!r}" for n in paid]
        return tx

    def _needs_help(self, marker: Tuple[str, int]) -> bool:
        """Is this demand's marker too small to pay for an answer and to leave the keeper a coin that nodes pass on?"""
        return self.demands[marker].tx.vout[0].value < HELP

    def _helper(self) -> Optional[Coin]:
        """The small coin that helps the next answer, the one that was cut first: it is in a block as a rule."""
        return next((c for c in self.coins.small if self._ready(c)), None)

    def _cut_small_coins(self, count: int):
        """Rule D9. So many small coins, cut off by one transaction of the keeper's own.

        Whatever goes into an answer rests on the marker from then on, and is of no use until the
        answer is buried: so nothing larger than this goes in. A node takes only so many transactions
        that hang together and are in no block yet, and an answer hangs on its small coin until that
        is in one: so they are cut when the demands are read, and one transaction cuts them all.
        """
        cut, coins = self._sign_own([(self.coins.spk, HELP)] * count)
        self._send_own(cut, coins, small=count)

    def _hand_over(self, tx: Tx):
        """Hand the chain a transaction, and return what it says, or None if it broke before it answered: then
        the transaction may be in, and counts as sent (rule D8)."""
        try:
            return self.chain.submit(tx)
        except Exception as why:
            self.log.append(f"a transaction was handed to the chain, with no word back: {type(why).__name__}: {why}")
            return None

    # ---------------------------------------------------------------- every block

    def step(self):
        """What the keeper does when a block arrives. Rules D1, D4, D7 and D8."""
        self.asked = 0
        for look in (self._look_at_deposits, self._look_at_payments, self._look_at_sent, self._read_new_blocks,
                     self._answer_demands):
            try:
                look()
            except Exception as why:  # rule D8: say so, and do the rest
                self.log.append(f"broke in {look.__name__}: {type(why).__name__}: {why}")

    def _look_at_deposits(self, invoices: Optional[List[bytes]] = None):
        """Rule D1. One question to the node for a look, however many deposits wait. Or only about these invoices, for
        a request that names them (rule D8)."""
        asked = {h for h in (self.deposits if invoices is None else invoices) if h in self.deposits}
        over = self.node.invoices_over(asked) if asked else {}
        for payment_hash, paid in over.items():
            if paid:  # the node took the money, and to do so it opened the secret
                self.K.deposit_collected(self.deposits[payment_hash])
            del self.deposits[payment_hash]  # paid, or its time is up and nobody can pay it any more

    def _look_at_payments(self, notes: Optional[List[bytes]] = None):
        """Rule D4. How the payments under way stand, asked once, like the deposits. Or only those for these notes."""
        flights = {h: self.flights[h] for h in (self.flights if notes is None else notes)}
        latest = self.node.payments(set(flights.values())) if flights else {}
        for note_hash, payment_hash in flights.items():
            p = latest.get(payment_hash)
            if p is not None and p.state == SUCCEEDED:
                self.K.learn(p.secret)
                del self.flights[note_hash]
            elif p is None or p.state == FAILED:  # over for good, or never sent at all
                self.K.payment_failed(note_hash)
                del self.flights[note_hash]

    def _look_at_sent(self):
        """Rule D7. A transaction of the keeper's that is not in the chain is handed to it again, oldest first.

        One that spends only the keeper's coins can always go back in, once those before it are. An
        answer cannot if its demand is gone, or has been answered or taken back: it is forgotten
        then, and if the demand comes back it is answered afresh.
        """
        def in_chain(tx):
            return self.chain.get_tx(tx.txid) is not None

        recent = self.chain.height - 2 * self.longest_window
        self.sent = {txid: s for txid, s in self.sent.items() if s[2] >= recent or not in_chain(s[0])}
        for txid, (tx, own, _height) in list(self.sent.items()):
            if in_chain(tx):
                continue
            res = self._hand_over(tx)
            if res is not None and res.ok:
                self.sent[txid] = (tx, own, self.chain.height)
                self.log.append("sent a transaction again after it dropped out of the chain")
            elif res is not None and not own:
                del self.sent[txid]

    def _read_if_new(self):
        """Rule D12, for a request. A demand counts from the block it is in, also before the look at that block. If the
        newest block is the one it was at the last reading, nothing is new all the way down, and a request, which
        anybody with a note may send again and again, costs no reading."""
        if self.chain.tip != self.read_tip:
            self._read_new_blocks()

    def _read_new_blocks(self):
        """Rule D7. Read the new blocks, and again as many as the longest window of any note: a reorg may have changed them."""
        tip = self.chain.tip  # asked first: a block that comes while these are read is new the next time
        self.longest_window = max(self.longest_window, self.K.window)
        start = max(0, min(self.read_to, self.chain.height) - self.longest_window + 1)
        for h, block in self.chain.blocks_from(start):
            for tx in block:
                if len(tx.vout) < 2 or (tx.txid, 0) in self.demands or self.chain.spender(tx.txid, 0) is not None:
                    continue
                note_hash, tag = self.K.note_for_marker(tx.vout[0].spk), parse_tag(tx.vout[1].spk)
                if note_hash is not None and tag is not None:
                    rec = self.K.recs[note_hash]
                    counts = check_demand(rec.note, rec.sig, tx, self.K.chain_id) is None
                    self.demands[(tx.txid, 0)] = Demand(note_hash, tag, tx, counts)
                    if counts:
                        self.K.learn(tag)  # it may wake the note, and what the note may need counts from now on (rule D12)
            self.read_to = h
        self.read_tip = tip

    def _window_ends(self, marker: Tuple[str, int]) -> int:
        """The block in which the user's take-back of this demand is valid."""
        got = self.chain.get_tx(marker[0])
        return (0 if got is None else got[1]) + self.K.recs[self.demands[marker].note].note.window

    def _answer_demands(self):
        """Rules D7 and D8. The work of one look, in this order.

        Ask the books about every demand that waits, the one whose window ends first before the
        others. Pay every note they plan to pay. Cut the small coins that the answers will need, now
        or later. Then send the answers that can be given now. A block takes what is handed over in
        one look together, so it matters what comes first only where a keeper holds too little for
        all of it, or where more of it hangs together than a node takes: what is left waits a block.
        One demand that cannot be handled does not stop the next (rule D8).
        """
        plans = []
        for marker in sorted(self.demands, key=self._window_ends):
            try:
                plans.append((marker, self._plan(marker)))
            except Exception as why:
                self.log.append(f"broke on a demand on note {self.K.recs[self.demands[marker].note].note.label!r}: "
                                f"{type(why).__name__}: {why}")
        try:
            self._pay_what_is_due(plans)
        except Exception as why:
            self.log.append(f"broke on paying what is due: {type(why).__name__}: {why}")
        for marker, plan in plans:
            try:
                if plan[0] in ("secret", "ref"):
                    self._show(marker, plan)
            except Exception as why:
                self.log.append(f"broke on a demand on note {self.K.recs[self.demands[marker].note].note.label!r}: "
                                f"{type(why).__name__}: {why}")

    def _plan(self, marker: Tuple[str, int]) -> tuple:
        """What the books plan for one demand (keeper.plan_answer). A demand that needs nothing more is forgotten."""
        demand = self.demands[marker]
        if self.chain.get_tx(marker[0]) is None or self.chain.spender(*marker) is not None:
            del self.demands[marker]  # gone in a reorg, answered already, or taken back
            return ("ignore", "the demand is not there to be answered")
        plan = self.K.plan_answer(demand.note, demand.tag, self.chain, demand.tx, buried=self.reorg_depth)
        if plan[0] == "ignore":
            del self.demands[marker]
        return plan

    def _what_is_due(self, plans: List[Tuple[Tuple[str, int], tuple]]) -> List[Tuple[str, bytes, int]]:
        """What the demands at hand need of the keeper's coins, in the order in which their windows end (rule D12).

        Each is a word, a note and the sats. "pay": the books plan to pay this note. "help": an answer
        whose marker is too small needs a small coin, and there is none for it yet. "keep": the books
        plan to wait, because a payment over Lightning for this note is still under way. It cannot be
        paid yet, and may have to be.
        """
        due, small, waiting, kept = [], sum(1 for c in self.coins.small if self._ready(c)), self._demanded(), set()
        for marker, plan in plans:
            if marker not in self.demands:
                continue  # nothing more to do about it
            note_hash = self.demands[marker].note
            if plan[0] == "wait" and note_hash in self.flights:
                if note_hash not in kept:  # once, and with what all its demands may need
                    due.append(("keep", note_hash, self._may_need(note_hash, markers=tuple(waiting.get(note_hash, ())))))
                    kept.add(note_hash)
                continue
            if plan[0] == "pay":
                due.append(("pay", note_hash, self.K.recs[note_hash].note.amount))
            if self._needs_help(marker):
                if small:
                    small -= 1
                else:
                    due.append(("help", note_hash, HELP))
        return due

    def _share_out(self, due: List[Tuple[str, bytes, int]]) -> Tuple[List[bytes], int, List[Tuple[str, bytes, int]], List[str]]:
        """Rule D12. Which notes the next transaction pays, how many small coins another one cuts, what is left over,
        and why, in words.

        What is due is gone through in order, and each takes its sats from what the keeper can spend, if
        there are enough left. One that there is not enough for does not keep the next from its own. One
        transaction pays up to 256 notes, because a pointer names 256 outputs (rule K7).
        """
        have, keep, paying, small, left, why = self._can_spend(), 0, [], 0, [], []
        for what, note_hash, sats in due:
            if what == "keep":
                keep += sats
                left.append((what, note_hash, sats))
                continue
            fee = NOTE_FEE if (paying if what == "pay" else small) else FEE
            room = len(paying) <= MAX_POINTER_VOUT if what == "pay" else small < MOST_HELP
            if room and have - sats - fee >= max(keep, DUST):
                have -= sats + fee
                if what == "pay":
                    paying.append(note_hash)
                else:
                    small += 1
            else:
                left.append((what, note_hash, sats))
                no = self._cannot_pay(sats, have, keep) or "it did not fit into one transaction with the others"
                why.append(f"could not {'pay' if what == 'pay' else 'cut a small coin for'} a demand on note "
                           f"{self.K.recs[note_hash].note.label!r}: {no}")
        return paying, small, left, why

    def _pay_what_is_due(self, plans: List[Tuple[Tuple[str, int], tuple]]):
        """Rules D7, D8 and D9. Pay what the books plan to pay, and cut the small coins that the answers will need.

        All of it in this look, by as many transactions as it takes. The books were told that each note
        is being paid. For every note that is left out, for want of money or because something broke,
        they are told that nothing was sent, and it is owed again: its demand is asked about at the next
        block.
        """
        to_pay = [self.demands[marker].note for marker, plan in plans if plan[0] == "pay"]
        try:
            due, why, refused = self._what_is_due(plans), [], False
            while due and not refused:
                paying, small, due, why = self._share_out(due)
                if not paying and not small:
                    break
                for make, what in ((self._pay_on_chain, paying), (self._cut_small_coins, small)):
                    try:
                        if what:
                            make(what)
                    except Refused as no:
                        refused = True  # the next transaction would be refused as well: what is left waits a block
                        self.log.append(f"could not pay what is due: {no}")
            self.log += why
        finally:  # rule D8: a note that nothing was sent for is owed again, whatever broke
            for note_hash in to_pay:
                if self.K.recs[note_hash].payout_at is None:
                    self.K.on_chain_payout_abandoned(note_hash)

    def _show(self, marker: Tuple[str, int], plan: tuple):
        """Answer one demand with what the books plan to show: a secret, or a pointer at a payment that is buried."""
        demand = self.demands[marker]
        n = self.K.recs[demand.note].note
        coin = (marker[0], marker[1], demand.tx.vout[0].value)
        helper = None
        if self._needs_help(marker):  # SPEC 12.14. The keeper helps with a small coin (rule D9)
            helper = self._helper()
            if helper is None:
                self.log.append(f"could not answer a demand on note {n.label!r}: its marker is too small, and there is no small coin")
                return
        key, script, spk, height = self.coins.key, self.coins.script, self.coins.spk, self.chain.height
        if plan[0] == "secret":
            tx = answer_with_secret(n, key, coin, plan[1], spk, helper, script)
        else:
            tx = answer_with_ref(n, key, coin, plan[1], plan[2], spk, helper, script)
        res = self._hand_over(tx)
        if res is not None and not res.ok:  # a plain no: it never left the keeper, and nothing of it is kept
            self.log.append(f"an answer on note {n.label!r} was not accepted: {res}")
            return
        if helper is not None:
            self.coins.spend([helper])
        self.coins.add((tx.txid, 0, tx.vout[0].value))  # the keeper's to spend once it is buried (rule D9)
        self.sent[tx.txid] = (tx, False, height)
        self.log.append(f"answered a demand on note {n.label!r}: {plan[0]}")
        del self.demands[marker]

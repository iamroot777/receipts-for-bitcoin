"""keeper.py: the keeper's side. What it signs, what it remembers, how it answers.

Most of the safety of an honest keeper lives in this file, not on the chain.
The chain can only punish a keeper for what it signed. This bookkeeping is
what stops a keeper from signing two promises for the same money.

The rules it enforces, each of which has a test in tests.py:

  K1  A note can be turned into new notes only while it is live, and into
      at least one.
  K2  A note is turned into new notes at most once.
  K3  New notes never add up to more than the note they replace.
  K4  A note's release secret pays out once: either the keeper pays the
      user's own invoice with it, or it wakes new notes. Never both.
  K5  No hash is accepted twice, in any role. And no hash is accepted whose
      secret the keeper already knows: a note on it would be born ended.
  K6  Before paying any invoice, the payment hash must belong to exactly one
      live note that asked for that payment, and that request is paid once.
  K7  Only a valid demand is answered (receipts.check_demand). It is answered
      with a secret if one is known, then with a pointer to an on-chain
      payment if one can be pointed at, and only then with money. A pointer
      can name outputs 0 to 255 only, so a payment at a higher output number
      does not count: the keeper could never show it. And a payment is
      pointed at only once it is buried as deep as the keeper's software
      asks, which is the deepest reorg it is built to survive: the keeper's
      own payment as much as one by somebody else. A pointer at a payment
      that a reorg took away is a bad answer. While its own payment is not
      buried the keeper waits. While only somebody else's is there, it pays
      the note itself.
  K8  Once the keeper decides to pay a note on the chain, every note made
      from it is void, from that moment, whether or not the payment has
      confirmed. Their demands are answered by pointing at that payment.
  K9  One answer at a time per note. While a payment for a note is under way
      (Lightning in flight, or an on-chain payout that cannot be pointed at yet), a new
      demand on it waits for the outcome.
  K10 No note smaller than `min_note`. A note below Bitcoin's dust limit
      could not be paid on the chain by a normal transaction, so a demand on
      it could not be answered with money.
  K11 Sign only what Bitcoin can carry out: a window of 1 to 65,535 blocks,
      real public keys, 32-byte hashes, no hash in two roles
      (receipts.note_problem).
  K12 A secret is exactly 32 bytes. Anything of another length that hashes to
      the right value is still not a secret: it ends nothing and wakes
      nothing, because no answer and no demand could carry it.
  K13 Only its activation secret wakes a note. A deposit wakes when the
      keeper collects it, which opens the secret the keeper made for it. A
      note made from another note wakes when that note's release secret is
      opened, which in the same step ends the old note. Nothing else wakes a
      note: two notes for the same money must never both be awake.
  K14 A note may name an invoice of the keeper's own as the invoice it is to
      pay, where rule K5 would refuse the hash: the invoice of a deposit note
      that is still asleep, for the same amount, which no other note names.
      Such a deposit is never collected from outside. The keeper pays the
      invoice by opening the deposit's secret, and only while the paying
      note is live. That one step ends the paying note and wakes the
      deposit note. It is how one user of a keeper pays another.

The rules are enforced where the books change. `Keeper.audit` looks at the
books as they stand and lists every way they contradict the rules. Honest
books give an empty list.
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from btc import Key, p2wsh, sha256
from receipts import MAX_POINTER_VOUT, SECRET_BYTES, Note, check_demand, marker_script, note_problem, sign_note

DORMANT, LIVE, REISSUED, PAYING, ON_CHAIN, DEAD = "dormant", "live", "reissued", "paying", "paying on chain", "dead"


class Refused(Exception):
    """The keeper will not do this, and says why."""


@dataclass
class Rec:
    note: Note
    sig: bytes
    state: str
    children: List[bytes] = field(default_factory=list)
    my_secret: Optional[bytes] = None  # the activation secret, when the keeper made it (deposits)
    payout_at: Optional[Tuple[str, int]] = None  # (txid, vout) of the keeper's on-chain payout, once sent
    paying: Optional[bytes] = None  # the payment hash of the Lightning payment under way, if any
    guarded: bool = False  # True once pay_guard has let that payment through


class Keeper:
    def __init__(self, key: Key, window: int, marker_min: int, chain_id: str = "regtest", min_note: int = 1000):
        self.key, self.window, self.marker_min, self.chain_id = key, window, marker_min, chain_id
        self.min_note = min_note
        self.least = min_note  # the lowest `min_note` that any note was signed under
        self._well_formed(key.pub, max(min_note, 1), sha256(b"release"))  # rule K11, for the keeper's own settings
        self.recs: Dict[bytes, Rec] = {}
        self.secrets: Dict[bytes, bytes] = {}  # hash -> secret, for every secret the keeper has learned
        self.used: set = set()  # every hash that appears in any note it signed
        self.by_marker: Dict[bytes, bytes] = {}  # marker script -> note hash, to recognise demands
        self.by_hash: Dict[bytes, List[bytes]] = {}  # hash -> the notes that name it, in any role
        self.named: Dict[bytes, bytes] = {}  # hash of an invoice of my own -> the note that is to pay it (rule K14)
        self.paid_inside: set = set()  # hashes of invoices of my own that a note of mine has paid (rule K14)
        self._n = 0

    def _rand(self, what: bytes) -> bytes:
        """Repeatable "randomness" for the demo, which nobody without the keeper's key can work out.

        A real keeper uses the operating system's. The secret that wakes a deposit comes from here,
        and whoever knows it can wake that deposit unpaid.
        """
        self._n += 1
        return self.key.secret_for(b"keeper-rng:" + what + self._n.to_bytes(8, "big"))

    def _check_unused(self, *hashes):
        for h in hashes:
            if h is not None and h in self.used:
                raise Refused("that hash is already used by another note (rule K5)")
            if h is not None and h in self.secrets:
                raise Refused("the keeper already knows the secret behind that hash; a note on it would be born "
                              "ended (rule K5)")

    def _claim_hashes(self, *hashes):
        self._check_unused(*hashes)
        for h in hashes:
            if h is not None:
                self.used.add(h)

    def own_invoice(self, payment_hash: Optional[bytes]) -> Optional[bytes]:
        """The deposit note of mine that an invoice with this hash pays for, or None."""
        for h, r in self._naming(payment_hash):
            if r.my_secret is not None and r.note.activate == payment_hash:
                return h
        return None

    def _naming(self, payment_hash) -> List[Tuple[bytes, Rec]]:
        """My notes that name this hash. The books hold notes nobody ever paid for, and are never gone through for one hash."""
        return [(h, self.recs[h]) for h in self.by_hash.get(payment_hash, ())] if isinstance(payment_hash, bytes) else []

    def _may_name(self, payout: Optional[bytes], amount: int) -> bool:
        """Rule K14. May a new note of this amount name this hash as its invoice, though my books hold the hash already?

        Only the invoice of a deposit note of mine that is still asleep and that no other note
        names. Any other hash is left to rule K5.
        """
        d = self.recs.get(self.own_invoice(payout))
        if d is None or d.state != DORMANT or payout in self.named:
            return False
        if d.note.amount != amount:
            raise Refused(f"that invoice is for a note of {d.note.amount} sats and this note is for {amount}; one "
                          f"secret would end the one and wake the other (rule K14)")
        return True

    def _well_formed(self, user: bytes, amount: int, release: bytes, payout: Optional[bytes] = None,
                     activate: Optional[bytes] = None, label: str = ""):
        """Rule K11. Refuse to sign what Bitcoin could not carry out. Called before anything is remembered."""
        if not all(isinstance(x, bytes) for x in (user, release)) or not isinstance(payout, (bytes, type(None))):
            raise Refused("keys and hashes must be bytes (rule K11)")
        probe = Note(keeper=self.key.pub, user=user, amount=amount, release=release, payout=payout,
                     activate=sha256(b"probe" + release) if activate is None else activate, label=label,
                     window=self.window, marker_min=self.marker_min, nonce=bytes(16), chain=self.chain_id)
        bad = note_problem(probe)
        if bad:
            raise Refused(f"{bad} (rule K11)")

    def _file(self, n: Note, state: str, my_secret: Optional[bytes] = None) -> Tuple[Note, bytes]:
        bad = note_problem(n)  # rule K11 once more, on the very note about to be signed
        if bad:
            raise Refused(f"{bad} (rule K11)")
        sig = sign_note(self.key, n)
        self.least = min(self.least, self.min_note)
        self.recs[n.hash()] = Rec(n, sig, state, my_secret=my_secret)
        self.by_marker[p2wsh(marker_script(n))] = n.hash()
        for named in {n.activate, *n.settle_hashes()}:
            self.by_hash.setdefault(named, []).append(n.hash())
        return n, sig

    def note_for_marker(self, marker_spk: bytes) -> Optional[bytes]:
        """Which of my notes a demand is about. A demand names its note only through its marker."""
        return self.by_marker.get(marker_spk)

    def _rec(self, note_hash: bytes) -> Rec:
        """My record of the note with this hash. A call about any other note is refused."""
        rec = self.recs.get(note_hash)
        if rec is None:
            raise Refused("not a note I signed")
        return rec

    # ------------------------------------------------------------ deposits

    def new_deposit(self, user_pub: bytes, amount: int, release: bytes, label: str = "") -> Tuple[Note, bytes]:
        """Sign a note for a deposit that has not arrived yet. It sleeps until the keeper collects."""
        if type(amount) is not int:
            raise Refused("the amount must be a whole number of sats (rule K11)")
        if amount < self.min_note:
            raise Refused(f"notes under {self.min_note} sats are not issued (rule K10)")
        self._well_formed(user_pub, amount, release, label=label)  # first: a stranger's hash may be anything at all
        self._check_unused(release)
        k = self._rand(b"activation")
        self._claim_hashes(sha256(k), release)
        n = Note(keeper=self.key.pub, user=user_pub, amount=amount, activate=sha256(k), release=release,
                 window=self.window, marker_min=self.marker_min, nonce=self._rand(b"nonce")[:16], label=label,
                 chain=self.chain_id)
        return self._file(n, DORMANT, my_secret=k)

    def deposit_secret(self, note_hash: bytes) -> Optional[bytes]:
        """The secret the keeper must show to collect this deposit. Showing it wakes the note.

        None for a note that is not a deposit: the keeper holds no secret that wakes it.
        """
        return self._rec(note_hash).my_secret

    def deposit_collected(self, note_hash: bytes):
        """The keeper has collected this deposit, and to do so it opened the secret it made for it.

        Rule K13. That secret is now public, and it is what wakes the note. A note made from
        another note has no such secret and is never woken here: it wakes in `learn`, when the
        old note's release secret is opened, and in no other way.
        """
        rec = self._rec(note_hash)
        if rec.my_secret is None:
            raise Refused("this note is not a deposit; only the secret behind `activate` wakes it (rule K13)")
        if rec.note.activate in self.named:
            raise Refused("a note of my own is to pay for this deposit; it is not collected from outside (rule K14)")
        self.learn(rec.my_secret)

    # ------------------------------------------------------------ turning one note into new ones

    def reissue(self, parent_hash: bytes, specs: List[dict]) -> List[Tuple[Note, bytes]]:
        """Replace a live note by new ones. They sleep until the user opens the old note's release secret.

        Each spec: {"user": pubkey, "amount": sats, "release": hash, "payout": hash or None, "label": str}
        """
        rec, wanted, own = self._checked(parent_hash, specs)
        p = rec.note
        self._claim_hashes(*wanted)
        out = []
        for s in specs:
            n = Note(keeper=self.key.pub, user=s["user"], amount=s["amount"], activate=p.release,
                     release=s["release"], payout=s.get("payout"), voids=[(p.pay_spk(), p.amount)],
                     parent=parent_hash, window=self.window, marker_min=self.marker_min,
                     nonce=self._rand(b"nonce")[:16], label=s.get("label", ""), chain=self.chain_id)
            out.append(self._file(n, DORMANT))
            rec.children.append(n.hash())
            if n.payout in own:
                self.named[n.payout] = n.hash()
        rec.state = REISSUED
        return out

    def check_reissue(self, parent_hash: bytes, specs: List[dict]) -> List[bytes]:
        """Would `reissue` refuse this request? Raises what it would raise, and changes nothing.

        Returns the hashes in the request that are invoices of my own (rule K14). The keeper's
        software has something to do about each of those before the new notes are signed.
        """
        return sorted(self._checked(parent_hash, specs)[2])

    def _checked(self, parent_hash: bytes, specs: List[dict]):
        """Every check of `reissue`. Returns the old note's record, the hashes to claim, and the invoices of my own."""
        rec = self._rec(parent_hash)
        if rec.state == REISSUED:
            raise Refused("this note was already turned into new notes (rule K2)")
        if rec.state == PAYING:
            raise Refused("a payment from this note is in flight (rule K4)")
        if rec.state != LIVE:
            raise Refused(f"this note is {rec.state}, not live (rule K1)")
        if not isinstance(specs, list) or any(not isinstance(s, dict) for s in specs):
            raise Refused("a request for new notes is a list, with one entry for each note (rule K11)")
        if any(type(s.get("amount")) is not int or not isinstance(s.get("user"), bytes)
               or not isinstance(s.get("release"), bytes) for s in specs):
            raise Refused("each new note needs a key, a release hash and a whole number of sats (rule K11)")
        if any(s.get("payout") is not None and not isinstance(s.get("payout"), bytes) for s in specs):
            raise Refused("an invoice is named by its payment hash, which is bytes (rule K11)")
        if not specs:
            raise Refused("a note is turned into at least one new note; none would only close a way out (rule K1)")
        p = rec.note
        if sum(s["amount"] for s in specs) > p.amount:
            raise Refused("the new notes add up to more than the old one (rule K3)")
        if any(s["amount"] < self.min_note for s in specs):
            raise Refused(f"notes under {self.min_note} sats are not issued (rule K10)")
        wanted = [h for s in specs for h in (s["release"], s.get("payout")) if h is not None]
        if len(set(wanted)) != len(wanted):
            raise Refused("the same hash appears twice in this request (rule K5)")
        own = {s["payout"] for s in specs if s.get("payout") is not None and self._may_name(s["payout"], s["amount"])}
        wanted = [h for h in wanted if h not in own]
        self._check_unused(*wanted)
        for s in specs:
            self._well_formed(s["user"], s["amount"], s["release"], s.get("payout"), activate=p.release,
                              label=s.get("label", ""))
        return rec, wanted, own

    # ------------------------------------------------------------ secrets

    def _parent_collected(self, rec: Rec) -> bool:
        """True once the keeper has decided to pay this note's parent on the chain (rule K8)."""
        p = self.recs.get(rec.note.parent)  # None for a deposit, which has no parent
        return p is not None and (p.state == ON_CHAIN or p.payout_at is not None)

    def _is_secret(self, secret: bytes) -> bool:
        """Rule K12. The judge reads no other length, so nothing else could ever be shown. Nor anything but bytes."""
        return isinstance(secret, bytes) and len(secret) == SECRET_BYTES

    def learn(self, secret: bytes):
        """Take note of a secret. It may end notes and wake others, in that order."""
        if not self._is_secret(secret):
            return
        h = sha256(secret)
        self.secrets[h] = secret
        for _hash, rec in self._naming(h):
            if h in rec.note.settle_hashes() and rec.payout_at is None and rec.state != ON_CHAIN:
                rec.state = DEAD
        for _hash, rec in self._naming(h):
            if rec.note.activate == h and rec.state == DORMANT and not self._parent_collected(rec):
                rec.state = LIVE

    # ------------------------------------------------------------ paying out

    def begin_withdrawal(self, note_hash: bytes) -> bytes:
        """The user wants this whole note paid to its own Lightning invoice. Returns the payment hash to pay."""
        rec = self._rec(note_hash)
        if rec.state == REISSUED:
            raise Refused("this note was turned into new notes; its release secret cannot also be paid out (rule K4)")
        if rec.state != LIVE:
            raise Refused(f"this note is {rec.state}, not live")
        rec.state, rec.paying, rec.guarded = PAYING, rec.note.release, False
        return rec.note.release

    def begin_payment(self, note_hash: bytes) -> bytes:
        """Pay the outside invoice this note was made for. Returns the payment hash to pay."""
        rec = self._rec(note_hash)
        if rec.note.payout is None:
            raise Refused("not a note made to pay an invoice")
        if rec.note.payout in self.named:
            raise Refused("the invoice this note is to pay is my own; it is paid by opening its secret, and not "
                          "over Lightning (rule K14)")
        if rec.state != LIVE:
            raise Refused(f"this note is {rec.state}, not live")
        rec.state, rec.paying, rec.guarded = PAYING, rec.note.payout, False
        return rec.note.payout

    def pay_own_invoice(self, note_hash: bytes) -> bytes:
        """Rule K14. Pay the invoice this note names, which is one of my own, by opening its secret. Returns the secret.

        One step with two effects: this note ends, because the secret is the one behind its `payout`,
        and the deposit note wakes, because the same secret is the one behind its `activate`. No
        money moves. So it is done only while this note is live: while its value can leave by no
        other road.
        """
        rec = self._rec(note_hash)
        if self.named.get(rec.note.payout) != note_hash:
            raise Refused("this note does not name an invoice of my own (rule K14)")
        if rec.state != LIVE:
            raise Refused(f"this note is {rec.state}, not live; its value could still leave another way (rule K14)")
        d = self.recs[self.own_invoice(rec.note.payout)]
        if d.state != DORMANT:
            raise Refused(f"the note that invoice pays for is {d.state}, not asleep (rule K14)")
        self.paid_inside.add(rec.note.payout)
        self.learn(d.my_secret)
        return d.my_secret

    def pay_guard(self, payment_hash: bytes) -> bytes:
        """Rule K6. Call this before paying ANY invoice. Returns the note the payment belongs to.

        It passes once for each begin_withdrawal or begin_payment, and only for
        the hash that call returned. A note with two ways to end (its own
        release hash and an outside invoice) must never have both paid.
        """
        owners = [h for h, r in self._naming(payment_hash) if r.state == PAYING and r.paying == payment_hash]
        if len(owners) != 1:
            raise Refused("no single live note asked for this payment (rule K6)")
        sleepers = [h for h, r in self._naming(payment_hash) if r.note.activate == payment_hash and r.state == DORMANT]
        if sleepers:
            raise Refused("paying this would wake sleeping notes (rule K4)")
        rec = self.recs[owners[0]]
        if rec.guarded:
            raise Refused("a payment for this note is already under way (rule K6)")
        rec.guarded = True
        return owners[0]

    def payment_failed(self, note_hash: bytes):
        """The Lightning payment for this note can no longer succeed. The note is owed again.

        Only call this when the payment is truly over. The books cannot see a payment: if it
        could still go through, the keeper would be paying twice.
        """
        rec = self._rec(note_hash)
        if rec.state == PAYING:
            rec.state, rec.paying, rec.guarded = LIVE, None, False

    def begin_on_chain_payout(self, note_hash: bytes):
        """Decide to pay this note on the chain (an ordinary withdrawal, or the answer to a demand).

        From here on every note made from it is void (rule K8).
        """
        rec = self._rec(note_hash)
        if rec.state not in (LIVE, REISSUED):
            raise Refused(f"this note is {rec.state}; it cannot be paid on the chain now")
        for h in rec.note.settle_hashes():
            if h in self.secrets:
                raise Refused("this note already ended: its secret is known")
        if self._parent_collected(rec):
            raise Refused("the note this one replaced was collected on the chain (rule K8)")
        rec.state = ON_CHAIN

    def record_on_chain_payment(self, note_hash: bytes, txid: str, vout: int):
        """The payout transaction has been sent. Remember where, so later demands can point at it.

        Rule K7 once more: a pointer names outputs 0 to 255. A payout anywhere else is a payment the
        keeper could never show, so the keeper's software must not make one, and the books refuse
        to take note of one.
        """
        rec = self._rec(note_hash)
        if not isinstance(txid, str) or len(txid) != 64 or any(c not in "0123456789abcdef" for c in txid):
            raise Refused("a payout is named by its transaction id, 64 hex digits; the keeper could never point at "
                          "anything else (rule K7)")
        if type(vout) is not int or not 0 <= vout <= MAX_POINTER_VOUT:
            raise Refused(f"a payout at output {vout} could never be pointed at; pay a note at one of the outputs "
                          f"0 to {MAX_POINTER_VOUT} (rule K7)")
        if rec.state != ON_CHAIN:
            self.begin_on_chain_payout(note_hash)
        rec.payout_at = (txid, vout)

    def on_chain_payout_abandoned(self, note_hash: bytes):
        """The payout can never confirm (never sent, or replaced away). The note is owed again.

        Only call this when the payout transaction cannot confirm any more. If it
        could still confirm, the keeper would be paying twice.
        """
        rec = self._rec(note_hash)
        if rec.state == ON_CHAIN:
            rec.payout_at = None
            rec.state = REISSUED if rec.children else LIVE
            for h in rec.note.settle_hashes():  # a secret seen meanwhile takes effect now: it ends this note, and may
                if h in self.secrets:           # wake those made from it. No other note was held up by this one
                    self.learn(self.secrets[h])

    # ------------------------------------------------------------ the books check themselves

    def audit(self) -> List[str]:
        """Every way these books contradict the rules at the top of this file. Honest books give an empty list.

        The rules are enforced where the books change. This looks at the books as they stand. So a
        mistake in one of those places shows at once, and not only later, when money moves. The
        random attacker in tests.py calls it after every step. A keeper can do the same, and stop
        paying the moment it reports anything.

        What it cannot see is the world: whether a deposit was truly collected, or a payment truly
        failed. The books take the keeper's word for those.
        """
        bad = []
        claimed = {}  # hash -> how many notes use it as their own: release, payout, or a deposit's activate
        for h, r in self.recs.items():
            n = r.note
            name = f"note {n.label or h.hex()[:8]!r}"
            awake = r.state in (LIVE, PAYING, REISSUED, ON_CHAIN)
            ended = any(s in self.secrets for s in n.settle_hashes())
            if awake and n.activate not in self.secrets:
                bad.append(f"{name} is {r.state} and the secret behind `activate` was never opened (rule K13)")
            if r.state == DEAD and not ended:
                bad.append(f"{name} is dead and no secret that ends it is known")
            if r.state in (DORMANT, LIVE, PAYING, REISSUED) and ended:
                bad.append(f"{name} is {r.state} though a secret that ends it is known")
            if r.payout_at is not None and r.state != ON_CHAIN:
                bad.append(f"{name} has an on-chain payout on record and is {r.state}")
            if r.payout_at is not None and not 0 <= r.payout_at[1] <= MAX_POINTER_VOUT:
                bad.append(f"{name} was paid at an output that cannot be pointed at (rule K7)")
            if r.state == PAYING and r.paying not in n.settle_hashes():
                bad.append(f"{name} has a payment in flight for a hash that is not its own (rule K6)")
            if r.guarded and r.state not in (PAYING, DEAD):
                bad.append(f"{name} has a payment that was let through and is {r.state} (rule K6)")
            p = self.recs.get(n.parent)  # the note this one replaced; None for a deposit
            tied = p is not None and h in p.children and n.activate == p.note.release
            collected = tied and (p.state == ON_CHAIN or p.payout_at is not None)
            if n.parent is not None and not tied:
                bad.append(f"{name} is not tied to the note it replaced")
            if awake and collected:
                bad.append(f"{name} is {r.state} though the note it replaced was collected on the chain (rule K8)")
            if awake and tied and not collected and p.state != DEAD:
                bad.append(f"{name} is {r.state} while the note it replaced is {p.state}: both could be paid (rules K4, K13)")
            kids = [self.recs[c].note for c in r.children if c in self.recs]
            if len(kids) != len(r.children):
                bad.append(f"{name} lists a note made from it that is not in the books")
            if r.state == REISSUED and not kids:
                bad.append(f"{name} was turned into no notes at all (rule K1)")
            if sum(k.amount for k in kids) > n.amount:
                bad.append(f"the notes made from {name} add up to more than it (rule K3)")
            if kids and r.state not in (REISSUED, ON_CHAIN, DEAD):
                bad.append(f"{name} has notes made from it and is {r.state} (rules K1, K2)")
            if n.amount < self.least:
                bad.append(f"{name} is under {self.least} sats (rule K10)")
            why = note_problem(n)
            if why:
                bad.append(f"{name} is not a note Bitcoin can carry out: {why} (rule K11)")
            for own in n.settle_hashes() + ([n.activate] if n.parent is None else []):
                if own == n.payout and self.named.get(own) == h:
                    continue  # the invoice of a deposit note of my own: looked at below (rule K14)
                claimed[own] = claimed.get(own, 0) + 1
                if own not in self.used:
                    bad.append(f"{name} uses a hash the books do not count as used (rule K5)")
        if any(count > 1 for count in claimed.values()):
            bad.append("one hash is used by more than one note (rule K5)")
        for invoice, payer in self.named.items():
            p, d = self.recs.get(payer), self.recs.get(self.own_invoice(invoice))
            if p is None or d is None or p.note.payout != invoice:
                bad.append("the books name an invoice of their own that no note of theirs is to pay (rule K14)")
                continue
            if p.note.amount != d.note.amount:
                bad.append(f"note {p.note.label!r} is to pay an invoice of my own for another amount (rule K14)")
            # The secret of such an invoice is opened by pay_own_invoice and by nothing else. Shown any other
            # way, it wakes the deposit note while the note that was to pay for it may have been paid, or may
            # still be paid, by another road: two notes for one sum.
            if invoice in self.secrets and invoice not in self.paid_inside:
                bad.append(f"note {d.note.label!r} was woken by the secret of an invoice of my own, and not by the "
                           f"note {p.note.label!r} that was to pay it, whose value could still be collected another "
                           f"way (rule K14)")
        return bad

    # ------------------------------------------------------------ answering a demand

    def plan_answer(self, note_hash: bytes, activation_secret: bytes, chain, demand_tx, buried: int = 0) -> tuple:
        """Rules K7 to K9. What to do about a demand seen on the chain.

        `chain` needs outputs_to(script) for confirmed outputs and get_tx(txid), and `height` when
        `buried` is more than 0. `buried`: how deep a payment must be, the keeper's own or anybody's,
        before it is pointed at (rule K7). The keeper's software passes the deepest reorg it is
        built to survive.

        `demand_tx` is the demand itself. The keeper plans only for a demand a
        watcher would count. A keeper that set out to pay something that is not a
        demand (a marker in a miner's coinbase, say, which nobody can spend for
        100 blocks) would keep its next, valid demand waiting (rule K9).

        Returns one of:
          ("ignore", why)        the demand is not valid; answering is not needed
          ("secret", preimage)   the note already ended; show the secret
          ("ref", txid, vout)    the note (or the note it replaced) was paid on the chain, and that is buried
          ("wait", why)          a payment is under way, or not buried yet; ask again at the next block
          ("pay",)               the note is owed: pay it now, then call record_on_chain_payment
        """
        rec = self.recs.get(note_hash)
        if rec is None:
            return ("ignore", "not a note I signed")
        n = rec.note
        if not self._is_secret(activation_secret) or sha256(activation_secret) != n.activate:
            return ("ignore", "the tag does not open the note, so the demand is not valid")
        self.learn(activation_secret)  # it is public now, whatever else is wrong with the demand
        bad = check_demand(n, rec.sig, demand_tx, self.chain_id)
        if bad:
            return ("ignore", bad)
        for h in n.settle_hashes():
            if h in self.secrets:
                return ("secret", self.secrets[h])
        # Paid on the chain? A payment can be pointed at when a pointer can name its output (0 to 255) and it is
        # buried so deep that no reorg the keeper is built to survive takes it away. That holds for the keeper's
        # own payment as for one by somebody else: a pointer at a payment that is gone is a bad answer (rule K7).
        def shown(spk: bytes, at_least: int) -> Optional[Tuple[str, int]]:
            for txid, vout, value, height in chain.outputs_to(spk):
                if value >= at_least and vout <= MAX_POINTER_VOUT and (buried <= 0 or chain.height - height >= buried):
                    return txid, vout
            return None

        paid = shown(n.pay_spk(), n.amount)
        if paid:
            return ("ref", *paid)
        if rec.state == ON_CHAIN:
            return ("wait", "my on-chain payout of this note is not buried yet")
        for spk, at_least in n.voids:  # the note this one replaced was collected on the chain
            void = shown(spk, at_least)
            if void:
                return ("ref", *void)
        if self._parent_collected(rec):
            return ("wait", "my on-chain payout of the note this one replaced is not buried yet")
        if rec.state == PAYING:
            return ("wait", "a Lightning payment for this note is still in flight")
        if rec.state not in (LIVE, REISSUED):
            return ("wait", f"note is {rec.state}; this needs a human")  # should be unreachable
        self.begin_on_chain_payout(note_hash)
        return ("pay",)

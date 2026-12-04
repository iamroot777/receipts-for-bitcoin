"""receipts.py: promise notes, the demand, the keeper's answers, and the judge.

The idea in one line: you cannot pay a keeper without getting its signed
promise, and a broken promise proves itself on the chain.

A KEEPER is anyone who holds bitcoin for someone else.

A NOTE is the keeper's signed promise to one user for one amount. It carries
hashes, and every change in its life is the opening of one of them:

  activate   The note counts only once this secret is public. For a deposit
             the secret is the keeper's, and the keeper has to open it to
             collect the money. So "the keeper got paid" and "the note is
             live" are one event.
  release    The user's secret. Opening it ends the note. The user opens it
             to be paid over Lightning (it is the payment hash of the user's
             own invoice), or to move the value into new notes.
  payout     Optional. The payment hash of somebody else's invoice. The
             keeper can only learn this secret by paying that invoice.
  voids      Optional. Outputs that end the note if they exist on the chain.
             A note made from an older note lists the older note's address
             here, so the same money cannot be collected twice.

A DEMAND is a small marker coin the user posts when the keeper stalls. The
script on the marker decides only WHO may spend it and WHEN:

  the keeper, at any time            (it answers)
  the user, after `window` blocks    (nobody answered)

The script also names the note, so one marker belongs to one note.

WHAT the keeper's answer proves is read off the answering transaction by
anyone, with the rules in judge_spend() below. An answer counts only if it
shows a secret that ends the note, or pays the note, or points at a payment
that is already on the chain. Anything else is a default with the keeper's
own signature on it.

Rule of thumb for the whole design: every way a note can end leaves proof
that the keeper can put on the chain by itself, so silence has one meaning.
"""
import json
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

from btc import (OP_CHECKSIG, OP_CHECKSIGVERIFY, OP_CSV, OP_DROP, OP_ELSE, OP_ENDIF, OP_EQUALVERIFY, OP_IF,
                 OP_RETURN, OP_SHA256, OP_SIZE, SEQ_FINAL, Key, Tx, TxIn, TxOut, is_pubkey, p2wsh, push, push_num,
                 script, sha256, sign_input, verify_msg)

TAG = b"RCP2"  # marks a demand
ATAG = b"RCA2"  # marks a keeper's evidence
EV_SECRET = 0x01  # evidence: a secret that ends the note
EV_REF = 0x03  # evidence: a payment already on the chain (txid + output number, 0 to 255)
FEE = 600  # sats that every transaction here pays, in place of a fee market. Only a payment can be much larger than
NOTE_FEE, COIN_FEE = 160, 250  # the others: it pays this on top for each further note it pays, and each further coin it
# spends. That is the rate of a plain payment of one note, for the 43 and the 69 vbytes they add (hole 39)
TRUE, FALSE = b"\x01", b""
MAX_WINDOW = 0xFFFF  # the longest wait, in blocks, that Bitcoin's relative lock can express (BIP68)
MAX_POINTER_VOUT = 255  # a pointer names an output with one byte
MAX_SATS = 21_000_000 * 100_000_000  # no amount can be larger than all the bitcoin there will be
PAYOUT_WAIT = 1  # confirmations a payment to a note's address needs before the user can move it
SECRET_BYTES = 32  # every secret is exactly this long, as a Lightning payment preimage is

Coin = Tuple[str, int, int]  # (txid, vout, value)

# Outcomes a demand can have
OPEN = "OPEN"
OVERDUE = "OVERDUE"
SETTLED = "SETTLED"
PAID = "PAID"
PAID_EARLIER = "PAID EARLIER"
VOID = "VOID"
DEFAULT = "DEFAULT"
BAD_ANSWER = "DEFAULT (BAD ANSWER)"
INVALID = "INVALID DEMAND"
UNKNOWN = "UNKNOWN NOTE"
NEEDS_CHAIN = "NEEDS THE CHAIN"

TERMS = (
    "Keeper owes user amount_sats in bitcoin, on the chain named in `chain`, once the secret behind `activate` is public. "
    "The debt ends when the keeper shows the secret behind `release` or `payout`, "
    "when an output of at least amount_sats pays this note's address, "
    "or when an output listed in `voids` exists. "
    "Keeper answers a demand posted on the Bitcoin chain within window_blocks."
)


# ---------------------------------------------------------------- the note


@dataclass
class Note:
    keeper: bytes  # keeper's public key
    user: bytes  # user's public key, fresh for every note
    amount: int  # sats owed
    activate: bytes  # hash: the note is live once its secret is public
    release: bytes  # hash: the user's secret, ends the note
    window: int  # blocks the keeper has to answer a demand
    marker_min: int  # smallest marker the keeper must answer, in sats
    nonce: bytes  # 16 random bytes, so no two notes are alike
    payout: Optional[bytes] = None  # hash: somebody else's invoice
    voids: List[Tuple[bytes, int]] = field(default_factory=list)  # (script, at least this many sats)
    parent: Optional[bytes] = None  # hash of the note this one replaces. The judge never reads it; a keeper's books do
    label: str = ""
    chain: str = "regtest"  # the one chain this note can be demanded on

    def encode(self) -> bytes:
        d = {
            "v": 2,
            "chain": self.chain,
            "label": self.label,
            "keeper": self.keeper.hex(),
            "user": self.user.hex(),
            "amount_sats": self.amount,
            "activate": self.activate.hex(),
            "release": self.release.hex(),
            "payout": self.payout.hex() if self.payout else None,
            "voids": [[spk.hex(), v] for spk, v in self.voids],
            "window_blocks": self.window,
            "marker_min_sats": self.marker_min,
            "nonce": self.nonce.hex(),
            "parent": self.parent.hex() if self.parent else None,
            "terms": TERMS,
        }
        return json.dumps(d, sort_keys=True, separators=(",", ":")).encode()

    @staticmethod
    def decode(raw: bytes) -> "Note":
        """Read a note. Raises ValueError, and nothing else, for anything that is not a well-formed note."""
        try:
            return Note._decode(raw)
        except ValueError:
            raise
        except Exception as e:  # a field that is missing or of the wrong kind
            raise ValueError(f"not a note: {type(e).__name__}: {e}") from None

    @staticmethod
    def _decode(raw: bytes) -> "Note":
        d = json.loads(raw)
        if not isinstance(d, dict) or d.get("v") != 2:
            raise ValueError("not a version 2 note")
        n = Note(
            keeper=bytes.fromhex(d["keeper"]),
            user=bytes.fromhex(d["user"]),
            amount=int(d["amount_sats"]),
            activate=bytes.fromhex(d["activate"]),
            release=bytes.fromhex(d["release"]),
            window=int(d["window_blocks"]),
            marker_min=int(d["marker_min_sats"]),
            nonce=bytes.fromhex(d["nonce"]),
            payout=bytes.fromhex(d["payout"]) if d["payout"] else None,
            voids=[(bytes.fromhex(s), int(v)) for s, v in d["voids"]],
            parent=bytes.fromhex(d["parent"]) if d["parent"] else None,
            label=d["label"],
            chain=d["chain"],
        )
        if n.encode() != raw:
            raise ValueError("note is not in its one canonical form")
        bad = note_problem(n)
        if bad:
            raise ValueError(bad)
        return n

    def hash(self) -> bytes:
        return sha256(self.encode())

    def pay_script(self) -> bytes:
        """The one address that counts as paying this note. Only the user can spend from it.

        The user can spend only once the payment has a confirmation (the last two
        opcodes). Without that wait a user could hang a huge, cheap transaction
        on the keeper's unconfirmed payment, and the keeper could then raise its
        fee only by outbidding all of it (pinning). See THREATS.md section 1, hole 6.
        """
        return script(push(self.hash()), OP_DROP, push(self.user), OP_CHECKSIGVERIFY, push_num(PAYOUT_WAIT), OP_CSV)

    def pay_spk(self) -> bytes:
        return p2wsh(self.pay_script())

    def settle_hashes(self) -> List[bytes]:
        return [self.release] + ([self.payout] if self.payout else [])


def is_plain(text, longest: int) -> bool:
    """One line of plain text: the characters from space to ~, so many at most. The same on every machine.

    The judge reads this rule, so it must not ask the machine what can be printed. Python's isprintable() does: its
    answer comes from the Unicode tables of the version at hand, and one proof file was a default on one Python and
    could not be read on another (THREATS.md, hole 56).
    """
    return isinstance(text, str) and len(text) <= longest and all(" " <= c <= "~" for c in text)


def note_problem(n: Note) -> Optional[str]:
    """None if this is a note Bitcoin can carry out. Otherwise the reason it is not.

    A keeper must not sign such a note, a wallet must not accept it, and a
    watcher gives no verdict on it.

    The window matters most. Bitcoin reads only 16 bits of a relative wait, and
    two higher bits change its meaning: one switches blocks to units of 512
    seconds, one switches the wait off (BIP68, BIP112). A window outside
    1..65535 would put one wait in the note and another in the marker's script.
    """
    if type(n.window) is not int or not 1 <= n.window <= MAX_WINDOW:
        return f"the window must be 1 to {MAX_WINDOW} blocks; Bitcoin cannot enforce {n.window}"
    if type(n.amount) is not int or not 1 <= n.amount <= MAX_SATS:
        return f"the amount must be 1 to {MAX_SATS} sats"
    if type(n.marker_min) is not int or not 0 <= n.marker_min <= MAX_SATS:
        return f"the smallest marker must be 0 to {MAX_SATS} sats"
    for name, key in (("keeper", n.keeper), ("user", n.user)):
        if not is_pubkey(key):
            return f"`{name}` is not a compressed public key"
    for name, h in (("activate", n.activate), ("release", n.release), ("payout", n.payout), ("parent", n.parent)):
        if h is not None and len(h) != 32:
            return f"`{name}` is not a 32-byte hash"
    roles = [n.activate, n.release] + ([n.payout] if n.payout is not None else [])
    if len(set(roles)) != len(roles):
        return "one hash is used in two roles; the secret that wakes a note must not also end it"
    if len(n.nonce) != 16:
        return "the nonce is not 16 bytes"
    for spk, least in n.voids:
        if not spk or type(least) is not int or not 1 <= least <= MAX_SATS:
            return "an entry of `voids` is not (script, sats)"
    for name, text, longest in (("chain", n.chain, 32), ("label", n.label, 80)):
        if not is_plain(text, longest):
            return f"`{name}` is not one line of plain text, from space to ~, of at most {longest} characters"
    if not n.chain:
        return "`chain` is empty"
    return None


def sign_note(keeper: Key, n: Note) -> bytes:
    return keeper.sign_msg(n.encode())


RECEIPT_WORD = "receipt "


def invoice_text(n: Note) -> str:
    """What the invoice for a deposit says it is for: this note and no other. It fits a BOLT 11 description."""
    return RECEIPT_WORD + n.hash().hex()


def note_named_in(text: str) -> Optional[bytes]:
    """The hash of the note an invoice's description names, or None if it names none."""
    if not isinstance(text, str) or not text.startswith(RECEIPT_WORD):
        return None
    try:
        h = bytes.fromhex(text[len(RECEIPT_WORD):])
    except ValueError:
        return None
    return h if len(h) == 32 else None


def note_is_signed(n: Note, sig: bytes) -> bool:
    return verify_msg(n.keeper, sig, n.encode())


# ---------------------------------------------------------------- scripts


def marker_script(n: Note) -> bytes:
    """Who may spend the demand marker, and when. Nothing else.

    It starts with the note's hash, so a marker belongs to exactly one note and
    the demand does not have to name the note anywhere else.
    """
    return script(
        push(n.hash()), OP_DROP,
        OP_IF,
            push(n.keeper), OP_CHECKSIG,                              # the keeper answers
        OP_ELSE,
            push_num(n.window), OP_CSV, OP_DROP,                      # or `window` blocks pass
            push(n.user), OP_CHECKSIG,                                # and the user takes it back
        OP_ENDIF,
    )


def htlc_script(h: bytes, claimer: bytes, refunder: bytes, wait: int) -> bytes:
    """Claimer takes it by showing the secret behind h. Refunder takes it back after `wait` blocks.

    Used for deposits, and as an on-chain stand-in for a Lightning payment.

    The secret must be exactly 32 bytes, as Lightning's own scripts demand (BOLT 3). A demand and an
    answer can only carry a 32-byte secret, so a coin that opened to any other length would let
    one side collect with a secret the other side could never show (THREATS.md, hole 12).
    """
    return script(
        OP_IF, OP_SIZE, push_num(SECRET_BYTES), OP_EQUALVERIFY, OP_SHA256, push(h), OP_EQUALVERIFY,
        push(claimer), OP_CHECKSIG,
        OP_ELSE, push_num(wait), OP_CSV, OP_DROP, push(refunder), OP_CHECKSIG,
        OP_ENDIF,
    )


def tag_output(activation_secret: bytes) -> TxOut:
    """The data output of a demand: the secret that makes the note live.

    The secret goes on the chain so the keeper cannot be kept in the dark: from
    this moment it knows the note is live, and it knows any secret this opens.
    Which note is meant is fixed by the marker next to it.
    36 bytes of data. Small on purpose: some nodes refuse to pass on larger data outputs.
    """
    assert len(activation_secret) == 32
    return TxOut(0, script(OP_RETURN, push(TAG + activation_secret)))


def parse_tag(spk: bytes) -> Optional[bytes]:
    """The activation secret, if this output is a demand tag."""
    n = len(TAG)
    if len(spk) == 2 + n + 32 and spk[0] == OP_RETURN and spk[1] == n + 32 and spk[2:2 + n] == TAG:
        return spk[2 + n:]
    return None


def evidence_secret(preimage: bytes) -> TxOut:
    return TxOut(0, script(OP_RETURN, push(ATAG + bytes([EV_SECRET]) + preimage)))


def evidence_ref(txid: str, vout: int) -> TxOut:
    if not 0 <= vout <= MAX_POINTER_VOUT:
        raise ValueError(f"a pointer can name outputs 0 to {MAX_POINTER_VOUT} only")
    return TxOut(0, script(OP_RETURN, push(ATAG + bytes([EV_REF]) + bytes.fromhex(txid) + bytes([vout]))))


def parse_evidence(spk: bytes) -> Optional[Tuple[int, bytes]]:
    n = len(ATAG)
    if len(spk) > 2 + n and spk[0] == OP_RETURN and spk[1] == len(spk) - 2 and spk[2:2 + n] == ATAG:
        return spk[2 + n], spk[3 + n:]
    return None


# ---------------------------------------------------------------- the judge


def _reads_as_true(item: bytes) -> bool:
    """How Bitcoin Script reads a stack item as yes or no: empty, all zeros, and "minus zero" are no.

    Nodes only pass on the two plain forms, empty and 0x01. A miner can put any
    form in a block, so the judge reads all of them the way the chain does.
    """
    for i, b in enumerate(item):
        if b != 0:
            return not (i == len(item) - 1 and b == 0x80)
    return False


def judge_spend(n: Note, spend_tx: Tx, in_idx: int,
                lookup_output: Optional[Callable[[str, int], Optional[Tuple[int, bytes]]]]) -> Tuple[str, str]:
    """Read the verdict off the transaction that spent a demand marker.

    lookup_output(txid, vout) returns (value, script) of a confirmed output, or
    None. Pass None when no chain is at hand (a phone checking a proof): then a
    pointer to an older payment cannot be followed and is reported as such.

    This function is the whole of the judging. It needs the note, one
    transaction, and for one kind of evidence one older output.
    """
    w = spend_tx.vin[in_idx].witness
    if len(w) != 3 or w[2] != marker_script(n):
        return INVALID, "this is not a spend of the note's marker"
    if not _reads_as_true(w[1]):  # the script took its second branch: the user's, after the wait
        return DEFAULT, f"nobody answered for {n.window} blocks; the user took the marker back"
    # The keeper spent the marker. Did it bring evidence?
    shown = read_evidence(n, spend_tx, lookup_output)
    return shown or (BAD_ANSWER, "the keeper took the marker and showed nothing that ends the note")


def read_evidence(n: Note, spend_tx: Tx,
                  lookup_output: Optional[Callable[[str, int], Optional[Tuple[int, bytes]]]]) -> Optional[Tuple[str, str]]:
    """What a transaction shows that ends the note: a payment, a secret, or a pointer. None if it shows nothing.

    Only the outputs are read. A transaction's id covers its outputs, so this
    reading holds for anyone who knows the transaction is in a block. The
    witness is not covered by the id, which matters to proof.py.
    """
    for o in spend_tx.vout:
        if o.spk == n.pay_spk() and o.value >= n.amount:
            return PAID, f"keeper paid {o.value} sats to the note's address in its answer"
    unfollowed = False
    for o in spend_tx.vout:
        ev = parse_evidence(o.spk)
        if ev is None:
            continue
        kind, data = ev
        if kind == EV_SECRET and len(data) == SECRET_BYTES:
            h = sha256(data)
            if h == n.release:
                return SETTLED, "keeper showed the user's release secret: paid over Lightning, or moved into new notes"
            if n.payout is not None and h == n.payout:
                return SETTLED, "keeper showed the secret of the invoice it was asked to pay"
        if kind == EV_REF and len(data) == 33:
            txid, vout = data[:32].hex(), data[32]
            if lookup_output is None:
                unfollowed = True
                continue
            got = lookup_output(txid, vout)
            if got is None:
                continue
            value, spk = got
            if spk == n.pay_spk() and value >= n.amount:
                return PAID_EARLIER, f"keeper pointed at an earlier payment of {value} sats to the note's address"
            for vspk, vmin in n.voids:
                if spk == vspk and value >= vmin:
                    return VOID, f"the note this one replaced was collected on the chain ({value} sats), so this one is void"
    if unfollowed:
        return NEEDS_CHAIN, "the keeper points at an older payment; checking that needs the chain"
    return None


def check_demand(n: Note, sig: bytes, demand_tx: Tx, chain_id: str = "regtest") -> Optional[str]:
    """None if this transaction is a valid demand on this note. Otherwise the reason it is not.

    chain_id is the chain the checker is reading. A note made for a test chain
    must never become a debt on the real one.
    """
    if not note_is_signed(n, sig):
        return "the keeper never signed this note"
    bad = note_problem(n)
    if bad:
        return f"this is not a note Bitcoin can carry out: {bad}"
    if n.chain != chain_id:
        return f"this note is for the chain '{n.chain}', and this is '{chain_id}'"
    if demand_tx.is_coinbase:
        return ("a demand cannot be a miner's own coinbase transaction: nobody can spend a coinbase output for "
                "100 blocks, so the keeper could not have answered while its window ran")
    if len(demand_tx.vout) < 2:
        return "a demand needs a marker (output 0) and a tag (output 1)"
    secret = parse_tag(demand_tx.vout[1].spk)
    if secret is None:
        return "output 1 is not a demand tag"
    m = demand_tx.vout[0]
    if m.spk != p2wsh(marker_script(n)):
        return "the marker does not belong to this note, so the keeper could not have answered it"
    if sha256(secret) != n.activate:
        return "the note was never activated: the tag does not open `activate`, so nothing is owed yet"
    if m.value < n.marker_min:
        return f"the marker holds {m.value} sats; the note asks for at least {n.marker_min}"
    return None


# ---------------------------------------------------------------- building transactions


def _sign_plain(tx: Tx, idx: int, key: Key, coin_script: bytes, value: int):
    tx.vin[idx].witness = [sign_input(key, tx, idx, coin_script, value), coin_script]


def build_demand(n: Note, activation_secret: bytes, coin: Coin, coin_key: Key, coin_script: bytes,
                 change_spk: bytes, marker_value: Optional[int] = None,
                 marker_spk: Optional[bytes] = None) -> Tx:
    """The user's demand: marker at output 0, tag at output 1, change at output 2.

    marker_value / marker_spk exist only so the demo can post broken demands.
    """
    txid, vout, value = coin
    mv = n.marker_min if marker_value is None else marker_value
    spk = p2wsh(marker_script(n)) if marker_spk is None else marker_spk
    tx = Tx(vin=[TxIn(txid, vout)],
            vout=[TxOut(mv, spk), tag_output(activation_secret), TxOut(value - mv - FEE, change_spk)])
    _sign_plain(tx, 0, coin_key, coin_script, value)
    return tx


def _answer_showing(n: Note, keeper: Key, marker: Coin, evidence: TxOut, dest_spk: bytes,
                    coin: Optional[Coin], coin_script: Optional[bytes], more: Tuple[Coin, ...] = ()) -> Tx:
    """An answer that shows something and pays nothing. The marker pays its fee, or coins of the keeper's help.

    `more` is further coins of the keeper's, locked like `coin`.
    """
    txid, vout, value = marker
    coins = ([coin] if coin is not None else []) + list(more)
    tx = Tx(vin=[TxIn(txid, vout)] + [TxIn(c[0], c[1]) for c in coins],
            vout=[TxOut(value + sum(c[2] for c in coins) - FEE, dest_spk), evidence])
    ms = marker_script(n)
    tx.vin[0].witness = [sign_input(keeper, tx, 0, ms, value), TRUE, ms]
    for i, c in enumerate(coins):
        _sign_plain(tx, 1 + i, keeper, coin_script, c[2])
    return tx


def answer_with_secret(n: Note, keeper: Key, marker: Coin, preimage: bytes, dest_spk: bytes,
                       coin: Optional[Coin] = None, coin_script: Optional[bytes] = None, more: Tuple[Coin, ...] = ()) -> Tx:
    """Keeper answers: "this note already ended, here is the secret that ended it".

    `coin` is a coin of the keeper's own, for a marker too small to pay the answer's fee.
    """
    return _answer_showing(n, keeper, marker, evidence_secret(preimage), dest_spk, coin, coin_script, more)


def answer_with_ref(n: Note, keeper: Key, marker: Coin, ref_txid: str, ref_vout: int, dest_spk: bytes,
                    coin: Optional[Coin] = None, coin_script: Optional[bytes] = None, more: Tuple[Coin, ...] = ()) -> Tx:
    """Keeper answers: "this was paid on the chain before, here is where"."""
    return _answer_showing(n, keeper, marker, evidence_ref(ref_txid, ref_vout), dest_spk, coin, coin_script, more)


def answer_with_payment(n: Note, keeper: Key, marker: Coin, coin: Coin, coin_script: bytes, change_spk: bytes,
                        pay_amount: Optional[int] = None, pay_spk: Optional[bytes] = None,
                        more: Tuple[Coin, ...] = ()) -> Tx:
    """Keeper answers by paying the note, in the same transaction that clears the marker.

    pay_amount / pay_spk exist only so the demo can try to cheat.
    `more` is further coins of the keeper's, locked like `coin`, for a note that no one coin covers.
    """
    m_txid, m_vout, m_value = marker
    coins = [coin, *more]
    amount = n.amount if pay_amount is None else pay_amount
    dest = n.pay_spk() if pay_spk is None else pay_spk
    tx = Tx(vin=[TxIn(m_txid, m_vout)] + [TxIn(c[0], c[1]) for c in coins],
            vout=[TxOut(amount, dest), TxOut(sum(c[2] for c in coins) + m_value - amount - FEE, change_spk)])
    ms = marker_script(n)
    tx.vin[0].witness = [sign_input(keeper, tx, 0, ms, m_value), TRUE, ms]
    for i, c in enumerate(coins):
        _sign_plain(tx, 1 + i, keeper, coin_script, c[2])
    return tx


def answer_with_nothing(n: Note, keeper: Key, marker: Coin, dest_spk: bytes) -> Tx:
    """Keeper takes the marker and shows nothing. Valid Bitcoin, and a default it signed itself."""
    txid, vout, value = marker
    tx = Tx(vin=[TxIn(txid, vout)], vout=[TxOut(value - FEE, dest_spk)])
    ms = marker_script(n)
    tx.vin[0].witness = [sign_input(keeper, tx, 0, ms, value), TRUE, ms]
    return tx


def build_default(n: Note, user: Key, marker: Coin, dest_spk: bytes, sequence: Optional[int] = None,
                  version: int = 2) -> Tx:
    """The user takes the marker back after `window` blocks. This transaction is the proof of default."""
    txid, vout, value = marker
    seq = n.window if sequence is None else sequence
    tx = Tx(vin=[TxIn(txid, vout, seq)], vout=[TxOut(value - FEE, dest_spk)], version=version)
    ms = marker_script(n)
    tx.vin[0].witness = [sign_input(user, tx, 0, ms, value), FALSE, ms]
    return tx


def payment_fee(outputs: int, coins: int) -> int:
    """What a payment costs that makes this many outputs besides its change, and spends this many coins."""
    return FEE + NOTE_FEE * (outputs - 1) + COIN_FEE * (coins - 1)


def pay_plain(outputs: List[Tuple[bytes, int]], coin: Coin, coin_key: Key, coin_script: bytes, change_spk: bytes,
              more: Tuple[Coin, ...] = ()) -> Tx:
    """An ordinary payment from coins locked to one key: one output for each (script, sats), in order, and then the change.

    `more` is further coins locked like `coin`, for a sum that no one coin covers. The fee grows with both.
    """
    coins = [coin, *more]
    left = sum(c[2] for c in coins) - sum(amount for _spk, amount in outputs) - payment_fee(len(outputs), len(coins))
    tx = Tx(vin=[TxIn(c[0], c[1]) for c in coins],
            vout=[TxOut(amount, spk) for spk, amount in outputs] + [TxOut(left, change_spk)])
    for i, c in enumerate(coins):
        _sign_plain(tx, i, coin_key, coin_script, c[2])
    return tx


def pay_note(n: Note, coin: Coin, coin_key: Key, coin_script: bytes, change_spk: bytes,
             amount: Optional[int] = None, more: Tuple[Coin, ...] = ()) -> Tx:
    """An ordinary on-chain payout, no demand involved. Output 0 pays the note's address, output 1 is the change."""
    return pay_plain([(n.pay_spk(), n.amount if amount is None else amount)], coin, coin_key, coin_script, change_spk, more)


def spend_payout(n: Note, user: Key, payout: Coin, dest_spk: bytes, sequence: int = PAYOUT_WAIT) -> Tx:
    """The user moves the coin it was paid. Shows the note's address really is the user's.

    `sequence` exists only so the tests can try to move the coin before it has a confirmation.
    """
    txid, vout, value = payout
    tx = Tx(vin=[TxIn(txid, vout, sequence)], vout=[TxOut(value - FEE, dest_spk)])
    ps = n.pay_script()
    tx.vin[0].witness = [sign_input(user, tx, 0, ps, value), ps]
    return tx


def htlc_claim(hs: bytes, key: Key, coin: Coin, preimage: bytes, dest_spk: bytes) -> Tx:
    txid, vout, value = coin
    tx = Tx(vin=[TxIn(txid, vout, SEQ_FINAL)], vout=[TxOut(value - FEE, dest_spk)])
    tx.vin[0].witness = [sign_input(key, tx, 0, hs, value), preimage, TRUE, hs]
    return tx


def htlc_refund(hs: bytes, key: Key, coin: Coin, wait: int, dest_spk: bytes) -> Tx:
    txid, vout, value = coin
    tx = Tx(vin=[TxIn(txid, vout, wait)], vout=[TxOut(value - FEE, dest_spk)])
    tx.vin[0].witness = [sign_input(key, tx, 0, hs, value), FALSE, hs]
    return tx

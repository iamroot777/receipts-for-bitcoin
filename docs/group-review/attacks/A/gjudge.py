"""gjudge.py: a judge for a group's demand, written by a reviewer straight from docs/GROUP_DEMAND.md.

It is not part of the project. Where the text leaves a choice open, the choice made here is said in a comment that
starts with OPEN. The attacks in this folder say which of those choices they lean on.

The two new terms of the note (group demands allowed, and what each further entry adds to the marker) are not in
receipts.Note. Here they are a `Terms` handed over beside the note, as if the keeper had signed them with it.
"""
import os
import sys
from typing import Callable, List, NamedTuple, Optional, Tuple

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))

from btc import OP_RETURN, Tx, p2wsh, push, sha256  # noqa: E402
from group_demand import EV_ONE_PAYMENT, EV_SECRET, LISTED, MOST, NAME, SHOWN, group_script  # noqa: E402
from receipts import (BAD_ANSWER, DEFAULT, NEEDS_CHAIN, OPEN, OVERDUE, PAID, PAID_EARLIER, SETTLED, VOID, Note,  # noqa: E402
                      _reads_as_true, note_is_signed, note_problem)

ENTRY = 32 + NAME
HEAD = len(LISTED) + 2 + 33


class Terms(NamedTuple):
    allowed: bool  # the note says that it can be demanded in a group
    each_more: int  # sats that every other entry in the list adds to the marker


def read_push(spk: bytes) -> Optional[bytes]:
    """The data of an output that is OP_RETURN and one push, written as btc.push writes it (the shortest way)."""
    if len(spk) < 2 or spk[0] != OP_RETURN:
        return None
    for skip in (1, 2, 3, 5):  # OPEN: SPEC 7.1 reads only a one-byte length. A list of two entries does not fit that.
        if spk[1:] == push(spk[1 + skip:]):
            return spk[1 + skip:]
    return None


def parse_list(spk: bytes) -> Optional[Tuple[int, bytes, List[bytes]]]:
    """(window, poster's key, entries) if this output is a group's list in its one form. None otherwise."""
    data = read_push(spk)
    if data is None or data[:len(LISTED)] != LISTED or len(data) < HEAD + ENTRY or (len(data) - HEAD) % ENTRY:
        return None
    window, poster = int.from_bytes(data[4:6], "big"), data[6:39]
    entries = [data[i:i + ENTRY] for i in range(HEAD, len(data), ENTRY)]
    if len(entries) > MOST or any(a >= b for a, b in zip(entries, entries[1:])):  # ascending, none twice, 250 at most
        return None
    return window, poster, entries


def fits(n: Note, entry: bytes) -> bool:
    return sha256(entry[:32]) == n.activate and entry[32:] == n.hash()[:NAME]


def counts(n: Note, sig: bytes, terms: Terms, demand: Tx, grace: int, chain_id: Optional[str] = None) -> Optional[str]:
    """None if this transaction counts as a group's demand on this note. Otherwise why not.

    The checks are those under "When it counts for a note", in that order, and no other. `chain_id`: None reads the text
    as it stands. A name adds rules 2 and 3 of SPEC section 8, which the text does not repeat.
    """
    if not note_is_signed(n, sig):
        return "the keeper never signed this note"
    if not terms.allowed:
        return "the note does not allow a group's demand"
    if chain_id is not None:
        if note_problem(n):
            return "not a note Bitcoin can carry out"
        if n.chain != chain_id:
            return f"the note is for the chain '{n.chain}'"
    if len(demand.vout) < 2:
        return "no marker and list"
    got = parse_list(demand.vout[1].spk)
    if got is None:
        return "output 1 is not a group's list in its one form"
    window, poster, entries = got
    listed = read_push(demand.vout[1].spk)
    # OPEN: the grace is not in the list. Here it is one number for everybody, which the caller knows.
    if demand.vout[0].spk != p2wsh(group_script(n.keeper, poster, window, grace, listed)):
        return "the marker does not belong to this keeper and this list"
    if not any(fits(n, e) for e in entries):
        return "the list holds no entry for this note"
    if window < n.window:
        return f"the list's window is {window}, the note's is {n.window}"
    if demand.vout[0].value < n.marker_min + terms.each_more * (len(entries) - 1):
        return "the marker is too small for this note"
    if demand.is_coinbase:
        return "a miner's coinbase"
    return None


def evidence_for(n: Note, spend: Tx, lookup_tx: Optional[Callable[[str], Optional[Tx]]]) -> Optional[Tuple[str, str]]:
    """What the answer shows for this one note. The same kinds as receipts.read_evidence, read out of one data output.

    OPEN: the text has two pure forms, a secret for each or one payment for all. Here the data output is a row of
    pieces of 33 bytes, each a secret or the id of a payment, in any order, and a note is settled by any piece that
    fits it. lookup_tx(txid) gives a transaction confirmed no later than the answer, or None. Without it (headers
    only) a pointer cannot be followed.
    """
    for o in spend.vout:
        if o.spk == n.pay_spk() and o.value >= n.amount:
            return PAID, "paid in the answer itself"
    unfollowed = False
    for o in spend.vout:
        data = read_push(o.spk)
        if data is None or data[:len(SHOWN)] != SHOWN or (len(data) - len(SHOWN)) % 33:
            continue
        for i in range(len(SHOWN), len(data), 33):
            kind, body = data[i], data[i + 1:i + 33]
            if kind == EV_SECRET and sha256(body) in n.settle_hashes():
                return SETTLED, "the keeper showed a secret that ends the note"
            if kind == EV_ONE_PAYMENT:
                if lookup_tx is None:
                    unfollowed = True
                    continue
                paid = lookup_tx(body.hex())
                for out in (paid.vout if paid is not None else []):
                    if out.spk == n.pay_spk() and out.value >= n.amount:
                        return PAID_EARLIER, "the keeper pointed at a payment that pays the note's address"
                    if any(out.spk == spk and out.value >= least for spk, least in n.voids):
                        return VOID, "the keeper pointed at a payment of the note this one replaced"
    return (NEEDS_CHAIN, "the answer points at a payment; following it needs the chain") if unfollowed else None


def verdict(n: Note, sig: bytes, terms: Terms, demand: Tx, grace: int, chain, chain_id: Optional[str] = None,
            headers_only: bool = False) -> Tuple[str, str]:
    """The verdict on one note of a group's demand that is in `chain`.

    headers_only: read the marker's spend as proof.py does, from its outputs alone and with nothing to follow a
    pointer by. Otherwise as watcher.py does: the witness says which path was taken, and the chain is at hand.
    """
    bad = counts(n, sig, terms, demand, grace, chain_id)
    if bad:
        return "DOES NOT COUNT", bad
    window = parse_list(demand.vout[1].spk)[0]
    height = chain.get_tx(demand.txid)[1]
    sp = chain.spender(demand.txid, 0)
    if sp is None:
        return (OPEN, "") if chain.height + 1 < height + window else (OVERDUE, "")
    spend, idx, at = sp

    def lookup(txid):
        got = chain.get_tx(txid)
        return None if got is None or got[1] > at else got[0]

    if headers_only:
        shown = evidence_for(n, spend, None)
        return shown or (DEFAULT, f"spent {at - height} blocks after the demand by a transaction that shows nothing for the note")
    w = spend.vin[idx].witness
    if not _reads_as_true(w[-2]):  # the outer chooser: not the keeper's path. The poster's or anybody's
        return DEFAULT, f"taken back {at - height} blocks after the demand, {'by the poster' if len(w) == 4 else 'with no signature'}"
    return evidence_for(n, spend, lookup) or (BAD_ANSWER, "the keeper took the marker and showed nothing for this note")

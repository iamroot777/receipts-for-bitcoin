"""group_judge.py: a short judge for a group's demand, written straight from docs/GROUP_DEMAND.md. It is the reviewer's, not the project's.

What the page says is followed to the letter. Where it leaves something open, there is a switch, and the switch is named:

  GRACE         "by anybody some blocks after that, a day say". The list does not hold this number, so it has to be a constant. 144 here.
  well_formed   SPEC 8, rules 2 and 3 (the note is well formed, the note's chain is the chain being read) are not in the page's
                paragraph "When it counts for a note". Off: the page as it stands. On: SPEC 8 carried over.
  voids         "the judge can look through that payment's outputs for the note's address". Off: the page as it stands. On: the
                `voids` of the note are looked for as well, as SPEC 7.2 has it for a single demand.

The notes are version 3: two more terms, as the page has it.
"""
import json
import os
import sys
from dataclasses import dataclass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "proto"))
sys.dont_write_bytecode = True

from btc import OP_RETURN, Tx, TxIn, TxOut, merkle_climb, p2wsh, sha256, tx_from_hex  # noqa: E402
from chain import Chain  # noqa: E402
from group_demand import (EV_ONE_PAYMENT, EV_SECRET, LISTED, MOST, NAME, SHOWN, Group, data_output, evidence_for_each,  # noqa: E402
                          evidence_one_payment, group_list, group_script)
from receipts import (BAD_ANSWER, DEFAULT, INVALID, NEEDS_CHAIN, OPEN, OVERDUE, PAID, PAID_EARLIER, SETTLED, TERMS, VOID, Note,  # noqa: E402
                      _reads_as_true, note_is_signed, note_problem, sign_note)

GRACE = 144  # "a day say"


@dataclass
class GroupNote(Note):
    """A note with the two new terms: that it may be demanded by a group, and what each further entry adds to the marker."""
    groups: bool = True
    more: int = 300

    def encode(self) -> bytes:
        d = json.loads(Note.encode(self))
        d.update(v=3, group_demands=self.groups, marker_more_sats=self.more)
        return json.dumps(d, sort_keys=True, separators=(",", ":")).encode()


# ---------------------------------------------------------------- reading the demand


def one_push(spk: bytes, lenient: bool = False):
    """The data of an OP_RETURN output with one push. Strict: the push is written the shortest way there is. The page does not say
    which forms of a push count (SPEC 7.1 does, for pushes of up to 75 bytes: "one byte that gives the length, then the data")."""
    if not spk or spk[0] != OP_RETURN or len(spk) < 2:
        return None
    op, at = spk[1], 2
    if 1 <= op <= 75:
        size = op
    elif op in (0x4C, 0x4D, 0x4E):
        width = {0x4C: 1, 0x4D: 2, 0x4E: 4}[op]
        size, at = int.from_bytes(spk[2:2 + width], "little"), 2 + width
        shortest = 0x4C if size <= 0xFF else 0x4D if size <= 0xFFFF else 0x4E
        if not lenient and (size <= 75 or op != shortest):
            return None
    else:
        return None
    if len(spk) < at + size or (not lenient and len(spk) != at + size):
        return None
    return spk[at:at + size]


def read_list(payload):
    """(window, poster's key, entries) of a group's list, or None. "There is one way to write it"."""
    if payload is None or payload[:4] != LISTED or len(payload) < 39 or (len(payload) - 39) % 36:
        return None
    entries = [payload[i:i + 36] for i in range(39, len(payload), 36)]
    if not 1 <= len(entries) <= MOST or entries != sorted(set(entries)):
        return None
    return int.from_bytes(payload[4:6], "big"), payload[6:39], entries


def why_it_does_not_count(n, sig, tx, grace=GRACE, well_formed=True, chain_id="regtest", lenient=False):
    """"When it counts for a note", sentence by sentence. None if it counts."""
    if not note_is_signed(n, sig):
        return "the keeper never signed this note"
    if well_formed:  # SPEC 8, rules 2 and 3. Not in the page's paragraph
        if note_problem(n):
            return "not a note Bitcoin can carry out"
        if n.chain != chain_id:
            return f"a note for the chain '{n.chain}', and this is '{chain_id}'"
    if not getattr(n, "groups", False):
        return "the note does not allow group demands"
    if len(tx.vout) < 2:
        return "no marker and list"
    payload = one_push(tx.vout[1].spk, lenient)
    listed = read_list(payload)
    if listed is None:
        return "output 1 is not a list"
    window, poster, entries = listed
    if tx.vout[0].spk != p2wsh(group_script(n.keeper, poster, window, grace, payload)):
        return "the marker does not belong to that keeper and that list"
    if not any(sha256(e[:32]) == n.activate and e[32:] == n.hash()[:NAME] for e in entries):
        return "the list does not hold the note's entry"
    if window < n.window:
        return f"the list's window is {window} and the note's is {n.window}"
    if tx.vout[0].value < n.marker_min + n.more * (len(entries) - 1):
        return "the marker is too small for this note"
    if tx.is_coinbase:
        return "a miner's coinbase"
    return None


# ---------------------------------------------------------------- reading the answer


def items(payload):
    """The evidence in an answer: [(kind, 32 bytes)]. Each item is 33 bytes. What is not a whole number of known items is no answer."""
    if payload is None or payload[:4] != SHOWN or (len(payload) - 4) % 33:
        return None
    out = [(payload[i], payload[i + 1:i + 33]) for i in range(4, len(payload), 33)]
    return out if all(kind in (EV_SECRET, EV_ONE_PAYMENT) for kind, _data in out) else None


def read_group_evidence(n, spend, lookup_tx, voids=True):
    """What a transaction shows for this one note, from its outputs. `lookup_tx(txid)` gives a confirmed transaction, no later than the
    spend itself, or None. `lookup_tx=None`: block headers only, no pointer can be followed."""
    for o in spend.vout:
        if o.spk == n.pay_spk() and o.value >= n.amount:
            return PAID, "paid in the spend itself"
    unfollowed = False
    for o in spend.vout:
        for kind, data in items(one_push(o.spk)) or []:
            if kind == EV_SECRET and sha256(data) in n.settle_hashes():
                return SETTLED, "a secret that ends the note"
            if kind == EV_ONE_PAYMENT:
                if lookup_tx is None:
                    unfollowed = True
                    continue
                t = lookup_tx(data.hex())
                if t is None:
                    continue
                if any(p.spk == n.pay_spk() and p.value >= n.amount for p in t.vout):
                    return PAID_EARLIER, "a payment to the note's address"
                if voids and any(p.spk == spk and p.value >= least for p in t.vout for spk, least in n.voids):
                    return VOID, "the note this one replaced was paid"
    return (NEEDS_CHAIN, "a pointer that block headers cannot follow") if unfollowed else None


def path_of(spend, idx):
    """Which of the script's three paths a spend took, as Bitcoin reads it: 'keeper', 'poster' or 'anybody'."""
    w = spend.vin[idx].witness
    if _reads_as_true(w[-2]):
        return "keeper"
    return "poster" if _reads_as_true(w[-3]) else "anybody"


class GroupWatcher:
    """Reads the chain, and says what became of a group's demand for one note."""

    def __init__(self, chain, chain_id="regtest", grace=GRACE, well_formed=True, voids=True, lenient=False):
        self.chain, self.chain_id, self.grace, self.well_formed, self.voids, self.lenient = chain, chain_id, grace, well_formed, voids, lenient

    def tx_no_later_than(self, height):
        def look(txid):
            got = self.chain.get_tx(txid)
            return None if got is None or got[1] > height else got[0]
        return look

    def verdict(self, n, sig, demand):
        got = self.chain.get_tx(demand.txid)
        if got is None:
            return "NOT IN THE CHAIN", ""
        why = why_it_does_not_count(n, sig, demand, self.grace, self.well_formed, self.chain_id, self.lenient)
        if why:
            return INVALID, why
        window = read_list(one_push(demand.vout[1].spk, self.lenient))[0]
        sp = self.chain.spender(demand.txid, 0)
        if sp is None:
            return (OPEN, "") if got[1] + window > self.chain.height + 1 else (OVERDUE, "")
        spend, idx, height = sp
        if path_of(spend, idx) != "keeper":
            return DEFAULT, f"nobody answered: the marker was spent by the path for {path_of(spend, idx)}, {height - got[1]} blocks after the demand"
        return read_group_evidence(n, spend, self.tx_no_later_than(height), self.voids) or (BAD_ANSWER, "the keeper's answer shows nothing for this note")


# ---------------------------------------------------------------- the file


def build_file(chain, n, sig, demand_txid, with_txs=()):
    """The default proof of SPEC 14 for a group's demand. `with_txs`: further transactions put into the file, each with its branch."""
    demand, _ = chain.get_tx(demand_txid)
    spend, _idx, _h = chain.spender(demand_txid, 0)
    place = {t: chain.merkle_branch(t) for t in (demand_txid, spend.txid, *with_txs)}
    return json.dumps(dict(note=n.encode().decode(), sig=sig.hex(), demand=demand.ser().hex(), spend=spend.ser().hex(),
                           more=[chain.get_tx(t)[0].ser().hex() for t in with_txs],
                           place={t: [h, i, [b.hex() for b in br]] for t, (h, i, br) in place.items()}), separators=(",", ":"))


def states_the_wait(spend, idx, window):
    """Does this input state a wait of at least so many blocks? The transaction's id covers it. The second and third path cannot be taken without."""
    seq = spend.vin[idx].sequence
    return spend.version >= 2 and not seq & (1 << 31) and not seq & (1 << 22) and (seq & 0xFFFF) >= window


def check_file(text, n, root_at, grace=GRACE, lookup_tx=None, wait_rule=False):
    """The checker of proof.py carried over: it has block headers, reads outputs and never a witness. (is it a default?, words)

    `wait_rule` is a fix that a3 proposes: a spend that states a wait of the window or more is a take-back, and its outputs show nothing.
    A keeper's answer states no wait."""
    f = json.loads(text)
    if f["note"].encode() != n.encode():
        return False, "another note"
    demand, spend = tx_from_hex(f["demand"]), tx_from_hex(f["spend"])
    more = [tx_from_hex(t) for t in f["more"]]
    for t in (demand, spend, *more):
        h, i, br = f["place"][t.txid]
        if merkle_climb(t.txid, i, [bytes.fromhex(b) for b in br]) != root_at(h):
            return False, f"{t.txid[:8]} is not in block {h}"
    why = why_it_does_not_count(n, bytes.fromhex(f["sig"]), demand, grace)
    if why:
        return False, why
    if not any((v.txid, v.vout) == (demand.txid, 0) for v in spend.vin):
        return False, "does not spend the marker"
    window = read_list(one_push(demand.vout[1].spk))[0]
    idx = next(i for i, v in enumerate(spend.vin) if (v.txid, v.vout) == (demand.txid, 0))
    waited = states_the_wait(spend, idx, window) and f["place"][spend.txid][0] - f["place"][demand.txid][0] >= window
    shown = None if wait_rule and waited else read_group_evidence(n, spend, lookup_tx)
    if shown:
        return False, f"not a default as far as this file shows: {shown[0]}: {shown[1]}"
    return True, DEFAULT + ": no answer in the window" if waited else BAD_ANSWER + ": the keeper took the marker and showed nothing that ends the note"

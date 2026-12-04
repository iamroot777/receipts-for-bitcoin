"""proof.py: a default, packed into one small file a stranger can check.

A default proof holds the note, the keeper's signature, the demand
transaction, the transaction that spent the marker, and the Merkle branch
that ties each of the two to a block. Checking it needs block headers and
nothing else: no node, no scan of the chain, no trust in whoever sent it.

What it proves: this keeper signed this promise, the promise was live, the
keeper was asked on the Bitcoin chain to honour it, and the marker was then
spent by a transaction that shows nothing that ends the note.

What a Merkle branch ties down, and what it does not. A branch ties down a
transaction's id. The id covers the inputs, the outputs and the wait on each
input. It does not cover the witness, which is where a spend of the marker
says who made it. So this checker does not read the witness at all. It
decides "default or not" from the outputs: a spend that pays the note, shows
its secret, or points at a true payment is never a default. And it says who
took the marker only when the covered fields leave one answer: a spend that
states no wait, or comes before the window is over, can only be the
keeper's. Otherwise it says a default happened and does not say whose hand
it was.

What it does not prove: that the keeper never paid. A keeper that paid the
note's address earlier and then failed to say so still shows up here. A
watcher with the whole chain can see that payment (watcher.py reports it);
this file alone cannot. The promise the keeper signed is to ANSWER, and that
is the promise this proof shows broken.

What it cannot show without the chain: a keeper that answers with a pointer
to a payment that does not exist. That is a default, and a watcher with the
chain says so. Block headers cannot prove a transaction is absent, so for
that one kind of answer the checker needs a way to look outputs up
(`lookup_output`), which means a node, or someone to show the payment.

Two more limits a checker should know. The proof is about the key named in
the note: pass `keeper` to check it is the keeper you mean. And a checker
with headers only inherits a known weakness of Bitcoin's Merkle tree, where
a 64-byte transaction can pass for an inner node (BIP 54 describes it, and
names ways for a checker to defend itself. None is built here).

A proof file is text from a stranger. Every field is checked for its shape
before it is used, and a file that cannot be read is a failed proof, never
a crash.
"""
import json
import re
from dataclasses import asdict, dataclass
from typing import Callable, List, Optional, Tuple

from btc import merkle_climb, tx_from_hex
from receipts import BAD_ANSWER, DEFAULT, Note, check_demand, read_evidence

FIELDS = ("note", "keeper_sig", "demand_tx", "demand_height", "demand_index", "demand_branch",
          "spend_tx", "spend_height", "spend_index", "spend_branch")
MAX_BRANCH = 32  # a block cannot hold enough transactions for a longer Merkle branch
HASH = re.compile("[0-9a-f]{64}")  # 32 bytes in hex. Python's own reader of hex skips spaces, so 64 characters can be fewer (hole 57)


@dataclass
class DefaultProof:
    note: str  # the note, in its canonical JSON
    keeper_sig: str
    demand_tx: str
    demand_height: int
    demand_index: int
    demand_branch: List[str]
    spend_tx: str
    spend_height: int
    spend_index: int
    spend_branch: List[str]

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))

    @staticmethod
    def from_json(s: str) -> "DefaultProof":
        """Read a proof file. Raises ValueError, and nothing else, if the text is not one.

        Only the outer shape is checked here. What is inside each field is
        checked by verify_default_proof.
        """
        try:
            d = json.loads(s)
        except (ValueError, TypeError, RecursionError) as e:
            raise ValueError(f"not a default proof: {e}") from None
        if not isinstance(d, dict) or set(d) != set(FIELDS):
            raise ValueError("not a default proof: it must have exactly the fields " + ", ".join(FIELDS))
        return DefaultProof(**d)


def build_default_proof(chain, n: Note, sig: bytes, demand_txid: str) -> DefaultProof:
    demand_tx, _ = chain.get_tx(demand_txid)
    sp = chain.spender(demand_txid, 0)
    if sp is None:
        raise ValueError("the marker is still unspent: there is nothing to prove yet")
    spend_tx, _idx, _h = sp
    dh, di, db = chain.merkle_branch(demand_txid)
    sh, si, sb = chain.merkle_branch(spend_tx.txid)
    return DefaultProof(
        note=n.encode().decode(), keeper_sig=sig.hex(),
        demand_tx=demand_tx.ser().hex(), demand_height=dh, demand_index=di, demand_branch=[b.hex() for b in db],
        spend_tx=spend_tx.ser().hex(), spend_height=sh, spend_index=si, spend_branch=[b.hex() for b in sb],
    )


def proof_problem(p: DefaultProof) -> Optional[str]:
    """None if every field has the shape it should. Otherwise what is wrong.

    Heights and positions are whole numbers from zero up. A negative height
    must never reach a list of headers: in many languages it would quietly
    name a block counted from the end.
    """
    for name in ("note", "keeper_sig", "demand_tx", "spend_tx"):
        if not isinstance(getattr(p, name), str):
            return f"`{name}` is not text"
    for which in ("demand", "spend"):
        height, index, branch = (getattr(p, f"{which}_{part}") for part in ("height", "index", "branch"))
        if type(height) is not int or height < 0:
            return f"`{which}_height` is not a whole number from zero up"
        if not isinstance(branch, list) or len(branch) > MAX_BRANCH:
            return f"`{which}_branch` is not a list of at most {MAX_BRANCH} hashes"
        if any(not isinstance(h, str) or not HASH.fullmatch(h) for h in branch):
            return f"`{which}_branch` holds something that is not a 32-byte hash in hex"
        if type(index) is not int or not 0 <= index < 1 << len(branch):
            return f"`{which}_index` is not a position in a block that fits its branch"
    return None


def _root_at(header_merkle_root: Callable[[int], bytes], height: int) -> Optional[bytes]:
    """The Merkle root in the header at this height, or None if the caller's headers have no such block."""
    try:
        root = header_merkle_root(height)
    except Exception:
        return None
    return root if isinstance(root, bytes) and len(root) == 32 else None


def _kind_of_default(n: Note, spend, idx: int, blocks_apart: int) -> str:
    """What can be said about a spend of the marker that shows nothing that ends the note.

    The user's take-back needs a wait on its input and needs that many blocks to
    have passed. Both are covered by the transaction's id and the two block
    heights. A spend without them can only be the keeper's. A spend with them
    is the user's take-back, or the keeper's own empty spend made late and
    dressed alike; only the witness tells those apart, and the file's witness
    proves nothing. Either way it is a default, so that is all that is said.
    """
    seq = spend.vin[idx].sequence
    waited = (spend.version >= 2 and not seq & (1 << 31) and not seq & (1 << 22)
              and (seq & 0xFFFF) >= n.window and blocks_apart >= n.window)
    if waited:
        return (f"{DEFAULT}: no answer in the window of {n.window} blocks; the marker was spent {blocks_apart} blocks "
                f"after the demand by a transaction that shows nothing that ends the note")
    return f"{BAD_ANSWER}: the keeper took the marker and showed nothing that ends the note"


def verify_default_proof(p: DefaultProof, header_merkle_root: Callable[[int], bytes], chain_id: str = "regtest",
                         lookup_output: Optional[Callable[[str, int, int], Optional[Tuple[int, bytes]]]] = None,
                         keeper: Optional[bytes] = None) -> Tuple[bool, str]:
    """(True, what kind of default) or (False, why the proof fails). It does not raise.

    header_merkle_root(height) must come from block headers the checker trusts,
    for example from its own node or from a headers-only client. chain_id names
    the chain those headers belong to.

    lookup_output(txid, vout, max_height) is only needed when the keeper
    answered with a pointer. It returns (value, script) of an output confirmed
    no later than max_height, or None (watcher.Watcher.output_at does this).
    The checker passes the height of the answer itself, once the Merkle branch
    has tied the answer to that block. Without lookup_output a pointer cannot
    be followed and the proof is reported as needing the chain.

    keeper, when given, is the public key the checker cares about. A proof
    about any other key says nothing about that keeper.
    """
    bad = proof_problem(p)
    if bad:
        return False, f"the proof cannot be read: {bad}"
    try:
        n = Note.decode(p.note.encode())
        sig = bytes.fromhex(p.keeper_sig)
        demand = tx_from_hex(p.demand_tx)
        spend = tx_from_hex(p.spend_tx)
        d_branch = [bytes.fromhex(b) for b in p.demand_branch]
        s_branch = [bytes.fromhex(b) for b in p.spend_branch]
    except Exception as e:  # malformed input is a failed proof, not a crash
        return False, f"the proof cannot be read: {e}"
    if keeper is not None and n.keeper != keeper:
        return False, "this proof is about a different keeper's key"
    bad = check_demand(n, sig, demand, chain_id)
    if bad:
        return False, bad
    if merkle_climb(demand.txid, p.demand_index, d_branch) != _root_at(header_merkle_root, p.demand_height):
        return False, f"the demand is not in block {p.demand_height}"
    if merkle_climb(spend.txid, p.spend_index, s_branch) != _root_at(header_merkle_root, p.spend_height):
        return False, f"the spend is not in block {p.spend_height}"
    idx = next((i for i, v in enumerate(spend.vin) if (v.txid, v.vout) == (demand.txid, 0)), None)
    if idx is None:
        return False, "the second transaction does not spend the demand's marker"
    # From here on, every fact used is covered by a transaction id that a Merkle branch tied to a block.
    follow = None if lookup_output is None else (lambda txid, vout: lookup_output(txid, vout, p.spend_height))
    try:
        shown = read_evidence(n, spend, follow)
    except Exception as e:  # the caller's way of looking outputs up failed: nothing can be said either way
        return False, f"the keeper's pointer could not be followed ({type(e).__name__}: {e})"
    if shown is not None:
        return False, f"this is not a default. The marker's spend reads as: {shown[0]}: {shown[1]}"
    return True, _kind_of_default(n, spend, idx, p.spend_height - p.demand_height)


def verify_default_proof_file(text: str, header_merkle_root: Callable[[int], bytes], **kw) -> Tuple[bool, str]:
    """The same, starting from the text of a proof file. It does not raise either."""
    try:
        p = DefaultProof.from_json(text)
    except ValueError as e:
        return False, str(e)
    return verify_default_proof(p, header_merkle_root, **kw)

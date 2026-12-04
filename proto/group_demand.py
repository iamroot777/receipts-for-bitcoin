"""group_demand.py: one demand for many people. A proposal, see docs/GROUP_DEMAND.md.

    python3 group_demand.py     build the transactions for groups of several sizes, show every one of them to the chain
                                model, and print what they cost

Here are the transactions and the judge that the proposal describes, so that attacks can be run against them
(group_tests.py). Nothing else in the project reads them: no watcher, no wallet and no keeper's software.

In short. Whoever posts the demand makes a coin first. The coin's script holds the list: for every note the secret that
wakes it and 8 bytes that say which note it is. To spend the coin is to show its script. So the list is in the chain, at a
quarter of the price of other bytes, and the coin's address proves that it was this list. The transaction that spends it
makes one marker for the whole group. Up to a block that the list names, only the keeper can spend the marker. After that
block anybody can, with no signature. The keeper's answer says for each entry what there is to show, and may leave a new
marker for those it has nothing for yet. Where it points at a payment it says in which block that stands, and at which
place. So a pointer at nothing can be seen for what it is by somebody who has block headers and nothing else.
"""
from typing import Callable, List, NamedTuple, Optional, Tuple

from btc import (OP_CHECKSIG, OP_CLTV, OP_DROP, OP_ELSE, OP_ENDIF, OP_IF, OP_RETURN, Key, Tx, TxIn, TxOut, merkle_branch, merkle_climb, p2wsh,
                 push, push_num, script, sha256, sign_input, single_key_script)
from chain import LOCK_IN_SECONDS, MAX_CONNECTED_SIZE, Chain
from receipts import (BAD_ANSWER, DEFAULT, FALSE, FEE, INVALID, OPEN, OVERDUE, PAID, PAID_EARLIER, SECRET_BYTES, SETTLED, TRUE, VOID, Coin, Note,
                      build_default, build_demand, marker_script, note_is_signed, note_problem, pay_plain, spend_payout)

LIST, SHOWN = b"RCP3", b"RCA3"  # how a list begins, and what an answer shows
NAME = 8  # bytes that say which note an entry is for. They tell apart the notes that one secret wakes, and nobody hits them by luck
ENTRY = SECRET_BYTES + NAME
PIECE = 520  # the most that a script can push at once (Bitcoin Core, script.h, MAX_SCRIPT_ELEMENT_SIZE)
MOST = 88  # entries in one list. With one more the coin's script is over the 3,600 bytes that nodes pass on (policy.h)
REST = 1_000  # sats that a new marker holds at least, so that somebody takes it when the deadline is over
SHARE = 8  # every further entry adds an eighth of what the note asks for a demand alone: what one more output in a payment costs, and more
LONGEST = 2  # times the note's window: a deadline further away does not count, or a stranger could have the keeper hold money back for a year


# ---------------------------------------------------------------- the list


class Listed(NamedTuple):
    raw: bytes
    deadline: int  # the last block in which only the keeper can spend the marker
    entries: List[bytes]


def name_of(n: Note) -> bytes:
    """Which note an entry is for: the start of the address of the note's own marker.

    The marker's script has the user's key in it. An invoice shows the note's hash to whoever pays it (rule D1), and the
    payment gives them the secret that wakes the note. They do not have the key, so they cannot write the entry.
    """
    return sha256(marker_script(n))[:NAME]


def entry(n: Note, activation_secret: bytes) -> bytes:
    return activation_secret + name_of(n)


def list_bytes(deadline: int, entries: List[bytes]) -> bytes:
    """The one way to write a list: the entries stand in ascending order, and none twice."""
    return LIST + deadline.to_bytes(4, "big") + b"".join(sorted(entries))


def read_list(raw: bytes) -> Optional[Listed]:
    """The list that these bytes are, or None if they are not exactly a list."""
    head = len(LIST) + 4
    if raw[:len(LIST)] != LIST or len(raw) <= head or (len(raw) - head) % ENTRY:
        return None
    deadline, entries = int.from_bytes(raw[len(LIST):head], "big"), [raw[i:i + ENTRY] for i in range(head, len(raw), ENTRY)]
    if len(entries) > MOST or any(a >= b for a, b in zip(entries, entries[1:])) or not 1 <= deadline < LOCK_IN_SECONDS:
        return None
    return Listed(raw, deadline, entries)


def list_script(raw: bytes, poster: bytes) -> bytes:
    """The script of the coin that a demand spends. It says the list, piece by piece, and that the poster has to sign."""
    pieces = [raw[i:i + PIECE] for i in range(0, len(raw), PIECE)]
    return script(*(part for p in pieces for part in (push(p), OP_DROP)), push(poster), OP_CHECKSIG)


def read_list_script(s: bytes) -> Optional[Listed]:
    """The list in a coin's script, or None if the script is not exactly what `list_script` writes."""
    raw, rest = b"", s[:-35]
    while rest:  # whatever is odd here comes out as another script below
        skip = {0x4C: 2, 0x4D: 3}.get(rest[0], 1)
        size = rest[0] if skip == 1 else int.from_bytes(rest[1:skip], "little")
        raw, rest = raw + rest[skip:skip + size], rest[skip + size + 1:]
    return read_list(raw) if list_script(raw, s[-34:-1]) == s else None


def revealed(demand: Tx, chain) -> Optional[Listed]:
    """The list that a transaction has put into the chain, or None if it is not a group's demand.

    Bitcoin lets a coin that is locked to a script's hash be spent only by whoever shows the script. So the coin's
    address, and not the witness that a file says it had, tells which list was shown.
    """
    first = demand.vin[0]
    made = chain.get_tx(first.txid)
    if made is None or not first.witness or made[0].vout[first.vout].spk != p2wsh(first.witness[-1]):
        return None
    return read_list_script(first.witness[-1])


def group_marker(keeper: bytes, listed: Listed) -> bytes:
    """Who may spend a group's marker, and from when. It names the list by its hash, so a marker belongs to one list."""
    return script(
        push(sha256(listed.raw)), OP_DROP,
        OP_IF,
            push(keeper), OP_CHECKSIG,               # the keeper, at any time
        OP_ELSE,
            push_num(listed.deadline), OP_CLTV,      # anybody, in the blocks after the deadline
        OP_ENDIF,
    )


# ---------------------------------------------------------------- what an answer shows


def data_output(payload: bytes) -> TxOut:
    return TxOut(0, script(OP_RETURN, push(payload)))


def read_data(spk: bytes) -> Optional[bytes]:
    """What a data output holds, if it is written in the one way there is: a single push in its shortest form."""
    return next((spk[1 + skip:] for skip in (1, 2, 3) if spk[:1] == bytes([OP_RETURN]) and push(spk[1 + skip:]) == spk[1:]), None)


class Place(NamedTuple):
    """A payment that an answer points at: the transaction's id, its block, and its place in the block."""
    txid: str
    height: int
    index: int


def evidence(shown: list, payments: Tuple[Place, ...] = ()) -> bytes:
    """What an answer shows, for the entries of a list in the list's order.

    `shown` has for each entry None (nothing yet), a secret of 32 bytes that ended the note, or a number: which of
    `payments` paid it. Each payment is written with a bit for every entry, and each secret with the number of its entry. So
    one payment for a whole list takes 55 bytes at most, which every node passes on.
    """
    out, bits = SHOWN + bytes([len(payments)]), [sum(1 << i for i, x in enumerate(shown) if x == k) for k in range(len(payments))]
    for p, b in zip(payments, bits):
        out += bytes.fromhex(p.txid) + p.height.to_bytes(4, "big") + p.index.to_bytes(3, "big") + b.to_bytes((len(shown) + 7) // 8, "little")
    return out + b"".join(bytes([i]) + x for i, x in enumerate(shown) if isinstance(x, bytes))


def read_evidence(spk: bytes, count: int) -> Optional[list]:
    """What stands for each of `count` entries: None, a secret, or a Place. None in all if the output is not exactly that, or
    names an entry twice."""
    data, head = read_data(spk) or b"", len(SHOWN) + 1
    if data[:len(SHOWN)] != SHOWN or len(data) < head:
        return None
    wide = 39 + (count + 7) // 8
    secrets = head + wide * data[head - 1]
    if len(data) < secrets or (len(data) - secrets) % (1 + SECRET_BYTES):
        return None
    named = []
    for row in (data[i:i + wide] for i in range(head, secrets, wide)):
        place = Place(row[:32].hex(), int.from_bytes(row[32:36], "big"), int.from_bytes(row[36:39], "big"))
        named += [(i, place) for i in range(8 * (wide - 39)) if row[39 + i // 8] >> i % 8 & 1]
    named += [(data[i], data[i + 1:i + 1 + SECRET_BYTES]) for i in range(secrets, len(data), 1 + SECRET_BYTES)]
    shown = dict(named)
    if len(shown) != len(named) or any(i >= count for i in shown):
        return None
    return [shown.get(i) for i in range(count)]


# ---------------------------------------------------------------- the transactions


class Group:
    """A group's demand, and every transaction that can spend its marker."""

    def __init__(self, keeper: Key, poster: Key, deadline: int, entries: List[bytes], marker: int):
        self.keeper, self.poster, self.marker = keeper, poster, marker
        self.listed = read_list(list_bytes(deadline, entries))
        assert self.listed is not None, "not a list"
        self.coin_script = list_script(self.listed.raw, poster.pub)
        self.script = group_marker(keeper.pub, self.listed)

    def coin(self, money: Coin, key: Key, money_script: bytes, change_spk: bytes, fee: int = FEE) -> Tx:
        """The poster makes the coin whose script is the list. Nobody can tell what is in it yet. It holds the marker and the demand's fee."""
        return pay_plain([(p2wsh(self.coin_script), self.marker + fee)], money, key, money_script, change_spk)

    def demand(self, made: Tx) -> Tx:
        """Spends that coin, and so shows the list, and makes the marker."""
        tx = Tx(vin=[TxIn(made.txid, 0)], vout=[TxOut(self.marker, p2wsh(self.script))])
        tx.vin[0].witness = [sign_input(self.poster, tx, 0, self.coin_script, made.vout[0].value), self.coin_script]
        return tx

    def answer(self, marker: Coin, shown: bytes, dest_spk: bytes, fee: int = FEE, rest: int = 0) -> Tx:
        """The keeper spends the marker and shows something. `rest`: a new marker with so many sats, for the entries it has nothing for yet."""
        left = [TxOut(marker[2] - rest - fee, dest_spk)]
        out = [TxOut(rest, p2wsh(self.script)), data_output(shown)] + left if rest else left + [data_output(shown)]
        tx = Tx(vin=[TxIn(marker[0], marker[1])], vout=out)
        tx.vin[0].witness = [sign_input(self.keeper, tx, 0, self.script, marker[2]), TRUE, self.script]
        return tx

    def take(self, marker: Coin, dest_spk: bytes, fee: int = FEE) -> Tx:
        """Anybody takes the marker when the deadline is over. It needs no signature, so a miner can take it for themselves."""
        tx = Tx(vin=[TxIn(marker[0], marker[1])], vout=[TxOut(marker[2] - fee, dest_spk)], locktime=self.listed.deadline)
        tx.vin[0].witness = [FALSE, self.script]
        return tx


# ---------------------------------------------------------------- the judge


def place_of(n: Note, listed: Listed) -> Optional[int]:
    """The entry that names this note: it holds the secret that wakes it, and says that it is this one."""
    return next((i for i, e in enumerate(listed.entries) if sha256(e[:SECRET_BYTES]) == n.activate and e[SECRET_BYTES:] == name_of(n)), None)


def marker_for(entries: int, alone: int) -> int:
    """What a group's marker has to hold for a note that asks for `alone` when it is demanded by itself."""
    return alone + (entries - 1) * -(-alone // SHARE)


def why_not(n: Note, sig: bytes, allowed: bool, demand: Tx, listed: Listed, height: int, chain_id: str = "regtest") -> Optional[str]:
    """None if this is a demand on this note. Otherwise the reason it is not. `height`: the block that the demand is in.

    `allowed`: does the note say that it can be demanded in a group? A note of today does not (receipts.Note). Here it is
    handed over next to the note, as if the keeper had signed it with the rest.
    """
    if not note_is_signed(n, sig):
        return "the keeper never signed this note"
    if note_problem(n):
        return f"this is not a note Bitcoin can carry out: {note_problem(n)}"
    if n.chain != chain_id:
        return f"this note is for the chain '{n.chain}', and this is '{chain_id}'"
    if not allowed:
        return "the note does not say that it can be demanded in a group"
    if place_of(n, listed) is None:
        return "the list has no entry for this note"
    if demand.vout[0].spk != p2wsh(group_marker(n.keeper, listed)):
        return "the marker does not belong to this keeper and this list, so the keeper could not have answered it"
    least, left = marker_for(len(listed.entries), n.marker_min), listed.deadline + 1 - height
    if demand.vout[0].value < least:
        return f"the marker holds {demand.vout[0].value} sats, and the note asks for {least} with a list this long"
    if not n.window <= left <= LONGEST * n.window:
        return f"the marker can be taken {left} blocks after the demand. The note gives the keeper {n.window}, and at most {LONGEST} times that counts"
    return None


def took_it_back(tx: Tx, idx: int, listed: Listed) -> bool:
    """Was the marker spent along the path that is open to anybody? That path asks for a lock time of the deadline or more,
    and the keeper's does not. A transaction's id covers its lock time, so a file can show this without the witness."""
    return listed.deadline <= tx.locktime < LOCK_IN_SECONDS and tx.vin[idx].sequence != 0xFFFFFFFF


def shown_for(n: Note, place: int, count: int, tx: Tx, follow: Callable[[Place], Optional[Tx]]) -> Optional[Tuple[str, str]]:
    """What an answer shows for one note: a payment, or the secret that ended it. None if it shows nothing for it.

    `follow(place)` is the transaction that a pointer names, if it stands where the pointer says, and None if it does not.
    """
    if any(o.spk == n.pay_spk() and o.value >= n.amount for o in tx.vout):
        return PAID, "the keeper's answer pays the note's address"
    shown = read_evidence(tx.vout[1].spk, count) if len(tx.vout) > 1 else None
    at = shown[place] if shown else None
    if isinstance(at, bytes):
        return (SETTLED, "the keeper showed a secret that ends the note") if sha256(at) in n.settle_hashes() else None
    paid = follow(at) if at is not None else None
    for o in paid.vout if paid is not None else []:
        if o.spk == n.pay_spk() and o.value >= n.amount:
            return PAID_EARLIER, f"the keeper pointed at a payment of {o.value} sats to the note's address"
        if any(o.spk == spk and o.value >= least for spk, least in n.voids):
            return VOID, "the note this one replaced was collected on the chain, so this one is void"
    return None


def read_spend(n: Note, place: int, listed: Listed, marker_spk: bytes, tx: Tx, idx: int, height: int,
               follow: Callable[[Place], Optional[Tx]]) -> Tuple[str, str]:
    """What one spend of the marker says about one note. OPEN: there is nothing for it yet, and the keeper has left a new marker.

    Only the height of its block is read, and what a transaction's id covers.
    """
    if took_it_back(tx, idx, listed):
        return DEFAULT, f"the keeper showed nothing for this note up to block {listed.deadline}, and the marker was taken back"
    shown = shown_for(n, place, len(listed.entries), tx, follow)
    if shown:
        return shown
    if height <= listed.deadline and tx.vout[0].spk == marker_spk and tx.vout[0].value >= REST:
        return OPEN, "nothing for this note yet, and a new marker"
    return BAD_ANSWER, "the keeper ended the demand and showed nothing for this note"


def judge(n: Note, sig: bytes, allowed: bool, demand: Tx, chain, chain_id: str = "regtest") -> Tuple[str, str]:
    """The verdict on one note of a group, as a watcher reads it off the chain. Every note that is published has its own."""
    listed, height = revealed(demand, chain), chain.get_tx(demand.txid)[1]
    bad = "this is not a group's demand" if listed is None else why_not(n, sig, allowed, demand, listed, height, chain_id)
    if bad:
        return INVALID, bad
    marker, place = (demand.txid, 0), place_of(n, listed)
    while True:
        spent = chain.spender(*marker)
        if spent is None:
            left = listed.deadline - chain.height
            return (OPEN, f"the keeper has {left} more block(s) to answer") if left > 0 else \
                (OVERDUE, "the deadline has passed with nothing for this note; anybody can take the marker")
        tx, idx, at = spent

        def follow(p: Place) -> Optional[Tx]:
            got = chain.get_tx(p.txid)
            return got[0] if got is not None and p.height <= at and chain.merkle_branch(p.txid)[:2] == (p.height, p.index) else None
        verdict = read_spend(n, place, listed, demand.vout[0].spk, tx, idx, at, follow)
        if verdict[0] != OPEN:
            return verdict
        marker = (tx.txid, 0)


# ---------------------------------------------------------------- one file that shows a default


class Placed(NamedTuple):
    """A transaction, and what ties it to its place in a block."""
    tx: Tx
    height: int
    index: int
    branch: List[bytes]


class File(NamedTuple):
    """What shows a default on one note of a group to somebody who has block headers and nothing else."""
    note: Note
    sig: bytes
    allowed: bool
    made: Tx  # made the coin with the list. The demand names it by its id, so it needs no block
    script: bytes  # that coin's script, which is the list
    demand: Placed
    spends: List[Placed]  # every spend of the marker, the first one first
    there: List[Placed]  # what stands at the places that the answers point at for this note


class Incomplete(Exception):
    """An answer points at a place for this note, and the file does not say what stands there."""


def standing_at(chain, height: int, index: int) -> Placed:
    """What stands at a place in a block, whatever somebody says does.

    Where a level of a Merkle tree has an odd number of nodes the last one stands twice. So every place holds something,
    up to the next power of two. Past that there is none, and the block's first transaction shows it by its branch.
    """
    txs = next(block for _h, block in chain.blocks_from(height))
    places, size = list(txs), 1
    while size < len(places):  # double the last node of this level if it stands alone
        if -(-len(places) // size) % 2:
            places += places[-size:]
        size *= 2
    at = index if index < len(places) else 0
    return Placed(places[at], height, at, merkle_branch([tx.txid for tx in places], at))


def make_file(n: Note, sig: bytes, allowed: bool, demand: Tx, chain) -> File:
    listed, first = revealed(demand, chain), demand.vin[0]
    spends, there, marker = [], [], (demand.txid, 0)
    while (spent := chain.spender(*marker)) is not None:
        tx, _idx, height = spent
        spends.append(placed(chain, tx.txid))
        shown = read_evidence(tx.vout[1].spk, len(listed.entries)) if len(tx.vout) > 1 else None
        at = shown[place_of(n, listed)] if shown else None
        if isinstance(at, Place) and at.height <= height:
            there.append(standing_at(chain, at.height, at.index))
        marker = (tx.txid, 0)
    return File(n, sig, allowed, chain.get_tx(first.txid)[0], first.witness[-1], placed(chain, demand.txid), spends, there)


def placed(chain, txid: str) -> Placed:
    height, index, branch = chain.merkle_branch(txid)
    return Placed(chain.get_tx(txid)[0], height, index, branch)


def stands_there(p: Placed, root: bytes) -> bool:
    """Is this transaction at this place of the block with this Merkle root? One of exactly 64 bytes is not taken: it could be an
    inner node of the tree, and the tree would seem less deep than it is (BIP54 describes it). An entry of the branch that is not
    32 bytes is not a hash, and with one the tree would seem deeper than it is (THREATS.md, hole 57)."""
    return (0 <= p.index < 1 << len(p.branch) and len(p.tx.ser(witness=False)) != 64 and all(len(b) == 32 for b in p.branch)
            and merkle_climb(p.tx.txid, p.index, p.branch) == root)


def check_file(f: File, root_at: Callable[[int], bytes], chain_id: str = "regtest") -> Tuple[bool, str]:
    """(True, the kind of default) or (False, why the file shows none). `root_at(height)` is the Merkle root in a block's header."""
    if not all(stands_there(p, root_at(p.height)) for p in [f.demand, *f.spends, *f.there]):
        return False, "a transaction is not where the file says it is"
    demand, first, listed = f.demand.tx, f.demand.tx.vin[0], read_list_script(f.script)
    if f.made.txid != first.txid or f.made.vout[first.vout].spk != p2wsh(f.script) or listed is None:
        return False, "the demand did not put this list into the chain"
    bad = why_not(f.note, f.sig, f.allowed, demand, listed, f.demand.height, chain_id)
    if bad:
        return False, bad
    marker, place = (demand.txid, 0), place_of(f.note, listed)
    for p in f.spends:
        idx = next((i for i, v in enumerate(p.tx.vin) if (v.txid, v.vout) == marker), None)
        if idx is None:
            return False, "a transaction in the file does not spend the marker"

        def follow(at: Place) -> Optional[Tx]:
            if at.height > p.height:
                return None  # it points at a block that was not there yet
            x = next((x for x in f.there if x.height == at.height and (x.index == at.index or at.index >= 1 << len(x.branch))), None)
            if x is None:
                raise Incomplete
            return x.tx if (x.tx.txid, x.index) == (at.txid, at.index) else None
        try:
            outcome, why = read_spend(f.note, place, listed, demand.vout[0].spk, p.tx, idx, p.height, follow)
        except Incomplete:
            return False, "an answer points at a payment for this note, and the file does not say what stands there"
        if outcome != OPEN:
            return outcome in (DEFAULT, BAD_ANSWER), f"{outcome}: {why}"
        marker = (p.tx.txid, 0)
    return False, "the marker is unspent: there is nothing to show yet"


# ---------------------------------------------------------------- what it costs


ALONE = 1_500  # sats in the marker of a demand alone, as in the demo


class Sizes(NamedTuple):
    """In vbytes. What the people pay for: the coin and the demand. And what the marker pays for: the answer, or the take."""
    coin: int
    demand: int
    take: int
    shown: int  # an answer with a secret for every note
    pointed: int  # an answer with one payment for all of them


def measure(people: int, chain: Chain) -> Sizes:
    """Each transaction is shown to the chain model, at the first height at which it may go in, and before that."""
    keeper, poster, purse = Key("gd-keeper"), Key("gd-poster"), Key("gd-purse")
    money, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))
    deadline = chain.height + 8
    entries = [sha256(b"gd-activate %d" % i) + sha256(b"gd-note %d" % i)[:NAME] for i in range(people)]
    g = Group(keeper, poster, deadline, entries, marker_for(people, ALONE))
    made = g.coin(chain.faucet(spk, 1_000_000), purse, money, spk)
    assert chain.submit(made).ok
    d = g.demand(made)
    assert chain.submit(d).ok and revealed(d, chain) == g.listed
    marker, at = (d.txid, 0, g.marker), chain.height
    shown = g.answer(marker, evidence([sha256(b"gd-release %d" % i) for i in range(people)]), spk)
    pointed = g.answer(marker, evidence([0] * people, (Place("ab" * 32, at, 0),)), spk)
    for answer in (shown, pointed):  # the keeper answers at any time
        assert chain.submit(answer).ok
        chain.rewind(at)
    take = g.take(marker, spk)
    chain.mine(deadline - 1 - at)
    assert not chain.submit(take).ok and chain.height == deadline - 1, "the block of the deadline is the keeper's"
    chain.mine(1)
    assert chain.submit(take).ok and chain.get_tx(take.txid)[1] == deadline + 1, "and the next is anybody's"
    return Sizes(made.vsize, d.vsize, take.vsize, shown.vsize, pointed.vsize)


def alone() -> Tuple[int, int, int, int]:
    """Vbytes of a demand and a take-back today, of moving the coin that pays a note, and of one payment for 256 notes."""
    k, user, purse = sha256(b"gd-alone"), Key("gd-user"), Key("gd-purse")
    n = Note(keeper=Key("gd-keeper").pub, user=user.pub, amount=20_000, activate=sha256(k), release=sha256(b"gd-r"), window=6,
             marker_min=1_500, nonce=b"\x07" * 16, label="alone")
    coins, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))
    d = build_demand(n, k, ("11" * 32, 0, 100_000), purse, coins, spk)
    return (d.vsize, build_default(n, user, (d.txid, 0, 1_500), spk).vsize, spend_payout(n, user, ("22" * 32, 0, n.amount), spk).vsize,
            pay_plain([(n.pay_spk(), n.amount)] * 256, ("33" * 32, 0, 10_000_000), purse, coins, spk).vsize)


if __name__ == "__main__":
    demand, take_back, moved, for_256 = alone()
    one, in_a_row = demand + take_back, MAX_CONNECTED_SIZE // for_256
    chain = Chain()
    print(f"alone: a demand of {demand} vbytes and a take-back of {take_back}: {one} for each person\n")
    print("| People | The coin with the list, and the demand | For each person | Fewer than alone | The keeper's answer: one payment for all, "
          "or a secret for each |")
    print("| --: | --: | --: | --: | --: |")
    sizes = {people: measure(people, chain) for people in (1, 2, 5, 10, 25, 50, MOST)}
    for people, s in sizes.items():
        each = (s.coin + s.demand) / people
        print(f"| {people} | {s.coin}, {s.demand:,} | {each:.0f} | {one / each:.1f} times | {s.pointed}, or {s.shown:,} |")
    print("\nThe same in sats, with what is in the marker, when the keeper does not answer. Alone, the marker comes back. In a group it goes to "
          "whoever takes it.\n")
    print("| Sats for a vbyte | Alone | One of 10 | One of 50 | " + f"One of {MOST} |")
    print("| --: | --: | --: | --: | --: |")
    for rate in (1, 3, 10, 30, 100):
        row = [((sizes[p].coin + sizes[p].demand) * rate + marker_for(p, ALONE)) / p for p in (10, 50, MOST)]
        print(f"| {rate} | {one * rate:,} | " + " | ".join(f"{x:,.0f}" for x in row) + " |")
    print(f"\nTo move the coin that pays a note takes {moved} vbytes. One payment for 256 notes is {for_256:,} vbytes, and a node takes {in_a_row} of "
          f"them that hang together: {256 * in_a_row:,} notes in a block.")
    print(f"\nEvery transaction was taken by the chain model, and none before its time. {chain.engine.checks} inputs were checked by "
          "Bitcoin Core's script interpreter.")

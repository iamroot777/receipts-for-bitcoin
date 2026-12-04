"""group_tests.py: attacks on one demand for many people, the proposal in docs/GROUP_DEMAND.md.

    python3 group_tests.py                   every test, and some random groups
    python3 group_tests.py --groups 40000 1  nothing but random groups, so many, from this seed. About five hundred in a second

The proposal was first attacked on paper by three fresh readers (docs/group-review/). What they found changed it, and
each attack of theirs that has a transaction in it is played here against the judge in group_demand.py. Every transaction
goes through the chain model, so Bitcoin Core's own script interpreter decides who can spend what.

The keeper here is its books (keeper.py) and a few transactions made by hand. There is no keeper's software for a group.
"""
import collections
import random
import sys
from typing import List, NamedTuple

import group_demand
from btc import (OP_CHECKSIG, OP_DROP, Key, Tx, TxIn, TxOut, dsha, merkle_branch, merkle_root, p2wsh, push, script, sha256, sign_input,
                 single_key_script)
from chain import Chain
from group_demand import (ENTRY, LIST, MOST, NAME, REST, SHOWN, File, Group, Place, Placed, check_file, data_output, entry, evidence, list_bytes,
                          list_script, make_file, marker_for, placed, read_evidence, read_list, read_list_script, revealed, standing_at)
from group_demand import judge as judge_one
from keeper import Keeper, Refused
from receipts import (BAD_ANSWER, DEFAULT, INVALID, OPEN, OVERDUE, PAID, PAID_EARLIER, SETTLED, VOID, Note, invoice_text, marker_script,
                      note_named_in, pay_plain, sign_note)

PASSED = []
GROUPS = tuple(int(a) for a in sys.argv[sys.argv.index("--groups") + 1:][:2]) if "--groups" in sys.argv else None


def test(fn):
    if GROUPS:
        return fn  # only the random groups at the end are run
    fn()
    PASSED.append(fn.__name__)
    print(f"  ok  {fn.__name__}")
    return fn


def other_root(S, height):
    """The right half of a block of four, as a branch has it."""
    return merkle_root([t.txid for t in S.chain.blocks[height][2:]])


class Held(NamedTuple):
    """A note and what its owner knows."""
    note: Note
    sig: bytes
    user: Key
    release: bytes
    activation: bytes

    @property
    def entry(self) -> bytes:
        return entry(self.note, self.activation)


class Scene:
    """A keeper's books, a chain, and whoever posts for a group."""

    def __init__(self, window=20, chain_id="regtest"):
        self.chain, self.K = Chain(), Keeper(Key("gt-keeper"), window, 1_500, chain_id=chain_id)
        self.poster, self.purse, self.n = Key("gt-poster"), Key("gt-purse"), 0
        self.money, self.spk = single_key_script(self.purse.pub), p2wsh(single_key_script(self.purse.pub))

    def note(self, amount=50_000) -> Held:
        self.n += 1
        user, s = Key(f"gt-user-{self.n}"), sha256(b"gt-release %d" % self.n)
        n, sig = self.K.new_deposit(user.pub, amount, sha256(s), f"note-{self.n}")
        self.K.deposit_collected(n.hash())
        return Held(n, sig, user, s, self.K.deposit_secret(n.hash()))

    def group(self, entries: List[bytes], deadline=None, marker=None) -> Group:
        """With the nearest deadline that the notes allow, if `post` is next: the demand is in the third block from here."""
        return Group(self.K.key, self.poster, deadline or self.chain.height + 2 + self.K.window, entries,
                     marker or marker_for(len(entries), self.K.marker_min))

    def post(self, g: Group) -> Tx:
        """Some money, the coin with the list, and the demand, each in a block of its own. Returns the demand."""
        made = g.coin(self.chain.faucet(self.spk, 1_000_000), self.purse, self.money, self.spk)
        assert self.chain.submit(made).ok
        d = g.demand(made)
        assert self.chain.submit(d).ok
        return d

    def posted(self, held: List[Held]):
        """A group's demand on these notes. Returns the group and the demand."""
        g = self.group([h.entry for h in held])
        return g, self.post(g)

    def verdict(self, h: Held, d: Tx, chain_id="regtest", allowed=True) -> str:
        return judge_one(h.note, h.sig, allowed, d, self.chain, chain_id)[0]

    def where(self, txid: str) -> Place:
        """A pointer at a transaction: its id, its block, and its place there."""
        return Place(txid, *self.chain.merkle_branch(txid)[:2])

    def pays(self, held: List[Held]) -> Place:
        """The keeper pays these notes with one transaction. Returns a pointer at it."""
        tx = pay_plain([(h.note.pay_spk(), h.note.amount) for h in held], self.chain.faucet(self.spk, 5_000_000), self.purse, self.money, self.spk)
        assert self.chain.submit(tx).ok
        return self.where(tx.txid)

    def answers(self, g: Group, marker, held, shown: dict, payments=(), rest=0) -> Tx:
        """The keeper's answer. `shown`: note -> what it shows for it. A note that is not in it gets nothing."""
        by_entry = {h.entry: shown.get(h.note.hash()) for h in held}
        tx = g.answer(marker, evidence([by_entry.get(e) for e in g.listed.entries], payments), self.spk, rest=rest)
        res = self.chain.submit(tx)
        assert res.ok, res
        return tx

    def file(self, h: Held, d: Tx) -> File:
        return make_file(h.note, h.sig, True, d, self.chain)

    def close(self):
        """Stop the script checker that this scene started. Ten thousand of them are more than a machine wants."""
        self.chain.engine.p.stdin.close()
        self.chain.engine.p.wait(timeout=10)

    def shows(self, h: Held, d: Tx):
        """Does one file show a default on this note to somebody with nothing but block headers?"""
        return check_file(self.file(h, d), self.chain.merkle_root)[0]


@test
def an_honest_keeper_answers_for_everybody():
    """One payment, one answer, and a good verdict for each. Or a secret each, for notes that had ended."""
    S = Scene()
    a, b, c = S.note(), S.note(), S.note()
    g, d = S.posted([a, b, c])
    assert [S.verdict(h, d) for h in (a, b, c)] == [OPEN] * 3
    paid = S.pays([a, b])
    S.answers(g, (d.txid, 0, g.marker), [a, b, c], {a.note.hash(): 0, b.note.hash(): 0, c.note.hash(): c.release}, (paid,))
    assert [S.verdict(h, d) for h in (a, b, c)] == [PAID_EARLIER, PAID_EARLIER, SETTLED]
    assert not any(S.shows(h, d) for h in (a, b, c)), "and no file shows a default"
    # A note can be paid in the answer itself, as with a single demand.
    e = S.note()
    g, d = S.posted([e])
    answer = g.answer((d.txid, 0, g.marker), evidence([None]), S.spk)
    money = S.chain.faucet(S.spk, 100_000)
    answer.vin.append(TxIn(money[0], money[1]))
    answer.vout.append(TxOut(e.note.amount, e.note.pay_spk()))
    answer.vin[0].witness = [sign_input(g.keeper, answer, 0, g.script, g.marker), b"\x01", g.script]
    answer.vin[1].witness = [sign_input(S.purse, answer, 1, S.money, money[2]), S.money]
    assert S.chain.submit(answer).ok and S.verdict(e, d) == PAID
    S.chain.rewind(S.chain.height - 1)
    for spk, sats in ((e.note.pay_spk(), e.note.amount - 1), (S.spk, e.note.amount)):  # a sat too little, or to somebody else
        answer.vout[-1] = TxOut(sats, spk)
        answer.vin[0].witness[0] = sign_input(g.keeper, answer, 0, g.script, g.marker)
        answer.vin[1].witness[0] = sign_input(S.purse, answer, 1, S.money, money[2])
        assert S.chain.submit(answer).ok and S.verdict(e, d) == BAD_ANSWER
        S.chain.rewind(S.chain.height - 1)


@test
def a_payment_and_the_answer_that_points_at_it_may_share_a_block():
    """As with a single demand: what is pointed at has to be in a block no later than the answer's."""
    S = Scene()
    a, b = S.note(), S.note()
    g, d = S.posted([a, b])
    money = S.chain.faucet(S.spk, 100_000)
    with S.chain.block():
        tx = pay_plain([(a.note.pay_spk(), a.note.amount)], money, S.purse, S.money, S.spk)
        assert S.chain.submit(tx).ok
        S.answers(g, (d.txid, 0, g.marker), [a, b], {a.note.hash(): 0}, (Place(tx.txid, S.chain.height + 1, 0),))
    assert S.chain.get_tx(tx.txid)[1] == S.chain.height and [S.verdict(h, d) for h in (a, b)] == [PAID_EARLIER, BAD_ANSWER]
    assert [check_file(S.file(h, d), S.chain.merkle_root)[1][:12] for h in (a, b)] == ["PAID EARLIER", "DEFAULT (BAD"]


@test
def a_lock_time_that_means_nothing_does_not_make_an_answer_a_take_back():
    """Wallets state lock times of their own accord. What tells a take-back is the lock time that its path asks for: a block's
    height, of the deadline or more, and not switched off. The keeper's own path asks for none."""
    S = Scene()
    a = S.note()
    for lock, sequence, outcome in ((0, 0xFFFFFFFE, PAID_EARLIER), ("deadline", 0xFFFFFFFF, PAID_EARLIER), ("deadline - 1", 0xFFFFFFFE, PAID_EARLIER)):
        g, d = S.posted([a])
        paid = S.pays([a])
        S.chain.mine(g.listed.deadline - 1 - S.chain.height)
        answer = g.answer((d.txid, 0, g.marker), evidence([0], (paid,)), S.spk)
        answer.locktime, answer.vin[0].sequence = {0: 0, "deadline": g.listed.deadline, "deadline - 1": g.listed.deadline - 1}[lock], sequence
        answer.vin[0].witness[0] = sign_input(g.keeper, answer, 0, g.script, g.marker)
        assert S.chain.submit(answer).ok and S.chain.height == g.listed.deadline and S.verdict(a, d) == outcome, lock
    listed, tx = g.listed, g.take((d.txid, 0, g.marker), S.spk)
    assert group_demand.took_it_back(tx, 0, listed)
    tx.locktime = 500_000_000  # a time in November 1985, which every block is past
    assert not group_demand.took_it_back(tx, 0, listed)


@test
def the_deadline_is_a_block_and_nothing_wraps():
    """Found by all three readers, and the worst of what they found. The proposal first gave the marker two relative waits:
    the list's window, and some blocks more for a path that needs no signature. Bitcoin reads 16 bits of a relative wait
    (BIP68), and nothing bounded the sum. With a window of 65,532 and a grace of 4 anybody could take the marker in the
    demand's own block, and an honest keeper read as a default on every note.

    The list now names a block. Up to it nobody but the keeper can spend the marker, however far away it is.
    """
    for deadline in (40, 127, 128, 255, 256, 32_767, 32_768, 65_532, 65_535, 65_536, 65_539, 70_000):
        S = Scene(window=min(deadline - 2, 65_535))
        h = S.note()
        g = S.group([h.entry], deadline)
        d = S.post(g)
        take, at = g.take((d.txid, 0, g.marker), S.spk), S.chain.height
        for lock in (0, 1, deadline - 65_536, deadline - 1):  # a spend along that path that states less, or nothing
            early = g.take((d.txid, 0, g.marker), S.spk)
            early.locktime = max(0, lock)
            assert not S.chain.submit(early).ok
        assert not S.chain.submit(take).ok, "it may not go into the next block"
        S.chain.mine(deadline - 1 - at)
        assert not S.chain.submit(take).ok and S.verdict(h, d) == OPEN, "the block of the deadline is still the keeper's"
        S.chain.mine(1)
        assert S.verdict(h, d) == OVERDUE and not S.shows(h, d)
        assert S.chain.submit(take).ok and S.chain.get_tx(take.txid)[1] == deadline + 1
        assert S.verdict(h, d) == DEFAULT and S.shows(h, d)


@test
def the_deadline_is_between_one_window_and_two():
    """The list names the deadline, and whoever posts chooses it. With less than the note's window the keeper has too little time. With
    a deadline a year away a note that the keeper cannot pay today has it hold back what that note may need for a year, and refuse
    everybody else's requests (rule D12). Reader B ran that. So the note's window is the least that counts, and twice that the most."""
    for blocks, outcome in ((19, INVALID), (20, OPEN), (40, OPEN), (41, INVALID)):
        S = Scene(window=20)
        h = S.note()
        d = S.post(S.group([h.entry], S.chain.height + 2 + blocks))
        assert revealed(d, S.chain).deadline + 1 - S.chain.get_tx(d.txid)[1] == blocks and S.verdict(h, d) == outcome


@test
def nobody_is_trusted_with_the_marker():
    """Found by readers A, B and C. The proposal first let the one who posted take the marker back, and anybody some blocks
    later. How many blocks stood nowhere on the chain, so the poster could choose a year, or a key that nobody has. A friend
    of the keeper's who posted for others could have left them without a default.

    There is no poster's path any more. When the deadline is over anybody takes the marker, and it makes no difference who.
    """
    S = Scene()
    h = S.note()
    g, d = S.posted([h])
    S.chain.mine(g.listed.deadline - S.chain.height)
    theirs = p2wsh(single_key_script(g.keeper.pub))  # the keeper itself is the first
    assert S.chain.submit(g.take((d.txid, 0, g.marker), theirs)).ok and S.verdict(h, d) == DEFAULT and S.shows(h, d)


@test
def a_list_is_written_in_one_way():
    """Found by readers A and C. The same list could stand in the chain in several forms, and one reader of the chain took a
    form for a demand that another did not. A coin whose script is not exactly the one form holds no list. The marker of
    such a demand is spent by the chain's rules like any other, and it counts for nobody."""
    S = Scene()
    a, b = S.note(), S.note()
    good = list_bytes(S.chain.height + 30, [a.entry, b.entry])
    assert [read_list(list_bytes(x, [a.entry])) is not None for x in (1, 499_999_999)] == [True, True], "the first deadline there is, and the last"
    key, head = S.poster.pub, good[:8]
    assert read_list(good) is not None and read_list_script(list_script(good, key)) == read_list(good)
    first, second = sorted([a.entry, b.entry])
    for what, raw in (("not in order", head + second + first), ("one twice", head + first + first), ("nobody in it", head), ("bytes left over", good + b"\x00"),
                      ("half an entry", good[:-1]), ("another first word", b"RCP2" + good[4:]), ("no deadline", LIST + bytes(4) + good[8:]),
                      ("a deadline in seconds", LIST + (500_000_000).to_bytes(4, "big") + good[8:]),
                      ("one too many", head + b"".join(sha256(b"%d" % i) + bytes(NAME) for i in range(MOST + 1)))):
        ordered = raw if what != "one too many" else head + b"".join(sorted(raw[i:i + ENTRY] for i in range(8, len(raw), ENTRY)))
        assert read_list(ordered) is None and read_list_script(list_script(ordered, key)) is None, what
    end = push(key) + bytes([OP_CHECKSIG])
    forms = {"cut in two": script(push(good[:40]), OP_DROP, push(good[40:]), OP_DROP) + end,
             "a longer length": b"\x4d" + len(good).to_bytes(2, "little") + good + bytes([OP_DROP]) + end,
             "four bytes of length": b"\x4e" + len(good).to_bytes(4, "little") + good + bytes([OP_DROP]) + end,
             "something else on top": script(push(good), OP_DROP, push(b"and more"), OP_DROP) + end,
             "a length that is longer than the rest": b"\x4c\xff" + good + bytes([OP_DROP]) + end,
             "only the end of one": end[1:]}
    for what, s in forms.items():
        assert read_list_script(s) is None, what
    for what in ("cut in two", "a longer length", "something else on top"):  # the chain takes them, and the judge calls them no demand
        g = S.group([a.entry, b.entry])
        g.coin_script = forms[what].replace(good[4:8], g.listed.raw[4:8])
        d = S.post(g)
        assert revealed(d, S.chain) is None and S.verdict(a, d) == INVALID, what
    # A transaction that is no demand at all: a plain payment, one that needs no signature, and a miner's own.
    plain = pay_plain([(S.spk, 5_000)], S.chain.faucet(S.spk, 50_000), S.purse, S.money, S.spk)
    assert S.chain.submit(plain).ok and S.verdict(a, plain) == INVALID
    free = S.chain.faucet(b"\x51", 50_000)
    open_to_all = Tx(vin=[TxIn(free[0], free[1])], vout=[TxOut(40_000, S.spk)])
    assert S.chain.submit(open_to_all).ok and S.verdict(a, open_to_all) == INVALID
    mined = S.chain.get_tx(S.chain.faucet(S.spk, 50_000)[0])[0]
    assert revealed(mined, S.chain) is None and S.verdict(a, mined) == INVALID
    mined.vin[0].witness = [bytes(32)]  # a miner's own transaction may hold that (BIP141)
    assert revealed(mined, S.chain) is None


@test
def a_list_that_was_never_on_the_chain_is_no_demand():
    """The marker says which list it belongs to by a hash, and nobody can read a list from that. Somebody posts such a marker out
    of a plain coin. The keeper sees an address it does not know. When the deadline is over they take the marker, and only then
    show the list. It has to be the list of the coin that the demand spent, or an honest keeper is in default on a demand that
    it never saw."""
    S = Scene()
    a = S.note()
    g = S.group([a.entry])
    hidden = pay_plain([(p2wsh(g.script), g.marker)], S.chain.faucet(S.spk, 50_000), S.purse, S.money, S.spk)
    assert S.chain.submit(hidden).ok and S.verdict(a, hidden) == INVALID
    S.chain.mine(40)
    assert S.chain.submit(g.take((hidden.txid, 0, g.marker), S.spk)).ok and S.verdict(a, hidden) == INVALID
    coin, spend = S.chain.get_tx(hidden.vin[0].txid)[0], S.chain.spender(hidden.txid, 0)[0]
    f = File(a.note, a.sig, True, coin, g.coin_script, placed(S.chain, hidden.txid), [placed(S.chain, spend.txid)], [])
    assert not check_file(f, S.chain.merkle_root)[0]
    # With a coin that did hold the list, and is not the one the demand spent.
    made = g.coin(S.chain.faucet(S.spk, 50_000), S.purse, S.money, S.spk)
    assert not check_file(f._replace(made=made), S.chain.merkle_root)[0]
    # And whoever hands a watcher the demand with another witness gets nowhere: the coin's address decides.
    d = S.post(S.group([a.entry]))
    other = S.group([a.entry])
    d.vin[0].witness[-1] = other.coin_script
    assert revealed(d, S.chain) is None


@test
def a_note_that_is_asleep_cannot_be_demanded():
    """An entry has to hold the secret that wakes the note. Without it nothing is owed, and the keeper owes no answer."""
    S = Scene()
    n, sig = S.K.new_deposit(Key("gt-sleeper").pub, 50_000, sha256(b"gt sleeper"), "never paid for")
    asleep = Held(n, sig, Key("gt-sleeper"), b"gt sleeper", sha256(b"a guess"))
    g, d = S.posted([asleep])
    assert S.verdict(asleep, d) == INVALID


@test
def the_biggest_list_is_one_that_nodes_pass_on():
    """88 entries. One more, and the coin's script is over the 3,600 bytes that Bitcoin Core passes on (policy.h)."""
    raw = [list_bytes(800_000, [sha256(b"%d" % i) + bytes(NAME) for i in range(n)]) for n in (MOST, MOST + 1)]
    small, large = (list_script(r, Key("gt-poster").pub) for r in raw)
    assert len(small) <= 3_600 < len(large) and read_list_script(small) is not None and read_list_script(large) is None
    S = Scene()
    d = S.post(S.group([sha256(b"%d" % i) + bytes(NAME) for i in range(MOST)], S.chain.height + 40))
    assert len(revealed(d, S.chain).entries) == MOST


@test
def every_node_passes_on_one_payment_for_all():
    """Bitcoin Core passed on at most 83 bytes of data output before version 30.0, and some nodes still do. One payment for the
    biggest list there is fits into that, and so does an answer with two secrets. Whatever else there is to show can be
    shown in steps of that size, each leaving a new marker. A list is in no data output at all."""
    one = evidence([0] * MOST, (Place("ab" * 32, 800_000, 3_000),))
    assert len(data_output(one).spk) == 57 and len(data_output(evidence([bytes(32)] * 2 + [None] * (MOST - 2))).spk) == 73


@test
def a_note_that_is_signed_later_is_in_no_list():
    """Found by reader A. Whoever holds a note knows the secret that will wake every note made from it. The first form of this
    proposal named a note by four bytes. Lists posted beforehand would fit one of many notes signed afterwards, and it would read
    as a default that was over before the note was there. About 170 lists of 250 did for a note of 1 BTC split into 100,000.

    An entry has eight bytes now, and the keeper chooses a part of every note's hash. 88 entries against 100,000 notes fit
    once in two million million tries. Behind that stands a rule for the keeper: it learns every secret in a list that is for
    it, whatever the entry is about. The note is over then, and nothing is made from it any more (rule K1).
    """
    assert NAME == 8 and 2 ** (8 * NAME) // (MOST * 100_000) > 2 * 10 ** 12
    for learns in (False, True):
        S, twin = Scene(), Scene()
        x = S.note()
        twin.note()
        r_y = sha256(b"gt release of y")
        spec = [{"user": x.user.pub, "amount": x.note.amount, "release": sha256(r_y), "label": "y"}]
        y_to_be = twin.K.reissue(x.note.hash(), spec)[0][0]  # the books of a demo are repeatable. This stands in for luck, and for nothing else
        g = S.group([entry(y_to_be, x.release)])
        d = S.post(g)
        if learns:
            for e in revealed(d, S.chain).entries:
                S.K.learn(e[:32])
        S.chain.mine(40)
        assert S.chain.submit(g.take((d.txid, 0, g.marker), S.spk)).ok
        try:
            y, sig = S.K.reissue(x.note.hash(), spec)[0]
        except Refused as why:
            assert learns and "K1" in str(why)
            continue
        S.K.learn(x.release)
        assert not learns and judge_one(y, sig, True, d, S.chain)[0] == DEFAULT, "with such luck, and without the rule, the attack works"


@test
def every_part_of_a_split_note_has_an_entry_of_its_own():
    """Found by the agent, reading the proposal before anybody else did. All the notes that one note is split into wake by
    the same secret. With nothing but the secret in the list, one entry stood for all of them, and the marker paid for one."""
    S = Scene()
    x = S.note(90_000)
    specs = [{"user": Key(f"gt-part-{i}").pub, "amount": 30_000, "release": sha256(b"gt-part %d" % i)} for i in range(3)]
    parts = [Held(n, sig, Key(f"gt-part-{i}"), b"gt-part %d" % i, x.release) for i, (n, sig) in enumerate(S.K.reissue(x.note.hash(), specs))]
    S.K.learn(x.release)
    g, d = S.posted(parts[:1])
    assert [S.verdict(p, d) for p in parts] == [OPEN, INVALID, INVALID], "only the one that is named"
    g, d = S.posted(parts)
    assert len(g.listed.entries) == 3 and [S.verdict(p, d) for p in parts] == [OPEN] * 3
    # The note that was split is over: its own secret is in the list, and the answer shows it.
    g, d = S.posted([x])
    S.answers(g, (d.txid, 0, g.marker), [x], {x.note.hash(): x.release})
    assert S.verdict(x, d) == SETTLED
    # And if it had been paid on the chain instead, its parts are void.
    S = Scene()
    x = S.note(90_000)
    parts = [Held(n, sig, Key(f"gt-part-{i}"), b"gt-part %d" % i, x.release) for i, (n, sig) in enumerate(S.K.reissue(x.note.hash(), specs))]
    for paid, outcome in ((S.where(S.chain.faucet(x.note.pay_spk(), x.note.amount - 1)[0]), BAD_ANSWER),
                          (S.where(S.chain.faucet(S.spk, x.note.amount)[0]), BAD_ANSWER), (S.pays([x]), VOID)):
        g, d = S.posted(parts)
        S.answers(g, (d.txid, 0, g.marker), parts, {p.note.hash(): 0 for p in parts}, (paid,))
        assert [S.verdict(p, d) for p in parts] == [outcome] * 3


@test
def one_file_shows_a_default_whatever_the_answer_holds():
    """Found by all three readers. An answer pointed at payments, and a pointer cannot be followed with block headers alone. So
    the one note that the keeper left out could not be shown to be left out, because the answer held a pointer for the others.
    And whoever took the marker back could put a pointer at nothing next to it, and spoil the file for everybody.

    An answer says for each entry what it shows, so the file for a note needs only what is shown for that note. And what a
    transaction says that states a lock time of the deadline or more is not read at all: only a take-back has to state one.
    """
    # The keeper pays two, shows it, and ends the demand with nothing for the third.
    S = Scene()
    a, b, c = S.note(), S.note(), S.note()
    g, d = S.posted([a, b, c])
    paid = S.pays([a, b])
    S.answers(g, (d.txid, 0, g.marker), [a, b, c], {a.note.hash(): 0, b.note.hash(): 0}, (paid,))
    assert [S.verdict(h, d) for h in (a, b, c)] == [PAID_EARLIER, PAID_EARLIER, BAD_ANSWER]
    assert [S.shows(h, d) for h in (a, b, c)] == [False, False, True]
    # Nobody answers, and a friend of the keeper's takes the marker with a transaction that points at nothing, or shows something true.
    for holds in ("a pointer at nothing", "a pointer at a true payment", "true secrets"):
        S = Scene()
        x, y = S.note(), S.note()
        g, d = S.posted([x, y])
        paid = S.pays([x, y])
        S.chain.mine(g.listed.deadline - S.chain.height)
        take = g.take((d.txid, 0, g.marker), S.spk)
        secrets = {x.entry: x.release, y.entry: y.release}
        take.vout.append(data_output(evidence([secrets[e] for e in g.listed.entries]) if holds == "true secrets"
                                     else evidence([0, 0], (paid if "true" in holds else paid._replace(txid="ab" * 32),))))
        assert S.chain.submit(take).ok
        assert [S.verdict(h, d) for h in (x, y)] == [DEFAULT] * 2 and all(S.shows(h, d) for h in (x, y)), holds
    # The keeper points, at the note's own place, at a payment that pays somebody else. The file holds that payment.
    S = Scene()
    a, b = S.note(), S.note()
    g, d = S.posted([a, b])
    paid = S.pays([a])
    S.answers(g, (d.txid, 0, g.marker), [a, b], {a.note.hash(): 0, b.note.hash(): 0}, (paid,))
    assert [S.verdict(h, d) for h in (a, b)] == [PAID_EARLIER, BAD_ANSWER] and [S.shows(h, d) for h in (a, b)] == [False, True]
    f = S.file(b, d)
    assert not check_file(f._replace(there=[]), S.chain.merkle_root)[0], "without it the file shows nothing"


@test
def a_pointer_at_nothing_is_refuted_with_headers_alone():
    """Reader B's idea, and the project's own open question: block headers cannot show that a transaction does not exist (SPEC 12.13). They
    can show what stands at one place of one block. So a pointer names the block and the place, and a file refutes a false one with the
    transaction that stands there. In a block of any size, at every place there is, and past the last."""
    for size in (1, 2, 3, 5, 6, 7, 8, 12):
        S = Scene(window=60)
        a = S.note()
        money = [S.chain.faucet(S.spk, 10_000) for _ in range(size)]
        with S.chain.block():
            for coin in money:
                assert S.chain.submit(pay_plain([(S.spk, 5_000)], coin, S.purse, S.money, S.spk)).ok
        full, depth = S.chain.height, len(S.chain.merkle_branch(S.chain.blocks[-1][0].txid)[2])
        for index in {0, 1, size - 1, size, (1 << depth) - 1, 1 << depth, 5_000}:
            there, root = standing_at(S.chain, full, index), S.chain.merkle_root(full)
            assert there.index == (index if index < 1 << depth else 0) and group_demand.stands_there(there, root)
            assert not group_demand.stands_there(there._replace(index=there.index + (1 << depth)), root), "and at no other place, or past the last"
            branch = S.chain.height
            g, d = S.posted([a])
            S.answers(g, (d.txid, 0, g.marker), [a], {a.note.hash(): 0}, (Place("ab" * 32, full, index),))
            assert S.verdict(a, d) == BAD_ANSWER and S.shows(a, d), (size, index)
            S.chain.rewind(branch)
    # A pointer has to be right in all it says. The payment is there, and the pointer names the next block, or the next place.
    S = Scene()
    a = S.note()
    for off in (dict(height=1), dict(index=1)):
        g, d = S.posted([a])
        paid = S.pays([a])
        wrong = paid._replace(**{k: getattr(paid, k) + v for k, v in off.items()})
        S.chain.faucet(S.spk, 1_000)  # something stands in the next block
        S.answers(g, (d.txid, 0, g.marker), [a], {a.note.hash(): 0}, (wrong,))
        assert S.verdict(a, d) == BAD_ANSWER and S.shows(a, d), off
    # Nobody can refute a true one: with what stands next to it, with a shorter branch, or with an inner node of the tree dressed as a transaction.
    S = Scene()
    a = S.note()
    g, d = S.posted([a])
    money = [S.chain.faucet(S.spk, 100_000) for _ in range(4)]
    with S.chain.block():
        for coin in money:
            assert S.chain.submit(pay_plain([(a.note.pay_spk(), a.note.amount)], coin, S.purse, S.money, S.spk)).ok
    paid = S.where(S.chain.blocks[-1][3].txid)
    S.answers(g, (d.txid, 0, g.marker), [a], {a.note.hash(): 0}, (paid,))
    f, root = S.file(a, d), S.chain.merkle_root
    assert S.verdict(a, d) == PAID_EARLIER and not check_file(f, root)[0] and check_file(f, root)[1].startswith("PAID EARLIER")
    other = standing_at(S.chain, paid.height, 2)

    class Inner(Tx):  # no transaction in this model has 64 bytes. This one says that it has, and that its id is the inner node's
        txid = merkle_root([t.txid for t in S.chain.blocks[paid.height][:2]])[::-1].hex()

        def ser(self, witness=True):
            return bytes(64)
    shallow = Placed(Inner(vin=[], vout=[]), paid.height, 0, [other_root(S, paid.height)])
    for what, there in (("the one before it", [other]), ("the one before it, said to be at its place", [other._replace(index=3)]),
                        ("what stands there in another block", [standing_at(S.chain, paid.height - 1, 3)]), ("an inner node", [shallow])):
        assert not check_file(f._replace(there=there), root)[0], what
    # Hole 57 of the project, which was here as well: an entry of a branch that is shorter than a hash. A tiny transaction that begins
    # with this one's id then passes for the pair of ids above it.
    rest = bytes(range(30))
    tiny = dsha(bytes.fromhex(d.txid)[::-1] + rest)[::-1].hex()  # the id of a transaction of 62 bytes
    block = ["11" * 32, tiny]
    under = Placed(d, 1, 1 << 1, [rest, *merkle_branch(block, 1)])
    assert d.txid not in block and not group_demand.stands_there(under, merkle_root(block)), "a transaction that is in no block"


@test
def a_payment_after_the_answer_is_not_evidence():
    """The keeper points at a payment that it makes only afterwards. With a single demand the judge does not take it, and here
    neither the chain nor the file does."""
    S = Scene()
    a = S.note()
    g, d = S.posted([a])
    tx = pay_plain([(a.note.pay_spk(), a.note.amount)], S.chain.faucet(S.spk, 100_000), S.purse, S.money, S.spk)
    S.answers(g, (d.txid, 0, g.marker), [a], {a.note.hash(): 0}, (Place(tx.txid, S.chain.height + 2, 0),))
    assert S.verdict(a, d) == BAD_ANSWER and S.shows(a, d)
    assert S.chain.submit(tx).ok and S.verdict(a, d) == BAD_ANSWER and S.shows(a, d)


@test
def a_slow_note_does_not_hold_up_the_others():
    """Found by readers A and B. One marker has one answer, and the keeper could give it only when it had something for every
    note. Whoever held a payment over Lightning for one note made the answer for 249 others late, and one block of delay
    then stood between an honest keeper and 250 defaults.

    The keeper may answer with a new marker, to the same script, for the entries it has nothing for yet. The deadline is a
    block, so it does not start again.
    """
    S = Scene()
    a, b, slow = S.note(), S.note(), S.note()
    g, d = S.posted([a, b, slow])
    paid = S.pays([a, b])
    S.chain.mine(3)
    first = S.answers(g, (d.txid, 0, g.marker), [a, b, slow], {a.note.hash(): 0, b.note.hash(): 0}, (paid,), rest=REST)
    assert [S.verdict(h, d) for h in (a, b, slow)] == [PAID_EARLIER, PAID_EARLIER, OPEN] and not S.shows(slow, d)
    branch = S.chain.height
    later = S.pays([slow])
    S.answers(g, (first.txid, 0, REST), [a, b, slow], {slow.note.hash(): 0}, (later,))
    assert [S.verdict(h, d) for h in (a, b, slow)] == [PAID_EARLIER] * 3 and not any(S.shows(h, d) for h in (a, b, slow))
    # If the keeper leaves it at the first answer, that is a default on the third note and on no other.
    S.chain.rewind(branch)
    S.chain.mine(g.listed.deadline - S.chain.height)
    assert [S.verdict(h, d) for h in (a, b, slow)] == [PAID_EARLIER, PAID_EARLIER, OVERDUE]
    assert S.chain.submit(g.take((first.txid, 0, REST), S.spk)).ok
    assert [S.verdict(h, d) for h in (a, b, slow)] == [PAID_EARLIER, PAID_EARLIER, DEFAULT]
    assert [S.shows(h, d) for h in (a, b, slow)] == [False, False, True]


@test
def what_is_not_a_new_marker_ends_the_demand():
    """The keeper leaves a new marker that nobody would take, or one to another script, or leaves one when the deadline is
    over, to put off the verdict. Each ends the demand for the notes it has shown nothing for."""
    for how in ("too small", "to another script", "after the deadline"):
        S = Scene()
        a, b = S.note(), S.note()
        g, d = S.posted([a, b])
        paid = S.pays([a])
        if how == "after the deadline":
            S.chain.mine(g.listed.deadline - S.chain.height)
        other = S.group([b.entry]).script if how == "to another script" else g.script
        answer = g.answer((d.txid, 0, g.marker), evidence([0 if e == a.entry else None for e in g.listed.entries], (paid,)), S.spk, rest=REST)
        answer.vout[0] = TxOut(REST - 1 if how == "too small" else REST, p2wsh(other))
        answer.vin[0].witness[0] = sign_input(g.keeper, answer, 0, g.script, g.marker)
        assert S.chain.submit(answer).ok
        assert [S.verdict(h, d) for h in (a, b)] == [PAID_EARLIER, BAD_ANSWER] and S.shows(b, d), how


@test
def a_late_answer_is_an_answer():
    """The deadline is over and nobody has taken the marker. The keeper may still show that it paid, as with a single demand. And
    in the block of the deadline it may still leave a new marker: that block is the keeper's."""
    S = Scene()
    a, b = S.note(), S.note()
    g, d = S.posted([a, b])
    paid = S.pays([a, b])
    S.chain.mine(g.listed.deadline - 1 - S.chain.height)
    first = S.answers(g, (d.txid, 0, g.marker), [a, b], {a.note.hash(): 0}, (paid,), rest=REST)
    assert S.chain.height == g.listed.deadline and [S.verdict(h, d) for h in (a, b)] == [PAID_EARLIER, OVERDUE]
    S.answers(g, (first.txid, 0, REST), [a, b], {b.note.hash(): 0}, (paid,))
    assert [S.verdict(h, d) for h in (a, b)] == [PAID_EARLIER] * 2
    a, b = S.note(), S.note()
    g, d = S.posted([a, b])
    paid = S.pays([a])
    S.chain.mine(g.listed.deadline + 5 - S.chain.height)
    S.answers(g, (d.txid, 0, g.marker), [a, b], {a.note.hash(): 0}, (paid,))
    assert [S.verdict(h, d) for h in (a, b)] == [PAID_EARLIER, BAD_ANSWER]


@test
def every_rule_for_a_single_demand_that_still_fits_holds_here():
    """Found by reader A. The proposal listed anew when a demand counts, and left out that the note is for this chain (hole 4)
    and that it is one Bitcoin can carry out (hole 7)."""
    S = Scene()
    a = S.note()
    g, d = S.posted([a])
    assert S.verdict(a, d) == OPEN and S.verdict(a, d, chain_id="main") == INVALID, "for another chain"
    assert S.verdict(a._replace(sig=a.sig[:-1] + bytes([a.sig[-1] ^ 1])), d) == INVALID, "the keeper never signed it"
    assert S.verdict(a, d, allowed=False) == INVALID, "the note does not allow it"
    assert S.verdict(S.note(), d) == INVALID, "a note that is not in the list"
    # A note that Bitcoin cannot carry out, signed all the same by a careless keeper.
    n = Note(keeper=S.K.key.pub, user=a.user.pub, amount=0, activate=sha256(b"k" * 32), release=sha256(b"r" * 32), window=20, marker_min=1_500, nonce=b"\x09" * 16)
    odd = Held(n, sign_note(S.K.key, n), a.user, b"r" * 32, b"k" * 32)
    g, d = S.posted([odd])
    assert S.verdict(odd, d) == INVALID
    # Another keeper's note in the list, and the marker for this one.
    other = Scene()
    other.K = Keeper(Key("gt-another keeper"), 20, 1_500)
    theirs, mine = other.note(), S.note()
    g, d = S.posted([theirs, mine])
    assert [S.verdict(theirs, d), S.verdict(mine, d)] == [INVALID, OPEN]


@test
def the_marker_pays_for_every_entry_whatever_it_is():
    """Entries that open nothing, or are about notes that were over long ago, cost the keeper a byte or a payment's id. The marker
    has to hold a share for each. One sat less, and the demand does not count."""
    S = Scene()
    a = S.note()
    junk = [sha256(b"gt junk %d" % i) + bytes(NAME) for i in range(9)]
    assert marker_for(10, 1_500) == 1_500 + 9 * 188 and marker_for(1, 1_500) == 1_500, "an eighth of what a demand alone asks for, rounded up"
    for sats, outcome in ((marker_for(10, 1_500), OPEN), (marker_for(10, 1_500) - 1, INVALID)):
        d = S.post(S.group([a.entry] + junk, marker=sats))
        assert S.verdict(a, d) == outcome


@test
def whoever_only_pays_an_invoice_cannot_name_the_note():
    """Found by readers A and B. The invoice for a deposit names its note by the note's hash (rule D1), and whoever pays it learns
    the secret that wakes the note. The first form of this proposal took the note's name in a list from that hash. So anybody who
    had paid somebody could have that note paid on the chain, where a small one is worth little: to move the coin costs ten times
    what its place in a list does. A single demand needs the note itself, which the payer does not have.

    Reader B's way: the name comes from the address of the note's own marker. Its script has the user's key in it.
    """
    S = Scene()
    bob = S.note()
    h = note_named_in(invoice_text(bob.note))
    guess = Note(**{**bob.note.__dict__, "user": Key("not bob").pub})  # everything that a keeper says in public, and another key
    assert h == bob.note.hash() and guess.hash() != h
    for name in (h[:NAME], h[-NAME:], sha256(h)[:NAME], sha256(marker_script(guess))[:NAME]):
        d = S.post(S.group([bob.activation + name]))
        assert S.verdict(bob, d) == INVALID
    assert S.verdict(bob, S.posted([bob])[1]) == OPEN, "and its owner can"


@test
def an_answer_is_read_in_one_way():
    """An answer's data output holds exactly a place for every entry of the list, or it shows nothing to anybody."""
    S = Scene()
    a, b = S.note(), S.note()
    paid = S.pays([a, b])
    g = S.group([a.entry, b.entry])
    good = evidence([0, 0], (paid,))
    assert read_evidence(data_output(good).spk, 2) == [paid, paid]
    assert read_evidence(data_output(evidence([None, a.release])).spk, 2) == [None, a.release]
    row = bytes.fromhex(paid.txid) + paid.height.to_bytes(4, "big") + paid.index.to_bytes(3, "big") + b"\x03"  # a pointer, and a bit for each of the two
    bad = {"a payment that stops early": SHOWN + b"\x01" + bytes(7), "a byte too few": good[:-1], "a byte too many": good + b"\x00", "fewer payments than it says": SHOWN + b"\x02" + row, "half a secret": SHOWN + b"\x01" + row[:39] + b"\x01" + b"\x01" + bytes(31),
           "an entry named by two payments": SHOWN + b"\x02" + row + row, "an entry with a payment and a secret": good + b"\x01" + a.release,
           "an entry with two secrets": SHOWN + b"\x00" + 2 * (b"\x00" + a.release), "an entry that is not there": SHOWN + b"\x01" + row[:39] + b"\x07",
           "a secret for one that is not there": SHOWN + b"\x00" + b"\x02" + a.release, "another first word": b"RCA2" + good[4:], "only the first word": SHOWN}
    outputs = {what: data_output(x).spk for what, x in bad.items()}
    for count in (2, 60, 88):  # a push has three ways to state its length, and each size has its own
        secrets = [sha256(b"%d" % i) for i in range(count)]
        assert read_evidence(data_output(evidence(secrets)).spk, count) == secrets
        assert read_evidence(data_output(evidence([0] * count, (paid,))).spk, count) == [paid] * count
    outputs["no word that it is data"] = b"\x61" + push(good)
    outputs["more after the push"] = b"\x6a" + push(good[:-1]) + good[-1:]
    outputs["cut in two"] = b"\x6a" + push(good[:20]) + push(good[20:])
    outputs["a longer length"] = b"\x6a\x4d" + len(good).to_bytes(2, "little") + good
    outputs["no data output"] = S.spk
    for what, spk in outputs.items():
        assert read_evidence(spk, 2) is None, what
        g = S.group([a.entry, b.entry])
        d = S.post(g)
        answer = g.answer((d.txid, 0, g.marker), good, S.spk)
        answer.vout[1] = TxOut(0 if spk[:1] == b"\x6a" else 330, spk)
        answer.vout[0].value -= 330
        answer.vin[0].witness[0] = sign_input(g.keeper, answer, 0, g.script, g.marker)
        assert S.chain.submit(answer).ok and S.verdict(a, d) == BAD_ANSWER, what
    # A secret that ends another note, a payment of too little, and an answer with no second output.
    c = S.note()
    for shown, payments in (([c.release, c.release], ()), ([0, 0], (S.where(S.chain.faucet(a.note.pay_spk(), a.note.amount - 1)[0]),))):
        g = S.group([a.entry, b.entry])
        d = S.post(g)
        assert S.chain.submit(g.answer((d.txid, 0, g.marker), evidence(shown, payments), S.spk)).ok and S.verdict(a, d) == BAD_ANSWER
    g = S.group([a.entry, b.entry])
    d = S.post(g)
    answer = g.answer((d.txid, 0, g.marker), good, S.spk)
    del answer.vout[1]
    answer.vin[0].witness[0] = sign_input(g.keeper, answer, 0, g.script, g.marker)
    assert S.chain.submit(answer).ok and S.verdict(a, d) == BAD_ANSWER and S.shows(a, d)


@test
def a_file_that_was_tampered_with_shows_nothing():
    """What a file says is checked against block headers, and what it says of the list against the coin that held it."""
    S = Scene()
    a, b = S.note(), S.note()
    g, d = S.posted([a, b])
    S.chain.mine(g.listed.deadline - S.chain.height)
    take = g.take((d.txid, 0, g.marker), S.spk)
    assert S.chain.submit(take).ok
    f, root = S.file(a, d), S.chain.merkle_root
    assert check_file(f, root)[0]
    other, e = S.posted([a])
    plain = pay_plain([(S.spk, 5_000)], S.chain.faucet(S.spk, 50_000), S.purse, S.money, S.spk)
    assert S.chain.submit(plain).ok
    at = placed(S.chain, plain.txid)
    for what, bent in (("the take-back is in another block", f._replace(spends=[f.spends[0]._replace(height=f.spends[0].height - 1)])),
                       ("the demand is in another block", f._replace(demand=f.demand._replace(height=f.demand.height + 1))),
                       ("another list", f._replace(script=other.coin_script)), ("another coin", f._replace(made=plain)),
                       ("not a list at all", f._replace(script=S.money)),
                       ("a transaction that spends something else", f._replace(spends=[at])), ("no spend at all", f._replace(spends=[])),
                       ("another chain", None), ("a demand that does not count", f._replace(allowed=False))):
        ok = check_file(f, root, "main")[0] if bent is None else check_file(bent, root)[0]
        assert not ok, what
    # A coin that really was spent, with a script that is no list, and the marker taken all the same.
    g = S.group([a.entry])
    g.coin_script = single_key_script(S.poster.pub)
    d = S.post(g)
    S.chain.mine(40)
    assert S.chain.submit(g.take((d.txid, 0, g.marker), S.spk)).ok
    bent = File(a.note, a.sig, True, S.chain.get_tx(d.vin[0].txid)[0], g.coin_script, placed(S.chain, d.txid),
                [placed(S.chain, S.chain.spender(d.txid, 0)[0].txid)], [])
    assert not check_file(bent, root)[0]


# ------------------------------------------------------------------ random groups

GOOD = (PAID, PAID_EARLIER, SETTLED, VOID)


class AnyGroup:
    """One random group, with a keeper that shows what is true, what is not, or nothing, and with thieves.

    It knows what it did, and so what the verdict on each note has to be. `want` has that: note -> a verdict, or GOOD.
    What a keeper does, it does with the transactions that the chain takes from it, and with no rule of its own.
    """

    def __init__(self, rng: random.Random):
        self.rng, self.window = rng, rng.choice([10, 14, 20])
        self.S = Scene(window=self.window)
        self.true = {}  # note -> what there is to show for it: a secret, or a Place
        self.held = [h for _ in range(rng.randint(1, 5)) for h in self.some_note()]
        self.listed = [h for h in self.held if rng.random() < 0.85] or self.held[:1]
        self.owner = {h.entry: h for h in self.listed}
        junk = [rng.randbytes(ENTRY) for _ in range(rng.choice([0, 0, 1, 7, 30]))]
        people, blocks = len(self.listed) + len(junk), rng.choice([self.window - 1, self.window, self.window, self.window + 3, 2 * self.window, 2 * self.window + 1])
        sats = marker_for(people, 1_500) - rng.choice([0, 0, 0, 0, 1])
        self.g = self.S.group(list(self.owner) + junk, self.S.chain.height + 2 + blocks, marker=sats)
        self.d = self.S.post(self.g)
        counts = self.window <= blocks <= 2 * self.window and sats == marker_for(people, 1_500)
        self.want = {h.note.hash(): OPEN if counts and h in self.listed else INVALID for h in self.held}
        self.strangers = [self.S.where(self.S.chain.faucet(self.S.spk, 1_000)[0]) for _ in range(2)]  # true places that pay nobody here
        self.marker, self.sats, self.did = (self.d.txid, 0), self.g.marker, collections.Counter()

    def some_note(self) -> List[Held]:
        """A note that is owed, or one that has ended, was paid, or was split and paid, so that its part is void."""
        h, roll = self.S.note(self.rng.choice([5_000, 20_000, 50_000])), self.rng.random()
        if roll < 0.2:
            self.S.K.learn(h.release)
            self.true[h.note.hash()] = h.release
        elif roll < 0.4:
            self.true[h.note.hash()] = self.S.pays([h])
        elif roll < 0.5:
            spec = [{"user": h.user.pub, "amount": h.note.amount // 2, "release": sha256(b"part of " + h.release)}]
            n, sig = self.S.K.reissue(h.note.hash(), spec)[0]
            self.true[n.hash()] = self.true[h.note.hash()] = self.S.pays([h])
            return [h, Held(n, sig, h.user, b"part of " + h.release, h.release)]
        return [h]

    def play(self):
        """Blocks pass, the keeper pays and answers, and somebody tries to take the marker, until it is gone."""
        S, rng = self.S, self.rng
        while self.marker:
            S.chain.mine(rng.choice([0, 1, 1, 2, 5, 9]))
            owed = [h for h in self.listed if h.note.hash() not in self.true and rng.random() < 0.3]
            if owed:
                self.true.update(dict.fromkeys((h.note.hash() for h in owed), S.pays(owed)))
            if rng.random() < 0.4 or S.chain.height > self.g.listed.deadline + 12:
                self.somebody_takes_it()
            elif rng.random() < 0.7:
                self.the_keeper_answers()

    def somebody_takes_it(self):
        """Along the path that is open to anybody, with whatever they like in the transaction: also with what is true."""
        rng, deadline = self.rng, self.g.listed.deadline
        tx = self.g.take((*self.marker, self.sats), self.S.spk, 200)
        if rng.random() < 0.6:
            shown, payments = self.something(0.7, 0.2)
            tx.vout.append(data_output(evidence(shown, payments)))
        tx.locktime = rng.choice([deadline, deadline, deadline + 1, deadline - 1, 0])
        if not self.S.chain.submit(tx).ok:
            assert self.S.chain.height < deadline or tx.locktime != deadline, "nobody can take the marker when the deadline is over"
            return
        assert self.S.chain.height > deadline, "somebody took the marker before the deadline was over"
        self.over(DEFAULT)
        self.did["taken by anybody"] += 1

    def something(self, truth: float, lies: float):
        """What an answer shows for each entry, and the payments it points at: something true, something false, or nothing."""
        rng, S, shown, payments = self.rng, self.S, [], []
        for e in self.g.listed.entries:
            roll, what = rng.random(), self.true.get(self.owner[e].note.hash()) if e in self.owner else None
            if roll >= truth or what is None:
                p = rng.choice(self.strangers + [x for x in self.true.values() if isinstance(x, Place)])
                what = None if not truth <= roll < truth + lies else rng.choice(
                    [rng.randbytes(32), p, p._replace(index=p.index + rng.choice([1, 2, 900])), p._replace(txid=rng.randbytes(32).hex()),
                     p._replace(height=S.chain.height + 5)])
            if isinstance(what, Place) and what not in payments:
                payments.append(what)
            shown.append(payments.index(what) if isinstance(what, Place) else what)
        return shown, tuple(payments)

    def the_keeper_answers(self):
        """With a lock time or without, with a new marker or without, in the right form or not quite."""
        S, rng, deadline = self.S, self.rng, self.g.listed.deadline
        shown, payments = self.something(0.6, 0.2)
        data, later = evidence(shown, payments), None
        owed = [h for h in self.listed if h.note.hash() not in self.true]
        if owed and rng.random() < 0.1:  # it points at a payment that it makes only in the block after the answer
            later = pay_plain([(h.note.pay_spk(), h.note.amount) for h in owed], S.chain.faucet(S.spk, 5_000_000), S.purse, S.money, S.spk)
            data = evidence([0 if e in self.owner and self.owner[e] in owed else None for e in self.g.listed.entries], (Place(later.txid, S.chain.height + 2, 0),))
        elif rng.random() < 0.07:
            data = rng.choice([data[:-1], data + b"\x00", b"RCA2" + data[4:]])
        rest = rng.choice([0, REST, REST, REST, REST + 500]) if self.sats >= 2 * REST + 600 else 0
        tx = self.g.answer((*self.marker, self.sats), data, S.spk, 600 if self.sats > 1_000 else 300, rest=rest)
        if rest and rng.random() < 0.15:
            tx.vout[0].value = REST - 1
        tx.locktime, tx.vin[0].sequence = rng.choice(5 * [(0, 0xFFFFFFFE)] + [(deadline, 0xFFFFFFFF), (max(0, min(S.chain.height, deadline - 1)), 0xFFFFFFFE),
                                                                            (deadline, 0xFFFFFFFE)])
        tx.vin[0].witness[0] = sign_input(self.g.keeper, tx, 0, self.g.script, self.sats)
        states_it = tx.locktime == deadline and tx.vin[0].sequence != 0xFFFFFFFF  # the lock time that only a take-back has to state
        res = S.chain.submit(tx)
        assert res.ok or states_it and S.chain.height < deadline, f"the keeper's answer was refused: {res}"
        if not res.ok:
            return
        read = read_evidence(tx.vout[1].spk if len(tx.vout) > 1 else b"", len(shown))
        for h in self.listed:
            what = read[self.g.listed.entries.index(h.entry)] if read else None
            if self.want[h.note.hash()] == OPEN and not states_it and what is not None and what == self.true.get(h.note.hash()):
                self.want[h.note.hash()] = GOOD
        self.marker, self.sats = (tx.txid, 0), tx.vout[0].value
        goes_on = rest and self.sats >= REST and S.chain.height <= deadline
        self.did["an answer" + (" that goes on" if goes_on else "")] += 1
        if states_it or not goes_on:
            self.over(DEFAULT if states_it else BAD_ANSWER)
        if later is not None:
            assert S.chain.submit(later).ok and S.where(later.txid).height == S.chain.get_tx(tx.txid)[1] + 1

    def over(self, verdict: str):
        """The marker is gone, or nothing follows from it: whoever was still waiting has this verdict."""
        self.marker = None
        self.want = {k: verdict if v == OPEN else v for k, v in self.want.items()}

    def agrees(self):
        """The watcher, the file and what is true have to say the same of every note."""
        for h in self.held:
            want, (got, why) = self.want[h.note.hash()], judge_one(h.note, h.sig, True, self.d, self.S.chain)
            assert got in GOOD if want is GOOD else got == want, f"the judge says {got} ({why}), and it is {'a good one' if want is GOOD else want}"
            if h in self.listed:
                shows, said = check_file(make_file(h.note, h.sig, True, self.d, self.S.chain), self.S.chain.merkle_root)
                assert shows == (got in (DEFAULT, BAD_ANSWER)), f"the file says {said}, and the judge {got}"
            self.did[f"a note that reads {got}"] += 1


def random_groups(runs: int, seed: int) -> collections.Counter:
    rng, did = random.Random(seed), collections.Counter()
    for i in range(runs):
        one = AnyGroup(rng)
        try:
            one.play()
            one.agrees()
        except AssertionError as why:
            raise AssertionError(f"random group {i} of seed {seed}: {why}") from None
        finally:
            one.S.close()
        did += one.did
    return did


@test
def the_watcher_and_the_file_agree_on_random_groups():
    """Whatever the keeper shows, and whoever takes the marker: every note has the verdict that it has to have, and one file shows a
    default, to somebody who has block headers and nothing else, exactly where the watcher sees one."""
    did = random_groups(1_000, 7)
    for what in ("an answer", "an answer that goes on", "taken by anybody") + tuple(f"a note that reads {v}" for v in (DEFAULT, BAD_ANSWER, INVALID, PAID_EARLIER, SETTLED, VOID)):
        assert did[what] >= 50, f"{what}: only {did[what]} times in 1,000 groups. What is not played is not tested"
    print(f"        1,000 random groups, {sum(n for what, n in did.items() if what.startswith('a note')):,} verdicts, and the file and the truth agreed with each")


if __name__ == "__main__":
    if GROUPS:
        did = random_groups(*GROUPS)
        print(f"{GROUPS[0]:,} random groups from seed {GROUPS[1]}: the watcher, the file and the truth agreed on every note")
        for what, n in sorted(did.items()):
            print(f"  {n:8,} {what}")
        sys.exit(0)
    print(f"\n{len(PASSED)} tests passed")
    sys.exit(0)

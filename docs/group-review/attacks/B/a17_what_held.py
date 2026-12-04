"""Attacks on the script and on the judge that did not work. With a judge that keeps SPEC 7 and 8 and a grace that is a constant."""
import itertools
from group_judge import *
from btc import Key, sign_input, single_key_script
from receipts import pay_plain

keeper, poster, purse, stranger = Key("a17-keeper"), Key("a17-poster"), Key("a17-purse"), Key("a17-stranger")
cs, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))
kcs, kspk = single_key_script(keeper.pub), p2wsh(single_key_script(keeper.pub))
W = 13


def note(i, **kw):
    k, r = sha256(b"a17-k%d" % i), sha256(b"a17-r%d" % i)
    n = GroupNote(keeper=keeper.pub, user=Key(f"a17-u{i}").pub, amount=20_000, activate=sha256(k), release=sha256(r), window=W, marker_min=1_500,
                  nonce=i.to_bytes(16, "big"), label=f"n{i}", **kw)
    return n, sign_note(keeper, n), k, r


def post(notes, window=W, marker=None, entries=None):
    chain = Chain()
    entries = entries or [(k, n.hash()) for n, _s, k, _r in notes]
    g = Group(keeper, poster, window, GRACE, entries, marker if marker is not None else 1_500 + 300 * (len(entries) - 1))
    d = g.demand(chain.faucet(spk, 1_000_000), purse, cs, spk, 2_000)
    assert chain.submit(d).ok
    return chain, g, d


# ---------------------------------------------------------------- the script
chain, g, d = post([note(i) for i in range(3)])
at = chain.height
yes, no = [b"\x01", b"\x02", b"\x00\x01", b"\x80\x00"], [b"", b"\x00", b"\x80", b"\x00\x80"]
tried = taken = 0
for blocks in (0, W - 1, W, W + GRACE - 1, W + GRACE):
    chain.rewind(at)
    chain.mine(max(0, blocks - 1))
    before = chain.height
    for signer, seq, outer, inner in itertools.product((None, keeper, poster, stranger), (0xFFFFFFFE, 0, W, W + GRACE), yes[:2] + no[:2], (None, *yes[:2], *no[:2])):
        tx = Tx(vin=[TxIn(d.txid, 0, seq)], vout=[TxOut(g.marker - 600, spk)])
        first = [sign_input(signer, tx, 0, g.script, g.marker)] if signer else []
        tx.vin[0].witness = first + ([inner] if inner is not None else []) + [outer, g.script]
        res = chain.submit(tx)
        tried += 1
        if res.ok:
            taken += 1
            by = path_of(tx, 0)
            waited = chain.height - at
            assert (by == "keeper" and signer is keeper and inner is None) or (by == "poster" and signer is poster and waited >= W) \
                or (by == "anybody" and signer is None and waited >= W + GRACE), (by, waited, outer, inner)
            chain.rewind(before)
print(f"{tried} ways to spend the marker, with every signer, wait and form of yes and no: {taken} were taken by Bitcoin Core's interpreter, each by the party and in the "
      "block the page says, and the judge reads the path that ran")

# ---------------------------------------------------------------- what counts
a, b, c = note(1), note(2), note(3, chain="signet")
old = GroupNote(**{**a[0].__dict__, "groups": False})
other_keeper = Key("a17-another-keeper")
theirs = GroupNote(**{**a[0].__dict__, "keeper": other_keeper.pub})
cases = {
    "a marker one sat too small for a list of two": (a, post([a, b], marker=1_799)[2]),
    "a window one block shorter than the note's": (a, post([a, b], window=W - 1)[2]),
    "an entry with the right secret and another four bytes": (a, post([], entries=[(a[2], bytes(32))])[2]),
    "an entry with the right four bytes and another secret": (a, post([], entries=[(b[2], a[0].hash())])[2]),
    "a note for another chain": (c, post([c])[2]),
    "a note that does not allow groups": ((old, sign_note(keeper, old)), post([(old, None, a[2], None)])[2]),
    "a note of another keeper's in this keeper's list": ((theirs, sign_note(other_keeper, theirs)), post([(theirs, None, a[2], None)])[2]),
    "a signature by somebody else": ((a[0], sign_note(other_keeper, a[0])), post([a])[2]),
}
cb = post([a])[2]
cb = Tx(vin=[TxIn("00" * 32, 0xFFFFFFFF)], vout=cb.vout[:2])
cases["a list in a miner's coinbase"] = (a, cb)
for what, (x, demand) in cases.items():
    assert why_it_does_not_count(x[0], x[1], demand) is not None, what
assert why_it_does_not_count(a[0], a[1], post([a, b])[2]) is None
entries = [x[2] + x[0].hash()[:4] for x in (a, b)]
head = LISTED + W.to_bytes(2, "big") + poster.pub
assert read_list(head + b"".join(sorted(entries))) and not read_list(head + b"".join(sorted(entries, reverse=True))) and not read_list(head + entries[0] * 2) and not read_list(head)
assert not read_list(head + b"".join(sorted(sha256(bytes([i])) + bytes(4) for i in range(251)))) and not read_list(head + entries[0] + b"\x00")
print(f"{len(cases)} lists that do not count for a note, and five that are not lists: none counts")

# ---------------------------------------------------------------- what a cheating keeper puts into its answer
x, y = note(20), note(21)


def answered(make, late_payment=False):
    chain, g, d = post([x, y])
    coin = chain.faucet(kspk, 1_000_000)
    pays = {"right": [(x[0].pay_spk(), 20_000), (y[0].pay_spk(), 20_000)], "y only": [(y[0].pay_spk(), 20_000)],
            "a sat short": [(x[0].pay_spk(), 19_999), (y[0].pay_spk(), 20_000)], "in halves": [(x[0].pay_spk(), 10_000), (x[0].pay_spk(), 10_000)]}
    which, evidence = make
    pay = pay_plain(pays[which], coin, keeper, kcs, kspk)
    if not late_payment:
        assert chain.submit(pay).ok
    a = g.answer(d, evidence(pay), kspk, 1_000)
    assert chain.submit(a).ok
    if late_payment:
        assert chain.submit(pay).ok
    return GroupWatcher(chain).verdict(*x[:2], d)[0]


cheats = {
    "nothing": (("y only", lambda p: b""), False),
    "the payment of the others": (("y only", lambda p: evidence_one_payment(p.txid)), False),
    "the secret that woke the note, off the list": (("y only", lambda p: evidence_for_each([x[2]])), False),
    "the secret of another note in the list": (("y only", lambda p: evidence_for_each([y[3]])), False),
    "a payment that is a sat short": (("a sat short", lambda p: evidence_one_payment(p.txid)), False),
    "a payment in two halves": (("in halves", lambda p: evidence_one_payment(p.txid)), False),
    "a payment that it signed and has not sent yet, and sends a block later": (("right", lambda p: evidence_one_payment(p.txid)), True),
    "a payment that does not exist": (("y only", lambda p: evidence_one_payment("00" * 32)), False),
}
for what, (make, late) in cheats.items():
    assert answered(make, late) == BAD_ANSWER, what
assert answered(("right", lambda p: evidence_one_payment(p.txid))) == PAID_EARLIER and answered(("y only", lambda p: evidence_for_each([x[3]]))) == SETTLED
print(f"{len(cheats)} answers that show nothing for one note of the list, among them a payment that is sent only after the answer: each a default on that note")

"""tests.py: the checks that do not need a story.

    python3 tests.py

demo.py walks through every path on a chain. This file tests the rules one
at a time, tries to break the proof format, and lets a random attacker loose
on the keeper's bookkeeping to see whether it can ever be made to pay out
more than it took in.
"""
import json
import random
import sys

from btc import (SEQ_FINAL, Key, Tx, TxIn, TxOut, dsha, merkle_branch, merkle_root, p2wsh, sha256, sign_input, single_key_script,
                 tx_from_hex)
from keeper import DEAD, DORMANT, LIVE, ON_CHAIN, PAYING, REISSUED, Keeper, Refused
from receipts import (ATAG, BAD_ANSWER, DEFAULT, EV_REF, EV_SECRET, FALSE, FEE, INVALID, MAX_POINTER_VOUT, MAX_SATS,
                      MAX_WINDOW, NEEDS_CHAIN, PAID, PAID_EARLIER, SECRET_BYTES, SETTLED, TRUE, UNKNOWN, VOID, Note,
                      answer_with_nothing, answer_with_payment, answer_with_ref, build_default, build_demand,
                      check_demand, evidence_ref,
                      evidence_secret, htlc_claim, htlc_refund, htlc_script, judge_spend, marker_script, note_is_signed,
                      invoice_text, is_plain, note_named_in, note_problem, parse_evidence, parse_tag, pay_note, sign_note,
                      spend_payout, tag_output)
from wallet import check_note, promise_or_gift

PASSED = []


def test(fn):
    fn()
    PASSED.append(fn.__name__)
    print(f"  ok  {fn.__name__}")
    return fn


def raises(exc, fn):
    """The message of the exception that `fn` must raise. Anything else it does fails the test."""
    try:
        fn()
    except exc as e:
        return str(e)
    except Exception as e:  # it did not refuse: it broke
        raise AssertionError(f"expected {exc.__name__}, got {type(e).__name__}: {e}") from e
    raise AssertionError("expected " + exc.__name__)


KEEPER = Key("t-keeper")
USER = Key("t-user")


def sample_note(**over) -> Note:
    base = dict(keeper=KEEPER.pub, user=USER.pub, amount=50_000, activate=sha256(b"k"), release=sha256(b"s"),
                window=6, marker_min=1500, nonce=b"\x01" * 16, label="t")
    base.update(over)
    return Note(**base)


def fresh_keeper():
    return Keeper(Key("rules-keeper"), 6, 1500)


def secret_of(i) -> bytes:
    """The release secret of test note i. A secret is 32 bytes."""
    return sha256(b"rel%d" % i)


def live(K, i, amount=100_000):
    n, sig = K.new_deposit(Key(f"u{i}").pub, amount, sha256(secret_of(i)), f"n{i}")
    K.deposit_collected(n.hash())
    return n


def spec(i, amount, payout=None):
    return {"user": Key(f"c{i}").pub, "amount": amount, "release": sha256(b"crel%d" % i), "payout": payout}


class NoChain:
    def outputs_to(self, spk):
        return []

    def get_tx(self, txid):
        return None


def demand_for(n: Note, secret: bytes) -> Tx:
    """The outputs of a demand on note n. Who funded it does not matter to anyone who judges it."""
    return Tx(vin=[TxIn("dd" * 32, 0)], vout=[TxOut(n.marker_min, p2wsh(marker_script(n))), tag_output(secret)])


def plan_for(K, note_hash: bytes, secret: bytes, chain=None):
    """What the keeper's books plan when a well-made demand on this note shows this secret."""
    rec = K.recs.get(note_hash)
    n = rec.note if rec is not None else sample_note()
    tag = secret if len(secret) == SECRET_BYTES else bytes(SECRET_BYTES)  # a tag cannot hold any other length
    return K.plan_answer(note_hash, secret, chain or NoChain(), demand_for(n, tag))


# ------------------------------------------------------------------ the note format


@test
def note_round_trip_and_hash():
    n = sample_note(payout=sha256(b"p"), voids=[(b"\x00\x20" + b"\x11" * 32, 7)], parent=b"\x22" * 32)
    assert Note.decode(n.encode()).encode() == n.encode()
    seen = {n.hash()}
    for change in (dict(amount=50_001), dict(window=7), dict(marker_min=1501), dict(nonce=b"\x02" * 16),
                   dict(release=sha256(b"s2")), dict(activate=sha256(b"k2")), dict(payout=sha256(b"p2")),
                   dict(voids=[(b"\x00\x20" + b"\x11" * 32, 8)]), dict(user=KEEPER.pub), dict(label="u"),
                   dict(chain="main")):
        fields = dict(payout=sha256(b"p"), voids=[(b"\x00\x20" + b"\x11" * 32, 7)], parent=b"\x22" * 32)
        fields.update(change)
        h = sample_note(**fields).hash()
        assert h not in seen, change
        seen.add(h)


@test
def note_has_one_canonical_form():
    n = sample_note()
    raises(ValueError, lambda: Note.decode(n.encode().replace(b'","', b'", "', 1)))
    assert "version 2" in raises(ValueError, lambda: Note.decode(n.encode().replace(b'"v":2', b'"v":1')))
    assert "version 2" in raises(ValueError, lambda: Note.decode(b"[]"))
    # Whatever is wrong with the bytes, the reader raises ValueError and nothing else.
    whole = json.loads(n.encode())
    pack = lambda d: json.dumps(d, sort_keys=True, separators=(",", ":")).encode()
    for broken in [b"", b"{", b"[]", b"5", b"null", b'{"v":2}', b"\xff\xfe"] + \
                  [pack({k: v for k, v in whole.items() if k != gone}) for gone in whole]:
        raises(ValueError, lambda: Note.decode(broken))
    for k in whole:  # one field at a time set to something of the wrong kind: a note, or a ValueError
        for wrong in (None, 5, -5, 0.5, [], {}, "zz", True, [[]], [["zz", 1]], [[1, 1]]):
            try:
                Note.decode(pack({**whole, k: wrong}))
            except ValueError:
                pass


@test
def each_note_has_its_own_address():
    a, b = sample_note(), sample_note(nonce=b"\x09" * 16)
    assert a.pay_spk() != b.pay_spk()
    assert a.pay_spk() == Note.decode(a.encode()).pay_spk()


@test
def a_note_reads_the_same_on_every_machine():
    """Hole 56. What a note calls itself is under the judge's rules, so the rule for it must not ask the machine.

    It asked Python which characters can be printed, and Python looks that up in the Unicode tables it was built with. A
    keeper could put a character into a label that only the newer of two versions knows. A wallet on the newer one took
    the note, and a checker there called the default a default. A checker on the older one could not read the very same
    file (docs/hole-56/). Plain text is the 95 characters from space to ~, whoever looks.

    The other thing that a library reads is the signature. Two of them fit the arithmetic, and only the one with the lower
    S counts, with nothing after it: the keeper could otherwise hand out the one that some libraries take and others refuse.
    """
    assert "".join(c for c in map(chr, range(sys.maxunicode + 1)) if is_plain(c, 1)) == bytes(range(32, 127)).decode()
    assert is_plain("", 5) and is_plain("~" * 5, 5) and not is_plain("~" * 6, 5) and not is_plain(b"t", 5) and not is_plain(None, 5)
    n = sample_note()
    sig = sign_note(KEEPER, n)
    r_end = 4 + sig[3]
    s = int.from_bytes(sig[r_end + 2:], "big")
    other = (0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141 - s).to_bytes(33, "big").lstrip(b"\x00")
    other = (b"\x00" if other[0] & 0x80 else b"") + other
    body = sig[2:r_end] + b"\x02" + bytes([len(other)]) + other
    assert note_is_signed(n, sig)
    for form in (b"\x30" + bytes([len(body)]) + body, sig + b"\x00", sig[:-1], b""):
        assert not note_is_signed(n, form), form.hex()


@test
def signature_covers_every_byte():
    n = sample_note()
    sig = sign_note(KEEPER, n)
    assert note_is_signed(n, sig)
    assert not note_is_signed(sample_note(amount=50_001), sig)
    assert not note_is_signed(n, sign_note(USER, n))
    assert not note_is_signed(n, b"")


@test
def data_outputs_parse_and_stay_under_40_bytes():
    out = tag_output(b"\x05" * 32)
    assert len(out.spk) - 2 == 36
    assert parse_tag(out.spk) == b"\x05" * 32
    assert parse_tag(out.spk[:-1]) is None
    assert parse_tag(evidence_secret(b"\x05" * 32).spk) is None
    assert parse_evidence(evidence_secret(b"\x05" * 32).spk) == (EV_SECRET, b"\x05" * 32)
    kind, data = parse_evidence(evidence_ref("ab" * 32, 3).spk)
    assert kind == EV_REF and data[:32].hex() == "ab" * 32 and data[32] == 3
    assert parse_evidence(out.spk) is None
    assert "a pointer can name" in raises(ValueError, lambda: evidence_ref("ab" * 32, 256))
    assert "a pointer can name" in raises(ValueError, lambda: evidence_ref("ab" * 32, -1))
    for o in (out, evidence_secret(b"\x05" * 32), evidence_ref("ab" * 32, 255)):
        assert len(o.spk) <= 40, "small enough for nodes that refuse larger data outputs"


@test
def a_note_bitcoin_cannot_carry_out_is_refused():
    """Hole 7. Bitcoin reads 16 bits of a relative wait, and two higher bits change what the wait means.

    A window outside 1..65535 would be one number in the note and another in the marker's script.
    Nobody may sign, accept, judge or prove such a note. The same goes for keys and hashes of the wrong shape.
    """
    assert note_problem(sample_note()) is None and note_problem(sample_note(window=1)) is None
    assert note_problem(sample_note(window=MAX_WINDOW)) is None
    any_tx = Tx(vin=[TxIn("dd" * 32, 0)], vout=[TxOut(1500, b"\x00\x20" + b"\x11" * 32), tag_output(b"\x0b" * 32)])
    agreed = dict(keeper=KEEPER.pub, user=USER.pub, amount=50_000, activate=sha256(b"k"), release=sha256(b"s"),
                  max_window=10 ** 12, min_window=1, my_hashes=[])
    for change, word in [
        (dict(window=0), "window"), (dict(window=-1), "window"), (dict(window=MAX_WINDOW + 1), "window"),
        (dict(window=65_536 + 6), "window"), (dict(window=(1 << 22) | 6), "window"),
        (dict(window=(1 << 31) | 6), "window"), (dict(window=True), "window"),
        (dict(amount=0), "amount"), (dict(amount=MAX_SATS + 1), "amount"), (dict(marker_min=-1), "marker"),
        (dict(user=USER.pub[1:]), "`user`"), (dict(user=b"\x04" + USER.pub[1:] * 2), "`user`"),
        (dict(user=b"\x02" + b"\xff" * 32), "`user`"), (dict(keeper=b"\x05" + KEEPER.pub[1:]), "`keeper`"),
        (dict(release=b"\x01" * 31), "`release`"), (dict(activate=b"\x01" * 33), "`activate`"),
        (dict(payout=b"\x01" * 20), "`payout`"), (dict(parent=b"\x01" * 5), "`parent`"),
        (dict(release=sha256(b"k")), "two roles"), (dict(payout=sha256(b"s")), "two roles"),
        (dict(payout=sha256(b"k")), "two roles"), (dict(nonce=b"\x01" * 15), "nonce"),
        (dict(voids=[(b"", 5)]), "voids"), (dict(voids=[(b"\x00\x20" + b"\x11" * 32, 0)]), "voids"),
        (dict(chain=""), "chain"), (dict(chain="main\nregtest"), "chain"),
        (dict(label="paid\n  block   1  note-1  PAID"), "label"), (dict(label="\x1b[2J"), "label"), (dict(label="x" * 81), "label"),
        (dict(label="savings \u2ffc"), "label"), (dict(label="caf\u00e9"), "label"), (dict(chain="regtest\u2ffc"), "chain"),  # hole 56
    ]:
        bad = sample_note(**change)
        why = note_problem(bad)
        assert why and word in why, (change, why)
        signer = KEEPER if "keeper" not in change else USER
        sig = sign_note(signer, bad)
        assert any(b.startswith("U1: this is not a note") for b in
                   check_note(bad, sig, **{**agreed, **{k: v for k, v in change.items() if k in agreed}})), change
        if "keeper" not in change:
            assert "not a note Bitcoin can carry out" in check_demand(bad, sig, any_tx), change
        raises(ValueError, lambda: Note.decode(bad.encode()))
    # the keeper signs none of it, and a refused request leaves no trace in its books
    assert "K11" in raises(Refused, lambda: Keeper(Key("k11"), MAX_WINDOW + 1, 1500))
    assert "K11" in raises(Refused, lambda: Keeper(Key("k11"), 0, 1500))
    K = fresh_keeper()
    n = live(K, 1)
    before = (set(K.used), set(K.recs), K._n)
    assert "K11" in raises(Refused, lambda: K.new_deposit(USER.pub[1:], 5000, sha256(b"r1"), "bad key"))
    assert "K11" in raises(Refused, lambda: K.new_deposit(USER.pub, 5000, b"\x01" * 20, "bad hash"))
    assert "K11" in raises(Refused, lambda: K.new_deposit(USER.pub, MAX_SATS + 1, sha256(b"r2"), "too much"))
    assert "K11" in raises(Refused, lambda: K.reissue(n.hash(), [{**spec(2, 5000), "user": b"\x02" + b"\xff" * 32}]))
    assert "K11" in raises(Refused, lambda: K.reissue(n.hash(), [{**spec(2, 5000), "payout": b"\x07" * 31}]))
    for not_text in (None, 5, ["x"]):  # the label is part of what gets signed
        assert "K11" in raises(Refused, lambda: K.new_deposit(USER.pub, 5000, sha256(b"r3"), not_text))
        assert "K11" in raises(Refused, lambda: K.reissue(n.hash(), [{**spec(2, 5000), "label": not_text}]))
    for request in (7, None, "give me notes", ["give me notes"], [None], [{}], [{**spec(2, 5000), "amount": "5000"}],
                    [{**spec(2, 5000), "amount": 5000.0}], [{**spec(2, 5000), "amount": float("nan")}, spec(3, 10 ** 12)],
                    [{**spec(2, 5000), "amount": True}], [{k: v for k, v in spec(2, 5000).items() if k != "user"}],
                    [spec(2, 5000), {k: v for k, v in spec(3, 5000).items() if k != "release"}],
                    [{k: v for k, v in spec(2, 5000).items() if k != "amount"}]):
        # a request of the wrong shape, as text from a stranger would be: refused, and never a crash
        assert "K11" in raises(Refused, lambda: K.reissue(n.hash(), request)), request
    for amount in ("5000", 5000.0, float("nan"), None, True):
        assert "K11" in raises(Refused, lambda: K.new_deposit(USER.pub, amount, sha256(b"r5"), "bad amount")), amount
    for not_bytes in ("aa" * 32, None, 7):  # a hash or a key handed over as text, or not at all: refused, not a crash
        assert "K11" in raises(Refused, lambda: K.new_deposit(USER.pub, 5000, not_bytes, "bad hash"))
        assert "K11" in raises(Refused, lambda: K.new_deposit(not_bytes, 5000, sha256(b"r4"), "bad key"))
        if not_bytes is not None:
            assert "K11" in raises(Refused, lambda: K.reissue(n.hash(), [{**spec(2, 5000), "payout": not_bytes}]))
    assert before == (set(K.used), set(K.recs), K._n) and K.recs[n.hash()].state == LIVE


@test
def bitcoin_reads_only_16_bits_of_a_wait():
    """Why hole 7 is a hole, shown on Bitcoin Core's own interpreter.

    A note that says 65,542 blocks gets a marker the user can take back after 6. A note whose window has
    the "off" bit set gets a marker the user can take back at once. In both cases the note says one thing
    and Bitcoin enforces another.
    """
    from chain import Chain

    chain, coins = Chain(), Key("w-coins")
    cs = single_key_script(coins.pub)
    k = b"\x0d" * 32
    for window, real_wait, sequence in ((65_536 + 6, 6, 6), ((1 << 31) | 6, 0, SEQ_FINAL)):
        n = sample_note(window=window, activate=sha256(k), nonce=bytes([real_wait]) * 16)
        demand = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
        assert chain.submit(demand).ok
        take = build_default(n, USER, (demand.txid, 0, 1500), p2wsh(cs), sequence=sequence)
        if real_wait:
            assert not chain.submit(take).ok, "not before the wait Bitcoin really enforces"
            chain.mine(real_wait - 1)
        res = chain.submit(take)
        assert res.ok and res.height - chain.get_tx(demand.txid)[1] == max(real_wait, 1), (window, res)
        assert check_demand(n, sign_note(KEEPER, n), demand) is not None, "and so no watcher judges such a note"


@test
def a_note_address_demands_a_one_block_wait():
    """Hole 6 (pinning). The user cannot move a payment before it has a confirmation.

    A relative wait of one block is not met by a coin that is still unconfirmed, so nobody can hang a
    transaction on the keeper's unconfirmed payment. The chain model confirms at once, so here only the
    script side shows: a spend that claims no wait is refused. node_tests.py shows the mempool side.
    """
    from chain import Chain

    chain, coins = Chain(), Key("pw-coins")
    cs = single_key_script(coins.pub)
    n = sample_note()
    pay = pay_note(n, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(pay).ok
    paid = (pay.txid, 0, n.amount)
    for no_wait in (SEQ_FINAL, 0xFFFFFFFF, 0):
        assert not chain.submit(spend_payout(n, USER, paid, p2wsh(cs), sequence=no_wait)).ok, hex(no_wait)
    assert not chain.submit(spend_payout(n, KEEPER, paid, p2wsh(cs))).ok, "and never by anyone but the user"
    assert chain.submit(spend_payout(n, USER, paid, p2wsh(cs))).ok


# ------------------------------------------------------------------ the user's checks


@test
def user_rules_catch_every_changed_field():
    n = sample_note(payout=sha256(b"p"), voids=[(b"\x00\x20" + b"\x11" * 32, 70_000)])
    sig = sign_note(KEEPER, n)
    agreed = dict(keeper=KEEPER.pub, user=USER.pub, amount=50_000, activate=sha256(b"k"), release=sha256(b"s"),
                  payout=sha256(b"p"), voids=[(b"\x00\x20" + b"\x11" * 32, 70_000)], min_window=6, max_window=6,
                  max_marker_min=1500, my_addresses=[b"\x00\x20" + b"\x11" * 32], my_hashes=[sha256(b"s")])
    assert check_note(n, sig, **agreed) == []
    for field, wrong, rule in [
        ("keeper", USER.pub, "U1"), ("user", KEEPER.pub, "U2"), ("amount", 49_999, "U2"),
        ("release", sha256(b"x"), "U2"), ("activate", sha256(b"x"), "U3"), ("payout", sha256(b"x"), "U4"),
        ("payout", None, "U4"), ("voids", [], "U5"), ("voids", [(b"\x00\x20" + b"\x11" * 32, 1)], "U5"),
        ("voids", agreed["voids"] + [(p2wsh(single_key_script(KEEPER.pub)), 1)], "U5"),
        ("min_window", 7, "U6"), ("max_marker_min", 1499, "U6"), ("chain_id", "main", "U7"),
        ("max_window", 5, "U6"), ("my_addresses", [], "U5"), ("my_addresses", [b"\x00\x20" + b"\x12" * 32], "U5"),
        ("my_hashes", [sha256(b"s"), sha256(b"p")], "U4"),
    ]:
        bad = check_note(n, sig, **{**agreed, field: wrong})
        assert bad and any(b.startswith(rule) for b in bad), (field, bad)
    assert any(b.startswith("U1") for b in check_note(n, sign_note(USER, n), **agreed))
    twin = sample_note(payout=sha256(b"s"))  # payout equal to its own release hash
    assert any("repeats" in b for b in check_note(twin, sign_note(KEEPER, twin), **{**agreed, "payout": sha256(b"s"), "voids": []}))


@test
def an_invoice_locked_to_my_own_hash_is_refused():
    """Hole 9. A pay note whose `payout` is the release hash of another note of mine.

    The keeper cannot pay such an invoice and does not need to. When I later open that release secret,
    to be paid for the other note, the same secret ends the pay note too, and nothing was paid for it.
    An honest keeper never signs this (rule K5). A dishonest one would, so the wallet has to look.
    """
    x_secret = b"\x41" * 32
    x = sample_note(release=sha256(x_secret), nonce=b"\x41" * 16)  # a note I hold
    pay = sample_note(release=sha256(b"\x42" * 32), payout=x.release, nonce=b"\x42" * 16)
    sig = sign_note(KEEPER, pay)
    agreed = dict(keeper=KEEPER.pub, user=USER.pub, amount=50_000, activate=pay.activate, release=pay.release,
                  payout=x.release, min_window=6)
    assert check_note(pay, sig, **agreed, my_hashes=[]) == [], "nothing looks wrong until the wallet looks at its own hashes"
    assert any(b.startswith("U4") for b in check_note(pay, sig, **agreed, my_hashes=[x.release, pay.release]))
    dest = TxOut(900, p2wsh(single_key_script(KEEPER.pub)))
    shown = Tx(vin=[TxIn("cc" * 32, 0)], vout=[dest, evidence_secret(x_secret)])
    shown.vin[0].witness = [b"sig", TRUE, marker_script(pay)]
    assert judge_spend(pay, shown, 0, None)[0] == SETTLED, "the judge cannot tell: the secret does open `payout`"


@test
def a_wallet_made_again_from_its_seed_knows_its_own_hashes():
    """Rule U4. Hole 54, found by reader B of the sixth review pass (docs/review-6/). Hole 9 was open again.

    The check that an invoice does not carry one of the wallet's own release hashes needs the list of them. The wallet
    kept that list in memory only, and made again from its seed it had every secret and an empty list, which it handed to
    the check in good faith. Every release hash comes from the seed and a number, so the list is made from those now,
    whatever the wallet remembers.
    """
    from wallet import NOTES, UserSecrets
    K = Keeper(KEEPER, 6, 1500)
    before = UserSecrets("a seed")
    x, _sig = K.new_deposit(before.key(1).pub, 90_000, before.release_hash(1), "x")
    again = UserSecrets("a seed")  # the phone was lost, and the wallet is made again from its seed
    mine = again.release_hash(2)
    trap = Note(keeper=KEEPER.pub, user=again.key(2).pub, amount=60_000, activate=sha256(b"an old note's"), release=mine,
                payout=x.release, window=6, marker_min=1500, nonce=b"\x02" * 16)
    said = check_note(trap, sign_note(KEEPER, trap), keeper=KEEPER.pub, user=again.key(2).pub, amount=60_000, activate=trap.activate,
                      release=mine, payout=x.release, min_window=6, my_hashes=again.hashes)
    assert any("one of my own hashes" in why for why in said), said
    assert before.hashes == again.hashes and sha256(again.secret("release", 77)) in again.hashes, "by whichever door it was given out"
    assert "number" in raises(ValueError, lambda: again.release_hash(NOTES)), "a number that no wallet made again would look for"


@test
def odd_secrets_hashes_and_payout_names_are_refused_not_crashes():
    """Found by reader A of the fifth review. Anyone may show the keeper a secret, and a stranger's request may
    put anything where a hash belongs. Text, a list, an object or nothing there is refused, or ends nothing, and
    the books do not break. And a payout is named by a transaction id, or the keeper could never point at it."""
    K = fresh_keeper()
    n, sig = K.new_deposit(USER.pub, 5000, sha256(b"o1"), "odd")
    K.deposit_collected(n.hash())
    before = (dict(K.secrets), {h: r.state for h, r in K.recs.items()})
    for odd in ("aa" * 16, "x" * 32, [b"\x01" * 32], {"secret": 1}, None, 7, b"\x01" * 31):
        try:
            K.learn(odd)
        except Exception as e:
            raise AssertionError(f"showing the keeper {odd!r} broke the books: {type(e).__name__}: {e}") from e
    assert before == (dict(K.secrets), {h: r.state for h, r in K.recs.items()}), "and it ended nothing"
    for odd in ([b"\x02" * 32], {"x": 1}):
        assert "K11" in raises(Refused, lambda: K.new_deposit(USER.pub, 5000, odd, "odd hash"))
        assert "K11" in raises(Refused, lambda: K.new_deposit(odd, 5000, sha256(b"o2"), "odd key"))
        assert "K11" in raises(Refused, lambda: K.reissue(n.hash(), [{"user": USER.pub, "amount": 5000,
                                                                       "release": sha256(b"o3"), "payout": odd}]))
    for txid in (None, 7, "aa", "zz" * 32, b"\x03" * 32):
        assert "K7" in raises(Refused, lambda: K.record_on_chain_payment(n.hash(), txid, 0))
    assert K.recs[n.hash()].state == LIVE and K.audit() == []


@test
def the_wallet_check_cannot_leave_out_what_only_the_wallet_knows():
    """Rules U4 and U6. Found by reader C of the fifth review.

    Two checks need what only the wallet knows: every release hash it has given out (U4, hole 9),
    and the shortest window it will take (U6). They were left out when nothing was given, so a
    wallet that forgot them accepted a note that breaks both. Now they must be given.
    """
    pay = sample_note(release=sha256(b"\x43" * 32), payout=sha256(b"\x44" * 32), nonce=b"\x43" * 16)
    sig = sign_note(KEEPER, pay)
    agreed = dict(keeper=KEEPER.pub, user=USER.pub, amount=50_000, activate=pay.activate, release=pay.release,
                  payout=pay.payout)
    for left_out in ({"min_window": 6}, {"my_hashes": []}):
        raises(TypeError, lambda: check_note(pay, sig, **agreed, **left_out))
    assert check_note(pay, sig, **agreed, min_window=6, my_hashes=[]) == []


@test
def a_wallet_can_tell_a_promise_from_a_gift():
    """Rule U10. Before it pays an invoice, the wallet asks what the payment buys.

    It buys a promise only if a note came with the invoice, the note passes every check, the invoice
    names that note, and paying this very invoice, for this very amount, is what wakes it. Anything
    else is a gift, and the wallet can say so before a sat moves.
    """
    K = fresh_keeper()
    release = sha256(b"u" * 32)
    n, sig = K.new_deposit(USER.pub, 50_000, release, "deposit")
    mine = dict(keeper=K.key.pub, user=USER.pub, release=release, min_window=6, max_marker_min=1500, my_hashes=[release])

    def looks(note=n, s=sig, **change):
        invoice = dict(invoice_hash=n.activate, invoice_amount=n.amount, invoice_text=invoice_text(n))  # as the keeper makes it
        return promise_or_gift(note, s, **{**invoice, **change}, **mine)

    assert looks() == [], "the keeper's own invoice for the note it signed: a promise"
    assert any("U10" in why for why in looks(note=None, s=None)), "an invoice with no note: a gift"
    assert any("U10" in why for why in looks(s=None)), "a note with no signature"
    assert any("U10" in why for why in looks(invoice_amount=None)), "an invoice with no amount"
    assert any("U2" in why for why in looks(invoice_amount=60_000)), "it asks for more than the note promises"
    assert any("U3" in why for why in looks(invoice_hash=sha256(b"another invoice"))), "paying it would not wake the note"
    assert any("U1" in why for why in looks(s=sign_note(USER, n))), "the note is not signed by the keeper"
    for text in ("thanks for your deposit", invoice_text(n)[:-2], invoice_text(n) + "00", "receipt zz", "", None,
                 invoice_text(sample_note())):
        assert any("U10" in why for why in looks(invoice_text=text)), f"it does not name the note: {text!r}"
    assert note_named_in(invoice_text(n)) == n.hash() and len(invoice_text(n).encode()) <= 639, "it fits an invoice"


# ------------------------------------------------------------------ the keeper's rules


@test
def a_marker_belongs_to_one_note():
    a, b = sample_note(), sample_note(nonce=b"\x09" * 16)
    assert marker_script(a) != marker_script(b)
    K = fresh_keeper()
    n = live(K, 1)
    assert K.note_for_marker(p2wsh(marker_script(n))) == n.hash()
    assert K.note_for_marker(p2wsh(marker_script(a))) is None


@test
def keeper_rules_k1_to_k6_and_k10():
    K = fresh_keeper()
    sleeping, _ = K.new_deposit(Key("u0").pub, 1000, sha256(b"rel0"), "n0")
    assert "K1" in raises(Refused, lambda: K.reissue(sleeping.hash(), [spec(1, 5000)]))
    assert "K10" in raises(Refused, lambda: K.new_deposit(Key("u8").pub, 999, sha256(b"rel8"), "tiny"))
    n = live(K, 1)
    assert "K3" in raises(Refused, lambda: K.reissue(n.hash(), [spec(2, 60_000), spec(3, 40_001)]))
    assert "K10" in raises(Refused, lambda: K.reissue(n.hash(), [spec(2, 99_001), spec(3, 999)]))
    assert "K5" in raises(Refused, lambda: K.reissue(n.hash(), [spec(2, 5000), spec(2, 5000)]))
    assert "K5" in raises(Refused, lambda: K.reissue(n.hash(), [{**spec(2, 5000), "release": n.release}]))
    assert "K5" in raises(Refused, lambda: K.reissue(n.hash(), [{**spec(2, 5000), "payout": n.activate}]))
    assert "K1" in raises(Refused, lambda: K.reissue(n.hash(), [])), "no new notes at all: it would only close a way out"
    assert K.recs[n.hash()].state == LIVE, "a refused request must change nothing"
    kids = K.reissue(n.hash(), [spec(2, 60_000), spec(3, 40_000, payout=sha256(b"inv"))])
    assert K.recs[n.hash()].state == REISSUED and all(K.recs[c.hash()].state == DORMANT for c, _ in kids)
    assert all(c.activate == n.release and c.voids == [(n.pay_spk(), n.amount)] for c, _ in kids)
    assert "K2" in raises(Refused, lambda: K.reissue(n.hash(), [spec(4, 5000)]))
    assert "K4" in raises(Refused, lambda: K.begin_withdrawal(n.hash()))
    assert "K6" in raises(Refused, lambda: K.pay_guard(n.release))
    assert "K6" in raises(Refused, lambda: K.pay_guard(sha256(b"nobody")))
    assert "K5" in raises(Refused, lambda: K.new_deposit(Key("u9").pub, 5000, n.release, "dup"))
    m = live(K, 5)
    assert K.begin_withdrawal(m.hash()) == m.release and K.recs[m.hash()].state == PAYING
    assert "K4" in raises(Refused, lambda: K.reissue(m.hash(), [spec(6, 5000)]))
    assert K.pay_guard(m.release) == m.hash()
    K.payment_failed(m.hash())
    assert K.recs[m.hash()].state == LIVE
    raises(Refused, lambda: K.begin_payment(m.hash()))  # not a pay note
    raises(Refused, lambda: K.begin_payment(kids[1][0].hash()))  # still asleep


@test
def no_note_is_born_ended():
    """Rule K5. Somebody shows the keeper a secret first, and then asks for a note that the secret ends.

    The books signed it. It was awake with the secret that ends it already known: a note that reads
    as owed and as settled at once, which the books' own audit calls a contradiction. An honest
    keeper signs no such note. The same goes for a note to pay an invoice whose secret the keeper
    already holds: it could show that secret and pay nothing.
    """
    K = fresh_keeper()
    s = secret_of(77)
    K.learn(s)
    before = (set(K.used), set(K.recs))
    assert "K5" in raises(Refused, lambda: K.new_deposit(USER.pub, 5000, sha256(s), "born ended"))
    n = live(K, 1)
    assert "K5" in raises(Refused, lambda: K.reissue(n.hash(), [{**spec(2, 5000), "release": sha256(s)}]))
    assert "K5" in raises(Refused, lambda: K.reissue(n.hash(), [{**spec(2, 5000), "payout": sha256(s)}]))
    assert before == (set(K.used) - {n.activate, n.release}, set(K.recs) - {n.hash()}) and K.audit() == []
    assert K.recs[n.hash()].state == LIVE, "a refused request changes nothing"


@test
def a_deposits_secret_cannot_be_worked_out_from_what_is_public():
    """The secret that wakes a deposit is the keeper's alone until the keeper opens it (rule K13).

    The prototype made it from the keeper's public key and a count of the notes so far. Anybody could
    work that out, show the keeper its own secret, and wake a deposit nobody had paid for: the books
    take a secret for what it hashes to, whoever brings it. It is now made from the keeper's private
    key, and still comes out the same on every run.
    """
    K = fresh_keeper()
    n, _ = K.new_deposit(USER.pub, 5000, sha256(secret_of(1)), "nobody paid for this")
    for count in range(0, 20):
        for what in (b"activation", b"nonce", b""):
            guess = sha256(b"keeper-rng:" + K.key.pub + what + count.to_bytes(8, "big"))
            K.learn(guess)  # anyone may show the keeper a secret
    assert K.recs[n.hash()].state == DORMANT, "a stranger worked out the keeper's secret and woke a deposit unpaid"
    again = fresh_keeper().new_deposit(USER.pub, 5000, sha256(secret_of(1)), "nobody paid for this")[0]
    assert again.hash() == n.hash(), "the demo must come out the same on every run"


@test
def one_request_is_paid_once():
    """Rule K6. A note with two ways to end must never have both paid, and no invoice is paid twice."""
    K = fresh_keeper()
    n = live(K, 1)
    [(c, _)] = K.reissue(n.hash(), [spec(2, 100_000, payout=sha256(b"inv"))])
    K.learn(secret_of(1))
    h = K.begin_payment(c.hash())
    assert h == c.payout and K.pay_guard(h) == c.hash()
    assert "K6" in raises(Refused, lambda: K.pay_guard(h)), "the same invoice a second time"
    assert "K6" in raises(Refused, lambda: K.pay_guard(c.release)), "the note's other way to end, while the first is in flight"
    K.payment_failed(c.hash())
    assert K.pay_guard(K.begin_withdrawal(c.hash())) == c.hash(), "after a failure the note can be paid the other way"
    assert "K6" in raises(Refused, lambda: K.pay_guard(c.payout))


@test
def a_payment_the_keeper_cannot_point_at_does_not_count():
    """Rule K7. A pointer has one byte for the output number, so outputs above 255 cannot be shown.

    Without this a user could pay its own note's address at output 300 of a large transaction, and the
    keeper's books would plan an answer that cannot be written.
    """
    K = fresh_keeper()
    n, m = live(K, 1), live(K, 2)

    class Far(NoChain):
        def outputs_to(self, spk):
            return [("bb" * 32, 300, n.amount, 10)] if spk == n.pay_spk() else []

    class FarAndNear(NoChain):
        def outputs_to(self, spk):
            return [("bb" * 32, 256, m.amount, 10), ("cc" * 32, 255, m.amount, 11)] if spk == m.pay_spk() else []

    assert plan_for(K, n.hash(), K.deposit_secret(n.hash()), Far()) == ("pay",)
    # The keeper's own payout must not land there either: it would be a payment the keeper can never show.
    q = live(K, 9)
    assert "K7" in raises(Refused, lambda: K.record_on_chain_payment(q.hash(), "ee" * 32, 300))
    assert "K7" in raises(Refused, lambda: K.record_on_chain_payment(q.hash(), "ee" * 32, -1))
    assert K.recs[q.hash()].state == LIVE and K.audit() == [], "refused before the books change"
    K.record_on_chain_payment(q.hash(), "ee" * 32, 255)
    assert K.recs[q.hash()].payout_at == ("ee" * 32, 255)
    assert plan_for(K, m.hash(), K.deposit_secret(m.hash()), FarAndNear()) == ("ref", "cc" * 32, 255)
    raises(ValueError, lambda: evidence_ref("bb" * 32, 300))
    (a, _), = K.reissue(live(K, 3).hash(), [spec(4, 100_000)])  # the same for a pointer at the note it replaced
    K.learn(secret_of(3))
    old_spk = a.voids[0][0]

    class FarVoid(NoChain):
        def outputs_to(self, spk):
            return [("dd" * 32, 4000, 100_000, 10)] if spk == old_spk else []

    assert plan_for(K, a.hash(), secret_of(3), FarVoid()) == ("pay",)


@test
def secrets_end_notes_before_they_wake_others():
    K = fresh_keeper()
    n = live(K, 1)
    (a, _), (b, _) = K.reissue(n.hash(), [spec(2, 60_000), spec(3, 40_000)])
    K.learn(secret_of(1))
    assert K.recs[n.hash()].state == DEAD
    assert K.recs[a.hash()].state == LIVE and K.recs[b.hash()].state == LIVE
    assert plan_for(K, n.hash(), K.deposit_secret(n.hash()), NoChain()) == ("secret", secret_of(1))
    assert plan_for(K, a.hash(), secret_of(1), NoChain()) == ("pay",)
    assert K.recs[a.hash()].state == ON_CHAIN
    plan = plan_for(K, a.hash(), secret_of(1), NoChain())
    assert plan[0] == "wait" and "my on-chain payout of this note" in plan[1], "rule K9: one answer at a time"
    wrong = sha256(b"wrong")
    assert plan_for(K, a.hash(), wrong, NoChain())[0] == "ignore"
    assert sha256(wrong) not in K.secrets, "a tag that does not open the note teaches the books nothing"
    assert plan_for(K, b"\x00" * 32, secret_of(1), NoChain())[0] == "ignore"
    K.begin_withdrawal(b.hash())  # a Lightning payment for the other note is now in flight
    plan = plan_for(K, b.hash(), secret_of(1), NoChain())
    assert plan[0] == "wait" and "in flight" in plan[1], "rule K9: a demand waits for the payment under way"


@test
def paying_the_old_note_voids_the_new_ones_at_once():
    """Rule K8. The hole: the user opens the old note's secret after the keeper has paid the old note."""
    K = fresh_keeper()
    n = live(K, 1)
    (a, _), (b, _) = K.reissue(n.hash(), [spec(2, 60_000, payout=sha256(b"inv")), spec(3, 40_000)])
    assert plan_for(K, n.hash(), K.deposit_secret(n.hash()), NoChain()) == ("pay",)
    K.record_on_chain_payment(n.hash(), "aa" * 32, 0)  # sent, not confirmed
    K.learn(secret_of(1))  # only now does the user open the old note's secret
    assert K.recs[a.hash()].state == DORMANT and K.recs[b.hash()].state == DORMANT
    raises(Refused, lambda: K.begin_payment(a.hash()))
    raises(Refused, lambda: K.begin_withdrawal(b.hash()))
    plan = plan_for(K, a.hash(), secret_of(1), NoChain())
    assert plan[0] == "wait" and "the note this one replaced" in plan[1]

    class Confirmed(NoChain):
        def outputs_to(self, spk):
            return [("aa" * 32, 0, n.amount, 10)] if spk == n.pay_spk() else []

    assert plan_for(K, a.hash(), secret_of(1), Confirmed()) == ("ref", "aa" * 32, 0)
    assert plan_for(K, b.hash(), secret_of(1), Confirmed()) == ("ref", "aa" * 32, 0)


@test
def an_abandoned_payout_puts_everything_back():
    K = fresh_keeper()
    n = live(K, 1)
    (a, _), = K.reissue(n.hash(), [spec(2, 100_000)])
    K.begin_on_chain_payout(n.hash())
    K.learn(secret_of(1))
    assert K.recs[a.hash()].state == DORMANT
    K.on_chain_payout_abandoned(n.hash())
    assert K.recs[n.hash()].state == DEAD and K.recs[a.hash()].state == LIVE


@test
def only_its_activation_secret_wakes_a_note():
    """Hole 15, rule K13. The keeper's own software tells the books "this deposit was collected".

    The books took that for any sleeping note. For a note made from another note there is no deposit:
    it must sleep until the old note's release secret is opened, because that one event also ends the
    old note. Woken any other way, both notes are awake, and the books pay both.
    """
    K = fresh_keeper()
    n = live(K, 1)
    assert K.recs[n.hash()].state == LIVE and K.deposit_secret(n.hash()) in K.secrets.values()
    [(c, _)] = K.reissue(n.hash(), [spec(2, 100_000)])
    assert "K13" in raises(Refused, lambda: K.deposit_collected(c.hash()))
    assert K.recs[c.hash()].state == DORMANT and K.recs[n.hash()].state == REISSUED and K.audit() == []
    raises(Refused, lambda: K.begin_on_chain_payout(c.hash()))  # asleep, so not owed
    K.begin_on_chain_payout(n.hash())  # the old note is still the one that is owed
    K.deposit_collected(n.hash())  # said twice of a real deposit: nothing changes
    assert K.recs[n.hash()].state == ON_CHAIN and K.recs[c.hash()].state == DORMANT and K.audit() == []


@test
def opening_a_deposits_secret_is_what_makes_the_note_owed():
    """SPEC section 10, its last paragraph, as seen from the chain. Two readers of the third review found it.

    The chain cannot see whether a keeper collected a deposit. It sees the secret. A keeper shows the
    secret in the transaction that collects. If that transaction never confirms, and the user takes
    the deposit back after its wait, the user holds the money and the secret. A demand that carries
    the secret is valid, and an honest keeper pays a note it was never paid for. So a keeper must not
    send that transaction unless it is sure to confirm before the user's take-back opens. On Lightning
    the node keeps this rule for the keeper: it refuses a payment whose height is too near (BOLT 4).
    """
    from chain import Chain

    chain, coins = Chain(), Key("race-coins")
    cs = single_key_script(coins.pub)
    K = fresh_keeper()
    n, sig = K.new_deposit(USER.pub, 50_000, sha256(b"\x51" * 32), "raced")
    hs = htlc_script(n.activate, K.key.pub, coins.pub, 12)
    coin = chain.faucet(p2wsh(cs), 100_000)
    lock = Tx(vin=[TxIn(coin[0], coin[1])], vout=[TxOut(50_000, p2wsh(hs)), TxOut(50_000 - FEE, p2wsh(cs))])
    lock.vin[0].witness = [sign_input(coins, lock, 0, cs, coin[2]), cs]
    assert chain.submit(lock).ok
    late = htlc_claim(hs, K.key, (lock.txid, 0, 50_000), K.deposit_secret(n.hash()), p2wsh(cs))  # sent, never confirmed
    k = late.vin[0].witness[1]  # whoever sees the keeper's transaction sees the secret
    chain.mine(12)
    assert chain.submit(htlc_refund(hs, coins, (lock.txid, 0, 50_000), 12, p2wsh(cs))).ok, "the user takes the deposit back"
    assert not chain.submit(late).ok and K.recs[n.hash()].state == DORMANT, "the keeper collected nothing"
    demand = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(demand).ok and check_demand(n, sig, demand) is None, "and the demand is one a watcher counts"
    assert K.plan_answer(n.hash(), k, chain, demand) == ("pay",), "the secret is public, so the note is owed"


@test
def the_books_know_only_their_own_notes():
    """A call about a note the keeper never signed is refused. It is never a crash, and it changes nothing."""
    K = fresh_keeper()
    n = live(K, 1)
    nobody = sha256(b"no such note")
    before = (set(K.used), {h: r.state for h, r in K.recs.items()}, dict(K.secrets))
    for call in (lambda: K.deposit_secret(nobody), lambda: K.deposit_collected(nobody),
                 lambda: K.reissue(nobody, [spec(2, 5000)]), lambda: K.begin_withdrawal(nobody),
                 lambda: K.begin_payment(nobody), lambda: K.payment_failed(nobody),
                 lambda: K.begin_on_chain_payout(nobody), lambda: K.record_on_chain_payment(nobody, "aa" * 32, 0),
                 lambda: K.on_chain_payout_abandoned(nobody)):
        assert "not a note I signed" in raises(Refused, call)
    assert before == (set(K.used), {h: r.state for h, r in K.recs.items()}, dict(K.secrets)) and K.audit() == []
    assert K.recs[n.hash()].state == LIVE


BOBS_SECRET = sha256(b"bob's release secret")  # 32 bytes, as every secret is
ALICES_PAY_SECRET = sha256(b"the release secret of alice's pay note")


def a_pay_note_for_bobs_invoice(K, amount=60_000):
    """Alice holds a live note of 100,000. Bob asks for a deposit note. Alice has a note made that is to pay his invoice.

    Returns the books' records of Alice's old note, her pay note, her change, and Bob's note.
    """
    old = live(K, 1)
    bob, _ = K.new_deposit(Key("bob").pub, 60_000, sha256(BOBS_SECRET), "bob")
    (pay, _), (change, _) = K.reissue(old.hash(), [{**spec(2, amount, payout=bob.activate), "release": sha256(ALICES_PAY_SECRET)},
                                                   spec(3, 100_000 - amount)])
    return [K.recs[n.hash()] for n in (old, pay, change, bob)]


@test
def one_user_of_a_keeper_pays_another():
    """Rule K14, for SPEC 12.12. Alice has the keeper pay Bob's invoice, and the invoice is the keeper's own.

    Rule K5 refused this: the invoice's hash is already the `activate` of Bob's note. It is the right
    way all the same, because Bob then holds a plain deposit note that nothing can void (hole 8). The
    keeper pays by opening the secret it made for Bob's deposit. That one secret ends Alice's pay
    note and wakes Bob's note, so the sum is owed once at every moment.
    """
    K = fresh_keeper()
    old, pay, change, bob = a_pay_note_for_bobs_invoice(K)
    assert pay.note.payout == bob.note.activate and [r.state for r in (old, pay, change, bob)] == [REISSUED, DORMANT, DORMANT, DORMANT]
    assert K.audit() == [], "one hash in two notes, and the books know why"
    assert "K14" in raises(Refused, lambda: K.pay_own_invoice(pay.note.hash())), "Alice has not opened her old secret yet"
    K.learn(secret_of(1))
    assert [r.state for r in (old, pay, change, bob)] == [DEAD, LIVE, LIVE, DORMANT] and K.audit() == []
    k = K.pay_own_invoice(pay.note.hash())
    assert sha256(k) == bob.note.activate and k == K.deposit_secret(bob.note.hash())
    assert [r.state for r in (old, pay, change, bob)] == [DEAD, DEAD, LIVE, LIVE] and K.audit() == []
    # What each can now make the keeper do: Alice nothing more for the sum she paid away, Bob everything.
    assert plan_for(K, pay.note.hash(), secret_of(1)) == ("secret", k), "a demand on the pay note is answered with the secret"
    assert plan_for(K, old.note.hash(), K.deposit_secret(old.note.hash())) == ("secret", secret_of(1))
    assert plan_for(K, bob.note.hash(), k) == ("pay",)
    assert bob.note.voids == [] and bob.note.payout is None, "and nothing but Bob's own secret or a payment to Bob ends his note"
    assert "K14" in raises(Refused, lambda: K.pay_own_invoice(pay.note.hash())), "paid once"
    assert "K14" in raises(Refused, lambda: K.pay_own_invoice(change.note.hash())), "a note that names no invoice of the keeper's"

    # The conditions, one at a time. A note for another amount: the secret would wake more, or less, than it ended.
    for amount in (59_999, 60_001, 1_000):
        K = fresh_keeper()
        assert "K14" in raises(Refused, lambda: a_pay_note_for_bobs_invoice(K, amount))
        assert not K.named and K.audit() == []
    # One invoice, one paying note: a second one, or two in one request, would both end by the one secret.
    K = fresh_keeper()
    old, pay, change, bob = a_pay_note_for_bobs_invoice(K)
    other = live(K, 5)
    assert "K5" in raises(Refused, lambda: K.reissue(other.hash(), [spec(6, 60_000, payout=bob.note.activate)]))
    K = fresh_keeper()
    n, (b, _) = live(K, 1), K.new_deposit(Key("bob").pub, 50_000, sha256(BOBS_SECRET), "bob")
    assert "K5" in raises(Refused, lambda: K.reissue(n.hash(), [spec(2, 50_000, payout=b.activate), spec(3, 50_000, payout=b.activate)]))
    # Only as the invoice a note is to pay. As a release hash it is refused, as any hash in the books is.
    assert "K5" in raises(Refused, lambda: K.reissue(n.hash(), [{**spec(2, 50_000), "release": b.activate}]))
    # A deposit that was collected is no longer asleep: its secret is public, and a note on it would be born ended.
    K.deposit_collected(b.hash())
    assert "K5" in raises(Refused, lambda: K.reissue(n.hash(), [spec(2, 50_000, payout=b.activate)]))
    # A deposit that a note is to pay is never called collected from outside: one secret, one payer.
    K = fresh_keeper()
    old, pay, change, bob = a_pay_note_for_bobs_invoice(K)
    assert "K14" in raises(Refused, lambda: K.deposit_collected(bob.note.hash())) and bob.state == DORMANT
    # The invoice is not paid over Lightning either, whatever has become of Bob's note meanwhile. If the
    # keeper's node paid itself, Alice's note would end and nothing of Bob's would have to wake.
    K.learn(secret_of(1))
    assert "K14" in raises(Refused, lambda: K.begin_payment(pay.note.hash()))
    K.learn(BOBS_SECRET)
    assert bob.state == DEAD and "K14" in raises(Refused, lambda: K.begin_payment(pay.note.hash()))
    assert pay.state == LIVE and K.audit() == []
    # Behind that stands rule K4, in pay_guard: a payment whose secret would wake a sleeping note is not let through.
    K = fresh_keeper()
    old, pay, change, bob = a_pay_note_for_bobs_invoice(K)
    K.learn(secret_of(1))
    pay.state, pay.paying = PAYING, pay.note.payout  # set by hand: the books' own methods do not get here
    assert "K4" in raises(Refused, lambda: K.pay_guard(pay.note.payout))

    # The secret is opened only while the paying note is live: while its value can leave by no other road.
    def turned_into_new_notes(K, pay):
        K.reissue(pay.note.hash(), [spec(7, 60_000)])

    def being_withdrawn(K, pay):
        K.pay_guard(K.begin_withdrawal(pay.note.hash()))

    def being_paid_on_the_chain(K, pay):
        K.begin_on_chain_payout(pay.note.hash())

    for other_road in (turned_into_new_notes, being_withdrawn, being_paid_on_the_chain):
        K = fresh_keeper()
        old, pay, change, bob = a_pay_note_for_bobs_invoice(K)
        K.learn(secret_of(1))
        other_road(K, pay)
        assert "K14" in raises(Refused, lambda: K.pay_own_invoice(pay.note.hash())), other_road.__name__
        assert bob.state == DORMANT and K.audit() == [], other_road.__name__
    # Bob opens his own release secret before he is paid. His sleeping note has ended. Alice's value stays hers.
    K = fresh_keeper()
    old, pay, change, bob = a_pay_note_for_bobs_invoice(K)
    K.learn(secret_of(1))
    K.learn(BOBS_SECRET)
    assert bob.state == DEAD
    assert "K14" in raises(Refused, lambda: K.pay_own_invoice(pay.note.hash())) and pay.state == LIVE and K.audit() == []

    # The books check themselves. Each line breaks them by hand in one way.
    def assert_state(rec, state):
        assert rec.state == state, (rec.note.label, rec.state)

    for breakage, word in [
        (lambda K, old, pay, change, bob: K.named.__setitem__(bob.note.activate, sha256(b"no such note")), "no note of theirs is to pay"),
        (lambda K, old, pay, change, bob: setattr(bob.note, "amount", 60_001), "for another amount"),
        # the secret gets out while the paying note is asleep, turned into new notes, or being paid on the chain
        (lambda K, old, pay, change, bob: K.learn(K.deposit_secret(bob.note.hash())), "could still be collected another way"),
        (lambda K, old, pay, change, bob: (K.learn(secret_of(1)), turned_into_new_notes(K, pay),
                                           K.learn(K.deposit_secret(bob.note.hash()))), "could still be collected another way"),
        (lambda K, old, pay, change, bob: (K.learn(secret_of(1)), being_paid_on_the_chain(K, pay),
                                           K.learn(K.deposit_secret(bob.note.hash()))), "could still be collected another way"),
        # the paying note was withdrawn over Lightning, and so ended by its own release secret; then the secret gets out
        (lambda K, old, pay, change, bob: (K.learn(secret_of(1)), being_withdrawn(K, pay), K.learn(ALICES_PAY_SECRET),
                                           assert_state(pay, DEAD), K.learn(K.deposit_secret(bob.note.hash()))),
         "could still be collected another way"),
        # the old note was paid on the chain, so the paying note never woke; then the secret gets out
        (lambda K, old, pay, change, bob: (K.begin_on_chain_payout(old.note.hash()), K.learn(secret_of(1)),
                                           assert_state(pay, DORMANT), K.learn(K.deposit_secret(bob.note.hash()))),
         "could still be collected another way"),
    ]:
        K = fresh_keeper()
        records = a_pay_note_for_bobs_invoice(K)
        breakage(K, *records)
        found = K.audit()
        assert any(word in line and "K14" in line for line in found), (word, found)


@test
def whoever_is_to_be_paid_reads_the_invoice_first():
    """Rule U10, on the receiving side. Found by a reader of the proposal in docs/TRANSFER.md.

    A keeper that cheats gives Bob a good note and an invoice that names that note in its words and
    carries the hash of some other note of the keeper's own. Bob hands the invoice to Alice. Alice
    pays it from her note. Her pay note ends by a secret that wakes nothing of Bob's, and there is no
    default anywhere: the judge sees a pay note settled by the secret of its invoice. Only Bob can
    catch this, by reading the invoice against his note before he hands it out.
    """
    K = fresh_keeper()
    bob, release = Key("bob"), sha256(BOBS_SECRET)
    note, sig = K.new_deposit(bob.pub, 60_000, release, "bob")
    shell, _ = K.new_deposit(Key("a key of the keeper's").pub, 60_000, sha256(sha256(b"shell")), "shell")
    mine = dict(keeper=K.key.pub, user=bob.pub, release=release, min_window=6, my_hashes=[release])
    honest = dict(invoice_hash=note.activate, invoice_amount=60_000, invoice_text=invoice_text(note))
    assert promise_or_gift(note, sig, **honest, **mine) == []
    false = dict(honest, invoice_hash=shell.activate)  # the words name Bob's note; the hash is the shell's
    assert any("U3" in line for line in promise_or_gift(note, sig, **false, **mine)), "Bob's wallet sees it"
    # What happens if Bob does not look. Every rule of the books is kept: the shell is a deposit note like any other.
    old = live(K, 1)
    [(pay, _)] = K.reissue(old.hash(), [spec(2, 60_000, payout=false["invoice_hash"])])
    K.learn(secret_of(1))
    k = K.pay_own_invoice(pay.hash())
    assert K.recs[pay.hash()].state == DEAD and K.recs[shell.hash()].state == LIVE and K.audit() == []
    assert K.recs[note.hash()].state == DORMANT and sha256(k) != note.activate, "Alice's value is gone, and Bob holds nothing"
    assert plan_for(K, pay.hash(), secret_of(1)) == ("secret", k), "and a demand on her pay note reads as settled"


@test
def second_lines_of_defence_hold_alone():
    """Some guards stand behind another rule. Each is shown here to hold when the rule in front of it has failed.

    The books cannot reach these states by their own methods, so each state is set by hand. That is the
    point: if a future change opens a way into one of them, the guard behind it still refuses, and the
    books' own audit names what is wrong.
    """
    # Rule K4, in pay_guard: a payment that would wake sleeping notes. In front of it: K1 and K4 at the request.
    K = fresh_keeper()
    n = live(K, 1)
    K.reissue(n.hash(), [spec(2, 100_000)])
    rec = K.recs[n.hash()]
    rec.state, rec.paying = PAYING, n.release
    assert "K4" in raises(Refused, lambda: K.pay_guard(n.release)) and K.audit()
    # A note whose secret is known is never paid on the chain. In front of it: a known secret ends the note.
    K = fresh_keeper()
    n = live(K, 1)
    K.learn(secret_of(1))
    assert K.recs[n.hash()].state == DEAD
    K.recs[n.hash()].state = LIVE
    assert "already ended" in raises(Refused, lambda: K.begin_on_chain_payout(n.hash())) and K.audit()
    # Rule K8: a note made from one that was collected on the chain is never paid. In front of it: it never wakes.
    K = fresh_keeper()
    n = live(K, 1)
    [(c, _)] = K.reissue(n.hash(), [spec(2, 100_000)])
    K.begin_on_chain_payout(n.hash())
    K.recs[c.hash()].state = LIVE
    assert "K8" in raises(Refused, lambda: K.begin_on_chain_payout(c.hash())) and K.audit()
    # Rule K11, at the moment of signing. In front of it: the same check on the request.
    K = fresh_keeper()
    real, Keeper._well_formed = Keeper._well_formed, lambda self, *a, **kw: None
    try:
        assert "K11" in raises(Refused, lambda: K.new_deposit(USER.pub[1:], 5000, sha256(b"r1"), "bad key"))
    finally:
        Keeper._well_formed = real
    # An answer is planned only for a note that is owed. In front of it: every state has its own answer above.
    K = fresh_keeper()
    n = live(K, 1)
    K.recs[n.hash()].state = DEAD  # dead, and no secret that ended it: the books do not know what happened
    try:
        plan = plan_for(K, n.hash(), K.deposit_secret(n.hash()), NoChain())
    except Refused as e:
        raise AssertionError(f"the plan for a note in a state nobody expected was an error: {e}") from e
    assert plan[0] == "wait" and "needs a human" in plan[1] and K.audit()


@test
def the_books_can_check_themselves():
    """Keeper.audit lists every way the books contradict their rules. Honest books give an empty list.

    Each line below breaks the books by hand in one way and checks that the audit names it.
    """
    def books():
        K = fresh_keeper()
        n = live(K, 1)
        (a, _), (b, _) = K.reissue(n.hash(), [spec(2, 60_000), spec(3, 40_000, payout=sha256(b"inv"))])
        return K, K.recs[n.hash()], K.recs[a.hash()], K.recs[b.hash()]

    K, n, a, b = books()
    assert K.audit() == []
    K.learn(secret_of(1))
    K.pay_guard(K.begin_payment(b.note.hash()))
    assert K.audit() == [], "and none after the old note ended, the new ones woke and a payment began"
    # What the keeper signs from now on says nothing about what it signed before (reader B of the sixth review).
    for setting in (90_000, 400, 90_000):
        K.min_note = setting
        if setting == 400:
            K.new_deposit(Key("u9").pub, 500, sha256(b"rel9"), "smaller than any before")
        assert K.audit() == [], setting
    for breakage, word in [
        (lambda K, n, a, b: setattr(a, "state", LIVE), "was never opened"),
        (lambda K, n, a, b: setattr(n, "state", DEAD), "no secret that ends it"),
        (lambda K, n, a, b: K.secrets.__setitem__(a.note.release, b"x" * 32), "a secret that ends it is known"),
        (lambda K, n, a, b: setattr(n, "payout_at", ("aa" * 32, 0)), "payout on record"),
        (lambda K, n, a, b: (setattr(n, "state", ON_CHAIN), setattr(n, "payout_at", ("aa" * 32, 300))), "cannot be pointed at"),
        (lambda K, n, a, b: (setattr(n, "state", PAYING), setattr(n, "paying", sha256(b"other"))), "not its own"),
        (lambda K, n, a, b: setattr(a, "guarded", True), "let through"),
        (lambda K, n, a, b: (K.learn(secret_of(1)), setattr(n, "state", REISSUED)), "both could be paid"),
        (lambda K, n, a, b: (setattr(n, "state", ON_CHAIN), setattr(a, "state", LIVE)), "collected on the chain"),
        (lambda K, n, a, b: n.children.clear(), "no notes at all"),
        (lambda K, n, a, b: n.children.append(sha256(b"gone")), "not in the books"),
        (lambda K, n, a, b: setattr(a.note, "amount", 60_001), "add up to more"),
        (lambda K, n, a, b: setattr(n, "state", LIVE), "has notes made from it"),
        (lambda K, n, a, b: setattr(b.note, "amount", 999), "K10"),
        (lambda K, n, a, b: setattr(a.note, "window", 0), "K11"),
        (lambda K, n, a, b: setattr(b.note, "payout", a.note.release), "more than one note"),
        (lambda K, n, a, b: setattr(a.note, "activate", sha256(b"elsewhere")), "not tied to the note it replaced"),
        (lambda K, n, a, b: K.used.discard(a.note.release), "do not count as used"),
    ]:
        K, n, a, b = books()
        breakage(K, n, a, b)
        found = K.audit()
        assert any(word in line for line in found), (word, found)


# ------------------------------------------------------------------ the judge


def fake_spend(n: Note, selector: bytes, outs) -> Tx:
    tx = Tx(vin=[TxIn("cc" * 32, 0, n.window)], vout=list(outs))
    tx.vin[0].witness = [b"sig", selector, marker_script(n)]
    return tx


@test
def judge_reads_every_kind_of_answer():
    parent_spk = p2wsh(single_key_script(Key("parent").pub))
    n = sample_note(payout=sha256(b"p"), voids=[(parent_spk, 80_000)])
    other = sample_note(nonce=b"\x03" * 16)
    dest = TxOut(900, p2wsh(single_key_script(KEEPER.pub)))
    chain = {("11" * 32, 0): (50_000, n.pay_spk()), ("22" * 32, 1): (80_000, parent_spk),
             ("33" * 32, 0): (49_999, n.pay_spk()), ("44" * 32, 0): (79_999, parent_spk),
             ("55" * 32, 0): (50_000, other.pay_spk())}
    look = lambda t, v: chain.get((t, v))
    J = lambda sel, outs, lk=look: judge_spend(n, fake_spend(n, sel, outs), 0, lk)[0]
    assert J(FALSE, [dest]) == DEFAULT
    assert J(TRUE, [TxOut(50_000, n.pay_spk()), dest]) == PAID
    assert J(TRUE, [dest, TxOut(50_001, n.pay_spk())]) == PAID
    assert J(TRUE, [TxOut(49_999, n.pay_spk()), dest]) == BAD_ANSWER
    assert J(TRUE, [TxOut(50_000, other.pay_spk()), dest]) == BAD_ANSWER
    assert J(TRUE, [dest, evidence_secret(b"s")]) == BAD_ANSWER, "a secret must be 32 bytes"
    s32, p32 = b"s".ljust(32, b"\x00"), b"p".ljust(32, b"\x00")
    m = sample_note(release=sha256(s32), payout=sha256(p32), voids=[(parent_spk, 80_000)])
    Jm = lambda outs, lk=look: judge_spend(m, fake_spend(m, TRUE, outs), 0, lk)[0]
    assert Jm([dest, evidence_secret(s32)]) == SETTLED
    assert Jm([dest, evidence_secret(p32)]) == SETTLED
    assert Jm([dest, evidence_secret(b"\x07" * 32)]) == BAD_ANSWER
    k32 = b"k".ljust(32, b"\x00")
    assert judge_spend(sample_note(activate=sha256(k32)), fake_spend(sample_note(activate=sha256(k32)), TRUE,
                       [dest, evidence_secret(k32)]), 0, look)[0] == BAD_ANSWER, "the activation secret ends nothing"
    assert J(TRUE, [dest]) == BAD_ANSWER
    assert J(TRUE, [dest, evidence_ref("11" * 32, 0)]) == PAID_EARLIER
    assert J(TRUE, [dest, evidence_ref("22" * 32, 1)]) == VOID
    assert J(TRUE, [dest, evidence_ref("33" * 32, 0)]) == BAD_ANSWER
    assert J(TRUE, [dest, evidence_ref("44" * 32, 0)]) == BAD_ANSWER
    assert J(TRUE, [dest, evidence_ref("55" * 32, 0)]) == BAD_ANSWER
    assert J(TRUE, [dest, evidence_ref("66" * 32, 0)]) == BAD_ANSWER, "a pointer to nothing"
    assert J(TRUE, [dest, evidence_ref("11" * 32, 0)], None) == NEEDS_CHAIN
    assert J(TRUE, [dest, TxOut(0, bytes([0x6A, 5]) + ATAG + bytes([EV_SECRET]))]) == BAD_ANSWER
    wrong = fake_spend(n, TRUE, [dest])
    wrong.vin[0].witness[2] = marker_script(other)[:-1]
    assert judge_spend(n, wrong, 0, look)[0] == INVALID


@test
def a_secret_is_32_bytes():
    """Hole 12. The judge reads a secret only if it is 32 bytes. The keeper must hold itself to the same.

    A user picks a release hash whose secret is 31 bytes, turns the note into a new one, and "opens" the
    secret. If the keeper took that as the end of the old note, a demand on the old note would leave it
    with a secret no answer can carry: a default, or a second payment. So such a thing is not a secret.
    """
    dest = TxOut(900, p2wsh(single_key_script(KEEPER.pub)))
    for odd in (b"", b"\x07", b"\x07" * 31, b"\x07" * 33, b"\x07" * 64, b"\x07" * 80):
        K = fresh_keeper()
        n, _ = K.new_deposit(USER.pub, 100_000, sha256(odd), "odd")
        K.deposit_collected(n.hash())
        [(c, _)] = K.reissue(n.hash(), [spec(2, 100_000)])
        K.learn(odd)
        assert K.recs[n.hash()].state == REISSUED and K.recs[c.hash()].state == DORMANT, len(odd)
        assert odd not in K.secrets.values()
        assert plan_for(K, c.hash(), odd, NoChain())[0] == "ignore", "no demand can carry that as its tag"
        assert plan_for(K, n.hash(), K.deposit_secret(n.hash()), NoChain()) == ("pay",), "the old note is still owed"
        # and this is why: shown in an answer, it reads as nothing
        m = sample_note(release=sha256(odd))
        assert judge_spend(m, fake_spend(m, TRUE, [dest, evidence_secret(odd)]), 0, None)[0] == BAD_ANSWER, len(odd)
    K = fresh_keeper()  # the same steps with a real secret end the old note and wake the new one
    n = live(K, 1)
    [(c, _)] = K.reissue(n.hash(), [spec(2, 100_000)])
    K.learn(secret_of(1))
    assert K.recs[n.hash()].state == DEAD and K.recs[c.hash()].state == LIVE and len(secret_of(1)) == SECRET_BYTES


@test
def a_hash_lock_opens_only_to_32_bytes():
    """Hole 12, on the chain. The coin that stands in for a Lightning payment opens to a 32-byte secret only.

    Lightning's own scripts check the length. Without the check a user could take the keeper's payment
    with a 31-byte secret, and a keeper could collect a deposit with a 33-byte one. Either way one side
    holds a secret that no answer and no demand can carry.
    """
    from chain import Chain

    chain, payer, taker = Chain(), Key("h-payer"), Key("h-taker")
    ps = single_key_script(payer.pub)
    for size in (31, 33, 1, 32):
        secret = bytes([size]) * size
        hs = htlc_script(sha256(secret), taker.pub, payer.pub, 12)
        coin = chain.faucet(p2wsh(ps), 100_000)
        lock = Tx(vin=[TxIn(coin[0], coin[1])], vout=[TxOut(50_000, p2wsh(hs)), TxOut(50_000 - FEE, p2wsh(ps))])
        lock.vin[0].witness = [sign_input(payer, lock, 0, ps, coin[2]), ps]
        assert chain.submit(lock).ok
        took = chain.submit(htlc_claim(hs, taker, (lock.txid, 0, 50_000), secret, p2wsh(ps))).ok
        assert took == (size == SECRET_BYTES), size


@test
def a_coinbase_cannot_be_a_demand():
    """Hole 13. A miner can give its own coinbase transaction the two outputs of a demand.

    Nobody can spend a coinbase output for 100 blocks, the keeper included, while the window would run
    from the demand's block as usual. With a window of 100 blocks or less the keeper would never have a
    block of its own to answer in. So a coinbase is not a demand: no verdict, and no proof.
    """
    from chain import Chain
    from proof import build_default_proof, verify_default_proof
    from watcher import Watcher

    chain, coins = Chain(), Key("cb-coins")
    cs = single_key_script(coins.pub)
    k = b"\x0c" * 32
    n = sample_note(activate=sha256(k), nonce=b"\x0c" * 16)
    sig = sign_note(KEEPER, n)
    ordinary = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert check_demand(n, sig, ordinary) is None
    mined = Tx(vin=[TxIn("00" * 32, 0xFFFFFFFF, sequence=0xFFFFFFFF)],
               vout=[TxOut(1500, p2wsh(marker_script(n))), tag_output(k)], locktime=7)
    why = check_demand(n, sig, mined)
    assert why and "coinbase" in why, why
    chain._confirm(mined)  # a block whose miner chose these outputs
    chain.mine(n.window - 1)
    take = build_default(n, USER, (mined.txid, 0, 1500), p2wsh(cs))
    assert chain.submit(take).ok, "the model has no 100-block rule, so here the take-back goes through at once"
    [row] = [r for r in Watcher(chain, {mined.txid: (n, sig)}).scan() if r["demand_txid"] == mined.txid]
    assert row["outcome"] == INVALID, row
    assert not chain.submit(Tx(vin=[TxIn(*chain.faucet(b"", 5000)[:2])], vout=[TxOut(4000, p2wsh(cs))])).ok, \
        "the model refuses what its script checker cannot be asked, and does not wait for ever"
    good, why = verify_default_proof(build_default_proof(chain, n, sig, mined.txid), chain.merkle_root)
    assert not good and "coinbase" in why, why
    # The keeper's books: planning to pay such a thing would keep the next, valid demand waiting (rules K7, K9).
    K = fresh_keeper()
    m = live(K, 1)
    km = K.deposit_secret(m.hash())
    in_coinbase = Tx(vin=[TxIn("00" * 32, 0xFFFFFFFF, sequence=0xFFFFFFFF)],
                     vout=[TxOut(1500, p2wsh(marker_script(m))), tag_output(km)], locktime=8)
    plan = K.plan_answer(m.hash(), km, NoChain(), in_coinbase)
    assert plan[0] == "ignore" and "coinbase" in plan[1] and K.recs[m.hash()].state == LIVE, plan
    valid = build_demand(m, km, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert K.plan_answer(m.hash(), km, NoChain(), valid) == ("pay",)


@test
def judge_reads_the_branch_the_script_took():
    """A spend of the marker is the user's take-back when the script took its second branch.

    Nodes only pass on the plain forms of yes and no, 0x01 and empty. A miner can put any form in a
    block. The judge reads them the way the chain does, so a take-back is never read as an answer.
    """
    from chain import Chain

    n = sample_note()
    dest = TxOut(900, p2wsh(single_key_script(KEEPER.pub)))
    for no in (b"", b"\x00", b"\x80", b"\x00\x00", b"\x00\x80"):
        assert judge_spend(n, fake_spend(n, no, [dest]), 0, None)[0] == DEFAULT, no
        assert judge_spend(n, fake_spend(n, no, [TxOut(50_000, n.pay_spk())]), 0, None)[0] == DEFAULT, no
    for yes in (b"\x01", b"\x02", b"\x81", b"\x00\x01", b"\x80\x00"):
        assert judge_spend(n, fake_spend(n, yes, [dest]), 0, None)[0] == BAD_ANSWER, yes
    # the same on the chain: Bitcoin's rules accept a take-back whose "no" is a zero byte
    chain, coins = Chain(), Key("j-coins")
    cs = single_key_script(coins.pub)
    k = b"\x0e" * 32
    m = sample_note(activate=sha256(k), nonce=b"\x0e" * 16)
    demand = build_demand(m, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(demand).ok
    chain.mine(m.window - 1)
    take = build_default(m, USER, (demand.txid, 0, 1500), p2wsh(cs))
    take.vin[0].witness[1] = b"\x00"
    assert chain.submit(take).ok
    assert judge_spend(m, take, 0, None)[0] == DEFAULT


@test
def whoever_holds_the_old_address_can_void_the_new_notes():
    """Hole 8. A note made from somebody else's note can be voided by that somebody for the price of a fee.

    `voids` exists so one sum cannot be collected twice. It also means: the holder of the old note's key
    can pay the old address with its own coin and take the coin straight back. Every note made from the
    old one is then void. Harmless when old and new belong to the same user, which is the only case the
    protocol describes. The wallet refuses any other case (rule U5).
    """
    from chain import Chain
    from watcher import Watcher

    chain, K = Chain(), Keeper(KEEPER, 6, 1500)
    alice, bob, coins = Key("v-alice"), Key("v-bob"), Key("v-coins")
    cs = single_key_script(coins.pub)
    a_secret, b_release = b"\x31" * 32, sha256(b"\x32" * 32)
    old, _ = K.new_deposit(alice.pub, 50_000, sha256(a_secret), "alice's note")
    K.deposit_collected(old.hash())
    [(new, new_sig)] = K.reissue(old.hash(), [{"user": bob.pub, "amount": 50_000, "release": b_release, "label": "bob's"}])
    K.learn(a_secret)  # Alice opens her secret: her note ends and Bob's is live
    assert K.recs[new.hash()].state == LIVE
    agreed = dict(keeper=KEEPER.pub, user=bob.pub, amount=50_000, activate=old.release, release=b_release,
                  voids=[(old.pay_spk(), old.amount)], min_window=6, my_hashes=[b_release])
    assert any(b.startswith("U5") for b in check_note(new, new_sig, **agreed)), "Bob's wallet refuses: not his address"
    assert check_note(new, new_sig, **agreed, my_addresses=[old.pay_spk()]) == [], "fine if the old note were his own"
    # What happens if Bob takes it anyway. Alice pays her own old address, and takes the coin back.
    pay = pay_note(old, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(pay).ok
    assert chain.submit(spend_payout(old, alice, (pay.txid, 0, old.amount), p2wsh(cs))).ok
    demand = build_demand(new, a_secret, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(demand).ok
    assert K.plan_answer(new.hash(), a_secret, chain, demand) == ("ref", pay.txid, 0), "the honest keeper's books say: void"
    assert chain.submit(answer_with_ref(new, KEEPER, (demand.txid, 0, 1500), pay.txid, 0, p2wsh(cs))).ok
    [row] = Watcher(chain, {demand.txid: (new, new_sig)}).scan()
    assert row["outcome"] == VOID, row


@test
def a_wrong_note_filed_under_a_demand_hides_nothing():
    """Anybody can publish a note next to a demand, and a keeper would like the wrong one to be found first.

    The marker commits to its note, so a watcher can tell which published note the demand is about.
    """
    from chain import Chain
    from watcher import Watcher

    chain, coins = Chain(), Key("f-coins")
    cs = single_key_script(coins.pub)
    k = b"\x0f" * 32
    right = sample_note(activate=sha256(k), nonce=b"\x0f" * 16, label="the note demanded")
    wrong = sample_note(activate=sha256(k), nonce=b"\x10" * 16, label="some other note the keeper signed")
    demand = build_demand(right, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(demand).ok
    chain.mine(right.window - 1)
    assert chain.submit(build_default(right, USER, (demand.txid, 0, 1500), p2wsh(cs))).ok
    pairs = [(wrong, sign_note(KEEPER, wrong)), (right, sign_note(KEEPER, right))]
    for filed in (pairs, pairs[::-1], pairs[1]):
        [row] = Watcher(chain, {demand.txid: filed}).scan()
        assert (row["outcome"], row["note"]) == (DEFAULT, "the note demanded"), row
    [row] = Watcher(chain, {demand.txid: [pairs[0]]}).scan()
    assert row["outcome"] == INVALID, "with only the wrong note published there is nothing to judge by"
    unsigned = (right, sign_note(USER, right))  # the right note, filed with a signature that is not the keeper's
    [row] = Watcher(chain, {demand.txid: [unsigned, pairs[1]]}).scan()
    assert row["outcome"] == DEFAULT, "a bad signature filed first does not hide the good one behind it"
    [row] = Watcher(chain, {demand.txid: [unsigned]}).scan()
    assert row["outcome"] == INVALID and "never signed" in row["detail"]
    [row] = Watcher(chain, {demand.txid: []}).scan()
    assert row["outcome"] == UNKNOWN, "an empty list is nobody having published"


@test
def a_demand_must_match_the_note_exactly():
    n = sample_note(activate=sha256(b"\x0b" * 32))
    sig = sign_note(KEEPER, n)
    good = Tx(vin=[TxIn("dd" * 32, 0)], vout=[TxOut(1500, p2wsh(marker_script(n))), tag_output(b"\x0b" * 32)])
    assert check_demand(n, sig, good) is None
    assert "never signed" in check_demand(n, sign_note(USER, n), good)
    assert "for the chain" in check_demand(n, sig, good, "main"), "a test-chain note is no debt on the real chain"
    for mutate, word in [
        (lambda t: t.vout.__setitem__(0, TxOut(1499, t.vout[0].spk)), "holds"),
        (lambda t: t.vout.__setitem__(0, TxOut(1500, p2wsh(single_key_script(USER.pub)))), "does not belong"),
        (lambda t: t.vout.__setitem__(1, tag_output(b"\x0c" * 32)), "never activated"),
        (lambda t: t.vout.__setitem__(0, TxOut(1500, p2wsh(marker_script(sample_note(nonce=b"\x04" * 16))))), "does not belong"),
        (lambda t: t.vout.reverse(), "not a demand tag"),
        (lambda t: t.vout.pop(), "needs a marker"),
    ]:
        t = Tx(vin=[TxIn("dd" * 32, 0)], vout=list(good.vout))
        mutate(t)
        why = check_demand(n, sig, t)
        assert why and word in why, (word, why)


@test
def a_pointer_names_a_payment_that_is_already_there():
    """Section 7.2. A pointer counts only if the payment it names was confirmed no later than the answer.

    A keeper knows the id of a payment before it sends it. If a pointer at a payment still to come
    counted, a keeper could answer inside its window and pay whenever it liked, or never.
    """
    from chain import Chain
    from watcher import Watcher

    chain, coins = Chain(), Key("ptr-coins")
    cs, kc = single_key_script(coins.pub), single_key_script(KEEPER.pub)
    k = b"\x1a" * 32
    n = sample_note(activate=sha256(k), nonce=b"\x1a" * 16)
    sig = sign_note(KEEPER, n)
    later = pay_note(n, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))  # made and signed, not sent
    demand = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(demand).ok
    assert chain.submit(answer_with_ref(n, KEEPER, (demand.txid, 0, 1500), later.txid, 0, p2wsh(kc))).ok
    assert chain.submit(later).ok  # the payment arrives after the answer that pointed at it
    [row] = Watcher(chain, {demand.txid: (n, sig)}).scan()
    assert row["outcome"] == BAD_ANSWER and "paid later" in row["detail"], row
    again = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(again).ok
    assert chain.submit(answer_with_ref(n, KEEPER, (again.txid, 0, 1500), later.txid, 7, p2wsh(kc))).ok
    verdicts = {r["demand_txid"]: r["outcome"] for r in Watcher(chain, {again.txid: (n, sig)}).scan()}
    assert verdicts[again.txid] == BAD_ANSWER, "an output number the transaction does not have is a pointer at nothing"


# ------------------------------------------------------------------ the adapter in front of a node


@test
def a_reorg_while_the_chain_is_read_leaves_nothing_of_the_old_fork():
    """Hole 51, found by reader B of the sixth review pass (docs/review-6/).

    node_chain.py reads a node's blocks by height. A reorg between two of its questions left a block of the old fork
    at one height with the new chain above it. To find a reorg it compares hashes from the top down and stops at the
    first that matches, so the dead block was never looked at again: a watcher, or a keeper's software, went on seeing
    transactions that are not in the chain. A block has to name the one before it now, or the reading starts again.
    """
    from btc import dsha, merkle_root
    from node_chain import NodeChain

    def coinbase(i):
        return Tx(vin=[TxIn("00" * 32, 0xFFFFFFFF, sequence=0xFFFFFFFF)], vout=[TxOut(1, b"\x51")], locktime=i)

    def fork(blocks, *numbers):  # blocks that name each other, with one transaction each: (hash, raw block, its transactions)
        for i in numbers:
            header = ((2).to_bytes(4, "little") + (blocks[-1][0] if blocks else bytes(32)) + merkle_root([coinbase(i).txid])
                      + i.to_bytes(12, "little"))
            blocks = blocks + [(dsha(header), header + b"\x01" + coinbase(i).ser(), [coinbase(i).txid])]
        return blocks

    start = fork([], 0, 1, 2)
    old, new = fork(start, 13, 14, 15), fork(start, 23, 24, 25, 26)
    for switches_at in range(len(old)):  # the node takes the other fork just after it has handed over this block
        best = [old]

        def rpc(method, *args):
            if method == "getblockcount":
                return len(best[0]) - 1
            if method == "getblockhash":
                return best[0][args[0]][0][::-1].hex()
            raw = next(r for h, r, _txids in old + new if h[::-1].hex() == args[0])
            if args[0] == old[switches_at][0][::-1].hex():
                best[0] = new
            return raw.hex()

        chain = NodeChain(rpc, mine_address="nobody")
        chain.height, chain.get_tx(coinbase(1).txid)  # whatever it has read by now, it is asked again
        assert [[t.txid for t in txs] for _h, txs in chain.blocks_from()] == [txids for _h, _raw, txids in new], \
            f"a dead block was kept when the node changed forks after it had handed over block {switches_at}"
        assert chain.get_tx(coinbase(13).txid) is None and chain.get_tx(coinbase(26).txid)[1] == 6


# ------------------------------------------------------------------ a random attacker against the keeper's books


class LooseChain:
    """Outputs appear only when confirm() is called, so the attacker can act in between."""

    def __init__(self):
        self.confirmed, self.pending, self.known, self.n = {}, [], set(), 0

    def broadcast(self, spk, value, vout=0):
        self.n += 1
        txid = sha256(b"tx%d" % self.n).hex()
        self.pending.append((txid, spk, value, vout))
        return txid

    def confirm(self):
        for txid, spk, value, vout in self.pending:
            self.confirmed.setdefault(spk, []).append((txid, vout, value, self.n))
            self.known.add(txid)
        self.pending = []

    def drop(self, txid) -> bool:
        """A transaction that has not confirmed is replaced away for good. False if it has confirmed already."""
        left = [t for t in self.pending if t[0] != txid]
        dropped, self.pending = len(left) != len(self.pending), left
        return dropped

    def outputs_to(self, spk):
        return list(self.confirmed.get(spk, []))

    def get_tx(self, txid):
        return (None, 0) if txid in self.known else None


INSIDE = [0]  # how often the random attacker got an invoice of the keeper's own paid


def attack_once(rng: random.Random, steps: int):
    """One random attack. The attacker is every user and every payee at once, and never plays fair.

    It also plays the keeper's own software getting things wrong, wherever the books can tell from
    what they hold: a call about a note they never signed, a deposit "collected" that is no deposit
    (hole 15), a request for no new notes at all, an invoice of the keeper's own paid for any note at
    all (rule K14). What the books cannot tell is left honest: a deposit is called collected only
    when it was, a payment failed only when it did.

    Two things are checked after every step. The keeper never pays out more than it took in, in all
    and for each deposit by itself. And the books never contradict their own rules, by their own audit,
    whether or not money has moved yet.
    """
    K, chain = Keeper(Key("fuzz-keeper"), 6, 1500), LooseChain()
    took_in = paid_out = 0
    notes, act, rel, pay = {}, {}, {}, {}  # hash -> note / activation secret / release secret / payout secret
    unpaid = set()  # deposits the keeper signed for and has not collected: nothing is owed on them
    root, paid = {}, {}  # note hash -> the deposit it comes from; deposit -> sats paid out for it and all made from it
    flights = []  # Lightning payments under way: (note hash, secret that the payee would open)
    sent = {}  # note hash -> txid of the keeper's on-chain payment of it, for as long as that could be abandoned
    own = {}  # note hash -> the unpaid deposit whose invoice it names (rule K14)
    count = [0]

    def secret(tag):
        """Mostly a real secret. Sometimes one of a length no answer or demand could carry (hole 12)."""
        count[0] += 1
        s = sha256(b"%s%d" % (tag, count[0]))
        return s if rng.random() < 0.9 else rng.choice([s[:31], s + b"\x00", s[:1]])

    def pays(h, sats):
        """The keeper paid this many sats for note h. A minus means a payment that will never confirm."""
        nonlocal paid_out
        paid_out += sats
        paid[root[h]] = paid.get(root[h], 0) + sats

    def check_books():
        assert paid_out <= took_in, f"the keeper paid out {paid_out} but only took in {took_in}"
        # The same, deposit by deposit. A total over all deposits would let one note be paid twice for as
        # long as some other note was still owed.
        for d, sats in paid.items():
            came_in = 0 if d in unpaid else notes[d].amount
            assert sats <= came_in, f"a deposit that brought in {came_in} sats has had {sats} paid out for it"
        wrong = K.audit()
        assert not wrong, f"the books contradict their own rules: {wrong[0]}"

    def pay_inside(h):
        """The keeper's software pays an invoice of the keeper's own by opening its secret (rule K14). It asks
        for any note at all. Where it is done, no money came in: the deposit note that wakes is paid for by
        the note that ends, and belongs to that note's deposit from here on."""
        K.pay_own_invoice(h)
        d = own.pop(h)
        assert d in unpaid, "the books paid an invoice of their own twice"
        unpaid.discard(d)
        root[d], act[d] = root[h], K.deposit_secret(d)
        INSIDE[0] += 1

    def demand(h):
        nonlocal paid_out
        n = notes[h]
        if len(act[h]) != SECRET_BYTES:
            return "no demand"  # its tag would have to carry a secret of the wrong length: nobody can post it
        plan = K.plan_answer(h, act[h], chain, demand_for(n, act[h]))
        if plan[0] == "ignore":
            assert h in unpaid, f"the keeper ignored a demand that opens the note: {plan[1]}"
        elif plan[0] == "pay":
            txid = sent[h] = chain.broadcast(n.pay_spk(), n.amount)
            K.record_on_chain_payment(h, txid, 0)
            pays(h, n.amount)
        elif plan[0] == "secret":
            assert sha256(plan[1]) in n.settle_hashes() and len(plan[1]) == SECRET_BYTES, \
                "the keeper planned an answer the judge would reject"
        elif plan[0] == "ref":
            hits = [o for o in chain.outputs_to(n.pay_spk()) if o[:2] == plan[1:] and o[2] >= n.amount]
            hits += [o for spk, vmin in n.voids for o in chain.outputs_to(spk) if o[:2] == plan[1:] and o[2] >= vmin]
            assert hits, "the keeper pointed at a payment the judge would reject"
            assert plan[2] <= MAX_POINTER_VOUT, "the keeper planned a pointer that cannot be written"
        else:
            assert plan[0] == "wait", plan
        return plan[0]

    for _ in range(steps):
        move = rng.choice(["deposit", "deposit", "reissue", "reissue", "reissue", "open", "withdraw", "pay",
                           "settle", "settle", "demand", "demand", "demand", "payout", "confirm", "abandon",
                           "again", "stranger", "collect", "collect", "none", "nobody", "inside", "inside",
                           "pay a user", "pay a user", "pay a user"])
        some = rng.choice(list(notes)) if notes else None
        try:
            if move == "deposit":
                amount, s = rng.randint(1_000, 100_000), secret(b"rel")
                if rng.random() < 0.1:
                    K.learn(s)  # the secret is shown first; a note on it would be born ended, so none is signed
                n, _ = K.new_deposit(Key("fz").pub, amount, sha256(s), "d")
                notes[n.hash()], rel[n.hash()], root[n.hash()] = n, s, n.hash()
                if rng.random() < 0.75:
                    K.deposit_collected(n.hash())
                    took_in += amount
                    act[n.hash()] = K.deposit_secret(n.hash())
                else:  # signed for and not paid: the user does not know the secret that wakes it, and guesses
                    unpaid.add(n.hash())
                    act[n.hash()] = sha256(b"a guess at the keeper's secret")
            elif move == "inside" and some:
                pay_inside(some)
            elif move == "pay a user" and some:
                # The whole path, in one move: another user of this keeper asks for a deposit note, the holder
                # of a note has that deposit's invoice paid from it, opens the old secret, and the keeper opens
                # its own. Any step may be left out or done wrongly; what follows must be refused or come out whole.
                amount = rng.randint(1000, max(1000, notes[some].amount))
                s_b = secret(b"rel")
                d, _ = K.new_deposit(Key("fz").pub, amount, sha256(s_b), "d")
                dh = d.hash()
                notes[dh], rel[dh], root[dh], act[dh] = d, s_b, dh, sha256(b"a guess at the keeper's secret")
                unpaid.add(dh)
                parts = [(amount if rng.random() < 0.9 else amount + rng.choice([-1, 1, 1000]), secret(b"rel"), dh)]
                if notes[some].amount - amount >= 1000 and rng.random() < 0.9:
                    parts.append((notes[some].amount - amount, secret(b"rel"), None))
                kids = K.reissue(some, [{"user": Key("fz").pub, "amount": a, "release": sha256(s),
                                         "payout": notes[to].activate if to else None} for a, s, to in parts])
                for (c, _), (a, s, to) in zip(kids, parts):
                    notes[c.hash()], act[c.hash()], rel[c.hash()], root[c.hash()] = c, rel[some], s, root[some]
                    if to:
                        assert notes[to].amount == a, "the books let a note name an invoice of their own for another amount"
                        own[c.hash()] = to
                if rng.random() < 0.9:
                    K.learn(rel[some])
                if rng.random() < 0.9:
                    pay_inside(kids[0][0].hash())
            elif move == "collect" and some:
                # The keeper's software says a deposit was collected. True only of a deposit not yet collected,
                # and then the money came in. Of any other note the books must refuse it or change nothing.
                K.deposit_collected(some)
                assert some not in own.values(), "the books let a deposit that a note of theirs is to pay be collected from outside"
                if some in unpaid:
                    unpaid.discard(some)
                    took_in += notes[some].amount
                    act[some] = K.deposit_secret(some)
            elif move == "none" and some:
                assert K.reissue(some, []) != [], "the books turned a note into no notes at all"
            elif move == "nobody":
                # A call about a note the keeper never signed. Refused, every time, and never a crash.
                ghost = sha256(b"no such note %d" % rng.randrange(10 ** 6))
                call = rng.choice([K.deposit_secret, K.deposit_collected, K.begin_withdrawal, K.begin_payment,
                                   K.payment_failed, K.begin_on_chain_payout, K.on_chain_payout_abandoned, K.pay_guard,
                                   lambda h: K.reissue(h, [{"user": Key("fz").pub, "amount": 5000, "release": h}]),
                                   lambda h: K.record_on_chain_payment(h, "aa" * 32, 0)])
                try:
                    call(ghost)
                except Refused:
                    pass
                except Exception as e:
                    raise AssertionError(f"the books broke on a note they never signed: {type(e).__name__}: {e}") from e
                else:
                    raise AssertionError("the books acted on a note they never signed")
                assert K.plan_answer(ghost, ghost, chain, demand_for(sample_note(), ghost))[0] == "ignore"
            elif move == "reissue" and some:
                parts, left = [], notes[some].amount
                for _ in range(rng.randint(1, 3)):
                    roll = rng.random()
                    if roll < 0.85:
                        a = rng.randint(1000, max(1000, left))  # an honest-looking split
                    elif roll < 0.93:
                        a = left + rng.randint(1, 5)  # more than is left
                    else:
                        a = rng.randint(1, 999)  # dust
                    left = max(0, left - a)
                    s = secret(b"rel")
                    ps = secret(b"inv") if rng.random() < 0.4 else None
                    parts.append((a, s, ps, None))
                if unpaid and rng.random() < 0.4:
                    # One new note is to pay the invoice of a deposit the keeper has not collected: another
                    # user of the same keeper. Mostly for that deposit's amount, sometimes for some other.
                    d = rng.choice(sorted(unpaid))
                    a = notes[d].amount if rng.random() < 0.8 else rng.randint(1000, 100_000)
                    parts[-1] = (a, parts[-1][1], None, d)
                kids = K.reissue(some, [{"user": Key("fz").pub, "amount": a, "release": sha256(s),
                                         "payout": notes[d].activate if d else sha256(ps) if ps else None}
                                        for a, s, ps, d in parts])
                for (c, _), (a, s, ps, d) in zip(kids, parts):
                    notes[c.hash()], act[c.hash()], rel[c.hash()], root[c.hash()] = c, rel[some], s, root[some]
                    if ps:
                        pay[c.hash()] = ps
                    if d:
                        assert notes[d].amount == a, "the books let a note name an invoice of their own for another amount"
                        assert d not in own.values(), "the books let two notes name one invoice of their own"
                        own[c.hash()] = d
            elif move == "open" and some:
                K.learn(rng.choice([rel[some]] + ([pay[some]] if some in pay else [])))
            elif move == "withdraw" and some:
                K.pay_guard(K.begin_withdrawal(some))
                flights.append((some, rel[some]))
            elif move == "pay" and some:
                K.pay_guard(K.begin_payment(some))
                assert some not in own, "the books let an invoice of the keeper's own be paid over Lightning"
                flights.append((some, pay[some]))
            elif move == "settle" and flights:
                h, s = flights.pop(rng.randrange(len(flights)))
                # The payee takes the money, which opens the secret. A Lightning payment opens to 32 bytes only.
                if len(s) == SECRET_BYTES and rng.random() < 0.6:
                    pays(h, notes[h].amount)
                    K.learn(s)
                else:
                    K.payment_failed(h)
            elif move == "demand" and some:
                demand(some)
            elif move == "payout" and some:
                K.begin_on_chain_payout(some)
                txid = sent[some] = chain.broadcast(notes[some].pay_spk(), notes[some].amount)
                K.record_on_chain_payment(some, txid, 0)
                pays(some, notes[some].amount)
            elif move == "abandon" and some in sent:
                # The keeper's payment of this note is replaced away before it confirms, and the keeper is told.
                # Only a payment that truly can no longer confirm is abandoned: the books are warned about the rest.
                if chain.drop(sent.pop(some)):
                    K.on_chain_payout_abandoned(some)
                    pays(some, -notes[some].amount)
            elif move == "confirm":
                chain.confirm()
            elif move == "again" and some:
                # Ask for a payment once more, for either hash of the note, hoping one is already in flight.
                # This goes straight to rule K6, as it would in a keeper that trusts that rule alone.
                which = rng.choice(["release"] + (["payout"] if some in pay else []))
                K.pay_guard(notes[some].release if which == "release" else notes[some].payout)
                flights.append((some, rel[some] if which == "release" else pay[some]))
            elif move == "stranger" and some:
                # Somebody pays a note's address with their own money, sometimes at an output number
                # that a pointer cannot name. It is not the keeper's money, so the books do not count it.
                chain.broadcast(notes[some].pay_spk(), notes[some].amount, vout=rng.choice([0, 1, 255, 256, 300, 70_000]))
        except Refused:
            pass
        # A payment the keeper refused to guard must not stay "in flight".
        for h in [h for h, r in K.recs.items() if r.state == PAYING and all(f[0] != h for f in flights)]:
            K.payment_failed(h)
        check_books()

    # The endgame: every payment settles, everything confirms, and the attacker demands every note, twice.
    for h, s in flights:
        if len(s) == SECRET_BYTES and rng.random() < 0.5:
            pays(h, notes[h].amount)
            K.learn(s)
        else:
            K.payment_failed(h)
    chain.confirm()
    for _round in range(2):
        for h in list(notes):
            demand(h)
        chain.confirm()
        check_books()
    for h in notes:
        assert demand(h) in ("secret", "ref", "no demand", "ignore"), \
            "after everything settled, no note may be owed twice or left hanging"
    check_books()
    return took_in, paid_out


@test
def a_random_attacker_cannot_drain_the_keeper():
    rng = random.Random(1591)
    runs, total_in, total_out, with_one = 4000, 0, 0, 0
    INSIDE[0] = 0
    for _ in range(runs):
        before = INSIDE[0]
        i, o = attack_once(rng, rng.randint(5, 60))
        total_in, total_out, with_one = total_in + i, total_out + o, with_one + (INSIDE[0] > before)
    assert total_out <= total_in
    print(f"        {runs} random attacks; the keeper took in {total_in} sats and paid out {total_out}, never more than it held")
    # A path the attacker never takes is a path nobody tested. This one is counted.
    assert with_one * 10 >= runs, f"only {with_one} of {runs} runs paid an invoice of the keeper's own (rule K14)"
    print(f"        in {with_one} of them one user paid another through the keeper's own invoice, {INSIDE[0]} times in all")


# ------------------------------------------------------------------ the proof format, on the chain model


def proofs_on_chain():
    from chain import Chain
    from proof import DefaultProof, build_default_proof, verify_default_proof, verify_default_proof_file

    chain = Chain()
    K, user, coins = Keeper(KEEPER, 6, 1500), Key("p-user"), Key("p-coins")
    cs = single_key_script(coins.pub)
    n, sig = K.new_deposit(user.pub, 40_000, sha256(b"\x21" * 32), "proof-note")
    K.deposit_collected(n.hash())
    k = K.deposit_secret(n.hash())
    demand = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(demand).ok
    assert "nothing to prove yet" in raises(ValueError, lambda: build_default_proof(chain, n, sig, demand.txid))
    chain.mine(5)
    take = build_default(n, user, (demand.txid, 0, 1500), p2wsh(cs))
    assert chain.submit(take).ok
    p = build_default_proof(chain, n, sig, demand.txid)
    root = chain.merkle_root
    good, why = verify_default_proof(DefaultProof.from_json(p.to_json()), root)
    assert good and why.startswith(DEFAULT), why
    assert tx_from_hex(p.demand_tx).txid == demand.txid and tx_from_hex(p.spend_tx).ser() == take.ser()

    def broken(**change):
        q = DefaultProof.from_json(p.to_json())
        for key, value in change.items():
            setattr(q, key, value)
        return verify_default_proof(q, root)

    bigger = Note.decode(p.note.encode())
    bigger.amount *= 10
    other, _ = K.new_deposit(user.pub, 40_000, sha256(b"\x22" * 32), "other")
    cases = {
        "the amount in the note is changed": broken(note=bigger.encode().decode()),
        "a different note is swapped in": broken(note=other.encode().decode()),
        "the signature is from someone else": broken(keeper_sig=sign_note(user, n).hex()),
        "the demand is said to be in another block": broken(demand_height=p.demand_height + 1),
        "the take-back is said to be in another block": broken(spend_height=p.spend_height - 1),
        "the take-back is swapped for the demand": broken(spend_tx=p.demand_tx),
        "the demand is swapped for the take-back": broken(demand_tx=p.spend_tx),
        "the note is not valid JSON": broken(note="{"),
        "a transaction is cut short": broken(spend_tx=p.spend_tx[:-8]),
        "a made-up Merkle branch is added": broken(demand_branch=["00" * 32]),
    }
    refused = []

    def refuse(result, what, word=""):
        ok, why = result
        assert not ok and word in why, (what, why)
        refused.append(what)

    for what, result in cases.items():
        refuse(result, what)
    refuse(verify_default_proof(p, root, chain_id="main"), "a test-chain proof says nothing about the real chain")
    # the proof is about the key in the note, and about no other keeper
    assert verify_default_proof(p, root, keeper=KEEPER.pub)[0]
    refuse(verify_default_proof(p, root, keeper=user.pub), "a proof about one key shown as a proof about another", "different keeper")
    # a transaction that never got into a block proves nothing, whatever it says (this one states too short a wait)
    early = build_default(n, user, (demand.txid, 0, 1500), p2wsh(cs), sequence=n.window - 1)
    refuse(broken(spend_tx=early.ser().hex()), "a take-back that is in no block", "is not in block")
    # an answer that points at a payment that does not exist is a default, and only the chain can show it
    from watcher import Watcher
    kc = single_key_script(KEEPER.pub)
    demand3 = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(demand3).ok
    assert chain.submit(answer_with_ref(n, KEEPER, (demand3.txid, 0, 1500), "ee" * 32, 0, p2wsh(kc))).ok
    p3 = build_default_proof(chain, n, sig, demand3.txid)
    refuse(verify_default_proof(p3, root), "a pointer at nothing, checked with headers only", NEEDS_CHAIN)
    with_chain = Watcher(chain, {}).output_at
    good, why = verify_default_proof(p3, root, lookup_output=with_chain)
    assert good and why.startswith(BAD_ANSWER), why
    verdicts = {r["demand_txid"]: r["outcome"] for r in Watcher(chain, {demand3.txid: (n, sig)}).scan()}
    assert verdicts[demand3.txid] == BAD_ANSWER, "a watcher with the chain calls it what it is"
    # an answered demand is not a default
    demand2 = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(demand2).ok
    ans = answer_with_payment(n, KEEPER, (demand2.txid, 0, 1500), chain.faucet(p2wsh(kc), 100_000), kc, p2wsh(kc))
    assert chain.submit(ans).ok
    refuse(verify_default_proof(build_default_proof(chain, n, sig, demand2.txid), root), "a demand that was paid", PAID)
    # a real transaction from a real block, which spends some other marker, in the place of the take-back
    oh, oi, ob = chain.merkle_branch(ans.txid)
    refuse(broken(spend_tx=ans.ser().hex(), spend_height=oh, spend_index=oi, spend_branch=[b.hex() for b in ob]),
           "a second transaction that does not spend this demand's marker", "does not spend the demand's marker")
    # and neither is a demand answered with a true pointer, with or without the chain at hand
    demand4 = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(demand4).ok
    assert chain.submit(answer_with_ref(n, KEEPER, (demand4.txid, 0, 1500), ans.txid, 0, p2wsh(kc))).ok
    p4 = build_default_proof(chain, n, sig, demand4.txid)
    refuse(verify_default_proof(p4, root), "a true pointer, checked with headers only", NEEDS_CHAIN)
    refuse(verify_default_proof(p4, root, lookup_output=with_chain), "a true pointer, checked with the chain", PAID_EARLIER)

    # Hole 14. A proof file is text from a stranger, and a Merkle branch does not cover a witness.
    # (a) Heights counted from the end. Headers kept in a plain list would take -1 for the last block.
    headers = [chain.merkle_root(h) for h in range(chain.height + 1)]
    listed = headers.__getitem__
    assert verify_default_proof(p, listed)[0] and not verify_default_proof(p4, listed, lookup_output=with_chain)[0]
    for field in ("spend_height", "demand_height"):
        alias = DefaultProof.from_json(p4.to_json())
        setattr(alias, field, getattr(alias, field) - len(headers))  # the same block, named by a negative number
        assert listed(getattr(alias, field)) == listed(getattr(p4, field))
        refuse(verify_default_proof(alias, listed, lookup_output=with_chain),
               f"a true pointer made to look false: {field} counted from the end", "cannot be read")
    # (b) The witness in the file. A paying answer that came late, and whose input happens to state a wait,
    #     has every covered field a take-back has. Emptying the chooser in the file must not make it a default.
    demand5 = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(demand5).ok
    chain.mine(n.window - 1)
    kcoin = chain.faucet(p2wsh(kc), 100_000)
    late = Tx(vin=[TxIn(demand5.txid, 0, n.window), TxIn(kcoin[0], kcoin[1])],
              vout=[TxOut(n.amount, n.pay_spk()), TxOut(kcoin[2] + 1500 - n.amount - FEE, p2wsh(kc))])
    late.vin[0].witness = [sign_input(KEEPER, late, 0, marker_script(n), 1500), TRUE, marker_script(n)]
    late.vin[1].witness = [sign_input(KEEPER, late, 1, kc, kcoin[2]), kc]
    assert chain.submit(late).ok
    p5 = build_default_proof(chain, n, sig, demand5.txid)
    refuse(verify_default_proof(p5, root), "a late paying answer", PAID)
    bent = tx_from_hex(p5.spend_tx)
    bent.vin[0].witness[1] = FALSE
    assert bent.txid == late.txid, "the id, and so the Merkle branch, does not cover the witness"
    refuse(verify_default_proof(DefaultProof(**{**p5.__dict__, "spend_tx": bent.ser().hex()}), root),
           "a paying answer with the chooser emptied in the file, to look like a take-back", PAID)
    #     The other way round: a true take-back with the chooser set in the file, to say "the keeper took it".
    #     The checker does not read the witness, so the file cannot put a keeper's hand where there was none.
    plain = verify_default_proof(p, root)
    assert plain[0] and plain[1].startswith(DEFAULT + ":"), plain
    framed = tx_from_hex(p.spend_tx)
    framed.vin[0].witness[1] = TRUE
    assert verify_default_proof(DefaultProof(**{**p.__dict__, "spend_tx": framed.ser().hex()}), root) == plain
    #     What the checker says about a spend that shows nothing, from the covered fields alone.
    demand6 = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(demand6).ok
    assert chain.submit(answer_with_nothing(n, KEEPER, (demand6.txid, 0, 1500), p2wsh(kc))).ok
    good, why = verify_default_proof(build_default_proof(chain, n, sig, demand6.txid), root)
    assert good and why.startswith(BAD_ANSWER), "no wait stated on the input: only the keeper can have made this spend"
    demand7 = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(demand7).ok
    chain.mine(n.window - 1)
    dressed = Tx(vin=[TxIn(demand7.txid, 0, n.window)], vout=[TxOut(1500 - FEE, p2wsh(kc))])
    dressed.vin[0].witness = [sign_input(KEEPER, dressed, 0, marker_script(n), 1500), TRUE, marker_script(n)]
    assert chain.submit(dressed).ok  # the keeper's own empty spend, made late and dressed like a take-back
    good, why = verify_default_proof(build_default_proof(chain, n, sig, demand7.txid), root)
    assert good and why.startswith(DEFAULT + ":"), "a default, and the file does not say whose hand took the marker"
    assert Watcher(chain, {demand7.txid: (n, sig)}).scan()[-1]["outcome"] == BAD_ANSWER, "the watcher sees the witness"
    #     A way of looking outputs up that fails, or that takes the wrong arguments, is a failed check and not a crash.
    def node_is_down(txid, vout, max_height):
        raise ConnectionError("the node is down")
    refuse(verify_default_proof(p4, root, lookup_output=node_is_down), "a pointer, with the node down", "could not be followed")
    refuse(verify_default_proof(p4, root, lookup_output=lambda txid, vout: None),
           "a pointer, with a lookup of the wrong shape", "could not be followed")
    # (c) Fields of the wrong kind are a failed proof, not a crash.
    not_text, not_a_list, not_a_hash = "is not text", "is not a list of at most", "not a 32-byte hash in hex"
    for field, junk, word in [
            ("demand_height", "5", ""), ("demand_height", 5.0, ""), ("spend_height", None, ""), ("spend_height", True, ""),
            ("spend_height", 10 ** 6, ""), ("demand_index", "0", ""), ("spend_index", 0.5, ""), ("spend_index", 10 ** 30, ""),
            ("demand_index", -7, ""), ("demand_branch", "00" * 32, not_a_list), ("spend_branch", ["zz" * 32], ""),
            ("spend_branch", [7], not_a_hash), ("demand_branch", ["00" * 32] * 33, not_a_list), ("note", 5, not_text),
            ("keeper_sig", None, not_text), ("demand_tx", b"\x00", not_text), ("spend_tx", ["00"], not_text)]:
        refuse(verify_default_proof(DefaultProof(**{**p.__dict__, field: junk}), listed), f"{field} set to {junk!r}", word)
    whole = json.loads(p.to_json())
    for what, text in [("a list", "[]"), ("not JSON", "{"), ("a number", "7"),
                       ("a field missing", json.dumps({f: v for f, v in whole.items() if f != "note"})),
                       ("a field too many", json.dumps({**whole, "extra": 1}))]:
        raises(ValueError, lambda: DefaultProof.from_json(text))
        refuse(verify_default_proof_file(text, listed), f"a file that is {what}", "not a default proof")
    assert verify_default_proof_file(p.to_json(), listed)[0]
    # (d) Hole 57. An entry of a branch is 32 bytes, and 64 characters are not always that: Python's reader of hex skips
    #     spaces. With a shorter one at the bottom, a tiny transaction that begins with the demand's id passes for the pair
    #     of ids above it, and a demand that is in no block is in this one.
    rest = bytes(range(30))
    tiny = dsha(bytes.fromhex(demand.txid)[::-1] + rest)[::-1].hex()  # the id of a transaction of 62 bytes
    block = ["11" * 32, tiny, "22" * 32]
    entries = [rest.hex() + " " * 4] + [b.hex() for b in merkle_branch(block, 1)]
    assert demand.txid not in block and all(len(e) == 64 for e in entries) and len(bytes.fromhex(entries[0])) == 30
    refuse(verify_default_proof(DefaultProof(**{**p.__dict__, "demand_index": 1 << 1, "demand_branch": entries}),
                                lambda h: merkle_root(block) if h == p.demand_height else root(h)),
           "a demand in no block, under an entry of 30 bytes and four spaces", not_a_hash)
    return len(refused)


@test
def a_default_proof_cannot_be_forged_or_bent():
    n = proofs_on_chain()
    print(f"        {n} false proofs, all refused")


if __name__ == "__main__":
    print(f"\n{len(PASSED)} test groups passed")
    sys.exit(0)

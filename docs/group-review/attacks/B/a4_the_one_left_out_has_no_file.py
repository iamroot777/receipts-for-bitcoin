"""The keeper pays everybody but one, and answers the group the cheapest way there is: one pointer at its one payment. X, who was left out, has no file.

The page: "An answer that leaves one note out counts against the keeper for that note and for no other", and "One file shows a default to a checker
with block headers, as now". For a watcher with the chain the first holds. But the pointer that is there for the 249 others is a pointer in the file of
X as well, and a checker with headers cannot follow it (SPEC 14, first limit). Today a keeper that wants this has to point at nothing, for the very
note it did not pay. In a group the ordinary answer does it.

Three files are tried for X: as SPEC 14 has it; with the payment itself put into the file; and the same against an answer to which the keeper has added
33 bytes, a pointer at nothing. Last, a form of the answer in which a pointer says whom it is for, so that what is shown for others is not in the way.
"""
from group_judge import *
from btc import Key, sign_input, single_key_script
from receipts import pay_plain

keeper, poster, purse = Key("a4-keeper"), Key("a4-poster"), Key("a4-purse")
cs, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))
kcs, kspk = single_key_script(keeper.pub), p2wsh(single_key_script(keeper.pub))
W, PEOPLE = 144, 250
notes = []
for i in range(PEOPLE):
    k, r = sha256(b"a4-k%d" % i), sha256(b"a4-r%d" % i)
    n = GroupNote(keeper=keeper.pub, user=Key(f"a4-user{i}").pub, amount=20_000, activate=sha256(k), release=sha256(r), window=W, marker_min=1_500,
                  nonce=i.to_bytes(16, "big"), label=f"n{i}")
    notes.append((n, sign_note(keeper, n), k))
X, X_sig, X_k = notes[77]
OTHERS = [x for x in notes if x[0] is not X]


def world(evidence_of):
    """The demand, the payment of all but X, and the keeper's answer with `evidence_of(payment, entries)` in it."""
    chain = Chain()
    g = Group(keeper, poster, W, GRACE, [(k, n.hash()) for n, _s, k in notes], 1_500 + 300 * (PEOPLE - 1))
    d = g.demand(chain.faucet(spk, 1_000_000), purse, cs, spk, 10_000)
    coin = chain.faucet(kspk, 50_000_000)
    assert chain.submit(d).ok
    pay = pay_plain([(n.pay_spk(), n.amount) for n, _s, _k in OTHERS], coin, keeper, kcs, kspk)
    assert chain.submit(pay).ok
    chain.mine(3)
    a = Tx(vin=[TxIn(d.txid, 0)], vout=[TxOut(g.marker - 10_000, kspk), data_output(evidence_of(pay, read_list(g.listed)[2]))])
    a.vin[0].witness = [sign_input(keeper, a, 0, g.script, g.marker), b"\x01", g.script]
    assert chain.submit(a).ok
    return chain, d, pay, a


def verdicts(chain, d):
    w = GroupWatcher(chain)
    return w.verdict(X, X_sig, d)[0], {w.verdict(n, sig, d)[0] for n, sig, _k in OTHERS}


def with_what_is_in_the_file(text):
    """A checker that follows a pointer if the payment is in the file, with its branch. One that is not there is not followed."""
    f = json.loads(text)
    have = {t.txid: t for t in map(tx_from_hex, f["more"])}
    shown = [d.hex() for o in tx_from_hex(f["spend"]).vout for kind, d in items(one_push(o.spk)) or [] if kind == EV_ONE_PAYMENT]
    return (lambda txid: have.get(txid)) if all(t in have for t in shown) else None


NOWHERE = bytes.fromhex("ab" * 32)
for what, evidence in (("one pointer, for the 249 others", lambda pay, _e: SHOWN + evidence_one_payment(pay.txid)),
                       ("the same, and 33 bytes more: a pointer at nothing", lambda pay, _e: SHOWN + evidence_one_payment(pay.txid) + bytes([4]) + NOWHERE)):
    chain, d, pay, a = world(evidence)
    mine, others = verdicts(chain, d)
    print(f"{what}: an answer of {a.vsize} vbytes")
    print(f"  a watcher with the chain: X reads {mine}; the 249 others {others}")
    plain = build_file(chain, X, X_sig, d.txid)
    good, why = check_file(plain, X, chain.merkle_root)
    print(f"  X's file as SPEC 14 has it, {len(plain):,} bytes: {good}: {why}")
    assert not good and mine == BAD_ANSWER and others == {PAID_EARLIER}
    fat = build_file(chain, X, X_sig, d.txid, with_txs=(pay.txid,))
    good, why = check_file(fat, X, chain.merkle_root, lookup_tx=with_what_is_in_the_file(fat))
    print(f"  X's file with the payment in it, {len(fat):,} bytes: {good}: {why}")
    assert good == ("nothing" not in what)

print("\nThe fix that is proposed: a pointer says for which entries of the list it is, with one byte for each: 0x04, the payment's id, how many, their numbers.")
NAMED = b"RCA4"


def with_names(pay, entries):
    x = entries.index(X_k + X.hash()[:NAME])
    return NAMED + b"\x04" + bytes.fromhex(pay.txid) + bytes([len(entries) - 1]) + bytes(i for i in range(len(entries)) if i != x)


def shown_for(n, entries, payload, lookup_tx):
    """What the answer shows for this note. A secret shows itself. A pointer counts, and has to be followed, only if it names the note's entry."""
    mine, at = next(i for i, e in enumerate(entries) if sha256(e[:32]) == n.activate and e[32:] == n.hash()[:NAME]), 4
    while at < len(payload):
        kind, data = payload[at], payload[at + 1:at + 33]
        if kind == 1:
            at += 33
            if sha256(data) in n.settle_hashes():
                return SETTLED
            continue
        count = payload[at + 33]
        named, at = payload[at + 34:at + 34 + count], at + 34 + count
        if mine in named:
            if lookup_tx is None:
                return NEEDS_CHAIN
            t = lookup_tx(data.hex())
            if t and any(p.spk == n.pay_spk() and p.value >= n.amount for p in t.vout):
                return PAID_EARLIER
    return None


chain, d, pay, a = world(with_names)
entries, payload = read_list(one_push(d.vout[1].spk))[2], one_push(a.vout[1].spk)
headers_only = shown_for(X, entries, payload, None)
others = {shown_for(n, entries, payload, lambda t: chain.get_tx(t)[0]) for n, _s, _k in OTHERS}
print(f"  an answer of {a.vsize} vbytes for {PEOPLE} people. X with headers only: {headers_only or BAD_ANSWER}. The others, with the chain: {others}")
assert headers_only is None and others == {PAID_EARLIER}
print("  A keeper that wants to spoil X's file has to name X's entry next to a pointer at nothing: a lie about X, as with a single demand today (SPEC 12.13).")

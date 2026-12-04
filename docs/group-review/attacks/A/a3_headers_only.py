"""a3_headers_only.py: what one file can show of a group's default to a checker with block headers.

proof.py decides from the outputs of the transaction that spent the marker, because a Merkle branch does not cover the
witness. Any pointer among them is "needs the chain" (SPEC 14, first limit). Read a group's answer the same way:

  A. The keeper pays A and B with one payment and answers with one pointer, as the proposal has it do. It shows
     nothing for C. With the chain: a default on C. With headers only: C's file is neither a proof nor a rebuttal,
     though the keeper did nothing but what its software is meant to do "at the last safe block".
  B. Nobody answers. The take-back is made by the poster, or by anybody with no signature. Whoever makes it adds a
     data output with one pointer at nothing. With the chain and the witness: a default on all three. With headers
     only: no file for any of them. In a single demand only the user can make such a take-back (SPEC 14). Here the
     poster can, or the keeper itself along the path that needs no signature.
"""
import gjudge  # noqa: F401
from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256, sign_input, single_key_script
from chain import Chain
from group_demand import SHOWN, Group, data_output, evidence_one_payment
from gjudge import Terms, verdict
from receipts import FALSE, Note, pay_plain, sign_note

WINDOW, GRACE = 13, 4
chain = Chain()
keeper, purse, poster = Key("a3-keeper"), Key("a3-purse"), Key("a3-poster")
coins, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))
kcoins, kspk = single_key_script(keeper.pub), p2wsh(single_key_script(keeper.pub))
terms = Terms(True, 300)


def notes(tag):
    out = []
    for name in "ABC":
        k = sha256(f"a3 {tag} activation {name}".encode())
        n = Note(keeper=keeper.pub, user=Key(f"a3-user-{name}").pub, amount=20_000, activate=sha256(k),
                 release=sha256(f"a3 {tag} release {name}".encode()), window=WINDOW, marker_min=1_500,
                 nonce=bytes([ord(name)]) * 16, label=name)
        out.append((n, sign_note(keeper, n), k))
    return out


def posted(group_notes):
    g = Group(keeper, poster, WINDOW, GRACE, [(k, n.hash()) for n, _s, k in group_notes], 1_500 + 300 * 2 + 600)
    d = g.demand(chain.faucet(spk, 100_000), purse, coins, spk, 600)
    assert chain.submit(d).ok
    return g, d


def show(group_notes, d):
    for n, sig, _k in group_notes:
        full, alone = verdict(n, sig, terms, d, GRACE, chain), verdict(n, sig, terms, d, GRACE, chain, headers_only=True)
        print(f"  note {n.label}: with the chain {full[0]:<22} from the file and headers: {alone[0]}")
    return [verdict(n, sig, terms, d, GRACE, chain, headers_only=True)[0] for n, sig, _k in group_notes]


print("A. the keeper pays A and B with one payment, points at it, and shows nothing for C")
abc = notes("first")
g, d = posted(abc)
pay = pay_plain([(n.pay_spk(), n.amount) for n, _s, _k in abc[:2]], chain.faucet(kspk, 1_000_000), keeper, kcoins, kspk)
assert chain.submit(pay).ok
chain.mine(3)
assert chain.submit(g.answer(d, evidence_one_payment(pay.txid), kspk, 600)).ok
got = show(abc, d)
assert got[2] == "NEEDS THE CHAIN"

print("\nB. nobody answers, and the take-back carries a pointer at nothing")
for who, by_anybody in (("the poster", False), ("anybody, with no signature", True)):
    abc = notes(who)
    g, d = posted(abc)
    chain.mine(WINDOW + (GRACE if by_anybody else 0) - 1)
    wait = WINDOW + (GRACE if by_anybody else 0)
    back = Tx(vin=[TxIn(d.txid, 0, wait)], vout=[TxOut(1_500, spk), data_output(SHOWN + evidence_one_payment("5a" * 32))])
    first = [] if by_anybody else [sign_input(poster, back, 0, g.script, g.marker), b"\x01"]
    back.vin[0].witness = first + ([FALSE, FALSE] if by_anybody else [FALSE]) + [g.script]
    assert chain.submit(back).ok
    print(f" taken back by {who}:")
    got = show(abc, d)
    assert got == ["NEEDS THE CHAIN"] * 3

print(f"\n{chain.engine.checks} inputs were checked by Bitcoin Core's script interpreter.")

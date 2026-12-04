"""What "When it counts for a note" and "The answer" do not say. Each case: two judges, both written from the page, and the two verdicts.

For a single demand SPEC 7 and 8 settle every one of these. The page gives its own list of conditions, which repeats some of SPEC 8 (the signature, the
coinbase, the marker's size) and not others, so it does not read as "SPEC 8, and these as well".
"""
import subprocess
import time

from group_keeper import *
from btc import Key, push
from driver_tests import spec_details
from receipts import pay_plain

keeper, purse = Key("a8-keeper"), Key("a8-purse")
cs, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))
kcs, kspk = single_key_script(keeper.pub), p2wsh(single_key_script(keeper.pub))


def note(i, **kw):
    k, r = sha256(b"a8-k%d" % i), sha256(b"a8-r%d" % i)
    n = GroupNote(keeper=keeper.pub, user=Key(f"a8-u{i}").pub, amount=20_000, activate=sha256(k), release=sha256(r), window=13, marker_min=1_500,
                  nonce=i.to_bytes(16, "big"), label=f"n{i}", **kw)
    return n, sign_note(keeper, n), k, r


def post(chain, notes, list_output=None):
    g = Group(keeper, purse, 13, GRACE, [(k, n.hash()) for n, _s, k, _r in notes], 1_500 + 300 * (len(notes) - 1))
    d = g.demand(chain.faucet(spk, 1_000_000), purse, cs, spk, 2_000)
    if list_output is not None:
        d.vout[1] = TxOut(0, list_output(g.listed))
        d.vin[0].witness = [sign_input(purse, d, 0, cs, 1_000_000), cs]
    assert chain.submit(d).ok
    return g, d


def silent(chain, g, d):
    chain.mine(12)
    assert chain.submit(g.take_back(d, spk, 600)).ok


def say(what, a, b):
    print(f"  {what}\n      {a[0]}: {a[1][0]}\n      {b[0]}: {b[1][0]}")
    assert a[1][0] != b[1][0]


print("An honest keeper is hurt:")
chain = Chain()
test_note = note(1, chain="signet")
g, d = post(chain, [test_note])
silent(chain, g, d)  # the keeper's software keeps to SPEC 8, rule 3, and does not answer for a test note
say("1. a note the keeper signed for a test chain, demanded by a group on the chain that counts (hole 4). SPEC 8, rules 2 and 3, are not on the page",
    ("a judge with the page's conditions", GroupWatcher(chain, well_formed=False).verdict(*test_note[:2], d)),
    ("a judge with SPEC 8 as well", GroupWatcher(chain).verdict(*test_note[:2], d)))

chain = Chain()
notes = [note(i) for i in range(10)]
g, d = post(chain, notes, lambda listed: bytes([OP_RETURN, 0x4E]) + len(listed).to_bytes(4, "little") + listed)
keeper_sees = why_it_does_not_count(*notes[0][:2], d)
silent(chain, g, d)
say(f"2. the list is pushed with a four-byte length (OP_PUSHDATA4), where two would do. The marker commits to the list, and not to how it is pushed. "
    f"A keeper that reads only the shortest form: {keeper_sees!r}",
    ("a judge that reads any push, as Bitcoin does", GroupWatcher(chain, lenient=True).verdict(*notes[0][:2], d)),
    ("a judge that reads the shortest form only", GroupWatcher(chain).verdict(*notes[0][:2], d)))

W = GroupWorld(window=20)
old = W.live_note(50_000)
specs = [{"user": old[2].pub, "amount": 50_000, "release": sha256(b"a8 child")}]
[(kid, kid_sig)] = W.D.reissue(old[0].hash(), specs, signed(old[2], "reissue", old[0], spec_details(specs)))
W.group([old])  # its owner collects the old note on the chain, and then demands the note made from it
W.blocks(6)
g, d = W.group([(kid, kid_sig, old[2], None, old[3])])
W.blocks(6)
say("3. the note this one replaced was paid on the chain, and the keeper points at that payment. \"The judge can look through that payment's outputs "
    "for the note's address\": the new note's address is not there, the old one's is",
    ("a judge that looks for the note's address", GroupWatcher(W.chain, voids=False).verdict(kid, kid_sig, d)),
    ("a judge that looks for `voids` too (SPEC 7.2)", GroupWatcher(W.chain).verdict(kid, kid_sig, d)))

OWN = sha256(b"a8 a secret of the keeper's own")


def twin_of(n):
    """A second note that n's entry fits: the same `activate`, the same first four bytes of the hash. The keeper signs it to itself. grind.c does the work."""
    for pad in range(64):
        t = GroupNote(keeper=n.keeper, user=keeper.pub, amount=n.amount, activate=n.activate, release=sha256(OWN), window=n.window,
                      marker_min=n.marker_min, nonce=n.nonce, label="x" * pad, voids=[(bytes(8), 1)])
        raw = t.encode()
        at = raw.rindex(b"0" * 16)
        if at % 64 + (len(raw) - at) + 9 <= 64:
            break
    began = time.time()
    digits = subprocess.run([os.path.join(HERE, "grind"), raw[:at].hex(), raw[at + 16:].hex(), n.hash()[:4].hex(), str(os.cpu_count() or 1)],
                            capture_output=True, text=True, check=True).stdout.strip()
    t.voids = [(bytes.fromhex(digits), 1)]
    assert t.hash()[:4] == n.hash()[:4] and t.hash() != n.hash() and note_problem(t) is None
    return t, sign_note(keeper, t), time.time() - began


print("\nA cheating keeper. \"A keeper that makes two such notes gains nothing: each note is judged by its own hashes\":")
if os.path.exists(os.path.join(HERE, "grind")):
    chain = Chain()
    x, x_sig, x_k, _r = note(40)
    g, d = post(chain, [(x, x_sig, x_k, None), note(41)])
    twin, twin_sig, seconds = twin_of(x)
    assert chain.submit(g.answer(d, evidence_for_each([OWN]), kspk, 600)).ok
    w = GroupWatcher(chain)
    published = [(twin, twin_sig), (x, x_sig)]  # anybody can publish a note next to a demand (SPEC 8), and the keeper was first
    first = next((n, s) for n, s in published if why_it_does_not_count(n, s, d) is None)  # what watcher.py does now: the note that is meant, with a true signature
    say(f"4. the keeper does not pay X. It took {seconds:.0f} seconds here to make another note that X's entry fits, with a release secret of the keeper's own, and the answer shows that",
        ("a watcher that judges a list entry by the first published note that fits it", w.verdict(*first, d)),
        ("a watcher that judges every published note that fits", w.verdict(x, x_sig, d)))
else:
    print("4. not run: build grind.c first: gcc -O3 -march=native -pthread grind.c -o grind")

print("\nWhat a keeper puts into its answer is read by one judge and not by the other:")


def answered(make):
    """Two notes; the keeper has paid both with one transaction, and answers with the outputs that `make(payment)` gives."""
    chain = Chain()
    two = [note(20), note(21)]
    g, d = post(chain, two)
    pay = pay_plain([(n.pay_spk(), n.amount) for n, *_ in two], chain.faucet(kspk, 1_000_000), keeper, kcs, kspk)
    assert chain.submit(pay).ok
    chain.mine(3)
    a = Tx(vin=[TxIn(d.txid, 0)], vout=[TxOut(g.marker - 1_000, kspk)] + make(pay, two))
    a.vin[0].witness = [sign_input(keeper, a, 0, g.script, g.marker), b"\x01", g.script]
    assert chain.submit(a).ok, "the chain takes it"
    return GroupWatcher(chain).verdict(*two[0][:2], d)[0]


forms = {
    "one data output, two known items": lambda pay, two: [data_output(SHOWN + evidence_one_payment(pay.txid) * 2)],
    "the pointer of a single demand, \"RCA2\" 0x03 txid output (\"the same kinds of evidence as now\")":
        lambda pay, two: [TxOut(0, bytes([OP_RETURN]) + push(b"RCA2\x03" + bytes.fromhex(pay.txid) + b"\x00"))],
    "one known item and then one of another kind, as a later version might have":
        lambda pay, two: [data_output(SHOWN + evidence_one_payment(pay.txid) + b"\x05" + bytes(32))],
    "the list of evidence cut short by a byte": lambda pay, two: [data_output((SHOWN + evidence_one_payment(pay.txid) * 2)[:-1])],
    "two data outputs, the first with nothing for this note": lambda pay, two: [data_output(SHOWN + b"\x01" + bytes(32)), data_output(SHOWN + evidence_one_payment(pay.txid))],
}
for what, make in forms.items():
    print(f"  {what}:\n      this reviewer's judge reads: {answered(make)}")
print("  Another judge can read each of the last four the other way and be as close to the page.")

"""A way to close a7, tried on the chain model: an answer may pass on the notes it cannot show anything for yet.

The keeper answers as soon as it can for everybody but the note whose payment over Lightning is still under way. The same transaction is a new demand: output 0 a
new marker, output 1 a new list with the entries that are left, the same poster, and a window that ends in the very block in which the old one would have. The
judge reads the new demand for a note that is in the new list. Nobody waits longer than before, and what is answered is buried long before the window ends.
"""
from group_judge import *
from btc import Key, sign_input, single_key_script
from receipts import pay_plain

keeper, poster, purse = Key("a16-keeper"), Key("a16-poster"), Key("a16-purse")
cs, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))
kcs, kspk = single_key_script(keeper.pub), p2wsh(single_key_script(keeper.pub))
W, PEOPLE = 144, 250
notes = []
for i in range(PEOPLE):
    k, r = sha256(b"a16-k%d" % i), sha256(b"a16-r%d" % i)
    n = GroupNote(keeper=keeper.pub, user=Key(f"a16-user{i}").pub, amount=5_000, activate=sha256(k), release=sha256(r), window=W, marker_min=1_500,
                  nonce=i.to_bytes(16, "big"), label=f"n{i}")
    notes.append((n, sign_note(keeper, n), k, r))
X, X_sig, X_k, X_r = notes[0]


def verdict(chain, n, sig, demand, ends=None):
    """The judge of group_judge.py, and one rule more: a note that the answer shows nothing for, and that is in the new list the answer makes, is judged by that list."""
    v = GroupWatcher(chain).verdict(n, sig, demand) if ends is None else (None, "")
    window, _key, entries = read_list(one_push(demand.vout[1].spk))
    ends = ends or chain.get_tx(demand.txid)[1] + window
    sp = chain.spender(demand.txid, 0)
    if ends is not None and v[0] is None:  # the second list: its window is shorter than the note's, and ends when the first would have
        if sp is None:
            return OPEN if ends > chain.height + 1 else OVERDUE
        v = (DEFAULT, "") if path_of(sp[0], sp[1]) != "keeper" else read_group_evidence(n, sp[0], GroupWatcher(chain).tx_no_later_than(sp[2])) or (BAD_ANSWER, "")
    if v[0] != BAD_ANSWER:
        return v[0]
    a, _i, at = sp
    second = read_list(one_push(a.vout[1].spk)) if len(a.vout) > 1 else None
    if second is None or at + second[0] != ends or second[1] != _key or a.vout[0].value < n.marker_min + n.more * (len(second[2]) - 1) \
            or a.vout[0].spk != p2wsh(group_script(n.keeper, second[1], second[0], GRACE, one_push(a.vout[1].spk))) \
            or not any(sha256(e[:32]) == n.activate and e[32:] == n.hash()[:NAME] for e in second[2]):
        return v[0]
    return verdict(chain, n, sig, a, ends)


for end in ("its payment goes through, and the keeper shows the secret", "no miner takes the keeper's second answer, and the poster takes the marker back"):
    chain = Chain()
    g = Group(keeper, poster, W, GRACE, [(k, n.hash()) for n, _s, k, _r in notes], 1_500 + 300 * (PEOPLE - 1))
    d = g.demand(chain.faucet(spk, 1_000_000), purse, cs, spk, 10_000)
    coin = chain.faucet(kspk, 50_000_000)
    assert chain.submit(d).ok
    at = chain.height
    pay = pay_plain([(n.pay_spk(), n.amount) for n, _s, _k, _r in notes[1:]], coin, keeper, kcs, kspk)
    assert chain.submit(pay).ok
    chain.mine(3)
    answer_in = chain.height + 1
    g2 = Group(keeper, poster, at + W - answer_in, GRACE, [(X_k, X.hash())], 1_500)
    a = Tx(vin=[TxIn(d.txid, 0)], vout=[TxOut(1_500, p2wsh(g2.script)), data_output(g2.listed), data_output(SHOWN + evidence_one_payment(pay.txid)),
                                        TxOut(g.marker - 1_500 - 2_000, kspk)])
    a.vin[0].witness = [sign_input(keeper, a, 0, g.script, g.marker), b"\x01", g.script]
    assert chain.submit(a).ok and chain.get_tx(a.txid)[1] == answer_in
    now = {verdict(chain, n, sig, d) for n, sig, _k, _r in notes[1:]}, verdict(chain, X, X_sig, d)
    chain.mine(at + W - 1 - chain.height)
    back = g2.take_back(a, spk, 600)
    if "secret" in end:
        assert chain.submit(g2.answer(a, evidence_for_each([X_r]), kspk, 600)).ok and not chain.submit(back).ok
    else:
        assert chain.submit(back).ok and chain.height == at + W, "valid in the block in which the first list's window ends, and not later"
    print(f"{answer_in - at} blocks after the demand, with an answer of {a.vsize} vbytes: the 249 read {now[0]}, the one with a payment under way reads {now[1]}. Then {end}: "
          f"{ {verdict(chain, n, sig, d) for n, sig, _k, _r in notes[1:]} }, and {verdict(chain, X, X_sig, d)}")
    assert now == ({PAID_EARLIER}, OPEN) and {verdict(chain, n, sig, d) for n, sig, _k, _r in notes[1:]} == {PAID_EARLIER}
    assert verdict(chain, X, X_sig, d) == (SETTLED if "secret" in end else DEFAULT)

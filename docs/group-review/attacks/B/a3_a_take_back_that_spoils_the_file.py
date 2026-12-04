"""The keeper is silent. A friend of the keeper's takes the marker back, as the poster or as "anybody", and adds one data output to it: a pointer
at a payment that does not exist. Nobody has a file that shows the default any more, for any note in the list.

SPEC 14: the checker of a file does not read the witness. It decides from the outputs, and a pointer that it cannot follow makes the file "neither a
proof nor a rebuttal". SPEC 14 also says of a take-back with evidence in it: "Only the user can make such a take-back." In a group that is no
longer so. The outputs of the second path are the poster's to choose, and those of the third are anybody's, because nothing signs them.

In a single demand a keeper can spoil the file too (SPEC 12.13), but only by an answer with its signature on it that points at nothing. Here it signs
nothing at all.
"""
from group_judge import *
from btc import Key, sign_input, single_key_script

keeper, poster, purse = Key("a3-keeper"), Key("a3-poster"), Key("a3-purse")
cs, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))
W, PEOPLE = 144, 250
notes = []
for i in range(PEOPLE):
    k, r = sha256(b"a3-k%d" % i), sha256(b"a3-r%d" % i)
    n = GroupNote(keeper=keeper.pub, user=Key(f"a3-user{i}").pub, amount=20_000, activate=sha256(k), release=sha256(r), window=W, marker_min=1_500,
                  nonce=i.to_bytes(16, "big"), label=f"n{i}")
    notes.append((n, sign_note(keeper, n), k))
NOWHERE = "ab" * 32


for who in ("the poster, the block the window ends", "anybody, a day later, with no signature"):
    chain = Chain()
    g = Group(keeper, poster, W, GRACE, [(k, n.hash()) for n, _s, k in notes], 1_500 + 300 * (PEOPLE - 1))
    d = g.demand(chain.faucet(spk, 1_000_000), purse, cs, spk, 10_000)
    assert chain.submit(d).ok
    at, anybody = chain.height, who.startswith("anybody")
    chain.mine(W - 1 + (GRACE if anybody else 0))
    results = {}
    for what in ("a clean take-back", "a take-back with a pointer at nothing"):
        tx = g.take_back(d, spk, 600, by_anybody=anybody)
        if "pointer" in what:
            tx.vout.append(data_output(SHOWN + evidence_one_payment(NOWHERE)))
            if not anybody:
                tx.vin[0].witness[0] = sign_input(poster, tx, 0, g.script, g.marker)
        before = chain.height
        res = chain.submit(tx)
        assert res.ok, res
        seen = {GroupWatcher(chain).verdict(n, sig, d)[0] for n, sig, _k in notes}
        files = [check_file(build_file(chain, n, sig, d.txid), n, chain.merkle_root) for n, sig, _k in notes]
        fixed = [check_file(build_file(chain, n, sig, d.txid), n, chain.merkle_root, wait_rule=True) for n, sig, _k in notes]
        results[what] = (seen, sum(ok for ok, _ in files), files[0][1], sum(ok for ok, _ in fixed), tx.vsize)
        chain.rewind(before)
    print(f"{who}:")
    for what, (seen, good, words, fixed, size) in results.items():
        print(f"  {what} ({size} vbytes): a watcher with the chain: {seen} for all {PEOPLE}; files that show a default with headers only: {good} of {PEOPLE}"
              f"; with the fix: {fixed}\n      the checker: {words}")
    assert results["a clean take-back"][1] == PEOPLE and results["a take-back with a pointer at nothing"][1] == 0
    assert results["a take-back with a pointer at nothing"][3] == PEOPLE

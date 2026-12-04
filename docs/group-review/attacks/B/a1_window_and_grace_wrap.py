"""The third path opens before the window. `window + grace` is one number in the script, and Bitcoin reads 16 bits of it (BIP112).

The list gives the window two bytes. With a list's window of 65,392 and a grace of a day (144) the script says 65,536 CHECKSEQUENCEVERIFY.
Bitcoin reads that as a wait of 0 blocks. Anybody takes the marker, with no signature, in the very block that holds the demand.
The page's rule "Its window is at least the note's" lets that window count for every note with a window of up to 65,392.

Players: an attacker with notes of its own (or anybody's whose entry is public). The keeper is honest and looks at every block.
"""
from group_judge import *
from btc import Key, single_key_script

keeper, poster, purse = Key("a1-keeper"), Key("a1-poster"), Key("a1-purse")
cs = single_key_script(purse.pub)
spk = p2wsh(cs)
kcs = single_key_script(keeper.pub)


def some_notes(count, window):
    out = []
    for i in range(count):
        k, r = sha256(b"a1-k%d" % i), sha256(b"a1-r%d" % i)
        n = GroupNote(keeper=keeper.pub, user=Key(f"a1-user{i}").pub, amount=20_000, activate=sha256(k), release=sha256(r), window=window,
                      marker_min=1_500, nonce=i.to_bytes(16, "big"), label=f"n{i}")
        out.append((n, sign_note(keeper, n), k, r))
    return out


def run(count, note_window, list_window, grace):
    chain = Chain()
    notes = some_notes(count, note_window)
    g = Group(keeper, poster, list_window, grace, [(k, n.hash()) for n, _s, k, _r in notes], 1_500 + 300 * (count - 1) + 600)
    coin, keepers = chain.faucet(spk, 1_000_000), chain.faucet(p2wsh(kcs), 50_000_000)
    with chain.block():
        d = g.demand(coin, purse, cs, spk, 10_000)
        assert chain.submit(d).ok
        same_block = chain.submit(g.take_back(d, spk, 600, by_anybody=True)).ok if (list_window + grace) % 65_536 == 0 else False
    at = chain.get_tx(d.txid)[1]
    watcher = GroupWatcher(chain, grace=grace)
    if not same_block:
        for _ in range(list_window + grace):
            if chain.submit(g.take_back(d, spk, 600, by_anybody=True)).ok:
                break
            assert not chain.submit(g.take_back(d, spk, 600)).ok, "the poster's own path was open first"
            chain.mine(1)
    spent = chain.spender(d.txid, 0)
    verdicts = [watcher.verdict(n, sig, d) for n, sig, _k, _r in notes]
    n, sig, _k, _r = notes[0]
    file_says = check_file(build_file(chain, n, sig, d.txid), n, chain.merkle_root, grace)
    print(f"  {count:3} notes with a window of {note_window}; the list says {list_window}, grace {grace}: the script's second number is "
          f"{list_window + grace}, which Bitcoin reads as {(list_window + grace) & 0xFFFF}")
    print(f"      demand in block {at}, marker taken by anybody in block {spent[2]}, {spent[2] - at} blocks later. The window would have ended after {list_window}")
    print(f"      the judge: {sum(v[0] == DEFAULT for v in verdicts)} of {count} notes: {verdicts[0][0]}: {verdicts[0][1]}")
    print(f"      the file, checked with headers: {file_says}")
    assert all(v[0] == DEFAULT for v in verdicts) and file_says[0] and file_says[1].startswith(BAD_ANSWER)


print("An honest keeper, and lists whose window is long:")
run(250, 144, 65_536 - 144, 144)   # taken in the block of the demand: the keeper has no block at all
run(3, 144, 65_535, 144)           # taken after 143 blocks: less than the notes' own window of 144
run(3, 13, 65_535, 4)              # the numbers of group_demand.py: its grace is 4
run(3, 1_008, 65_500, 144)         # notes with a window of a week, taken after 108 blocks: a payment over Lightning may be held for 996
print("\nA keeper that pays in the next block, points when that is buried 3 deep, and answers, needs 5 blocks or more. It was honest in all four.")

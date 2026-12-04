"""a1_wrap.py: the third path's wait is window + grace, and Bitcoin reads 16 bits of it.

The list's window is two bytes, so it is 65,535 at most. The script's second number is window + grace, and nothing
keeps that under 65,536. OP_CHECKSEQUENCEVERIFY compares only the low 16 bits (BIP 68, BIP 112: the mask 0x0000ffff,
and bit 22 for the unit). A window of 65,536 - grace makes the wait of the path that needs no signature 0 blocks.

Somebody demands one note of their own with that window and takes the marker back, with no signature, in the block of
the demand. The window is "at least the note's", so the demand counts. The keeper never had a block.
"""
import gjudge  # noqa: F401  (puts ../proto on the path)
from btc import Key, p2wsh, sha256, single_key_script
from chain import Chain
from group_demand import Group
from gjudge import Terms, verdict
from receipts import Note, sign_note

GRACE = 144  # "a day say". Any number does: the poster picks the window to match
chain = Chain()
keeper, user, purse, poster = Key("a1-keeper"), Key("a1-user"), Key("a1-purse"), Key("a1-poster")
coins, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))

k = sha256(b"a1 activation secret")
n = Note(keeper=keeper.pub, user=user.pub, amount=20_000, activate=sha256(k), release=sha256(b"a1-r"), window=144,
         marker_min=1_500, nonce=b"\x01" * 16, label="a1")
sig, terms = sign_note(keeper, n), Terms(True, 300)

for grace in (GRACE, 4):
    window = 65_536 - grace
    g = Group(keeper, poster, window, grace, [(k, n.hash())], 1_500 + 600)
    coin = chain.faucet(spk, 100_000)
    back = None
    with chain.block():  # the demand and the take-back in one block
        d = g.demand(coin, purse, coins, spk, 600)
        assert chain.submit(d).ok
        back = g.take_back(d, spk, 600, by_anybody=True)
        res = chain.submit(back)
    assert res.ok, res
    assert chain.get_tx(d.txid)[1] == chain.get_tx(back.txid)[1]
    v = verdict(n, sig, terms, d, grace, chain)
    print(f"grace {grace}, window {window:,}: the script's second number is {window + grace:,}. The marker was taken with no "
          f"signature in block {chain.get_tx(back.txid)[1]}, the block of the demand.")
    print(f"  the judge from the text: {v[0]}: {v[1]}")
    assert v[0] == "DEFAULT"
    seq = back.vin[0].sequence
    print(f"  the spend states a wait of {seq & 0xFFFF} blocks (sequence {seq:#x}). proof.py's rule for whose hand it was, "
          f"\"a spend that states no wait, or comes before the window is over, can only be the keeper's\", would name the keeper.")

# and with a window one block shorter the same spend is refused, as it should be
window = 65_535 - GRACE
g = Group(keeper, poster, window, GRACE, [(k, n.hash())], 1_500 + 600)
d = g.demand(chain.faucet(spk, 100_000), purse, coins, spk, 600)
assert chain.submit(d).ok
early = g.take_back(d, spk, 600, by_anybody=True)
assert not chain.submit(early).ok
print(f"\nwith window + grace = 65,535 the same take-back is refused in the next block: the hole is the 17th bit.")
print(f"{chain.engine.checks} inputs were checked by Bitcoin Core's script interpreter.")

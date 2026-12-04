"""Hole 9 is open again for a wallet that was restored from its seed, and for hashes it took by the other door.

Rule U4: `payout` must not be one of my own release hashes. The check asks for the list of every release hash the wallet has given out,
and hole 32 made that list impossible to leave out. The list lives in memory only (`UserSecrets.hashes`). The class says "a backup of
the seed is a backup of all of them". A wallet made again from its seed has every secret, and an empty list. It hands that list to the
check in good faith, and the check finds nothing. The same holds for every hash made from `secret("release", i)` and not from
`release_hash(i)`: the demo itself gives out hashes that way (scenes 7 to 9), and its later checks run on a list without them.
"""
from common import *
from receipts import Note, TRUE, evidence_secret, judge_spend, marker_script, sign_note
from wallet import UserSecrets, check_note

keeper = Key("a keeper that cheats")
print(__doc__.split("\n")[0])
for restored in (False, True):
    w = UserSecrets("alice")
    x = Note(keeper=keeper.pub, user=w.key(1).pub, amount=90_000, activate=sha256(b"deposit x"), release=w.release_hash(1), window=20, marker_min=1500, nonce=b"\x01" * 16)
    if restored:
        w = UserSecrets("alice")  # the phone was lost, and the wallet is made again from its seed
        assert sha256(w.secret("release", 1)) == x.release, "it has the secret of note x, and will open it to be paid for x"
    mine = w.release_hash(2)
    # Somebody in league with the keeper gives Alice an invoice to pay. Its payment hash is the release hash of her own note x.
    trap = Note(keeper=keeper.pub, user=w.key(2).pub, amount=60_000, activate=sha256(b"old note"), release=mine, payout=x.release, window=20, marker_min=1500, nonce=b"\x02" * 16)
    said = check_note(trap, sign_note(keeper, trap), keeper=keeper.pub, user=w.key(2).pub, amount=60_000, activate=trap.activate, release=mine,
                      payout=x.release, min_window=13, my_hashes=w.hashes)
    print(f"  wallet {'made again from its seed' if restored else 'as it was'}: the check of the pay note says {said or 'nothing is wrong'}")
    shown = Tx(vin=[TxIn("cc" * 32, 0)], vout=[TxOut(900, b"\x00\x20" + bytes(32)), evidence_secret(w.secret("release", 1))])
    shown.vin[0].witness = [b"sig", TRUE, marker_script(trap)]
    verdict = judge_spend(trap, shown, 0, None)[0]
assert said == [] and verdict == SETTLED
print(f"  when Alice is paid for x over Lightning, that secret answers her demand on the 60,000 as well: {verdict}. Nobody was paid the 60,000")

"""Class 5. SPEC U4 says a wallet refuses a pay note whose payout is one of its own release hashes, and U6 that
the window is not so short that a default means nothing. In wallet.check_note both are opt-in: my_hashes=() and
min_window=1 are the defaults, so a caller that passes only what U1..U3 need gets [] for a note that U4 and U6 forbid."""
from common import *
from wallet import check_note, UserSecrets
from receipts import Note, sign_note
keeper, user = Key("k"), Key("u")
w = UserSecrets("seed")
own_release_hash = w.release_hash(1)        # a hash the wallet gave out earlier, for another note
n = Note(keeper=keeper.pub, user=user.pub, amount=10_000, activate=sha256(b"old release"), release=w.release_hash(2),
         window=1, marker_min=0, nonce=bytes(16), payout=own_release_hash, voids=[(b"\x00\x20" + bytes(32), 10_000)])
sig = sign_note(keeper, n)
args = dict(keeper=keeper.pub, user=user.pub, amount=10_000, activate=n.activate, release=n.release, payout=own_release_hash,
            voids=n.voids, my_addresses=[n.voids[0][0]])
print("defaults        :", check_note(n, sig, **args))
print("with my_hashes  :", check_note(n, sig, my_hashes=w.hashes, min_window=6, **args))

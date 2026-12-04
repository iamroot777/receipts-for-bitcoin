"""wallet.py: the user's side. Secrets, fresh keys, and the checks before trusting a note.

A user's wallet must check every note BEFORE it pays for it or opens a
secret for it. A watcher cannot do this for the user: the watcher only sees
what the keeper signed, and the user is the one who knows what was agreed.

The rules, each with a test in tests.py:

  U1  The keeper's signature covers exactly this note, and the note is one
      Bitcoin can carry out (receipts.note_problem).
  U2  The note names my key, my release hash, and the amount we agreed.
  U3  `activate` is the hash I expect: the payment hash of the deposit I am
      about to pay, or the release hash of the note being replaced.
  U4  `payout` is the payment hash of the invoice I asked to have paid, or
      absent. It is not a hash of my own: if it were, opening that secret
      later, to be paid for another note, would end this one unpaid.
  U5  `voids` lists exactly the address of the note being replaced, for at
      least its full amount, and that address is mine. For a deposit it is
      empty. Nothing else. Whoever holds the key to a `voids` address can
      void the note by paying that address, which costs them only a fee if
      the address is their own.
  U6  The window is no longer than I am willing to wait and no shorter than
      makes a default mean something. The marker is affordable.
  U7  The note names the chain I am on.

  U10 Before I pay an invoice as a deposit: it names my note, its payment hash
      is the note's `activate`, and its amount is the note's amount. An
      invoice that brings no such note buys no promise. Paying it is a gift,
      and the wallet says so (promise_or_gift).

Two more rules are about what the wallet does later, so no function here can
check them. They are written down in docs/SPEC.md:

  U8  Never take a Lightning payment locked to a note's release hash for less
      than the note's full amount. Taking it opens the secret that ends the note.
  U9  Never hand out a note's address or use it for anything else. Whoever
      pays that address pays the keeper's debt.
"""
from typing import Collection, List, Optional, Sequence, Tuple

from btc import Key, sha256
from receipts import Note, note_is_signed, note_named_in, note_problem

MAX_WINDOW_DEFAULT = 2016  # blocks; about two weeks. The longest wait this wallet accepts unless told otherwise.
NOTES = 10_000  # how many notes a wallet can number


class UserSecrets:
    """Every secret and key comes from one seed, so a backup of the seed is a backup of all of them.

    And of which hashes are the wallet's own (rule U4). It takes every release hash it could ever have
    given out for one that it did, and needs to remember none.

    It is no backup of the notes, of the keeper's signatures, or of the secret that the payment of a deposit
    brought. Without those nobody can judge a demand (docs/SPEC.md section 9).
    """

    def __init__(self, seed: str):
        self.seed = seed.encode()
        self.hashes = frozenset(sha256(self.secret("release", i)) for i in range(NOTES))

    def secret(self, purpose: str, i: int) -> bytes:
        return sha256(b"user-secret:" + self.seed + purpose.encode() + i.to_bytes(8, "big"))

    def release_hash(self, i: int) -> bytes:
        """The hash to put in note number i."""
        if not 0 <= i < NOTES:
            raise ValueError(f"a note's number is 0 to {NOTES - 1}: this wallet, made again from its seed, would not know the hash")
        return sha256(self.secret("release", i))

    def key(self, i: int) -> Key:
        return Key(f"{self.seed.decode()}/note-key/{i}")


def check_note(n: Note, sig: bytes, *, keeper: bytes, user: bytes, amount: int, activate: bytes, release: bytes,
               min_window: int, my_hashes: Collection[bytes], payout: Optional[bytes] = None,
               voids: Sequence[Tuple[bytes, int]] = (), max_window: int = MAX_WINDOW_DEFAULT,
               max_marker_min: int = 10_000, chain_id: str = "regtest",
               my_addresses: Collection[bytes] = ()) -> List[str]:
    """Every reason not to accept this note. An empty list means it is what was agreed.

    min_window:   the shortest window I will take (rule U6).
    my_hashes:    every release hash I have ever given out, or may have (UserSecrets.hashes).
                  An invoice I ask to have paid must not carry one of them (rule U4).
    my_addresses: the addresses (scripts) of the notes I hold the keys to. A note
                  with `voids` is only safe if every address in it is one of these.

    `min_window` and `my_hashes` have no default. Only the wallet knows them, and a
    check that is given nothing for them checks nothing.
    """
    bad = []
    if not note_is_signed(n, sig):
        bad.append("U1: the keeper's signature does not cover this note")
    wrong = note_problem(n)
    if wrong:
        bad.append(f"U1: this is not a note Bitcoin can carry out: {wrong}")
    if n.keeper != keeper:
        bad.append("U1: the note names a different keeper")
    if n.user != user:
        bad.append("U2: the note is not made out to my key")
    if n.release != release:
        bad.append("U2: the release hash is not mine")
    if n.amount != amount:
        bad.append(f"U2: the amount is {n.amount}, we agreed {amount}")
    if n.activate != activate:
        bad.append("U3: `activate` is not the hash I expect")
    if n.payout != payout:
        bad.append("U4: `payout` is not the invoice I asked to have paid")
    if n.payout is not None and n.payout in (n.release, n.activate):
        bad.append("U4: `payout` repeats one of the note's own hashes")
    if n.payout is not None and n.payout in my_hashes:
        bad.append("U4: `payout` is one of my own hashes; opening that secret later would end this note unpaid")
    if list(n.voids) != list(voids):
        bad.append("U5: `voids` is not exactly the address of the note being replaced")
    if any(spk not in my_addresses for spk, _ in n.voids):
        bad.append("U5: `voids` names an address I do not hold the key to; whoever holds it could void this note")
    if n.window < min_window:
        bad.append(f"U6: the window is {n.window} blocks, I need at least {min_window}")
    if n.window > max_window:
        bad.append(f"U6: the window is {n.window} blocks, I will wait at most {max_window}")
    if n.marker_min > max_marker_min:
        bad.append(f"U6: a demand would cost {n.marker_min} sats, more than I accept")
    if n.chain != chain_id:
        bad.append(f"U7: the note is for the chain '{n.chain}', I am on '{chain_id}'")
    return bad


def promise_or_gift(n: Optional[Note], sig: Optional[bytes], *, invoice_hash: bytes, invoice_amount: Optional[int],
                    invoice_text: str, **agreed) -> List[str]:
    """Rule U10. Every reason why paying this invoice would be a gift. An empty list: it buys the promise.

    A payment either buys something in the same step, or a signed promise, or nothing. This is the
    wallet's look at which it is, before any money moves. `agreed` is what check_note wants to
    know, less `activate` and `amount`: those two are read off the invoice, because the invoice is
    what will be paid.
    """
    if n is None or sig is None:
        return ["U10: no note came with this invoice, so paying it buys no promise"]
    if invoice_amount is None:
        return ["U10: the invoice states no amount, so it is not the price of any note"]
    bad = check_note(n, sig, activate=invoice_hash, amount=invoice_amount, **agreed)
    if note_named_in(invoice_text) != n.hash():
        bad.append("U10: the invoice does not name this note")
    return bad

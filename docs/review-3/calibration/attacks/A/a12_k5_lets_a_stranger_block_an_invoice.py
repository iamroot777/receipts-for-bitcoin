"""a12: rule K5 can be used by one user against another, at no cost.

THREATS section 2: "Reuse a hash across notes | K5. Reuse only ever harms the one who reuses".

K5 marks a hash as used when a note is SIGNED, and a deposit note is signed before anything is paid
(SPEC 6.1 step 2). So anybody can ask for a deposit note whose `release` is a hash they picked, never
pay for it, and that hash is refused for ever after, in any role.

Mallory sees Bob's invoice (an invoice is not a secret). She asks the keeper for a 1,000-sat deposit
note with release = the invoice's payment hash and walks away. Alice, an honest user with a live
note, can no longer have that invoice paid through this keeper. Nobody loses money; Alice needs a new
invoice from Bob, and Mallory can repeat it. The books also grow by one signed note per request.
"""
from _common import say, sha256, Key, Keeper, Refused

if __name__ == "__main__":
    K = Keeper(Key("k12"), 6, 1500)
    bob_invoice_hash = sha256(sha256(b"bob's invoice secret"))

    a, _ = K.new_deposit(Key("alice").pub, 100_000, sha256(sha256(b"alice release")), "alice")
    K.deposit_collected(a.hash())

    K.new_deposit(Key("mallory").pub, 1_000, bob_invoice_hash, "never-paid")
    say("  Mallory is given a deposit note whose release hash is the payment hash of Bob's invoice. She pays nothing.")

    spec = [{"user": Key("alice-2").pub, "amount": 30_000, "release": sha256(b"\x01" * 32), "payout": bob_invoice_hash},
            {"user": Key("alice-3").pub, "amount": 70_000, "release": sha256(b"\x02" * 32)}]
    try:
        K.reissue(a.hash(), spec)
        refused = None
    except Refused as e:
        refused = str(e)
    say(f"  Alice asks to have Bob's invoice paid from her live note: Refused: {refused}")
    assert refused and "K5" in refused and K.recs[a.hash()].state == "live"
    say()
    say("a12: a hash can be burnt by somebody who is not the one who needs it.")

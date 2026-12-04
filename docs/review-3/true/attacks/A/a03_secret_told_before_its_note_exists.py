"""a03: a secret is shown to the keeper BEFORE the note that uses its hash is asked for.

"Anyone may ask for a deposit, and anyone may show the keeper a secret" (rule D6).
`Keeper.learn` remembers every 32-byte secret. `new_deposit` and `reissue` check a new hash
against the hashes of other notes (rule K5). They never check it against the secrets the
keeper already holds.

So a stranger, with two requests that cost nothing (no deposit is paid):
    tell(s)                      the keeper now holds s
    deposit(key, 1000, SHA256(s))  a sleeping note whose release secret is already known

`Keeper.audit` then reports, for good: "note ... is dormant though a secret that ends it is
known". SPEC section 10 says honest books give an empty list, and that a keeper can "stop
paying the moment it reports anything". A keeper that does so has been switched off by a
stranger. A keeper that does not has an audit it must learn to ignore. The random attackers
in tests.py and driver_tests.py assert an empty audit after every step; neither ever shows
a secret before its note exists.

Second part, same cause, worse for a user. If the secret behind a pay note's `payout` hash
is shown to the keeper before (or after) the note is made, the honest keeper's books count
the note as ended though the keeper paid nobody. This part is close to a row THREATS.md
already has ("collude with the payee"), so it is shown, not claimed as new.
"""
from _world import World, invoice_details, signed, spec_details
from btc import Key, sha256

print("--- part 1: a stranger, two free requests")
W = World(window=30, tag="a03")
honest, hs, hkey, hsecret, hk = W.live_note(50_000)[0:5]  # somebody else's note, to show the keeper is in use
assert W.K.audit() == []
s = sha256(b"any 32 bytes the stranger likes")
W.D.tell(s)
n, sig, inv = W.D.deposit(Key("a stranger").pub, 1_000, sha256(s), "free")
W.tick()
print(f"   the stranger paid nothing: invoice of {inv.amount} sats unpaid, note is {W.K.recs[n.hash()].state!r}")
print(f"   Keeper.audit(): {W.K.audit()}")
assert W.K.audit(), "expected the books to contradict their own rules"
W.blocks(40)
print(f"   40 blocks later: {W.K.audit()}")

print("--- part 2: the payee shows its secret first; the keeper's books then count the pay note as ended, unpaid")
W = World(window=30, tag="a03b")
n, sig, key, s_old, k = W.live_note(50_000)
payee = W.net.node("payee", own_software=True)
p_secret = sha256(b"the payee's invoice secret")
inv = payee.invoice(50_000, payment_hash=sha256(p_secret), final_wait=6)
W.D.tell(p_secret)  # anyone who knows it may show it: the payee, or whoever paid this invoice before
specs = [{"user": key.pub, "amount": 50_000, "release": sha256(b"r2" * 16), "payout": inv.payment_hash}]
[(pay_note, pay_sig)] = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
W.D.tell(s_old)  # the user opens the old note: it ends, the pay note wakes
print(f"   pay note is {W.K.recs[pay_note.hash()].state!r}; audit: {W.K.audit()}")
W.D.pay(pay_note.hash(), inv, signed(key, "pay", pay_note, invoice_details(inv)))
payee.cancel(inv.payment_hash)  # the payee refuses the money
W.tick()
d = W.demand(pay_note, pay_sig, s_old)  # "if it does not pay, the user demands that note" (SPEC 6.5)
W.tick()
row = W.row(d)
paid = sum(p.amount for p in W.net.payments if p.payer == "keeper" and p.state == "succeeded")
print(f"   the keeper paid {paid} sats over Lightning and {W.chain.outputs_to(pay_note.pay_spk())} on the chain")
print(f"   watcher: {row['outcome']}: {row['detail']}")
print("RESULT  part 1: the books fail their own audit after two free requests by a stranger")

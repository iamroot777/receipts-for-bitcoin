"""F3 (and the happy path). The proposal's preconditions live only in the new open_k(); every other road to
learn(k) (tell, a demand tag, deposit_collected, _look_at_payments) skips them, and Keeper.audit has no rule for them.
Also shows what is and is not on the chain after a correct open_k (F2).
Run from DIR: python3 attacks/learn_bypass.py"""
from common import *
from receipts import parse_tag


def setup(tag):
    W = World(tag=tag)
    O, Osig, Akey, Rs, _ = W.live_note(50_000)                      # Alice's note
    bob = W.user("bob"); bs = sha256(b"bob-release")
    B, Bsig, inv = W.D.deposit(bob.pub, 50_000, sha256(bs), "bob")   # Bob's note + invoice, asleep
    spec = {"user": Akey.pub, "amount": 50_000, "release": sha256(b"alice-pay-release"), "payout": inv.payment_hash, "label": "pay-bob"}
    sig = signed(Akey, "reissue", O, spec_details([spec]))
    (P, Psig), = request_internal_pay(W, O.hash(), spec, sig)
    return W, O, Osig, Akey, Rs, B, Bsig, bob, P, Psig, inv


# ---- happy path and what is public
W, O, Osig, Akey, Rs, B, Bsig, bob, P, Psig, inv = setup("h")
W.D.tell(Rs)                                                        # Alice opens R_O: P wakes
assert W.K.recs[P.hash()].state == LIVE
k = open_k(W.K, P.hash(), B.hash())
print("after open_k: P", W.K.recs[P.hash()].state, "B", W.K.recs[B.hash()].state, "audit:", [a for a in W.K.audit() if 'more than one note' not in a])
on_chain = any(k in tx.ser() for _, blk in W.chain.blocks_from(0) for tx in blk)
print("k appears anywhere on the chain:", on_chain, " (TRANSFER.md table row 4 says 'k is public')")
d = W.demand(B, Bsig, b"\x00" * 32)                                 # Bob without k: his demand has no valid tag
print("Bob's demand without k:", W.verdict(d))

# ---- bypass: P is being paid on the chain (demand by Alice), then k reaches the books by another road
W, O, Osig, Akey, Rs, B, Bsig, bob, P, Psig, inv = setup("x")
d = W.demand(P, Psig, Rs)                                           # Alice's demand on P: tag = R_O, public
W.tick()
rp = W.K.recs[P.hash()]
print("P after Alice's demand:", rp.state, "verdict", W.verdict(d))
assert rp.state == ON_CHAIN
try:
    open_k(W.K, P.hash(), B.hash()); print("open_k allowed?!")
except Refused as e:
    print("open_k refuses (as the proposal says):", e)
k = W.K.recs[B.hash()].my_secret                                    # prototype rng is public (SPEC 12.7); any leak does the same
W.D.tell(k)                                                         # anyone may show the keeper a secret (D6)
print("after tell(k): P", W.K.recs[P.hash()].state, "(paid on chain, payout_at", bool(W.K.recs[P.hash()].payout_at), ") B", W.K.recs[B.hash()].state)
print("audit (minus the expected K5 line):", [a for a in W.K.audit() if 'more than one note' not in a])
assert W.K.recs[B.hash()].state == LIVE and W.K.recs[P.hash()].state == ON_CHAIN
print("RESULT: keeper owes P (paid on chain, 50000) and B (live, 50000) for one 50000 deposit; audit() silent.")

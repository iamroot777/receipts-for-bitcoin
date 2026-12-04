"""a04: a keeper that refuses to pay can make sure no default proof can ever be made.

Claim attacked: README "A default fits in a 2.4 kB file checkable from block headers", SPEC 14
"A checker needs block headers and nothing else", and THREATS section 3 "Point at a payment that
does not exist | Lookup fails | Judge".

A watcher with the whole chain does call a pointer to nothing DEFAULT (BAD ANSWER). The default
proof cannot: proof.verify_default_proof passes no chain to the judge, so ANY well-formed pointer
reads as NEEDS THE CHAIN and the proof is refused as "not a default". The proof file has no field
that could carry the missing part, and "this transaction id is nowhere on the chain" cannot be
shown from headers at all.

So the keeper's best move when it will not pay: take the marker with a pointer to nothing.
It keeps the money, keeps the marker, and no file the user can hand to a stranger proves the default.
"""
from _common import World, say, sha256
from proof import DefaultProof, build_default_proof, verify_default_proof
from receipts import BAD_ANSWER, answer_with_nothing, answer_with_ref

if __name__ == "__main__":
    W = World()
    n, sig, uk, k = W.live_deposit(1, 100_000, sha256(b"\x09" * 32), "unpaid")

    say("--- the keeper takes the marker and shows nothing (the case the docs cover) ---")
    m1, d1 = W.post_demand(n, sig, k)
    assert W.chain.submit(answer_with_nothing(n, W.kkey, m1, W.kw.spk)).ok
    r1 = W.report(only={d1.txid})[0]
    p1 = build_default_proof(W.chain, n, sig, d1.txid)
    good1, why1 = verify_default_proof(DefaultProof.from_json(p1.to_json()), W.chain.merkle_root)
    say(f"  default proof verifies: {good1} -> {why1}")

    say("--- the keeper takes the marker and points at a transaction that does not exist ---")
    m2, d2 = W.post_demand(n, sig, k)
    assert W.chain.submit(answer_with_ref(n, W.kkey, m2, "ab" * 32, 0, W.kw.spk)).ok
    r2 = W.report(only={d2.txid})[0]
    p2 = build_default_proof(W.chain, n, sig, d2.txid)
    good2, why2 = verify_default_proof(DefaultProof.from_json(p2.to_json()), W.chain.merkle_root)
    say(f"  default proof verifies: {good2} -> {why2}")

    assert r1["outcome"] == BAD_ANSWER and good1
    assert r2["outcome"] == BAD_ANSWER and not good2
    say()
    say(f"  the note is still unpaid: {W.paid_out} sats paid out of {W.took_in} taken in")
    say("a04: with one junk pointer the keeper turns a provable default into one only a full-chain watcher can see.")

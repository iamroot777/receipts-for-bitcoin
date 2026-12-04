"""a09: the judge and Bitcoin do not agree on which branch of the marker was taken.

receipts.judge_spend says "the user's branch" only when the selector in the witness is the empty
string. Bitcoin's OP_IF takes the ELSE branch for every value that reads as false: b"", b"\\x00",
b"\\x80", b"\\x00\\x00". (That the selector must be minimal is a relay rule for these scripts, not a
block rule, so the chain model, which runs Core's interpreter with block rules, accepts all four.
On a real network a miner has to include it. That part is argued, not run.)

So the user's own take-back, after the full window, with selector b"\\x00", is read as
"DEFAULT (BAD ANSWER): the keeper took the marker and showed nothing". No keeper signature is in it.
The witness is not signed, so a miner can also make this change to somebody else's take-back.

Both readings are defaults, so nobody gains money. What is false is who did it: SPEC 7.3 calls a
bad answer "a default with the keeper's own signature on it".
"""
from _common import World, say, sha256
from btc import verify_hash, sighash_v0
from proof import DefaultProof, build_default_proof, verify_default_proof
from receipts import BAD_ANSWER, DEFAULT, build_default, marker_script

if __name__ == "__main__":
    W = World()
    n, sig, uk, k = W.live_deposit(1, 50_000, sha256(b"\x11" * 32), "sel")
    seen = {}
    for sel in (b"", b"\x00", b"\x80", b"\x00\x00"):
        marker, demand = W.post_demand(n, sig, k)
        W.chain.mine(W.K.window - 1)
        tx = build_default(n, uk, marker, W.uw.spk)
        tx.vin[0].witness[1] = sel
        res = W.chain.submit(tx)
        assert res.ok, res
        row = W.report(only={demand.txid})[0]
        h = sighash_v0(tx, 0, marker_script(n), marker[2])
        by_user = verify_hash(n.user, tx.vin[0].witness[0][:-1], h)
        by_keeper = verify_hash(n.keeper, tx.vin[0].witness[0][:-1], h)
        p = build_default_proof(W.chain, n, sig, demand.txid)
        good, why = verify_default_proof(DefaultProof.from_json(p.to_json()), W.chain.merkle_root)
        say(f"  selector {sel!r:<11} signed by user: {by_user}, by keeper: {by_keeper}; proof file says: {why[:60]}")
        seen[sel] = (row["outcome"], by_user, by_keeper)
    assert seen[b""][0] == DEFAULT
    assert all(seen[s] == (BAD_ANSWER, True, False) for s in (b"\x00", b"\x80", b"\x00\x00"))
    say()
    say("a09: a take-back signed by the user is reported as the keeper taking the marker.")

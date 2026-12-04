"""a03: `window_blocks` is a number in the note and an operand of OP_CHECKSEQUENCEVERIFY in the marker.

The note, the wallet (U6), the watcher and the default proof read it as a plain integer.
Bitcoin reads only its low 16 bits, plus bit 22 (count in time, not blocks) and bit 31 (no check at
all), and refuses operands longer than 5 bytes. Nothing in the prototype checks the range.

Case A (a keeper cheats a user): window = 2**40. wallet.check_note accepts the note ("the window is at
        least as long as I need"). The user's branch of the marker can never be spent, so there can
        never be a default. The watcher says OPEN for ever.
Case B: window = 65536 + 2. Bitcoin enforces a wait of 2 blocks. The watcher calls the take-back a
        DEFAULT "for 65538 blocks"; proof.py refuses the same take-back.
Case C: window = 2**31. Bitcoin enforces no wait at all. The user takes the marker back in the very
        next block and the watcher calls it a DEFAULT.

Cases B and C need a keeper that signs such a window (its own setting), so they are a trap for a
keeper rather than an attack by a user. They show that the three readers disagree.
"""
from _common import World, say, sha256
from proof import DefaultProof, build_default_proof, verify_default_proof
from receipts import DEFAULT, OPEN, build_default
from wallet import check_note


def setup(window):
    W = World(window=window)
    n, sig, uk, k = W.live_deposit(1, 50_000, sha256(b"\x07" * 32), "w")
    bad = check_note(n, sig, keeper=W.kkey.pub, user=uk.pub, amount=50_000, activate=n.activate,
                     release=sha256(b"\x07" * 32), min_window=6, max_marker_min=1500)
    say(f"  note signed with window_blocks = {window}; wallet.check_note (min_window=6) objects to: {bad or 'nothing'}")
    marker, demand = W.post_demand(n, sig, k)
    return W, n, sig, uk, marker, demand


def case_a():
    say("--- case A: window = 2**40, a keeper that can never be in default ---")
    W, n, sig, uk, marker, demand = setup(2 ** 40)
    W.chain.mine(300)
    tries = 0
    for version in (2, 1):
        for seq in (0, 1, 6, 0xFFFF, 0x0040FFFF, 0x7FFFFFFF, 0xFFFFFFFE, 0xFFFFFFFF):
            res = W.chain.submit(build_default(n, uk, marker, W.uw.spk, sequence=seq, version=version))
            assert not res.ok
            assert any("script check failed" in r for r in res.reasons), res.reasons
            tries += 1
    say(f"  the keeper stays silent. 300 blocks later the user tries to take the marker back with {tries} different"
        f" sequence/version settings:")
    say(f"  every one is refused, each with: input 0: script check failed in Bitcoin Core's interpreter")
    rows = W.report(only={demand.txid})
    assert rows[0]["outcome"] == OPEN
    return True


def case_b():
    say("--- case B: window = 65536 + 2, read as 2 by Bitcoin ---")
    W, n, sig, uk, marker, demand = setup(65536 + 2)
    early = W.chain.submit(build_default(n, uk, marker, W.uw.spk, sequence=2))
    assert not early.ok
    W.chain.mine(1)
    res = W.chain.submit(build_default(n, uk, marker, W.uw.spk, sequence=2))
    assert res.ok, res
    say(f"  the user takes the marker back with sequence 2: {res} (the demand was in block {W.chain.get_tx(demand.txid)[1]})")
    rows = W.report(only={demand.txid})
    assert rows[0]["outcome"] == DEFAULT
    p = build_default_proof(W.chain, n, sig, demand.txid)
    good, why = verify_default_proof(DefaultProof.from_json(p.to_json()), W.chain.merkle_root)
    say(f"  proof.py on the same take-back: {good} -> {why}")
    return not good


def case_c():
    say("--- case C: window = 2**31, read as 'no wait' by Bitcoin ---")
    W, n, sig, uk, marker, demand = setup(2 ** 31)
    res = W.chain.submit(build_default(n, uk, marker, W.uw.spk, sequence=0xFFFFFFFE))
    assert res.ok, res
    say(f"  the user takes the marker back at once: {res} (the demand was in block {W.chain.get_tx(demand.txid)[1]})")
    rows = W.report(only={demand.txid})
    assert rows[0]["outcome"] == DEFAULT
    return True


if __name__ == "__main__":
    a = case_a()
    say()
    b = case_b()
    say()
    c = case_c()
    assert a and b and c
    say()
    say("a03: the window in the note is not the window Bitcoin enforces, and no reader checks its range.")

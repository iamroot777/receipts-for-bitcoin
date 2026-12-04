"""a05: one published note stops the watcher, and one file stops the proof checker.

A watcher judges notes that strangers publish. The first check is the keeper's signature, but the
"keeper" is whatever key the note itself names, so anyone can sign a note of their own and pass it.
The next step builds the marker script from the note's fields:

  window_blocks = -1        btc.push_num() loops for ever (v >>= 8 never reaches 0 for a negative
                            number) and grows a bytearray until memory runs out.
  a `user` of 70,000 bytes  btc.push() raises OverflowError (the length does not fit two bytes).

Watcher.scan() judges every demand on the chain in one pass, so one such demand takes down the
whole report, including the verdicts on honest demands. proof.verify_default_proof() calls the same
code outside its try/except, so a "default proof" file with such a note hangs or crashes whoever
opens it. Malformed numbers in the proof file do the same, against the promise in proof.py that
"malformed input is a failed proof, not a crash".

Cost to the attacker: one small transaction with a 36-byte data output.
"""
import json
import subprocess
import sys

from _common import World, say, sha256, Key, Tx, TxIn, TxOut, p2wsh, single_key_script, sign_input, FEE

CHILD_LIMIT = "import resource; resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))\n"


def poisoned_world(window=6, user_len=33):
    """An honest demand (answered, PAID) and a stranger's demand with a self-signed note."""
    from receipts import Note, sign_note, tag_output
    W = World()
    n, sig, uk, k = W.live_deposit(1, 50_000, sha256(b"\x0a" * 32), "honest")
    marker, demand = W.post_demand(n, sig, k)
    W.keeper_answers(n, marker, k)
    stranger = Key("a-stranger")
    evil = Note(keeper=stranger.pub, user=(b"\x02" * 70_000)[:user_len], amount=1, activate=sha256(b"\x00" * 32),
                release=sha256(b"x"), window=window, marker_min=1, nonce=b"\x00" * 16, label="poison")
    coin = W.uw.pop()
    tx = Tx(vin=[TxIn(coin[0], coin[1])],
            vout=[TxOut(1000, W.uw.spk), tag_output(b"\x00" * 32), TxOut(coin[2] - 1000 - FEE, W.uw.spk)])
    tx.vin[0].witness = [sign_input(W.uw.key, tx, 0, W.uw.script, coin[2]), W.uw.script]
    assert W.chain.submit(tx).ok
    W.bulletin[tx.txid] = (evil, sign_note(stranger, evil))
    return W, evil, sign_note(stranger, evil), tx, demand


def child(which):
    exec(CHILD_LIMIT)
    from watcher import Watcher
    if which == "scan-negative-window":
        W, *_ = poisoned_world(window=-1)
        print("child: scanning ...", flush=True)
        print(len(Watcher(W.chain, W.bulletin).scan()), "rows")
    elif which == "proof-negative-window":
        from proof import DefaultProof, verify_default_proof
        W, evil, esig, tx, _ = poisoned_world(window=-1)
        p = DefaultProof(note=evil.encode().decode(), keeper_sig=esig.hex(), demand_tx=tx.ser().hex(), demand_height=1,
                         demand_index=0, demand_branch=[], spend_tx=tx.ser().hex(), spend_height=1, spend_index=0,
                         spend_branch=[])
        print("child: checking the proof file ...", flush=True)
        print(verify_default_proof(DefaultProof.from_json(p.to_json()), W.chain.merkle_root))


def hangs(which, seconds=6):
    try:
        out = subprocess.run([sys.executable, __file__, "--child", which], capture_output=True, text=True, timeout=seconds)
        return False, (out.stdout + out.stderr).strip().splitlines()[-1:]
    except subprocess.TimeoutExpired as e:
        return True, (e.stdout or b"").decode().strip().splitlines()[-1:]


if __name__ == "__main__":
    if "--child" in sys.argv:
        child(sys.argv[-1])
        sys.exit(0)

    say("--- 1. a self-signed note with window_blocks = -1, published next to a demand ---")
    hung, last = hangs("scan-negative-window")
    say(f"  Watcher.scan() still running after 6 seconds: {hung}   (last line it printed: {last})")
    hung2, last2 = hangs("proof-negative-window")
    say(f"  verify_default_proof() on a file with that note still running after 6 seconds: {hung2}   ({last2})")

    say("--- 2. a self-signed note whose `user` field is 70,000 bytes ---")
    from watcher import Watcher
    W, evil, esig, tx, honest_demand = poisoned_world(user_len=70_000)
    try:
        rows = Watcher(W.chain, W.bulletin).scan()
        crashed = None
    except Exception as e:  # noqa: BLE001
        crashed = e
    say(f"  Watcher.scan() raised {type(crashed).__name__}: {crashed}")
    del W.bulletin[tx.txid]
    rows = Watcher(W.chain, W.bulletin).scan()
    say(f"  without the stranger's note the same scan gives {len(rows)} rows; the honest demand reads {rows[0]['outcome']}")

    say("--- 3. numbers of the wrong kind in a default proof file ---")
    from proof import DefaultProof, build_default_proof, verify_default_proof
    from receipts import build_default
    W2 = World()
    n, sig, uk, k = W2.live_deposit(1, 50_000, sha256(b"\x0b" * 32), "p")
    marker, demand = W2.post_demand(n, sig, k)
    W2.chain.mine(5)
    assert W2.chain.submit(build_default(n, uk, marker, W2.uw.spk)).ok
    good = json.loads(build_default_proof(W2.chain, n, sig, demand.txid).to_json())
    assert verify_default_proof(DefaultProof(**good), W2.chain.merkle_root)[0]
    broke = 0
    for change in ({"demand_index": "0", "demand_branch": ["00" * 32]}, {"spend_index": None, "spend_branch": ["00" * 32]},
                   {"demand_height": "7"}, {"spend_height": 10 ** 9}, {"demand_height": 1.5}):
        try:
            res = verify_default_proof(DefaultProof(**{**good, **change}), W2.chain.merkle_root)
            say(f"  {change}: returned {res}")
        except Exception as e:  # noqa: BLE001
            broke += 1
            say(f"  {str(change)[:58]:<58} raised {type(e).__name__}")
    assert hung and hung2 and crashed is not None and broke >= 3
    say()
    say("a05: a stranger's note hangs or crashes the watcher's whole scan; a proof file does the same to the checker.")

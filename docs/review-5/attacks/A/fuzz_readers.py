"""fuzz_readers.py: text from a stranger, thrown at the three readers: Note.decode, the proof checker, the watcher.

Looks for a crash (anything but ValueError from Note.decode, anything raised by the proof checker),
for a proof that checks though it was changed, and for a changed note that still decodes to the same hash.
"""
import json
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))
from btc import Key, p2wsh, sha256, single_key_script  # noqa: E402
from chain import Chain  # noqa: E402
from keeper import Keeper  # noqa: E402
from proof import build_default_proof, verify_default_proof_file  # noqa: E402
from receipts import Note, build_default, build_demand  # noqa: E402
from watcher import Watcher  # noqa: E402

rng = random.Random(20261202)
chain = Chain()
K, user, coins = Keeper(Key("fr-keeper"), 6, 1500), Key("fr-user"), Key("fr-coins")
cs = single_key_script(coins.pub)
n, sig = K.new_deposit(user.pub, 40_000, sha256(b"\x21" * 32), "proof-note")
K.deposit_collected(n.hash())
k = K.deposit_secret(n.hash())
demand = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
assert chain.submit(demand).ok
chain.mine(5)
assert chain.submit(build_default(n, user, (demand.txid, 0, 1500), p2wsh(cs))).ok
good = build_default_proof(chain, n, sig, demand.txid).to_json()
assert verify_default_proof_file(good, chain.merkle_root)[0]
lookup = Watcher(chain, {}).output_at

JUNK = [None, True, False, 0, -1, 1, 2 ** 31, 2 ** 64, -2 ** 63, 0.5, 1e308, "", "00", "zz", "0" * 64, "f" * 66, [], [[]], {}, {"a": 1},
        ["00" * 32], "\u0000", "\ud800", "9" * 5000, [None] * 40]


def mutate_text(s: str) -> str:
    kind = rng.randrange(6)
    i = rng.randrange(len(s))
    if kind == 0:
        return s[:i] + rng.choice("0123456789abcdef\"{}[],:\\ \n-e.") + s[i + 1:]
    if kind == 1:
        return s[:i] + s[i + 1:]
    if kind == 2:
        j = rng.randrange(len(s))
        return s[:min(i, j)] + s[max(i, j):]
    if kind == 3:
        return s[:i] + s[i:i + rng.randrange(1, 40)] * 2 + s[i:]
    if kind == 4:
        return s[:i] + rng.choice(["null", "1e999", "-0", "NaN", "Infinity", "[" * 2000, "\\ud800"]) + s[i:]
    return s[:i] + chr(rng.randrange(1, 0x2FFF)) + s[i:]


def main():
    crashes, accepted, same_hash, harmless_changes = 0, 0, 0, 0
    good_verdict = verify_default_proof_file(good, chain.merkle_root)[1]
    whole = json.loads(good)
    note_text = n.encode().decode()
    note_whole = json.loads(note_text)
    for trial in range(60_000):
        # the proof file
        if trial % 3 == 0:
            text = mutate_text(good)
        elif trial % 3 == 1:
            d = dict(whole)
            d[rng.choice(list(d))] = rng.choice(JUNK)
            text = json.dumps(d)
        else:
            d = dict(whole)
            f = rng.choice(["demand_tx", "spend_tx", "note", "keeper_sig"])
            d[f] = mutate_text(d[f])
            text = json.dumps(d)
        try:
            ok, why = verify_default_proof_file(text, chain.merkle_root, lookup_output=lookup if trial % 2 else None)
        except BaseException as e:  # the checker says it does not raise
            crashes += 1
            print(f"PROOF CHECKER RAISED {type(e).__name__}: {str(e)[:80]}")
            continue
        if ok and text != good:
            same = json.loads(text)
            if same != whole:  # a changed file that still checks
                # The witness of a transaction is not covered by its id, and hex may be written in capitals.
                # Such a file says the same thing. Anything else that still checks is a forged proof.
                from btc import tx_from_hex
                changed = [f for f in whole if same.get(f) != whole[f]]
                harmless = why == good_verdict and all(
                    (f in ("demand_tx", "spend_tx") and tx_from_hex(same[f]).txid == tx_from_hex(whole[f]).txid)
                    or (f in ("keeper_sig", "note", "demand_branch", "spend_branch") and
                        (same[f].lower() if isinstance(same[f], str) else same[f]) == whole[f])
                    for f in changed)
                harmless_changes += harmless
                if not harmless:
                    accepted += 1
                    print(f"A CHANGED PROOF STILL CHECKS; fields changed: {changed}; verdict {why[:70]}")
        # the note
        if trial % 2:
            raw = mutate_text(note_text).encode("utf-8", "surrogatepass")
        else:
            d = dict(note_whole)
            d[rng.choice(list(d))] = rng.choice(JUNK)
            raw = json.dumps(d, sort_keys=True, separators=(",", ":")).encode()
        try:
            m = Note.decode(raw)
        except ValueError:
            continue
        except BaseException as e:
            crashes += 1
            print(f"Note.decode RAISED {type(e).__name__}: {str(e)[:80]}")
            continue
        if raw != n.encode() and m.hash() == n.hash():
            same_hash += 1
    print(f"60,000 changed proofs and 60,000 changed notes: {crashes} crashes; {accepted} changed proofs checked and said "
          f"something else; {harmless_changes} checked with the same transactions and the same verdict (only a witness "
          f"or the case of hex differed); {same_hash} changed notes kept their hash")


if __name__ == "__main__":
    main()

"""two_verdicts.py: one proof file, one checker, two versions of Python, two verdicts (THREATS.md, hole 56).

    python3 two_verdicts.py make FILE                    two real defaults on the chain model, and their proof files
    python3 two_verdicts.py check FILE [--as-it-was]     what this Python says of both

The two defaults differ in one thing, the label that the keeper put into the note. One is plain. The other ends in
U+2FFC, a character that came with Unicode 15.1. Python 3.12 has the tables of Unicode 15.0 and Python 3.13 those of 15.1.

`make` and `--as-it-was` put back the rule as it was: a label was whatever the Python at hand calls printable.
Without `--as-it-was` the rule is the one in receipts.py now, and the command fails if it does not say: the plain one is a
default, and the odd one is no note at all. `output.txt` has what both said, under both versions.
"""
import json
import os
import sys
import unicodedata

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "proto"))
import receipts
from btc import Key, p2wsh, single_key_script
from proof import build_default_proof, verify_default_proof_file
from receipts import build_default, build_demand, htlc_claim, htlc_script


def as_it_was():
    receipts.is_plain = lambda text, longest: isinstance(text, str) and text.isprintable() and len(text) <= longest


def make(path):
    from chain import Chain
    from keeper import Keeper
    from wallet import UserSecrets, check_note
    from watcher import Watcher
    as_it_was()
    made = {}
    for name, label in (("plain", "savings"), ("odd", "savings ⿼")):
        chain, key, me, purse = Chain(), Key("keeper of no principles"), UserSecrets("a user"), Key("a purse")
        spk = p2wsh(single_key_script(purse.pub))
        K = Keeper(key, 144, 1500)
        n, sig = K.new_deposit(me.key(0).pub, 100_000, me.release_hash(0), label)  # nobody agrees on a label: it is the keeper's
        against = check_note(n, sig, keeper=key.pub, user=me.key(0).pub, amount=100_000, activate=n.activate,
                             release=me.release_hash(0), min_window=100, my_hashes=me.hashes)
        deposit = htlc_script(n.activate, key.pub, purse.pub, 200)  # the deposit, which opens the secret that wakes the note
        assert chain.submit(htlc_claim(deposit, key, chain.faucet(p2wsh(deposit), 100_600), K.deposit_secret(n.hash()), spk)).ok
        demand = build_demand(n, K.deposit_secret(n.hash()), chain.faucet(spk, 100_000), purse, single_key_script(purse.pub), spk)
        assert chain.submit(demand).ok
        chain.mine(143)  # and the keeper says nothing
        assert chain.submit(build_default(n, me.key(0), (demand.txid, 0, 1500), spk)).ok
        made[name] = {"keeper": key.pub.hex(), "proof": build_default_proof(chain, n, sig, demand.txid).to_json(),
                      "roots": [chain.merkle_root(h).hex() for h in range(chain.height + 1)]}
        print(f"made, label {name}: the wallet's reasons against the note: {against}; the watcher: "
              f"{Watcher(chain, {demand.txid: (n, sig)}).scan()[0]['outcome']}")
    with open(path, "w") as f:
        json.dump(made, f, indent=1)


def check(path, old_rule):
    if old_rule:
        as_it_was()
    with open(path) as f:
        made = json.load(f)
    said = {}
    for name, m in made.items():
        good, why = verify_default_proof_file(m["proof"], lambda h: bytes.fromhex(m["roots"][h]), keeper=bytes.fromhex(m["keeper"]))
        print(f"Python {sys.version.split()[0]}, Unicode {unicodedata.unidata_version}, the rule {'as it was' if old_rule else 'as it is '}, "
              f"label {name:5}: {'a default' if good else 'NOT A PROOF: ' + why}")
        said[name] = good
    if not old_rule and said != {"plain": True, "odd": False}:
        sys.exit(f"that is not what the rule says: {said}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["make"]:
        make(sys.argv[2])
    elif sys.argv[1:2] == ["check"]:
        check(sys.argv[2], "--as-it-was" in sys.argv)
    else:
        sys.exit(__doc__)

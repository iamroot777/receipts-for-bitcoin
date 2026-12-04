"""Random bending of proof files and notes. It must never raise, and a file that still checks must be about the same default.

    python3 fuzz_proof.py RUNS SEED
"""
import json
import random

from common import *
from chain import Chain
from proof import build_default_proof, verify_default_proof_file
from receipts import Note, TRUE, answer_with_nothing, answer_with_payment, answer_with_ref, answer_with_secret, sign_note

runs, rng = int(sys.argv[1]), random.Random(int(sys.argv[2]))
chain, K, user, coins = Chain(), Keeper(Key("fp-keeper"), 6, 1500), Key("fp-user"), Key("fp-coins")
cs, kc = single_key_script(coins.pub), single_key_script(K.key.pub)
files, true_ones = [], []


def add(kind, act):
    s = sha256(kind.encode())
    n, sig = K.new_deposit(user.pub, 40_000, sha256(s), kind)
    K.deposit_collected(n.hash())
    k = K.deposit_secret(n.hash())
    with chain.block():  # blocks with more than one transaction, so that the Merkle branches are not empty
        for _ in range(rng.randint(0, 4)):
            chain.faucet(p2wsh(cs), 1_000 + rng.randrange(1000))
        d = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
        assert chain.submit(d).ok
        chain.faucet(p2wsh(cs), 777)
    with chain.block() if kind != "late" and kind != "default" else chain.block():
        chain.faucet(p2wsh(cs), 778)
    if kind in ("default", "late"):
        chain.mine(5)
    with chain.block():
        chain.faucet(p2wsh(cs), 779 + rng.randrange(100))
        res = chain.submit(act(n, (d.txid, 0, 1500), s))
        assert res.ok, (kind, res)
        chain.faucet(p2wsh(cs), 780)
    p = build_default_proof(chain, n, sig, d.txid)
    files.append((kind, p.to_json()))


add("default", lambda n, m, s: build_default(n, user, m, p2wsh(cs)))
add("nothing", lambda n, m, s: answer_with_nothing(n, K.key, m, p2wsh(kc)))
add("secret", lambda n, m, s: answer_with_secret(n, K.key, m, s, p2wsh(kc)))
add("payment", lambda n, m, s: answer_with_payment(n, K.key, m, chain.faucet(p2wsh(kc), 100_000), kc, p2wsh(kc)))
add("pointer", lambda n, m, s: answer_with_ref(n, K.key, m, chain.faucet(n.pay_spk(), 40_000)[0], 0, p2wsh(kc)))
look = Watcher(chain, {}).output_at
truth = {}
for kind, text in files:
    ok, why = verify_default_proof_file(text, chain.merkle_root, lookup_output=look, keeper=K.key.pub)
    truth[kind] = ok
    if ok:
        d = json.loads(text)
        true_ones.append((d["note"], d["demand_height"], d["spend_height"]))
print("  as they are:", truth)
assert truth == {"default": True, "nothing": True, "secret": False, "payment": False, "pointer": False}
headers = [chain.merkle_root(h) for h in range(chain.height + 1)]
passed = 0
for i in range(runs):
    kind, text = rng.choice(files)
    d = json.loads(text)
    for _ in range(rng.choice([1, 1, 1, 2, 3])):
        f = rng.choice(list(d))
        other = json.loads(rng.choice(files)[1])
        v = d[f]
        how = rng.randrange(8)
        if how == 0:
            d[f] = other[f]
        elif how == 1 and isinstance(v, str) and v:
            at = rng.randrange(len(v))
            d[f] = v[:at] + rng.choice("0123456789abcdef{}\",: \x00\ud800") + v[at + rng.choice([0, 1]):]
        elif how == 2 and isinstance(v, int):
            d[f] = rng.choice([v + 1, v - 1, -v, v - len(headers), v + (1 << 32), v * 1.0, str(v), True])
        elif how == 3 and isinstance(v, list):
            d[f] = rng.choice([v[:-1], v + ["00" * 32], v[::-1], v * 2, other.get(f), [], None])
        elif how == 4:
            d[f] = rng.choice([None, [], {}, 0, "", "00", 1e999, [[]], "zz"])
        elif how == 5 and isinstance(v, str) and len(v) > 8:
            at = 2 * rng.randrange(len(v) // 2)
            d[f] = v[:at] + "%02x" % rng.randrange(256) + v[at + 2:]
        elif how == 6 and isinstance(v, str):
            d[f] = v.upper()
        elif how == 7 and isinstance(v, str):
            d[f] = v + rng.choice(["", " ", "00", "\n"])
    try:
        bent = json.dumps(d)
    except ValueError:
        continue
    for root in (chain.merkle_root, headers.__getitem__):
        ok, why = verify_default_proof_file(bent, root, lookup_output=look, keeper=K.key.pub)  # must not raise
        if ok:
            passed += 1
            assert (d["note"], d["demand_height"], d["spend_height"]) in true_ones, (kind, why, d)
print(f"  {runs} bent files: none raised; {passed} checks still passed, every one about a default that is true")
bad = 0
raw = [K.recs[h].note.encode() for h in K.recs]
for i in range(runs):
    r = bytearray(rng.choice(raw))
    for _ in range(rng.choice([1, 2, 3])):
        at = rng.randrange(len(r))
        r[at:at + rng.choice([0, 1, 2])] = bytes([rng.randrange(256)]) * rng.choice([0, 1, 2])
    try:
        n = Note.decode(bytes(r))
        assert n.encode() == bytes(r)
    except ValueError:
        bad += 1
print(f"  {runs} bent notes: {bad} refused with a ValueError, the rest are notes in their one form, none raised anything else")

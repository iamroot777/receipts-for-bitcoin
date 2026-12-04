"""Class 4. Mutate a valid default proof file at random (JSON-level and byte-level) and check that verify_default_proof_file
never raises, never accepts a proof about a different note/keeper, and accepts nothing but the original or a harmless re-encoding."""
from common import *
import json, random, proof
from btc import tx_from_hex
W = World(window=8)
a, a_sig, a_key, a_s, a_k = W.live_note(amount=50_000)
d = W.demand(a, a_sig, a_k)
W.chain.mine(a.window)
assert W.take_back(a, a_key, d)
p = proof.build_default_proof(W.chain, a, a_sig, d.txid)
text = p.to_json()
hdr = W.chain.merkle_root
ok, why = proof.verify_default_proof_file(text, hdr, keeper=W.keeper_key.pub)
print("original:", ok, why[:70])
rng = random.Random(5)
raised = accepted = 0
COUNT2 = {}
weird = []
for i in range(40000):
    t = list(text)
    mode = rng.random()
    if mode < 0.5:       # byte-level
        for _ in range(rng.randint(1, 3)):
            j = rng.randrange(len(t)); t[j] = rng.choice('0123456789abcdef"{}[],:-. 0xnulltrue')
        s = "".join(t)
    else:                # field-level
        dd = json.loads(text); k = rng.choice(list(dd))
        dd[k] = rng.choice([None, True, -1, 1.0, 2**70, "", "zz", [], {}, [""]*40, "0"*64, dd[k], str(dd[k])[:-1], 10**4300 if False else 0])
        s = json.dumps(dd)
    try:
        ok, why = proof.verify_default_proof_file(s, hdr, keeper=W.keeper_key.pub)
    except BaseException as e:
        raised += 1; weird.append((type(e).__name__, str(e)[:80])); continue
    if ok:
        try: same = json.loads(s) == json.loads(text)
        except Exception: same = False
        if not same:
            accepted += 1
            a0, b0 = json.loads(s), json.loads(text)
            diff = [k for k in b0 if a0.get(k) != b0[k]]
            harmless = True
            for k in diff:
                if k in ("demand_tx", "spend_tx"):
                    try:
                        x, y = tx_from_hex(a0[k]), tx_from_hex(b0[k])
                        if x.ser(witness=False) != y.ser(witness=False): harmless = False
                    except Exception: harmless = False
                else: harmless = False
            COUNT2[(tuple(diff), harmless)] = COUNT2.get((tuple(diff), harmless), 0) + 1
print("mutations 40000; exceptions escaping:", raised, "; accepted although changed:", accepted)
print(COUNT2)

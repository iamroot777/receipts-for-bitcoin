"""Class 1/3. The stock random attacker of proto/driver_tests.py, loaded WITHOUT its tests, with four extra moves it lacks:
  replay   - a stranger replays an old signed 'withdraw on chain' request (D6 signatures carry no nonce)
  selfpay  - a demand that also pays the note's own address (output 2), with the marker larger than the minimum
  paypar   - somebody pays the PARENT address of a note (voids its children) at any moment
  tellall  - anyone tells the keeper any secret anyone has used (release, payout, tag)
Same checks as the stock attacker (paid <= came in, audit, no default for an awake keeper, all verdicts good at the end)."""
import os, random, re, sys
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "proto"))
os.chdir(os.path.join(here, "..", "proto"))
src = open("driver_tests.py").read()
src = src.replace('def test(fn):\n    fn()\n', 'def test(fn):\n    return fn\n    fn()\n', 1)
src = src.split('@test\ndef a_random_attacker_cannot_beat_the_keepers_software')[0]   # drop the stock runner
src = src.replace('"reorg", "reorg", "again", "again", "pocket"])', '"reorg", "reorg", "again", "again", "pocket", "replay", "replay", "selfpay", "paypar", "tellall"])', 1)
extra = '''
            elif move == "on chain" and h and False:
                pass
            elif move == "replay" and OLD:
                oh, osig = rng.choice(OLD)
                W.D.withdraw_on_chain(oh, osig)
            elif move == "selfpay" and h and mine[h]["tag"] is not None and len(mine[h]["tag"]) == 32:
                m = mine[h]; nn = m["note"]
                coin = W.chain.faucet(p2wsh(W.purse_script), 400_000)
                mv = rng.choice([nn.marker_min, nn.marker_min + 5000, 30_000])
                from receipts import tag_output, marker_script
                from btc import Tx, TxIn, TxOut, sign_input
                tx = Tx(vin=[TxIn(coin[0], coin[1])], vout=[TxOut(mv, p2wsh(marker_script(nn))), tag_output(m["tag"]),
                        TxOut(nn.amount, nn.pay_spk()), TxOut(coin[2] - mv - nn.amount - 600, p2wsh(W.purse_script))])
                tx.vin[0].witness = [sign_input(W.purse, tx, 0, W.purse_script, coin[2]), W.purse_script]
                assert W.chain.submit(tx).ok
                W.bulletin[tx.txid] = (nn, m["sig"]); demands.append((tx, h))
            elif move == "paypar" and h:
                par = W.K.recs[h].note.parent
                if par is not None:
                    pn = W.K.recs[par].note
                    W.chain.faucet(pn.pay_spk(), pn.amount)
            elif move == "tellall":
                pool = [x for m in mine.values() for x in (m["release"], m["payout"], m["tag"]) if x is not None and len(x) == 32]
                if pool:
                    W.D.tell(rng.choice(pool))
'''
src = src.replace('            elif move == "reorg":\n                look_through()', extra + '            elif move == "reorg":\n                look_through()', 1)
# remember signed on-chain withdrawals for replay
src = src.replace('''                W.D.withdraw_on_chain(h, owner_signs(h, "withdraw on chain", [], wrong=rng.random() < 0.05))''',
'''                _s = owner_signs(h, "withdraw on chain", [])
                OLD.append((h, _s))
                W.D.withdraw_on_chain(h, _s)''', 1)
WIN = os.environ.get("FUZZ_WINDOWS")
if WIN:
    assert "rng.choice([8, 12, 20, 30])" in src
    src = src.replace("rng.choice([8, 12, 20, 30])", "rng.choice([%s])" % WIN, 1)
AM = os.environ.get("FUZZ_ANSWER_MARGIN")
if AM:
    assert "answer_margin=2, tag=f" in src
    src = src.replace("answer_margin=2, tag=f", "answer_margin=%s, tag=f" % AM, 1)
RD = os.environ.get("FUZZ_REORG_DEPTH")
if RD is not None:
    assert 'tag=f"fz{rng.randrange(10 ** 9)}")' in src
    src = src.replace('tag=f"fz{rng.randrange(10 ** 9)}")', 'tag=f"fz{rng.randrange(10 ** 9)}", reorg_depth=%s)' % RD, 1)
src = "OLD = []\n" + src
for needle in ('"replay", "replay", "selfpay"', 'elif move == "replay" and OLD', "OLD.append((h, _s))", "def test(fn):\n    return fn"):
    assert needle in src, needle
COUNT = {}
src = src.replace('        h = rng.choice(list(mine)) if mine else None\n', '        h = rng.choice(list(mine)) if mine else None\n        COUNT[move] = COUNT.get(move, 0) + 1\n', 1)
assert "COUNT[move]" in src
g = {"__name__": "fuzz_ext_loaded", "COUNT": COUNT}
exec(compile(src, "driver_tests_modified", "exec"), g)
runs = int(sys.argv[1]) if len(sys.argv) > 1 else 100
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 90210
rng = random.Random(seed)
tin = tout = tj = 0
for i in range(runs):
    g["OLD"].clear()
    try:
        a, b, c = g["attack_the_driver_once"](rng, rng.randint(15, 80))
    except AssertionError as e:
        print(f"run {i}: ASSERTION: {str(e)[:300]}"); raise
    tin, tout, tj = tin + a, tout + b, tj + c
print({k: v for k, v in sorted(COUNT.items())})
print(f"{runs} runs, seed {seed}: took in {tin}, paid out {tout}, demands judged {tj}, no assertion fired")

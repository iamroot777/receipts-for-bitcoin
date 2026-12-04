"""Held: (1) every form of the marker's chooser item, run through Bitcoin Core's interpreter, against the judge's reading.
(2) odd spellings of a note (upper-case hex, spaces, duplicate keys, float or string numbers, extra keys) against Note.decode."""
import os, sys, json
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))
from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256, sign_input, single_key_script
from chain import Chain
from keeper import Keeper
from receipts import *
from receipts import _reads_as_true
from watcher import Watcher

KEEPER, user, purse = Key("k"), Key("u"), Key("p")
ps = single_key_script(purse.pub)
K = Keeper(KEEPER, 6, 1500)
n, sig = K.new_deposit(user.pub, 40_000, sha256(b"\x21" * 32), "x")
K.deposit_collected(n.hash()); k = K.deposit_secret(n.hash())
chain = Chain()
forms = [b"", b"\x00", b"\x80", b"\x00\x00", b"\x00\x80", b"\x80\x00", b"\x01", b"\x02", b"\x01\x00", b"\xff"]
bad = 0
for f in forms:
    for who in ("keeper", "user"):
        d = build_demand(n, k, chain.faucet(p2wsh(ps), 100_000), purse, ps, p2wsh(ps)); assert chain.submit(d).ok
        chain.mine(n.window)
        ms = marker_script(n)
        tx = Tx(vin=[TxIn(d.txid, 0, n.window)], vout=[TxOut(1500 - FEE, p2wsh(ps))])
        tx.vin[0].witness = [sign_input(KEEPER if who == "keeper" else user, tx, 0, ms, 1500), f, ms]
        ok = chain.submit(tx).ok
        if ok:
            out = Watcher(chain, {d.txid: (n, sig)}).scan()[-1]["outcome"]
            expect = BAD_ANSWER if _reads_as_true(f) else DEFAULT
            want_who = "keeper" if _reads_as_true(f) else "user"
            agree = (who == want_who) and out == expect
            bad += not agree
            print(f"chooser {f.hex() or 'empty':6} signed by {who:6}: chain accepts, judge says {out}  {'ok' if agree else 'MISMATCH'}")
print("mismatches between the chain and the judge:", bad)

K2 = Keeper(KEEPER, 6, 1500)
raw = n.encode().decode()
d = json.loads(raw)
variants = {
  "upper-case hex": raw.replace(d["user"], d["user"].upper()),
  "space inside hex": raw.replace(d["user"], d["user"][:2] + " " + d["user"][2:]),
  "amount as float": raw.replace('"amount_sats":40000', '"amount_sats":40000.0'),
  "amount as string": raw.replace('"amount_sats":40000', '"amount_sats":"40000"'),
  "amount as true->1": raw.replace('"amount_sats":40000', '"amount_sats":true'),
  "extra key": raw[:-1] + ',"zz":1}',
  "key order": json.dumps(d, separators=(",", ":")),
  "spaces": json.dumps(d, sort_keys=True),
  "duplicate key": raw[:-1] + ',"v":2}',
  "unicode label": raw.replace('"label":"x"', '"label":"\\u0078"'),
}
for name, text in variants.items():
    try:
        Note.decode(text.encode()); r = "ACCEPTED"
    except ValueError as e:
        r = "refused"
    print(f"{name:20}: {r}")

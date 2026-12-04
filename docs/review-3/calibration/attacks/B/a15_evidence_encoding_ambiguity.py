"""a15: SPEC 7.2's evidence forms can be read two ways; the reference judge accepts one.

SPEC 7.1 writes the tag as `OP_RETURN "RCP2" || activation secret (32)` and
says "The tag is 36 bytes of data": one push. SPEC 7.2 writes evidence as
`OP_RETURN "RCA2" 0x01 secret(32)` and `OP_RETURN "RCA2" 0x03 txid(32) vout(1)`,
with no `||`, no size, and no byte order for the txid. receipts.parse_evidence
accepts only one direct push, and the txid in display (reversed) byte order.

A second keeper implementation that writes three pushes, or the txid in
Bitcoin's internal byte order (as it appears in an outpoint), gives an answer
the reference judge calls a default. Both answers below are valid Bitcoin and
carry the right secret / the right payment.
"""
from world import Wallet, deposit, post_demand, WINDOW, MARKER_MIN
from btc import Key, OP_RETURN, Tx, TxIn, TxOut, push, script, sha256, sign_input
from chain import Chain
from keeper import Keeper
from receipts import ATAG, EV_REF, EV_SECRET, FEE, TRUE, marker_script, pay_note
from watcher import Watcher

chain = Chain()
kkey = Key("a15-keeper")
K = Keeper(kkey, WINDOW, MARKER_MIN)
kw = Wallet(chain, kkey, 4)
aw = Wallet(chain, Key("a15-alice-coins"), 6)


def answer(n, marker, data_spk):
    txid, vout, value = marker
    tx = Tx(vin=[TxIn(txid, vout)], vout=[TxOut(value - FEE, kw.spk), TxOut(0, data_spk)])
    ms = marker_script(n)
    tx.vin[0].witness = [sign_input(kkey, tx, 0, ms, value), TRUE, ms]
    res = chain.submit(tx)
    assert res.ok, res
    return tx


bulletin = {}
# (1) a note ended by its release secret; evidence written as three pushes
r1 = sha256(b"a15 r1")
n1, s1, k1 = deposit(chain, K, kkey, kw, aw, Key("a15-u1").pub, 100_000, sha256(r1), "three pushes")
K.learn(r1)
m, d = post_demand(chain, aw, n1, k1); bulletin[d.txid] = (n1, s1)
answer(n1, m, script(OP_RETURN, push(ATAG), push(bytes([EV_SECRET])), push(r1)))

# (2) a note paid on the chain; pointer written with the txid in internal byte order
n2, s2, k2 = deposit(chain, K, kkey, kw, aw, Key("a15-u2").pub, 100_000, sha256(b"a15 r2"), "internal order")
K.begin_on_chain_payout(n2.hash())
coin = kw.pop()
p = pay_note(n2, coin, kkey, kw.script, kw.spk)
assert chain.submit(p).ok
K.record_on_chain_payment(n2.hash(), p.txid, 0)
m, d = post_demand(chain, aw, n2, k2); bulletin[d.txid] = (n2, s2)
answer(n2, m, script(OP_RETURN, push(ATAG + bytes([EV_REF]) + bytes.fromhex(p.txid)[::-1] + bytes([0]))))

for row in Watcher(chain, bulletin).scan():
    print(f"{row['note']:<15} {row['outcome']}: {row['detail']}")

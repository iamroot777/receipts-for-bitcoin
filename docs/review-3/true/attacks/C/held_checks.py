"""Attacks that were tried and did not work. Each prints HELD with the evidence.  Run: python3 attacks/held_checks.py"""
from _world import World, p2wsh, single_key_script  # noqa: F401
from btc import Tx, TxIn, TxOut, sha256, sign_input
from receipts import (BAD_ANSWER, DEFAULT, FALSE, INVALID, PAID, SETTLED, Note, build_default, evidence_secret,
                      judge_spend, marker_script, note_problem, TRUE)

w = World(window=12, tag="held")
n, sig, ukey, rel, act = w.live_note()
ks = single_key_script(w.keeper_key.pub)


def spend_with_chooser(chooser, key, seq, outs, who):
    d = w.demand(n, sig, act)
    tx = Tx(vin=[TxIn(d.txid, 0, seq)], vout=outs)
    ms = marker_script(n)
    tx.vin[0].witness = [sign_input(key, tx, 0, ms, d.vout[0].value), chooser, ms]
    return d, tx


# H1 non-minimal choosers: which of them does Core's interpreter accept, and does the judge read the branch the same way?
for label, ch, key, branch_true in [("keeper, 0x02", b"\x02", w.keeper_key, True), ("keeper, 0x0100 (non-minimal)", b"\x01\x00", w.keeper_key, True),
                                    ("user, 0x00", b"\x00", ukey, False), ("user, 0x80 (minus zero)", b"\x80", ukey, False),
                                    ("user, 0x000080", b"\x00\x00\x80", ukey, False), ("user, 0x8000", b"\x80\x00", ukey, True)]:
    w2 = w
    d = w.demand(n, sig, act)   # no tick: this keeper is asleep for the chooser test
    seq = 0xFFFFFFFE if branch_true else 12
    tx = Tx(vin=[TxIn(d.txid, 0, seq)], vout=[TxOut(d.vout[0].value - 600, p2wsh(w.purse_script))])
    ms = marker_script(n)
    tx.vin[0].witness = [sign_input(key, tx, 0, ms, d.vout[0].value), ch, ms]
    if not branch_true:
        w.chain.mine(12)
    res = w.chain.submit(tx)
    if res.ok:
        verdict = judge_spend(n, tx, 0, None)[0]
        expect = (BAD_ANSWER if branch_true else DEFAULT)
        print(f"H1 chooser {label}: chain {'accepts' if res.ok else 'rejects'}; judge={verdict}; branch Core ran matches judge: {verdict == expect}")
        assert verdict == expect
    else:
        print(f"H1 chooser {label}: chain rejects ({res.reasons[0][:60]}), nothing for the judge to misread")

# H3 one answer transaction spends two markers: evidence for one note must not leak to the other
n2, sig2, k2, rel2, act2 = w.live_note()
dA, dB = w.demand(n, sig, act), w.demand(n2, sig2, act2)
ms1, ms2 = marker_script(n), marker_script(n2)
tx = Tx(vin=[TxIn(dA.txid, 0), TxIn(dB.txid, 0)], vout=[TxOut(n.amount, n.pay_spk()), TxOut(1000, p2wsh(ks))])
tx.vin[0].witness = [sign_input(w.keeper_key, tx, 0, ms1, dA.vout[0].value), TRUE, ms1]
tx.vin[1].witness = [sign_input(w.keeper_key, tx, 1, ms2, dB.vout[0].value), TRUE, ms2]
coin = w.chain.faucet(p2wsh(ks), n.amount + 5000)
tx.vin.append(TxIn(*coin[:2])); tx.vin[2].witness = [sign_input(w.keeper_key, tx, 2, ks, coin[2]), ks]
tx.vout[1] = TxOut(coin[2] + dA.vout[0].value + dB.vout[0].value - n.amount - 600, p2wsh(ks))
for i in (0, 1):
    pass
tx.vin[0].witness[0] = sign_input(w.keeper_key, tx, 0, ms1, dA.vout[0].value)
tx.vin[1].witness[0] = sign_input(w.keeper_key, tx, 1, ms2, dB.vout[0].value)
tx.vin[2].witness = [sign_input(w.keeper_key, tx, 2, ks, coin[2]), ks]
r = w.chain.submit(tx)
print("H3 two markers, one payment to note A's address:", r)
oa = judge_spend(n, tx, 0, None)[0]; ob = judge_spend(n2, tx, 1, None)[0]
print(f"   verdict A={oa}  verdict B={ob}")
assert oa == PAID and ob == BAD_ANSWER

# H4 a secret of the right hash but kind byte 0x02, or trailing byte: not evidence
from btc import OP_RETURN, push, script
for label, payload in [("kind 0x02", b"RCA2\x02" + rel), ("33 bytes", b"RCA2\x01" + rel + b"\x00"), ("31 bytes", b"RCA2\x01" + rel[:31])]:
    d = w.demand(n, sig, act)
    t = Tx(vin=[TxIn(d.txid, 0)], vout=[TxOut(d.vout[0].value - 600, p2wsh(ks)), TxOut(0, script(OP_RETURN, push(payload)))])
    t.vin[0].witness = [sign_input(w.keeper_key, t, 0, ms1, d.vout[0].value), TRUE, ms1]
    v = judge_spend(n, t, 0, None)[0]
    print(f"H4 answer carrying {label}: judge={v}")
    assert v == BAD_ANSWER
w.close()
print("HELD")

"""a06: the default proof reads "who spent the marker" from bytes that the block header does not cover.

proof.verify_default_proof ties the spending transaction to a block by its txid. A txid does not
cover the witness. The checker then asks judge_spend, which decides DEFAULT from one witness item
(`w[1] == b""`) before it looks at any output, and nothing verifies a signature. Whoever writes the
proof file can therefore swap the witness of the keeper's real answer for `[anything, b"", script]`.

Two later checks stand in the way, and both are about the keeper's transaction, not about the forger:
  1. the answer must have been mined `window` or more blocks after the demand (a late answer), and
  2. the answer's marker input must carry a sequence number whose low 16 bits are >= window, with
     bits 22 and 31 clear. (Bitcoin then only accepts the answer once the marker is that old, so
     check 2 implies check 1.)
The answer builders in receipts.py always use sequence 0xFFFFFFFE, so check 2 stops the forgery
against THIS keeper code. Nothing in SPEC.md tells a keeper to do that. A keeper whose wallet writes
the age of the coin it spends into the sequence number, and who answers after the window (the user
has not taken the marker back yet), is framed with a file that verifies.

Run: the keeper PAYS the note in its answer (the watcher says PAID). The forged file says DEFAULT.
"""
from _common import World, say, sha256, Tx, TxIn, TxOut, sign_input, FEE
from btc import tx_from_hex
from proof import DefaultProof, build_default_proof, verify_default_proof
from receipts import DEFAULT, PAID, TRUE, marker_script


def late_paying_answer(W, n, marker, sequence):
    """The same transaction as receipts.answer_with_payment, with a chosen sequence number on the marker input."""
    coin = W.kw.pop()
    m_txid, m_vout, m_value = marker
    c_txid, c_vout, c_value = coin
    tx = Tx(vin=[TxIn(m_txid, m_vout, sequence), TxIn(c_txid, c_vout)],
            vout=[TxOut(n.amount, n.pay_spk()), TxOut(c_value + m_value - n.amount - FEE, W.kw.spk)])
    ms = marker_script(n)
    tx.vin[0].witness = [sign_input(W.kkey, tx, 0, ms, m_value), TRUE, ms]
    tx.vin[1].witness = [sign_input(W.kkey, tx, 1, W.kw.script, c_value), W.kw.script]
    return tx


def forge(chain, n, sig, demand_txid):
    p = build_default_proof(chain, n, sig, demand_txid)
    spend = tx_from_hex(p.spend_tx)
    idx = next(i for i, v in enumerate(spend.vin) if (v.txid, v.vout) == (demand_txid, 0))
    spend.vin[idx].witness = [b"not a signature", b"", marker_script(n)]   # the txid does not change
    p.spend_tx = spend.ser().hex()
    return DefaultProof.from_json(p.to_json())


def run(sequence, label):
    say(f"--- the keeper's answer carries sequence {sequence:#x} ({label}) ---")
    W = World()
    n, sig, uk, k = W.live_deposit(1, 100_000, sha256(b"\x0c" * 32), "paid-late")
    marker, demand = W.post_demand(n, sig, k)
    W.chain.mine(W.K.window)            # the keeper is late; the user has not taken the marker back
    ans = late_paying_answer(W, n, marker, sequence)
    res = W.chain.submit(ans)
    assert res.ok, res
    rows = W.report(only={demand.txid})
    assert rows[0]["outcome"] == PAID
    honest = build_default_proof(W.chain, n, sig, demand.txid)
    say(f"  the honest proof file: {verify_default_proof(honest, W.chain.merkle_root)}")
    forged = forge(W.chain, n, sig, demand.txid)
    good, why = verify_default_proof(forged, W.chain.merkle_root)
    say(f"  the forged proof file: ({good}, {why!r})")
    return good, why


if __name__ == "__main__":
    g1, _ = run(0xFFFFFFFE, "what receipts.py always writes")
    say()
    g2, why2 = run(6, "a wallet that writes the marker's age in blocks there")
    assert not g1 and g2 and why2.startswith(DEFAULT)
    say()
    say("a06: for a late answer with a small sequence number, a file that verifies says DEFAULT about a note that was PAID.")

"""A cheaper design that does the same: the list in a witness script, at a quarter of the price, and one file with headers still shows it.

The page knows that the secrets "could go into a witness, which older nodes pass on and which counts a quarter", and says of the evidence that it "could
not, as the judge reads outputs". The trouble with a witness is that a transaction's id does not cover it. But a coin locked to the hash of a script can
only be spent by showing that script, and that hash is in the output of the transaction that made the coin, whose id the spend names. So:

  1. The poster makes a coin (a "carrier") locked to the hash of:  <520 bytes of the list> DROP ... <the poster's key> CHECKSIG.
  2. The demand spends it. Output 0 is the marker, as on the page. Output 1 is a data output of 4 bytes, "RCP4", to find it by.
  The list is in the demand's witness, and it is in the block, or the demand would not be. The marker commits to it by its hash, as on the page.
  The file holds the transaction that made the carrier (its id is in the demand's input), the demand, and the script. A checker with headers needs no more.

The keeper's secrets can go the same way: it makes a carrier of its own, for instance with the payment it makes anyway, and its answer spends the marker
and the carrier.

Every transaction below is shown to the chain model, which checks it with Bitcoin Core's interpreter. What nodes pass on was not run: the limit of 3,600 bytes for
a witness script that a node passes on is from memory of Bitcoin Core's policy.h, and has to be looked up.
"""
from group_judge import *
from btc import OP_CHECKSIG, OP_DROP, Key, push, script, sign_input, single_key_script

SCRIPT_MOST, PUSH_MOST = 3_600, 520
keeper, poster, purse = Key("a11-keeper"), Key("a11-poster"), Key("a11-purse")
cs, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))
kcs, kspk = single_key_script(keeper.pub), p2wsh(single_key_script(keeper.pub))
RATE = 600 / 165


def carriers(payload, key):
    """The scripts that carry these bytes, each of a size that nodes pass on."""
    room, out = SCRIPT_MOST - 35, []
    while payload:
        parts, left = [], room
        while payload and left > 4:
            take = min(PUSH_MOST, left - 4, len(payload))
            parts += [push(payload[:take]), OP_DROP]
            payload, left = payload[take:], left - take - 4
        out.append(script(*parts, push(key.pub), OP_CHECKSIG))
    return out


def carried(ws):
    """The bytes a carrier holds, or None if this is not one. One form, byte for byte."""
    data, at = b"", 0
    while at < len(ws) and len(ws) - at > 35:
        op = ws[at]
        size, skip = (op, 1) if 1 <= op <= 75 else (ws[at + 1], 2) if op == 0x4C else (int.from_bytes(ws[at + 1:at + 3], "little"), 3) if op == 0x4D else (None, 0)
        if size is None or ws[at + skip + size] != OP_DROP:
            return None
        data, at = data + ws[at + skip:at + skip + size], at + skip + size + 1
    return data if data and ws[at:at + 1] == b"\x21" and ws[-1] == OP_CHECKSIG and len(ws) - at == 35 else None


def from_witness(tx, made_by):
    """The list, or the evidence, that this transaction's carriers hold. `made_by(txid)`: the transaction that made a coin, from the chain or from a file.
    Each script has to hash to the output that its coin was locked to. Nothing else of the witness is believed."""
    data = b""
    for i in tx.vin:
        ws = i.witness[-1] if i.witness else b""
        made = made_by(i.txid)
        if made is not None and made.txid == i.txid and made.vout[i.vout].spk == p2wsh(ws) and carried(ws):
            data += carried(ws)
    return data or None


def make_carriers(chain, payload, key, owner, owner_script, value, keep_change=True):
    """The transaction that makes the carriers. Returns it and their coins. Their sats are what the transaction that spends them needs."""
    scripts = carriers(payload, key)
    coin = chain.faucet(p2wsh(owner_script), 10_000_000)
    each = value // len(scripts) + 1
    tx = Tx(vin=[TxIn(coin[0], coin[1])], vout=[TxOut(each, p2wsh(s)) for s in scripts] + [TxOut(10_000_000 - each * len(scripts) - 2_000, p2wsh(owner_script))])
    tx.vin[0].witness = [sign_input(owner, tx, 0, owner_script, coin[2]), owner_script]
    assert chain.submit(tx).ok
    return tx, [(tx.txid, i, each, s) for i, s in enumerate(scripts)]


def spend_carriers(tx, coins, key, first):
    for i, (_txid, _vout, value, ws) in enumerate(coins):
        tx.vin[first + i].witness = [sign_input(key, tx, first + i, ws, value), ws]


def run(people, entry=36):
    chain = Chain()
    W = 144
    ks = [sha256(b"a11-k%d" % i) for i in range(people)]
    notes = []
    for i, k in enumerate(ks):
        r = sha256(b"a11-r%d" % i)
        n = GroupNote(keeper=keeper.pub, user=Key(f"a11-u{i}").pub, amount=20_000, activate=sha256(k), release=sha256(r), window=W, marker_min=1_500,
                      nonce=i.to_bytes(16, "big"), label=f"n{i}")
        notes.append((n, sign_note(keeper, n), k, r))
    listed = group_list(W, poster.pub, [(k, n.hash()) for n, _s, k, _r in notes])
    if entry != 36:  # 12 bytes of the secret and 4 of the hash, for deposits
        listed = listed[:39] + b"".join(sorted(k[:12] + n.hash()[:4] for n, _s, k, _r in notes))
    ms, marker = group_script(keeper.pub, poster.pub, W, GRACE, listed), 1_500 + 300 * (people - 1)
    made, coins = make_carriers(chain, listed, poster, purse, cs, marker + 10_000)
    d = Tx(vin=[TxIn(c[0], c[1]) for c in coins], vout=[TxOut(marker, p2wsh(ms)), data_output(b"RCP4")])
    spend_carriers(d, coins, poster, 0)
    res = chain.submit(d)
    assert res.ok, res
    assert from_witness(d, lambda t: chain.get_tx(t)[0]) == listed, "the keeper reads the list off the chain"
    # The file: the transaction that made the carriers, the demand with its witness, and the demand's branch. Headers do the rest.
    f = json.loads(json.dumps(dict(made=made.ser().hex(), demand=d.ser().hex(), place=[chain.merkle_branch(d.txid)[0], chain.merkle_branch(d.txid)[1]])))
    fd, fm = tx_from_hex(f["demand"]), tx_from_hex(f["made"])
    assert merkle_climb(fd.txid, f["place"][1], []) == chain.merkle_root(f["place"][0])
    assert from_witness(fd, lambda t: fm if t == fm.txid else None) == listed and p2wsh(group_script(keeper.pub, poster.pub, W, GRACE, listed)) == fd.vout[0].spk
    bent = tx_from_hex(f["demand"])  # a file with one byte of the list changed in the witness
    ws = bytearray(bent.vin[0].witness[-1])
    ws[60] ^= 1
    bent.vin[0].witness[-1] = bytes(ws)
    assert bent.txid == d.txid and from_witness(bent, lambda t: fm if t == fm.txid else None) != listed, "the id is the same, and the list is not believed"
    # The keeper answers with a secret for each, carried the same way, and with a pointer as on the page.
    at = chain.height
    shown = SHOWN + evidence_for_each([r for _n, _s, _k, r in notes])
    k_made, k_coins = make_carriers(chain, shown, keeper, keeper, kcs, 2_000)
    a = Tx(vin=[TxIn(d.txid, 0)] + [TxIn(c[0], c[1]) for c in k_coins], vout=[TxOut(marker, kspk)])
    a.vin[0].witness = [sign_input(keeper, a, 0, ms, marker), b"\x01", ms]
    spend_carriers(a, k_coins, keeper, 1)
    res = chain.submit(a)
    assert res.ok and from_witness(a, lambda t: chain.get_tx(t)[0]) == shown, res
    chain.rewind(at)
    chain.mine(W)
    back = Tx(vin=[TxIn(d.txid, 0, W)], vout=[TxOut(marker - 600, spk)])
    back.vin[0].witness = [sign_input(poster, back, 0, ms, marker), b"\x01", b"", ms]
    assert chain.submit(back).ok
    chain.engine.p.stdin.close()
    extra = made.vsize  # a transaction of its own. A poster that pays somebody anyway can add the outputs to that, for 43 vbytes each
    return made.vsize, 43 * len(coins), d.vsize, back.vsize, k_made.vsize, a.vsize


print("| People | On the page: demand, take-back | each | List in a witness: the carrier's transaction, demand, take-back | each | 12 + 4 bytes in a witness (deposits only), each | Answer with a secret for each: on the page; in a witness, with the carrier's transaction |")
print("| --: | --: | --: | --: | --: | --: | --: |")
from group_demand import measure  # noqa: E402
c = Chain()
for people in (1, 2, 5, 10, 25, 50, 100, 250):
    d, back, _any, shown, _pointed = measure(people, c)
    made, _outs, d2, back2, k_made, a2 = run(people)
    m3, _o3, d3, b3, _k3, _a3 = run(people, entry=16)
    print(f"| {people} | {d:,}, {back} | {(d + back) / people:.0f} | {made}, {d2:,}, {back2} | {(made + d2 + back2) / people:.0f} | {(m3 + d3 + b3) / people:.0f} | {shown:,}; {k_made + a2:,} |")
print("\nEvery transaction was taken by the chain model. The list was read off the witness by the keeper, and off a file by a checker with headers only. A file with one byte of "
      "the list changed has the same transaction id, and is not believed.")

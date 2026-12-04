"""Where docs/SPEC.md's text and the code read the same thing differently.

SPEC 4: "`chain` and `label` are each one line of plain text." No length is stated.
SPEC 7.1: the tag is OP_RETURN "RCP2" || activation secret.  SPEC 7.2: evidence is
"OP_RETURN and one push of ...". Which push opcode is not stated.

The code (receipts.note_problem, parse_tag, parse_evidence) also requires: chain at most 32
characters, label at most 80, and a push whose opcode is its own length (no OP_PUSHDATA1).
Bitcoin itself takes either form of push in an OP_RETURN output.

    cd attacks && python3 spec_text_vs_code.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))

from btc import OP_RETURN, Key, Tx, TxIn, TxOut, p2wsh, script, sha256, sign_input, single_key_script  # noqa: E402
from chain import Chain  # noqa: E402
from receipts import (ATAG, EV_SECRET, FEE, TAG, TRUE, Note, judge_spend, marker_script, note_problem, parse_evidence,  # noqa: E402
                      parse_tag, sign_note)
from watcher import Watcher  # noqa: E402

KEEPER, USER = Key("sv-keeper"), Key("sv-user")


def note(**over):
    base = dict(keeper=KEEPER.pub, user=USER.pub, amount=50_000, activate=sha256(b"\x71" * 32),
                release=sha256(b"\x72" * 32), window=6, marker_min=1500, nonce=b"\x07" * 16, label="sv")
    base.update(over)
    return Note(**base)


def pushdata1(data: bytes) -> bytes:
    return bytes([0x4C, len(data)]) + data  # OP_PUSHDATA1 <len> <data>: one push, not the shortest form


if __name__ == "__main__":
    print("(a) one line of plain text, longer than the code allows")
    for field, text in (("chain", "regtest-" + "x" * 25), ("label", "y" * 81)):
        print(f"  {field} of {len(text)} characters: note_problem -> {note_problem(note(**{field: text}))!r}")

    chain = Chain()
    coins = Key("sv-coins")
    cs = single_key_script(coins.pub)
    n = note()
    sig = sign_note(KEEPER, n)
    k = b"\x71" * 32

    print("(b) a demand whose tag is OP_RETURN and one push of RCP2||secret, written with OP_PUSHDATA1")
    tag_spk = script(OP_RETURN, pushdata1(TAG + k))
    coin = chain.faucet(p2wsh(cs), 100_000)
    d = Tx(vin=[TxIn(coin[0], coin[1])], vout=[TxOut(1500, p2wsh(marker_script(n))), TxOut(0, tag_spk),
                                             TxOut(100_000 - 1500 - FEE, p2wsh(cs))])
    d.vin[0].witness = [sign_input(coins, d, 0, cs, 100_000), cs]
    print(f"  tag script {len(tag_spk)} bytes; chain model accepts the transaction: {chain.submit(d).ok}")
    print(f"  parse_tag -> {parse_tag(tag_spk)!r}; watcher row -> {Watcher(chain, {d.txid: (n, sig)}).judge(d, chain.height)!r}")

    print("(c) an answer showing the right release secret in one push, written with OP_PUSHDATA1")
    ev_spk = script(OP_RETURN, pushdata1(ATAG + bytes([EV_SECRET]) + b"\x72" * 32))
    ans = Tx(vin=[TxIn(d.txid, 0)], vout=[TxOut(1500 - FEE, p2wsh(cs)), TxOut(0, ev_spk)])
    ans.vin[0].witness = [sign_input(KEEPER, ans, 0, marker_script(n), 1500), TRUE, marker_script(n)]
    print(f"  evidence script {len(ev_spk)} bytes (SPEC 7.1: at most 40); chain model accepts: {chain.submit(ans).ok}")
    print(f"  parse_evidence -> {parse_evidence(ev_spk)!r}; judge_spend -> {judge_spend(n, ans, 0, None)[0]}")
    chain.engine.p.stdin.close()

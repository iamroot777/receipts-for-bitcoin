"""A plainer script: the keeper at any time, and anybody once the window is over. No poster's path, no poster's key in the list, no second number.

What the poster's path buys is the marker back for the poster when the keeper is silent. What it costs: the poster's key in the list and the script, a second
wait that is nowhere on the chain (a2) and that wraps (a1), and a day in which one person decides whether the default is recorded. With two paths, the first
miner after the window has the marker's sats to gain by recording it.
"""
from group_judge import *
from btc import OP_CHECKSIG, OP_CSV, OP_DROP, OP_ELSE, OP_ENDIF, OP_IF, Key, push, push_num, script, sign_input, single_key_script
from group_demand import measure

keeper, purse = Key("a12-keeper"), Key("a12-purse")
cs, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))


def plain_list(window, entries):
    return LISTED + window.to_bytes(2, "big") + b"".join(sorted(entries))


def plain_script(window, listed):
    return script(push(sha256(listed)), OP_DROP, OP_IF, push(keeper.pub), OP_CHECKSIG, OP_ELSE, push_num(window), OP_CSV, OP_ENDIF)


def run(people, window):
    chain = Chain()
    listed = plain_list(window, [sha256(b"a12-k%d" % i) + sha256(b"a12-n%d" % i)[:4] for i in range(people)])
    ms, marker = plain_script(window, listed), 1_500 + 300 * (people - 1)
    coin = chain.faucet(spk, 1_000_000)
    d = Tx(vin=[TxIn(coin[0], coin[1])], vout=[TxOut(marker, p2wsh(ms)), data_output(listed), TxOut(1_000_000 - marker - 600, spk)])
    d.vin[0].witness = [sign_input(purse, d, 0, cs, coin[2]), cs]
    assert chain.submit(d).ok
    at = chain.height
    a = Tx(vin=[TxIn(d.txid, 0)], vout=[TxOut(marker - 600, spk), data_output(SHOWN + evidence_one_payment("ab" * 32))])
    a.vin[0].witness = [sign_input(keeper, a, 0, ms, marker), b"\x01", ms]
    assert chain.submit(a).ok
    chain.rewind(at)
    back = Tx(vin=[TxIn(d.txid, 0, window)], vout=[TxOut(marker - 600, spk)])
    back.vin[0].witness = [b"", ms]
    for early in (0, 1, window - 1):
        soon = Tx(vin=[TxIn(d.txid, 0, early)], vout=back.vout)
        soon.vin[0].witness = [b"", ms]
        assert not chain.submit(soon).ok, "before its time"
    chain.mine(window - 2)
    assert not chain.submit(back).ok
    chain.mine(1)
    assert chain.submit(back).ok and chain.height == at + window
    chain.engine.p.stdin.close()
    return d.vsize, back.vsize


c = Chain()
print("| People | On the page: demand, take-back | each | Two paths: demand, take-back by anybody | each |")
print("| --: | --: | --: | --: | --: |")
for people in (1, 2, 10, 100, 250):
    d, back, *_ = measure(people, c)
    d2, back2 = run(people, 144)
    print(f"| {people} | {d:,}, {back} | {(d + back) / people:.0f} | {d2:,}, {back2} | {(d2 + back2) / people:.0f} |")
run(3, 65_535)
print("\nTaken by the chain model, and none before its time, with a window of 144 and with the longest there is, 65,535.")

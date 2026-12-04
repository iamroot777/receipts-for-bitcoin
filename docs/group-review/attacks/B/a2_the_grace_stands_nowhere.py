"""The second number of the script, the grace, stands in no place the keeper can read. "By anybody some blocks after that, a day say."

The list holds the window and the poster's key. The marker is the hash of a script that also holds window + grace. A keeper that reads the chain
has to work the script out to see that the marker is its own. With a grace it does not expect, it sees a list and a marker that are not for it.

Two ways to build the judge from the page:
  (a) the grace is a constant. Then the page has to say which. A poster who uses another one has posted nothing, and 1 and 2 hold.
  (b) the judge takes the script from the witness of whoever spent the marker, and checks in it what the page names: the hash of the list, the
      keeper's key, the window, the poster's key. "The marker belongs to that keeper and to that list" is then true for any grace.
Here is what (b) does to an honest keeper.
"""
from group_judge import *
from btc import Key, single_key_script

keeper, poster, purse = Key("a2-keeper"), Key("a2-poster"), Key("a2-purse")
cs, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))
k, r = sha256(b"a2-k"), sha256(b"a2-r")
n = GroupNote(keeper=keeper.pub, user=Key("a2-user").pub, amount=20_000, activate=sha256(k), release=sha256(r), window=144, marker_min=1_500,
              nonce=b"\x01" * 16, label="n")
sig = sign_note(keeper, n)


def judge_b(n, demand, spend):
    """The script is taken from the witness. It has to hash to the marker, and to be the page's script for this list and keeper, with any second number."""
    script = spend.vin[0].witness[-1]
    payload = one_push(demand.vout[1].spk)
    window, key, _entries = read_list(payload)
    same = group_script(n.keeper, key, window, 0, payload)
    start = same[:same.rindex(b"\x67") + 1]  # up to the second OP_ELSE: everything but the second number
    if p2wsh(script) != demand.vout[0].spk or not script.startswith(start) or script[-3:] != b"\xb2\x68\x68":
        return INVALID
    return DEFAULT if path_of(spend, 0) != "keeper" else "an answer"


print("the same list, the same keeper, four graces:")
listed = group_list(144, poster.pub, [(k, n.hash())])
for grace in (144, 143, 1_008, 1 << 31):
    print(f"  grace {grace:>10}: marker {p2wsh(group_script(keeper.pub, poster.pub, 144, grace, listed)).hex()[4:20]}...")

for grace in (143, 1 << 31):
    chain = Chain()
    g = Group(keeper, poster, 144, grace, [(k, n.hash())], 2_100)
    d = g.demand(chain.faucet(spk, 100_000), purse, cs, spk, 600)
    assert chain.submit(d).ok
    sees = why_it_does_not_count(n, sig, d, GRACE)
    tx = Tx(vin=[TxIn(d.txid, 0, (144 + grace) & 0xFFFF if grace < 65_536 else 1)], vout=[TxOut(1_500, spk)])
    tx.vin[0].witness = [b"", b"", g.script]
    while not chain.submit(tx).ok:
        chain.mine(1)
    at = chain.get_tx(d.txid)[1]
    print(f"\n  a list with a window of 144, and a marker with a grace of {grace}:")
    print(f"      the honest keeper, which expects {GRACE}: {sees!r}: it never saw a demand")
    print(f"      anybody takes the marker {chain.spender(d.txid, 0)[2] - at} blocks after the demand; judge (b): {judge_b(n, d, tx)}")
    assert sees and judge_b(n, d, tx) == DEFAULT
print("\n  2^31 is the bit that switches a relative wait off (BIP112): hole 7 again, through the second number.")

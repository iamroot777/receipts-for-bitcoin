"""a4_list_forms.py: "there is one way to write the list, byte for byte" holds for the list, and not for the output it is in.

The marker's script holds the hash of the list's bytes. It does not hold how output 1 carries them. SPEC 7.1 has the
rule for every data output so far: OP_RETURN and one push with a one-byte length, and a watcher reads no other. That
form ends at 75 bytes, and a list of two entries is 111. So a group's list needs a rule of its own, and the text has
none. Bitcoin has several ways to push the same bytes, and a data output may hold several pushes.

Here one list goes out three times under the same marker script: as group_demand.py writes it, with a four-byte
length, and cut into two pushes. Two readers look at each: one that takes only the shortest single push, and one that
takes whatever is pushed after OP_RETURN, as a block explorer shows it. Where they differ, a keeper with the first
reader sees no demand and a watcher with the second sees one that nobody answered.
"""
import gjudge
from btc import OP_RETURN, Key, Tx, TxIn, TxOut, p2wsh, push, sha256, sign_input, single_key_script
from chain import Chain
from group_demand import Group
from gjudge import Terms, verdict
from receipts import Note, parse_evidence, sign_note

WINDOW, GRACE = 13, 4
chain = Chain()
keeper, purse, poster = Key("a4-keeper"), Key("a4-purse"), Key("a4-poster")
coins, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))
made = []
for name in "AB":
    k = sha256(f"a4 activation {name}".encode())
    n = Note(keeper=keeper.pub, user=Key(f"a4-{name}").pub, amount=20_000, activate=sha256(k), release=sha256(k + b"r"),
             window=WINDOW, marker_min=1_500, nonce=bytes([ord(name)]) * 16, label=name)
    made.append((n, sign_note(keeper, n), k))
g = Group(keeper, poster, WINDOW, GRACE, [(k, n.hash()) for n, _s, k in made], 1_500 + 300 + 600)
L = g.listed

short = bytes([OP_RETURN]) + push(L)
print(f"the list for two people is {len(L)} bytes. As group_demand.py writes it, output 1 starts {short[:3].hex()}: "
      f"SPEC 7.1's reader (one byte of length) takes it: {short[1] == len(short) - 2}")
assert short[1] != len(short) - 2


def any_pushes(script: bytes):
    """Everything pushed after OP_RETURN, joined: the lenient reader."""
    out, i = b"", 1
    while i < len(script):
        op = script[i]
        if op < 0x4c:
            size, i = op, i + 1
        elif op in (0x4c, 0x4d, 0x4e):
            width = {0x4c: 1, 0x4d: 2, 0x4e: 4}[op]
            size, i = int.from_bytes(script[i + 1:i + 1 + width], "little"), i + 1 + width
        else:
            return None
        out, i = out + script[i:i + size], i + size
    return out


forms = {
    "as group_demand.py writes it": short,
    "with a four-byte length": bytes([OP_RETURN, 0x4e]) + len(L).to_bytes(4, "little") + L,
    "cut into two pushes": bytes([OP_RETURN]) + push(L[:60]) + push(L[60:]),
}
strict_read = gjudge.read_push
for what, script in forms.items():
    coin = chain.faucet(spk, 100_000)
    d = Tx(vin=[TxIn(coin[0], coin[1])], vout=[TxOut(g.marker, p2wsh(g.script)), TxOut(0, script), TxOut(coin[2] - g.marker - 600, spk)])
    d.vin[0].witness = [sign_input(purse, d, 0, coins, coin[2]), coins]
    assert chain.submit(d).ok
    at = chain.height
    chain.mine(WINDOW - 1)
    assert chain.submit(g.take_back(d, spk, 600)).ok  # nobody answered
    n, sig, _k = made[0]
    gjudge.read_push = strict_read
    strict = verdict(n, sig, Terms(True, 300), d, GRACE, chain)[0]
    gjudge.read_push = any_pushes
    lenient = verdict(n, sig, Terms(True, 300), d, GRACE, chain)[0]
    gjudge.read_push = strict_read
    print(f"  {what:<30} shortest single push only: {strict:<16} whatever is pushed: {lenient}")

print(f"\nthe same marker script each time: {p2wsh(g.script).hex()}")
print(f"{chain.engine.checks} inputs were checked by Bitcoin Core's script interpreter.")

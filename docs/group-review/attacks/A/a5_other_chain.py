"""a5_other_chain.py: "when it counts for a note" does not say that the note is for the chain being read.

Rule 3 of SPEC section 8 (hole 4) is not among the conditions in GROUP_DEMAND.md, and neither is rule 2. In a single
demand the marker holds the note's hash, and the note names its chain. A group's marker holds the keeper's key and the
list, and neither names a chain. A keeper that uses one key on a test chain and on the real one signs a note on the test
chain. Its activation secret and four bytes of its hash are posted in a list on the other chain, where the keeper's
books hold no such note.

A judge that checks exactly what the text lists calls it a default. With rules 2 and 3 added it does not count.
"""
import gjudge  # noqa: F401
from btc import Key, p2wsh, sha256, single_key_script
from chain import Chain
from group_demand import Group
from gjudge import Terms, verdict
from receipts import Note, sign_note

WINDOW, GRACE = 13, 4
chain = Chain()  # the chain that is read here calls itself "regtest"
keeper, purse, poster = Key("a5-keeper"), Key("a5-purse"), Key("a5-poster")
coins, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))
k = sha256(b"a5 activation")
n = Note(keeper=keeper.pub, user=Key("a5-user").pub, amount=20_000, activate=sha256(k), release=sha256(b"a5 r"),
         window=WINDOW, marker_min=1_500, nonce=b"\x05" * 16, label="a test note", chain="testnet4")
sig = sign_note(keeper, n)
g = Group(keeper, poster, WINDOW, GRACE, [(k, n.hash())], 1_500 + 600)
d = g.demand(chain.faucet(spk, 100_000), purse, coins, spk, 600)
assert chain.submit(d).ok
chain.mine(WINDOW - 1)
assert chain.submit(g.take_back(d, spk, 600)).ok
as_written = verdict(n, sig, Terms(True, 300), d, GRACE, chain)
with_rule = verdict(n, sig, Terms(True, 300), d, GRACE, chain, chain_id="regtest")
print(f"a note for '{n.chain}', listed on 'regtest', and nobody answered:")
print(f"  the conditions as the text lists them: {as_written[0]}")
print(f"  with rules 2 and 3 of SPEC 8 added:    {with_rule[0]}: {with_rule[1]}")
assert as_written[0] == "DEFAULT" and with_rule[0] == "DOES NOT COUNT"

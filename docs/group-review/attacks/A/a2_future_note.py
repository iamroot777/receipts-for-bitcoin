"""a2_future_note.py: a list can name a note that the keeper has not signed yet.

A single demand's marker holds the note's whole hash, so the note is older than the demand. A group's list holds a
secret and four bytes. The secret that wakes the notes made from a note X is X's release secret, and X's owner has it
before those notes exist. So the owner can post a list first and have the notes signed after.

Steps, with the keeper's books as they are in proto/keeper.py:
  1. Mallory holds a live note X. She posts a group's demand whose entry is (X's release secret, four bytes).
  2. No note of the keeper's wakes by that secret yet. The keeper "shows nothing" for the entry. Nothing in the text,
     and nothing in keeper.py or driver.py today, makes it remember a secret from an entry that fits no note.
  3. The window passes. Mallory takes the marker back.
  4. Mallory has X turned into a new note Y (SPEC 6.4). X is live in the books, so rule K1 lets it. She opens the secret.
  5. Y's hash starts with the four bytes. The judge: signed, live, listed, window and marker large enough, marker
     taken back after the window. A default on Y, which was signed after the take-back.

Step 5 needs luck: the keeper picks 16 random bytes of every note, so one entry fits one new note with a chance of
1 in 2^32. Entries cost 36 vbytes each and notes made by splitting cost nothing, and it is entries times notes that
has to reach 2^32. THIS SCRIPT DOES NOT HAVE THAT LUCK. The demo's keeper draws its "random" bytes from its key and a
count, so a twin of it tells the script which four bytes Y will have. That stands in for the luck, and for nothing else.

Then the same with a keeper that learns every secret it reads in a list: step 4 is refused.
"""
import gjudge  # noqa: F401
from btc import Key, p2wsh, sha256, single_key_script
from chain import Chain
from group_demand import Group
from gjudge import Terms, verdict
from keeper import Keeper, Refused

WINDOW, GRACE = 13, 4
chain = Chain()
purse, poster, mallory = Key("a2-purse"), Key("a2-poster"), Key("a2-mallory")
coins, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))
r_x, r_y = sha256(b"a2 release secret of X"), sha256(b"a2 release secret of Y")
spec = [{"user": mallory.pub, "amount": 50_000, "release": sha256(r_y), "label": "Y"}]


def keeper_with_x():
    k = Keeper(Key("a2-keeper"), window=WINDOW, marker_min=1_500)
    x, _sig = k.new_deposit(mallory.pub, 50_000, sha256(r_x), "X")
    k.deposit_collected(x.hash())
    return k, x


twin, x = keeper_with_x()  # stands in for a lucky draw: see the top of this file
four = twin.reissue(x.hash(), spec)[0][0].hash()[:4]

for learns in (False, True):
    books, x = keeper_with_x()
    key = books.key
    # 1. the list, before Y exists
    g = Group(key, poster, WINDOW, GRACE, [(r_x, four + bytes(28))], 1_500 + 600)
    d = g.demand(chain.faucet(spk, 100_000), purse, coins, spk, 600)
    assert chain.submit(d).ok
    at = chain.height
    # 2. the keeper reads it. No note of its own wakes by this secret
    wakes = [h for h, rec in books._naming(sha256(r_x)) if rec.note.activate == sha256(r_x)]
    assert wakes == [], "nothing to show anything for"
    if learns:
        books.learn(r_x)  # the rule the text does not have
    # 3. the window passes, and the poster takes the marker back
    chain.mine(WINDOW - 1)
    back = g.take_back(d, spk, 600)
    assert chain.submit(back).ok and chain.get_tx(back.txid)[1] == at + WINDOW
    # 4. only now is Y signed
    print(f"the keeper {'learns' if learns else 'does not learn'} a secret from an entry that fits none of its notes:")
    try:
        y, y_sig = books.reissue(x.hash(), spec)[0]
    except Refused as no:
        print(f"  the keeper refuses to sign Y: {no}\n")
        continue
    books.learn(r_x)  # Mallory opens X's secret: X ends, Y wakes
    assert books.audit() == [] and y.hash()[:4] == four
    # 5. the judge
    v = verdict(y, y_sig, Terms(True, 300), d, GRACE, chain)
    print(f"  demand in block {at}, marker taken back in block {at + WINDOW}, note Y signed at height {chain.height}.")
    print(f"  the judge from the text, on Y: {v[0]}: {v[1]}")
    print(f"  the keeper's books check themselves: {books.audit() or 'nothing wrong'}\n")
    assert v[0] == "DEFAULT"

print(f"{chain.engine.checks} inputs were checked by Bitcoin Core's script interpreter.")

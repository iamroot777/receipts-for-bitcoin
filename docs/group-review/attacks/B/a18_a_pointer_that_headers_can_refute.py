"""An idea for what is left of a3 and a4 (and for SPEC 12.13): a pointer that also names the block and the place in it.

Headers cannot show that a transaction does not exist. They can show which transaction stands at one place of one block: a place in a Merkle tree holds one id.
So a pointer (id, height, place) that is false can be refuted by a file with the id that does stand there and its branch. An honest keeper points only at a
payment that is buried, so its place does not change under the reorgs it is built for. It costs about 7 bytes for each pointer.

Run on the chain model's trees, which are Bitcoin's. The checker has to know how deep the tree of a block is. On Bitcoin the branch of the coinbase shows that.
"""
import os
import random
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "proto"))
from btc import merkle_branch, merkle_climb, merkle_root, sha256  # noqa: E402

rng = random.Random(1)


def stands_there(root, depth, place, txid, branch):
    return len(branch) == depth and 0 <= place < 1 << depth and merkle_climb(txid, place, branch) == root


def padded(ids):
    """Bitcoin doubles the last id, or the last inner hash, where a level is odd. So every place below 2 ** depth holds an id."""
    depth = 0
    while 1 << depth < len(ids):
        depth += 1
    out, width = list(ids), len(ids)
    for level in range(depth):  # at each level an odd number of nodes means that the last one stands twice
        block = 1 << level
        nodes = (len(out) + block - 1) // block
        if nodes % 2:
            out += out[-block:]
    return out, depth


refuted = kept = 0
for count in list(range(1, 40)) + [100, 255, 256, 257, 1_000]:
    ids = [sha256(b"%d %d" % (count, i)).hex() for i in range(count)]
    root, (full, depth) = merkle_root(ids), padded(ids)
    assert len(full) == 1 << depth and merkle_root(full) == root
    for _ in range(60):
        place = rng.randrange(0, 1 << depth)
        true_id, branch = full[place], merkle_branch(full, place)
        assert stands_there(root, depth, place, true_id, branch)
        nowhere = rng.randbytes(32).hex()  # what a keeper points at that has paid nothing
        assert nowhere != true_id and not stands_there(root, depth, place, nowhere, branch)
        refuted += 1
        # Nobody can refute a true pointer: no other id climbs to the root from the same place with the branch of that place.
        other = full[(place + 1) % len(full)]
        if other != true_id:
            assert not stands_there(root, depth, place, other, branch) and not stands_there(root, depth, place, other, merkle_branch(full, (place + 1) % len(full)))
            kept += 1
print(f"{refuted} pointers at nothing, in blocks of 1 to 1,000 transactions and at places past the last one too: each refuted by the id that stands there and its branch. "
      f"{kept} tries to refute a true one with the id next to it: none worked")

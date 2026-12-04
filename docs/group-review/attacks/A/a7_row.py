"""a7_row.py: how many notes fall due in a block of group demands, and how many the keeper's software can pay in a block.

Arithmetic, and one run of the limit it rests on. The keeper's software for a group is not written, so the whole
attack is NOT run: this shows only the two numbers that it is made of.

  - a group's demand names a note in about 37 vbytes. A payment pays a note in 43 and more.
  - driver.py takes "the smallest coin that will do" for each payment (Coins.take). After the first payment of a look
    that is the change of the payment before, so the payments of one look hang together, and the keeper's node takes a
    row of at most 101,000 vbytes that are in no block yet (chain.py, MAX_CONNECTED_SIZE; SPEC section 15).
"""
import gjudge  # noqa: F401
from btc import Key, p2wsh, sha256, single_key_script
from chain import MAX_CONNECTED_SIZE, Chain
from group_demand import MOST, Group
from receipts import pay_plain

chain = Chain()
node = chain.keepers_node()
keeper, poster, purse = Key("a7-keeper"), Key("a7-poster"), Key("a7-purse")
kcs, kspk = single_key_script(keeper.pub), p2wsh(single_key_script(keeper.pub))
coin = chain.faucet(kspk, 100_000_000)
took, size = 0, 0
with chain.block():
    for row in range(12):
        outs = [(p2wsh(sha256(b"a7 note %d %d" % (row, i))), 1_000) for i in range(256)]
        tx = pay_plain(outs, coin, keeper, kcs, kspk)
        res = node.submit(tx)
        if not res.ok:
            print(f"payment {row + 1} of 256 notes is refused: {res.reasons[0]}")
            break
        took, size, coin = took + 1, tx.vsize, (tx.txid, 256, tx.vout[256].value)
per_block = took * 256
print(f"one row takes {took} payments of 256 notes ({size:,} vbytes each, limit {MAX_CONNECTED_SIZE:,}): {per_block:,} notes paid in a block")

g = Group(keeper, poster, 13, 4, [(sha256(b"a7 s %d" % i), sha256(b"a7 n %d" % i)) for i in range(MOST)], 100_000)
d = g.demand(chain.faucet(p2wsh(single_key_script(purse.pub)), 1_000_000), purse, single_key_script(purse.pub), kspk, 10_000)
groups_in_a_block = 1_000_000 // d.vsize
print(f"a demand for {MOST} is {d.vsize:,} vbytes: {d.vsize / MOST:.1f} for each note, where a payment's output is 43. "
      f"A block holds {groups_in_a_block} such demands, {groups_in_a_block * MOST:,} notes. One demand each, as today, at 212 vbytes: {1_000_000 // 212:,}.")

R = 3
for window in (13, 20, 30, 144):
    last_payment = window - 2 * R - 2  # paid in block D + j, buried at D + j + R, answered in D + j + R + 1, which must be <= D + window - R - 1
    late_from = last_payment * per_block
    groups = -(-late_from // MOST) + 1
    print(f"window {window:>3}: a note has to be paid by block D+{last_payment}. Notes from number {late_from:,} on are too late: "
          f"{groups:,} groups in one block, {groups * d.vsize / 1e6:.2f} of a block"
          + ("" if groups <= groups_in_a_block else ", which is more than one block holds: not this way"))

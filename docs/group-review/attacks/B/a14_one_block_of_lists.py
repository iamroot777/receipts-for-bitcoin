"""One block of lists demands more notes than the keeper's node takes payments for before the window is over.

The page: "Demand a thousand small notes for next to nothing ... The marker pays the fees. The keeper has to have the coins there". And what must be true: "An
honest keeper can always answer in time, whatever notes somebody puts next to each other". The coins are there in this run, eight of 1 BTC each.

A payment pays 256 notes and is 11,132 vbytes, and a node takes 101,000 vbytes that hang together and are in no block yet (node_tests.py, section 13). Each
payment spends the change of the one before, so 9 of them go out in a look: 2,304 notes a block. A demand alone is 212 vbytes, so one block holds about 4,700
of them: two looks' work. In lists a note is 37 vbytes, and one block holds about 27,000: twelve looks' work.

An attacker splits 0.25 BTC into notes of 1,000 sats, which is free, and posts them all in one block. Five honest people's list is last in the same block.
"""
import time
from group_keeper import *


def run(window, lists, singles=0, fixed=False):
    W = GroupWorld(window=window, coins=8, coin=100_000_000)
    W.D.rows_of_their_own = fixed
    spk, payer = p2wsh(W.purse_script), W.net.node("payer")

    def note_(i, amount):
        key = Key(f"{W.tag}-a14-{i}")
        s = sha256(b"release" + key.pub)
        n, sig, inv = W.D.deposit(key.pub, amount, sha256(s), "")
        return n, sig, key, s, payer.pay(inv).secret

    small = [note_(i, 1_000) for i in range(250 * lists + singles)]
    honest = [note_(f"honest {i}", 50_000) for i in range(5)]
    coins = [W.chain.faucet(spk, 1_000_000) for _ in range(lists)] + [W.chain.faucet(spk, 100_000) for _ in range(singles + 1)]
    W.tick()
    W.blocks(4)
    with W.chain.block():
        for j in range(lists):
            W.group(small[250 * j:250 * j + 250], coin=coins[j])
        for (n, sig, key, s, k), c in zip(small[250 * lists:], coins[lists:]):
            assert W.chain.submit(build_demand(n, k, c, W.purse, W.purse_script, spk)).ok
        g, last = W.group(honest, coin=coins[-1])
    at, size = W.chain.height, sum(tx.vsize for tx in W.chain.blocks[W.chain.height])
    began, paid_in_a_look = time.time(), []
    while W.chain.spender(last.txid, 0) is None:
        before = W.chain.height
        if W.chain.height + 1 >= at + window:
            assert W.chain.submit(g.take_back(last, spk, 600)).ok
            break
        W.look()
        if W.chain.height == before:
            W.chain.mine(1)
        else:
            paid_in_a_look.append(sum(len(tx.vout) - 1 for tx in W.chain.blocks[-1] if len(tx.vout) > 2))
    outs, sp = [W.chain.outputs_to(x[0].pay_spk()) for x in honest], W.chain.spender(last.txid, 0)
    verdicts = set(W.verdicts(honest, last))
    in_time = verdicts <= set(GOOD) and sp[2] + 3 < at + window
    print(f"  window {window}, {250 * lists + singles:6,} notes of 1,000 sats " + (f"in {lists} lists" if lists else "with a demand each") + (", a keeper that starts a row from each whole coin" if fixed else "") + f", {size:9,} vbytes of one block. Paid in each look: "
          f"{', '.join(map(str, paid_in_a_look[:3]))}... The five honest people are paid {str(outs[0][0][3] - at) + ' blocks after' if outs[0] else 'by no block before their window ended'}, "
          f"their marker is spent {sp[2] - at} after: {' '.join(verdicts)}{'' if in_time or not verdicts <= set(GOOD) else ', and not buried in time'}. ({time.time() - began:.0f} s)", flush=True)
    W.close()
    return verdicts, in_time, size


v, in_time, size = run(13, 0, singles=4_600)
assert in_time and size < 1_000_000
for lists in (50, 100):
    v, in_time, size = run(13, lists)
    assert size < 1_000_000 and not in_time and v <= {DEFAULT, BAD_ANSWER}
v, in_time, size = run(13, 100, fixed=True)
assert in_time
v, in_time, size = run(18, 100)
assert v <= {DEFAULT, BAD_ANSWER}
v, in_time, size = run(19, 100)  # one block more, and the honest people's payment is buried when the keeper has to answer
assert in_time

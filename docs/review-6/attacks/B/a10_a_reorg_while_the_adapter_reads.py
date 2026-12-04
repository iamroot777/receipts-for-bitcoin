"""The node adapter keeps a block of a dead fork for good if the chain is reorged while it reads more than one block.

NodeChain._sync compares hashes from the top down and stops at the first that matches: everything below is taken to match too. That is
true of one chain. But _sync reads block after block by height, and asks nothing about how they hang together (a header names the block
before it, and that is not looked at). A reorg of two blocks between two of those questions leaves the old block at one height and the
new chain above it. From then on the top matches, so the dead block is never looked at again. A watcher on that adapter, or a keeper's
software, sees transactions that are not in the chain, misses others that are, and does not recover.

Run against a stand-in for bitcoind's RPC (two forks of hand-made blocks, real block hashes), not against bitcoind.
"""
from common import *
from btc import dsha, merkle_root
from node_chain import NodeChain
from receipts import answer_with_ref, pay_note

KEEPER, USER, COINS = Key("a10-keeper"), Key("a10-user"), Key("a10-coins")
K = Keeper(KEEPER, 20, 1500)
n, sig = K.new_deposit(USER.pub, 50_000, sha256(b"r" * 32), "demanded")
K.deposit_collected(n.hash())
k, cs, ks = K.deposit_secret(n.hash()), single_key_script(COINS.pub), single_key_script(KEEPER.pub)


def coin(value, spk, i):
    return Tx(vin=[TxIn("00" * 32, 0xFFFFFFFF, sequence=0xFFFFFFFF)], vout=[TxOut(value, spk)], locktime=i)


def block(prev, txs, salt):
    header = (2).to_bytes(4, "little") + prev + merkle_root([t.txid for t in txs]) + salt.to_bytes(12, "little")
    return dsha(header), header + bytes([len(txs)]) + b"".join(t.ser() for t in txs)


def chain_of(blocks, start=None):
    out = list(start or [])
    for salt, txs in blocks:
        out.append(block(out[-1][0] if out else bytes(32), txs, salt))
    return out


c1, c2 = coin(100_000, p2wsh(cs), 1), coin(1_000_000, p2wsh(ks), 2)
pay = pay_note(n, (c2.txid, 0, 1_000_000), KEEPER, ks, p2wsh(ks))
demand = build_demand(n, k, (c1.txid, 0, 100_000), COINS, cs, p2wsh(cs))
answer = answer_with_ref(n, KEEPER, (demand.txid, 0, 1500), pay.txid, 0, p2wsh(ks))
common_part = chain_of([(0, [coin(1, p2wsh(cs), 0)]), (1, [c1]), (2, [c2])])
fork_a = chain_of([(10, [coin(1, p2wsh(cs), 10), pay]), (11, [coin(1, p2wsh(cs), 11)])], common_part)  # the keeper's payment is in block 3 here
fork_b = chain_of([(20, [coin(1, p2wsh(cs), 20)]), (21, [coin(1, p2wsh(cs), 21), demand]), (22, [coin(1, p2wsh(cs), 22), answer])], common_part)  # and nowhere here


class Rpc:
    def __init__(self, reorg_in_the_middle):
        self.best, self.switch = fork_a if reorg_in_the_middle else fork_b, reorg_in_the_middle

    def __call__(self, method, *a):
        if method == "getblockcount":
            return len(self.best) - 1
        if method == "getblockhash":
            return self.best[a[0]][0][::-1].hex()
        if method == "getblock":
            raw = next(r for h, r in fork_a + fork_b if h[::-1].hex() == a[0])
            if self.switch and a[0] == fork_a[3][0][::-1].hex():
                self.best, self.switch = fork_b, False  # the node takes the other fork just after it has handed over block 3
            return raw.hex()
        raise AssertionError(method)


print(__doc__.split("\n")[0])
bulletin = {demand.txid: (n, sig)}
for what, middle in (("read after the reorg", False), ("reorged while it was read", True)):
    c = NodeChain(Rpc(middle), mine_address="nobody")
    for _ in range(5):  # asked again and again: it does not recover
        rows = Watcher(c, bulletin).scan()
    whole = all(c.rpc("getblockhash", h) == c._hashes[h] for h in range(c.height + 1))
    print(f"  {what}: height {c.height}, every indexed block is in the node's chain: {whole}; the payment is 'in the chain': {c.get_tx(pay.txid) is not None}; "
          f"the watcher says {[r['outcome'] for r in rows]}")
    got = [r["outcome"] for r in rows]
assert got == [PAID_EARLIER] and not whole

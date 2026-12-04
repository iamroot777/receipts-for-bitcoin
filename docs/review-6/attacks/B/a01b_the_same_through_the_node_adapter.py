"""a01 once more, as small as it gets, and through the project's own adapter for a node (node_chain.NodeChain, mock_rpc.MockRpc).

Part 1, on the chain model: which single question to the node, left unanswered, makes the keeper pay twice? Every call the
keeper's software makes in the look that pays is made to fail once, one call at a time, and the payments are counted.
Part 2, on NodeChain, where `height` is an RPC ("getblockcount"): the node takes the payment, then times out for three RPCs.
"""
from common import *
import common
from mock_rpc import MockRpc
from node_chain import NodeChain


class FailsOnce:
    """Answers every call but the k-th, which is refused with a timeout. A submit that fails was taken all the same."""

    def __init__(self, real, k):
        self.real, self.k, self.n, self.failed = real, k, 0, None

    def _ask(self, name):
        self.n += 1
        if self.n == self.k:
            self.failed = name
            raise TimeoutError(f"no reply to {name}")

    def submit(self, tx):
        res = self.real.submit(tx)
        self._ask("submit")
        return res

    def __getattr__(self, name):
        got = getattr(self.real, name)
        if callable(got):
            def call(*a):
                self._ask(name)
                return got(*a)
            return call
        self._ask(name)
        return got


def scene(k):
    W = World(window=20, coins=2)
    n, sig, key, s, kk = W.live_note(50_000)
    W.blocks(4)
    d = W.demand(n, sig, kk)
    real = W.D.chain
    W.D.chain = F = FailsOnce(real, k)
    W.look()
    W.D.chain = real
    W.blocks(8)
    got = (F.failed, F.n, W.paid_to(n) // n.amount, W.verdict(d))
    W.close()
    return got


print(__doc__.split("\n")[0])
calls = scene(10 ** 9)[1]
twice = []
for k in range(1, calls + 1):
    failed, _n, times, verdict = scene(k)
    if times != 1:
        twice.append((k, failed, times, verdict))
print(f"  part 1: the look that pays asks the node {calls} things. Failing one of them, one at a time, makes the keeper pay more than once for:")
for k, failed, times, verdict in twice:
    print(f"     call number {k}: `{failed}`: the note of 50,000 was paid {times} times, verdict {verdict}")

# ------------------------------------------------------------------ part 2
W = World.__new__(World)  # the test world's helpers, on the node adapter
rpc = MockRpc()
W.chain, W.tag = NodeChain(rpc), "adapter"
W.net = Lightning(lambda: W.chain.height)
W.keeper_key = Key("adapter-keeper")
W.K = Keeper(W.keeper_key, 20, 1500)
ks = single_key_script(W.keeper_key.pub)
coins = Coins(W.keeper_key, [W.chain.faucet(p2wsh(ks), 1_000_000) for _ in range(2)])
W.chain.mine(20)
W.D = Driver(W.K, W.net.node("keeper"), W.chain, coins)
W.purse = Key("adapter-purse")
W.purse_script = single_key_script(W.purse.pub)
W.bulletin, W.n, W.born = {}, 0, 0


def tick():
    seen = None
    while seen != W.chain.height:
        seen = W.chain.height
        W.net.on_block()
        W.D.step()


W.tick = tick
n, sig, key, s, k = W.live_note(50_000)
W.blocks(4)
coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
d = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))
assert W.chain.submit(d).ok
W.bulletin[d.txid] = (n, sig)
left, real_call = [None], MockRpc.__call__


def call(self, method, *params):
    if left[0]:
        left[0] -= 1
        raise TimeoutError(f"timed out: {method}")
    got = real_call(self, method, *params)
    if method == "sendrawtransaction" and left[0] is None and n.pay_spk().hex() in params[0]:
        left[0] = 3  # bitcoind has taken the payment. The next three RPCs time out
    return got


MockRpc.__call__ = call
W.D.step()
MockRpc.__call__ = real_call
print("  part 2, on node_chain.NodeChain: the keeper's log of that look:")
for line in W.D.log[-2:]:
    print("     ", line)
print(f"     the books say the note is {W.K.recs[n.hash()].state}; the chain holds {W.paid_to(n)} sats at its address")
W.blocks(8)
print(f"     some blocks later: {W.paid_to(n)} sats paid on the chain for a note of {n.amount}; verdict {W.verdict(d)}; audit {W.K.audit()}")
assert W.paid_to(n) == 2 * n.amount

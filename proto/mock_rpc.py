"""mock_rpc.py: a stand-in for bitcoind's RPC, backed by the chain model.

It exists for one reason: to run node_chain.py end to end without a node, so
that its block parsing, indexing and call order are tested before the first
real run. It answers only the calls node_chain.py makes.

    python3 demo.py --mock-rpc

It is not Bitcoin. Rules it enforces are the chain model's (see chain.py).
"""
from btc import address_to_spk, merkle_root, sha256, tx_from_hex
from chain import Chain
from node_chain import RpcError


class MockRpc:
    def __init__(self):
        self.model = Chain()
        self._owed = 0  # blocks the model already made for transactions the node would still hold in its mempool

    def __call__(self, method: str, *params):
        return getattr(self, "rpc_" + method)(*params)

    def named(self, method: str, **params):
        if method == "sendtoaddress":
            return self.rpc_sendtoaddress(params["address"], params["amount"])
        raise RpcError("mock: named call not supported: " + method)

    def _block_hash(self, h: int) -> str:
        return sha256(b"mock-block-%d" % h).hex()

    def rpc_getnewaddress(self):
        return "bcrt1qmockmockmockmockmockmockmockmockmockmockmockmockmockmockm"

    def rpc_getblockcount(self):
        return self.model.height

    def rpc_getblockhash(self, h: int):
        if not 0 <= h <= self.model.height:
            raise RpcError("Block height out of range")
        return self._block_hash(h)

    def rpc_getblock(self, block_hash: str, verbosity: int = 0):
        h = next(i for i in range(self.model.height + 1) if self._block_hash(i) == block_hash)
        txs = self.model.blocks[h]
        prev = bytes.fromhex(self._block_hash(h - 1))[::-1] if h else b"\x00" * 32
        header = (2).to_bytes(4, "little") + prev + merkle_root([t.txid for t in txs]) + b"\x00" * 12
        assert len(header) == 80 and len(txs) < 0xFD
        return (header + bytes([len(txs)]) + b"".join(t.ser() for t in txs)).hex()

    def rpc_generatetoaddress(self, n: int, addr: str):
        use = min(n, self._owed)
        self._owed -= use
        self.model.mine(n - use)
        return []

    def rpc_sendrawtransaction(self, raw: str):
        tx = tx_from_hex(raw)
        res = self.model.submit(tx)
        if not res.ok:
            raise RpcError("; ".join(res.reasons))
        self._owed += 1
        return tx.txid

    def rpc_sendtoaddress(self, addr: str, amount):
        whole, _, frac = str(amount).partition(".")
        value = int(whole) * 100_000_000 + int((frac + "0" * 8)[:8])
        txid, _vout, _value = self.model.faucet(address_to_spk(addr), value)
        self._owed += 1
        return txid

    def rpc_getrawtransaction(self, txid: str, verbose: bool = False):
        got = self.model.get_tx(txid)
        if got is None:
            raise RpcError("No such mempool or blockchain transaction")
        return got[0].ser().hex()

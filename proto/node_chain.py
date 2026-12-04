"""node_chain.py: the interface of chain.py, in front of a real `bitcoind -regtest`.

STATUS: runs against Bitcoin Core on regtest. The first real run needed no
change to this file; see docs/LOG.md for the version and what was seen.
Reading the chain again after a reorg, and sending a transaction without
mining it, were added afterwards for node_tests.py.

With this class the script rules, the waits, the fees and the relay policy
are all enforced by Bitcoin Core itself. Nothing is modelled.

    sh node.sh start                # or your own: bitcoind -regtest -daemon -fallbackfee=0.0002
    python3 demo.py --regtest

Settings, all optional, read from the environment:

    BITCOIN_RPC_URL       default http://127.0.0.1:18443
    BITCOIN_RPC_COOKIE    path to the .cookie file (default ~/.bitcoin/regtest/.cookie)
    BITCOIN_RPC_USER / BITCOIN_RPC_PASSWORD   used instead of the cookie when set
    RECEIPTS_WALLET       wallet name, default "receipts-demo"

Regtest only. This file refuses to talk to any other network: the demo keys
are public (they are made from fixed names), so real coins sent to them
would be lost.

NodeChain mines a block whenever a transaction is handed over. MinerChain is
the same node for tests that play the miner (driver_tests.py --node): a block
holds what the test says. There the keeper's software sees the node through
KeepersNode: its transactions go through the node's own relay rules and wait
in its mempool until a block takes them.
"""
import base64
import contextlib
import json
import os
import urllib.error
import urllib.request
from typing import Dict, Iterator, List, Optional, Tuple

from btc import Key, Reader, Tx, TxIn, TxOut, address, merkle_branch, p2wsh, parse_tx, sign_input, single_key_script
from chain import Result


class RpcError(Exception):
    pass


class HttpRpc:
    """A JSON-RPC client for bitcoind. Call it like a function: rpc("getblockcount")."""

    def __init__(self, url: str, user: str, password: str):
        self.url = url
        self.auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()

    def _post(self, method: str, params):
        body = json.dumps({"jsonrpc": "1.0", "id": "receipts", "method": method, "params": params}).encode()
        req = urllib.request.Request(self.url, body, {"Authorization": self.auth, "Content-Type": "text/plain"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                reply = json.loads(resp.read())
        except urllib.error.HTTPError as e:  # bitcoind answers errors with HTTP 500 and a JSON body
            try:
                reply = json.loads(e.read())
            except Exception:
                raise RpcError(f"HTTP {e.code} from bitcoind") from None
        if reply.get("error"):
            raise RpcError(reply["error"].get("message", str(reply["error"])))
        return reply["result"]

    def __call__(self, method: str, *params):
        return self._post(method, list(params))

    def named(self, method: str, **params):
        return self._post(method, params)

    def at(self, path: str) -> "HttpRpc":
        other = HttpRpc.__new__(HttpRpc)
        other.url, other.auth = self.url.rstrip("/") + path, self.auth
        return other


class NodeChain:
    """Everything the prototype needs from a chain, answered by a node."""

    def __init__(self, rpc, wallet=None, mine_address: Optional[str] = None, hrp: str = "bcrt"):
        self.rpc = rpc  # node calls
        self.wallet = wallet or rpc  # wallet calls (sendtoaddress)
        self.hrp = hrp
        self.mine_address = mine_address or self.wallet("getnewaddress")
        self._synced = -1
        self._blocks: List[List[Tx]] = []
        self._hashes: List[str] = []  # block hash at each height, to notice a reorg
        self._roots: List[bytes] = []
        self._where: Dict[str, Tuple[int, int]] = {}
        self._spent_by: Dict[Tuple[str, int], Tuple[Tx, int, int]] = {}
        self._paid_to: Dict[bytes, List[Tuple[str, int, int, int]]] = {}

    @classmethod
    def from_env(cls) -> "NodeChain":
        url = os.environ.get("BITCOIN_RPC_URL", "http://127.0.0.1:18443")
        user, password = os.environ.get("BITCOIN_RPC_USER"), os.environ.get("BITCOIN_RPC_PASSWORD")
        if not user:
            cookie = os.environ.get("BITCOIN_RPC_COOKIE", os.path.expanduser("~/.bitcoin/regtest/.cookie"))
            with open(cookie) as f:
                user, password = f.read().strip().split(":", 1)
        node = HttpRpc(url, user, password)
        net = node("getblockchaininfo")["chain"]
        if net != "regtest":
            raise SystemExit(f"This demo only runs on regtest. The node at {url} is on '{net}'.")
        name = os.environ.get("RECEIPTS_WALLET", "receipts-demo")
        if name not in node("listwallets"):
            try:
                node("loadwallet", name)
            except RpcError:
                node("createwallet", name)
        wallet = node.at("/wallet/" + name)
        chain = cls(node, wallet)
        if float(wallet("getbalance")) < 1:
            node("generatetoaddress", 101, chain.mine_address)  # a block reward can be spent after 100 blocks
        return chain

    # ------------------------------------------------------------ the interface (see chain.py)

    @property
    def height(self) -> int:
        self._sync()
        return self._synced

    @property
    def tip(self) -> str:
        """The newest block's hash. A block names the one before it, so the same hash is the same chain, all the way down."""
        self._sync()
        return self._hashes[-1]

    def mine(self, n: int = 1):
        if n > 0:
            self.rpc("generatetoaddress", n, self.mine_address)

    def faucet(self, spk: bytes, value: int) -> Tuple[str, int, int]:
        """A coin of `value` sats locked to `spk`, paid by the node's wallet and confirmed."""
        tx, vout = self._from_wallet(spk, value)
        self.mine(1)
        return tx.txid, vout, value

    def _from_wallet(self, spk: bytes, value: int) -> Tuple[Tx, int]:
        """The node's wallet pays `value` sats to `spk`. Returns the transaction, which is in no block yet, and the output."""
        addr = address(spk, self.hrp)
        amount = f"{value // 100_000_000}.{value % 100_000_000:08d}"
        if hasattr(self.wallet, "named"):
            txid = self.wallet.named("sendtoaddress", address=addr, amount=amount, fee_rate=5)
        else:
            txid = self.wallet("sendtoaddress", addr, amount)
        tx = parse_tx(Reader(bytes.fromhex(self.rpc("getrawtransaction", txid))))
        return tx, next(i for i, o in enumerate(tx.vout) if o.spk == spk and o.value == value)

    def broadcast(self, tx: Tx) -> Result:
        """Send a transaction to the node's mempool and leave it there, unconfirmed."""
        try:
            self.rpc("sendrawtransaction", tx.ser().hex())
        except RpcError as e:
            return Result(False, [f"node: {e}"])
        return Result(True, [])

    def submit(self, tx: Tx) -> Result:
        """Send a transaction. If the node takes it, mine one block so it is confirmed."""
        res = self.broadcast(tx)
        if not res.ok:
            return res
        self.mine(1)
        return Result(True, [], self.height)

    def spender(self, txid: str, vout: int) -> Optional[Tuple[Tx, int, int]]:
        self._sync()
        return self._spent_by.get((txid, vout))

    def get_tx(self, txid: str) -> Optional[Tuple[Tx, int]]:
        self._sync()
        w = self._where.get(txid)
        if w is None:
            return None
        return self._blocks[w[0]][w[1]], w[0]

    def outputs_to(self, spk: bytes) -> List[Tuple[str, int, int, int]]:
        self._sync()
        return list(self._paid_to.get(spk, []))

    def blocks_from(self, start: int = 0) -> Iterator[Tuple[int, List[Tx]]]:
        self._sync()
        for h in range(start, self._synced + 1):
            yield h, self._blocks[h]

    def merkle_root(self, height: int) -> bytes:
        """Straight from the block header."""
        self._sync()
        if type(height) is not int or not 0 <= height <= self._synced:
            raise ValueError(f"there is no block {height!r}")
        return self._roots[height]

    def merkle_branch(self, txid: str) -> Tuple[int, int, List[bytes]]:
        self._sync()
        h, idx = self._where[txid]
        return h, idx, merkle_branch([t.txid for t in self._blocks[h]], idx)

    # ------------------------------------------------------------ internals

    def _sync(self):
        """Read every new block from the node and index it. After a reorg, forget the blocks that are gone.

        Every block that is kept names the one before it. So if the newest of them is on the node's best chain, all
        are. A block that does not follow the last one was read across a reorg, and the reading starts again.
        """
        tip = self.rpc("getblockcount")
        keep = min(self._synced, tip)
        while keep >= 0 and self._hashes[keep] != self.rpc("getblockhash", keep):
            keep -= 1  # this block is no longer on the best chain
        if keep < self._synced:
            self._forget_after(keep)
        while self._synced < tip:
            h = self._synced + 1
            block_hash = self.rpc("getblockhash", h)
            r = Reader(bytes.fromhex(self.rpc("getblock", block_hash, 0)))
            header = r.take(80)
            if h and header[4:36][::-1].hex() != self._hashes[h - 1]:
                self._forget_after(h - 2)
                return self._sync()
            txs = [parse_tx(r) for _ in range(r.cs())]
            self._blocks.append(txs)
            self._hashes.append(block_hash)
            self._roots.append(header[36:68])
            self._index(h, txs)
            self._synced = h

    def _index(self, h: int, txs: List[Tx]):
        for i, tx in enumerate(txs):
            self._where[tx.txid] = (h, i)
            for n, o in enumerate(tx.vout):
                self._paid_to.setdefault(o.spk, []).append((tx.txid, n, o.value, h))
            for n, inp in enumerate(tx.vin):
                self._spent_by[(inp.txid, inp.vout)] = (tx, n, h)

    def _forget_after(self, keep: int):
        """Drop every block above height `keep`, and what the lookups hold of them."""
        for txs in self._blocks[keep + 1:]:
            for tx in txs:
                self._where.pop(tx.txid, None)
                for o in tx.vout:
                    self._paid_to[o.spk] = [row for row in self._paid_to.get(o.spk, []) if row[3] <= keep]
                for inp in tx.vin:
                    self._spent_by.pop((inp.txid, inp.vout), None)
        del self._blocks[keep + 1:], self._hashes[keep + 1:], self._roots[keep + 1:]
        self._synced = keep


class MinerChain(NodeChain):
    """A node whose only miner is the test. A block holds what the test puts into it and nothing else, whatever waits
    in the node's mempool, as it is for any miner to decide.

    A transaction the test hands over (a user's, or the miner's own) goes straight into a block: Bitcoin's own rules
    apply to it, and no relay rules. What the keeper's software hands over goes through its node's relay rules
    (KeepersNode), and the next block takes it: the miner is honest to the keeper, except in a reorg, where a test
    says block by block what goes in.
    """

    def __init__(self, rpc, wallet=None, mine_address: Optional[str] = None, hrp: str = "bcrt"):
        super().__init__(rpc, wallet, mine_address, hrp)
        self.run = rpc("getblockhash", rpc("getblockcount"))[:16]  # keys of this run only, on a chain used before
        self._count = 0
        self._stale = True  # the node may have blocks this object has not read: nobody else mines
        self._open: Optional[List[Tx]] = None  # the block that is being filled, if one is held open
        self._take = False  # is the open block to take what waits of the keeper's
        self.keepers: Dict[str, Tx] = {}  # what the keeper's software has handed over, in order
        self._bank = Key("bank" + self.run)
        self._bank_script = single_key_script(self._bank.pub)
        self._coins: List[Tuple[str, int, int]] = []  # the bank's coins, for `faucet`: none until `_open_the_bank`

    def keepers_node(self) -> "KeepersNode":
        self.keepers = {}
        return KeepersNode(self)

    # ------------------------------------------------------------ the interface (see chain.py)

    def mine(self, n: int = 1):
        assert self._open is None, "a block is held open: close it before mining another"
        for _ in range(n):
            self._make([])

    @contextlib.contextmanager
    def block(self):
        """Hold the next block open, as in chain.py. If the keeper's software hands something over meanwhile, the
        block takes what waits of the keeper's as well."""
        assert self._open is None, "a block is held open already"
        self._open, self._take = [], False
        try:
            yield
        finally:
            filled, take, self._open, self._take = self._open, self._take, None, False
            if take:
                filled = self._with_what_waits(filled)
            why = self._make(filled) if filled else None
            assert why is None, f"the node took every transaction of this block and not the block: {why}"

    @contextlib.contextmanager
    def look(self):
        """The block after a look of the keeper's software. It takes whatever waits of the keeper's, in order."""
        with self.block():
            self._take = True
            yield

    def submit(self, tx: Tx) -> Result:
        """Hand a transaction to the miner: into the open block, or into a block of its own."""
        if self._open is None:
            why = self._make([tx])
            return Result(True, [], self.height) if why is None else Result(False, [f"node: {why}"])
        why = self._make(self._open + [tx], only_ask=True)
        if why is not None:
            return Result(False, [f"node: {why}"])
        self._open.append(tx)
        return Result(True, [], self.height + 1)

    def faucet(self, spk: bytes, value: int) -> Tuple[str, int, int]:
        """A coin of `value` sats, from the bank: money that the node's wallet paid to a key of this run."""
        if not self._coins:
            self._open_the_bank()
        if len(self._coins) > 300:  # forget the coins whose spending no reorg of a test will reach
            self._coins = [c for c in self._coins if (sp := self.spender(c[0], c[1])) is None or self.height - sp[2] < 20]
        coin = next((c for c in self._coins if c[2] >= value + 1_000 + 330 and self.spender(c[0], c[1]) is None
                     and (got := NodeChain.get_tx(self, c[0])) is not None and self.height - got[1] >= 20), None)
        if coin is None:
            raise SystemExit("the bank has no coin left for the tests")
        tx = Tx(vin=[TxIn(coin[0], coin[1])], vout=[TxOut(value, spk), TxOut(coin[2] - value - 1_000, p2wsh(self._bank_script))])
        tx.vin[0].witness = [sign_input(self._bank, tx, 0, self._bank_script, coin[2]), self._bank_script]
        res = self.submit(tx)
        assert res.ok, res
        self._coins.append((tx.txid, 1, tx.vout[1].value))
        return tx.txid, 0, value

    def rewind(self, height: int) -> List[Tx]:
        """A reorg: every block above `height` is gone. Returns the transactions that were in them.

        The node puts them back into its mempool, where they wait. No block takes them unless the test, or the
        keeper's software, sees to it.
        """
        assert self._open is None, "a block is held open: close it before a reorg"
        dropped = [tx for _h, block in self.blocks_from(height + 1) for tx in block if not tx.is_coinbase]
        self.rpc("invalidateblock", self.rpc("getblockhash", height + 1))
        self._stale = True
        assert self.height == height
        return dropped

    def leave(self):
        """Leave the node as the next one to use it expects it. What the tests' reorgs left in its mempool is mined:
        otherwise the next block of whoever mines one would hold it. And the node's clock runs again."""
        for _ in range(10):
            if not self.rpc("getrawmempool"):
                break
            self.rpc("generatetoaddress", 1, self.mine_address)
        assert not self.rpc("getrawmempool"), "something stays in the node's mempool that no block takes"
        self.rpc("setmocktime", 0)
        self._stale = True

    def get_tx(self, txid: str) -> Optional[Tuple[Tx, int]]:
        for tx in self._open or []:
            if tx.txid == txid:
                return tx, self.height + 1
        return super().get_tx(txid)

    def spender(self, txid: str, vout: int) -> Optional[Tuple[Tx, int, int]]:
        for tx in self._open or []:
            for n, i in enumerate(tx.vin):
                if (i.txid, i.vout) == (txid, vout):
                    return tx, n, self.height + 1
        return super().spender(txid, vout)

    # ------------------------------------------------------------ internals

    def _open_the_bank(self, coins: int = 60, sats: int = 500_000_000):
        """Have the node's wallet pay this run's bank, and split that into coins that no reorg of a test will reach."""
        if float(self.wallet("getbalance")) * 1e8 < coins * sats + 10 ** 8:
            self.rpc("generatetoaddress", 200, self.mine_address)  # a block reward can be spent after 100 blocks
            self._stale = True
        if float(self.wallet("getbalance")) * 1e8 < coins * sats + 10 ** 8:
            raise SystemExit(f"This regtest chain is {self.height} blocks long, its block rewards have shrunk to next to nothing and the "
                             "wallet has spent the rest. Start a fresh one:  sh proto/node.sh wipe, then sh proto/node.sh start")
        spk = p2wsh(self._bank_script)
        paid, vout = self._from_wallet(spk, coins * sats + 100_000)
        tx = Tx(vin=[TxIn(paid.txid, vout)], vout=[TxOut(sats, spk) for _ in range(coins)])
        tx.vin[0].witness = [sign_input(self._bank, tx, 0, self._bank_script, paid.vout[vout].value), self._bank_script]
        assert self.submit(paid).ok and self.submit(tx).ok
        self._coins = [(tx.txid, n, sats) for n in range(coins)]
        self.mine(20)

    def _sync(self):
        if self._stale:
            super()._sync()
            self._stale = False

    def _nobody(self) -> str:
        """An address nobody has, new for every block: so no block is ever the same as one a reorg threw away."""
        self._count += 1
        return address(p2wsh(single_key_script(Key(f"nobody {self._count}" + self.run).pub)), self.hrp)

    def _make(self, txs: List[Tx], only_ask: bool = False) -> Optional[str]:
        """Mine a block with exactly these transactions. Returns what the node has against it, or None.
        `only_ask`: the node says what it has against such a block, and no block is made."""
        try:
            self.rpc("generateblock", self._nobody(), [tx.ser().hex() for tx in txs], not only_ask)
        except RpcError as e:
            if "time-too-new" not in str(e):
                return str(e)
            # Blocks made faster than time passes drift ahead of the clock, and a node takes none that is two hours ahead.
            self.rpc("setmocktime", self.rpc("getblockheader", self.rpc("getbestblockhash"))["time"])
            return self._make(txs, only_ask)
        self._stale = self._stale or not only_ask
        return None

    def _with_what_waits(self, txs: List[Tx]) -> List[Tx]:
        """These transactions, and those of the keeper's that wait in the mempool and that a block can take with them."""
        waiting = set(self.rpc("getrawmempool"))
        for txid, tx in self.keepers.items():
            if txid in waiting and self._make(txs + [tx], only_ask=True) is None:
                txs = txs + [tx]
        return txs


class KeepersNode:
    """What the keeper's software sees of a MinerChain: the blocks, and its own transactions that wait in its node's
    mempool for the next one.

    Such a transaction counts as there, at the height the next block will have, as in the open block of chain.py.
    What others have in the mempool does not: the software acts on blocks.
    """

    def __init__(self, chain: MinerChain):
        self._chain = chain

    def __getattr__(self, name):
        return getattr(self._chain, name)

    def submit(self, tx: Tx) -> Result:
        """Send it to the node, as any wallet does. Accepted, it waits in the mempool, and the next block takes it."""
        try:
            self._chain.rpc("sendrawtransaction", tx.ser().hex())
        except RpcError as e:
            return Result(False, [f"node: {e}"])
        self._chain.keepers.setdefault(tx.txid, tx)
        if self._chain._open is None:
            with self._chain.look():
                pass
            return Result(True, [], self._chain.height)
        self._chain._take = True
        return Result(True, [], self._chain.height + 1)

    def _waits(self, txid: str) -> bool:
        try:
            self._chain.rpc("getmempoolentry", txid)
            return True
        except RpcError:
            return False

    def get_tx(self, txid: str) -> Optional[Tuple[Tx, int]]:
        got = NodeChain.get_tx(self._chain, txid)
        if got is None and txid in self._chain.keepers and self._waits(txid):
            return self._chain.keepers[txid], self._chain.height + 1
        return got

    def spender(self, txid: str, vout: int) -> Optional[Tuple[Tx, int, int]]:
        got = NodeChain.spender(self._chain, txid, vout)
        if got is None:
            for tx in self._chain.keepers.values():
                for n, i in enumerate(tx.vin):
                    if (i.txid, i.vout) == (txid, vout) and NodeChain.get_tx(self._chain, tx.txid) is None and self._waits(tx.txid):
                        return tx, n, self._chain.height + 1
        return got

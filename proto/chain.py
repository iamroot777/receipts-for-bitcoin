"""chain.py: a stand-in for a Bitcoin node, honest about what it is.

Every input of every transaction is checked by Bitcoin Core's own script
interpreter (libbitcoinconsensus v26.0, through ./verifier). That covers the
signatures, the hash locks and the script side of the waits.

The rules that need the chain itself are modelled here in a few lines, from
the published specs: coins must exist and be unspent, outputs cannot exceed
inputs, a relative wait must really have passed (BIP68), and a transaction that
states a lock time goes only into blocks above it. A miner's 100
blocks before it can spend its reward are not modelled. node_chain.py is the
same interface in front of a real `bitcoind -regtest`.

A node also has relay rules: what it passes on, and so what it takes from its
own user. The keeper's software sees the chain through a node of its own
(`Chain.keepers_node`), which refuses what Bitcoin Core was seen to refuse
from such software: too low a fee for the size, an output that is dust, a
transaction that is too large, and one too many, or too much, in a row that is
in no block yet. Whoever else hands
a transaction to the model is a miner or in league with one, and for a block
those rules do not hold.

A transaction that is accepted gets a new block of its own, which keeps heights
easy to follow. A node does not work like that: it takes what was handed over
since the last block into the next one together (node_tests.py, section 10).
So a block can be held open here (`Chain.block`). Everything accepted while it
is open goes into that one block. There is still no mempool: a transaction is
in the next block or it is refused.

Everything else in this prototype talks to a chain only through the methods
of `Chain` listed under "the interface". Swap the class, keep the methods.
"""
import contextlib
import os
import subprocess
from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional, Tuple

from btc import OP_RETURN, Tx, TxIn, TxOut, merkle_branch, merkle_root

VERIFIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verifier", "target", "release", "verifier")
# Bitcoin Core's own relay rules, as far as they are modelled (its source files src/policy/policy.h and policy.cpp;
# node_tests.py sections 7, 10, 11 and 13 show each at work on a node)
MAX_SIZE = 100_000  # vbytes of one transaction
MAX_CONNECTED = 64  # transactions in no block yet that hang together
MAX_CONNECTED_SIZE = 101_000  # and their vbytes
RELAY_FLOOR = 0.1  # sats per vbyte that a transaction has to pay (1.0 before version 29.1)
DUST = 330  # the least an output to the kind of script used here (pay to a script's hash) has to hold
LOCK_IN_SECONDS = 500_000_000  # a lock time under this is a block's height, and from here on a time (Bitcoin Core, LOCKTIME_THRESHOLD)


class ScriptEngine:
    """Bitcoin Core's script interpreter, kept running as a child process."""

    def __init__(self):
        if not os.path.exists(VERIFIER):
            raise SystemExit(
                "The script checker is not built yet. Run:  (cd verifier && cargo build --release)"
            )
        self.p = subprocess.Popen(
            [VERIFIER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1
        )
        self.checks = 0

    def ok(self, spk: bytes, amount: int, tx: Tx, idx: int) -> bool:
        if not spk:
            return False  # the checker reads four words a line and skips any other line: an empty script
            # would get no reply at all. The model refuses such a spend rather than wait for ever.
        self.p.stdin.write(f"{spk.hex()} {amount} {tx.ser().hex()} {idx}\n")
        self.p.stdin.flush()
        self.checks += 1
        return self.p.stdout.readline().strip() == "OK"


@dataclass
class Result:
    ok: bool
    reasons: List[str]
    height: Optional[int] = None

    def __str__(self):
        return f"accepted in block {self.height}" if self.ok else "REJECTED: " + "; ".join(self.reasons)


class Chain:
    def __init__(self):
        self.engine = ScriptEngine()
        self.blocks: List[List[Tx]] = [[]]  # blocks[h] holds the transactions of block h
        self._names = [0]  # a name for each block, which no other block ever has: what its hash is on a real chain
        self._named = 0
        self.utxo: Dict[Tuple[str, int], dict] = {}
        self._spent_by: Dict[Tuple[str, int], Tuple[Tx, int, int]] = {}
        self._where: Dict[str, Tuple[int, int]] = {}  # txid -> (height, index in block)
        self._paid_to: Dict[bytes, List[Tuple[str, int, int, int]]] = {}  # spk -> [(txid, vout, value, height)]
        self._n = 0
        self._open: Optional[List[Tx]] = None  # the block that is being filled, if one is held open
        self._together: Dict[str, set] = {}  # txid in the open block -> the transactions there it hangs together with

    # ------------------------------------------------------------ the interface

    @property
    def height(self) -> int:
        """The height of the newest block. A block that is held open is not a block yet."""
        return len(self.blocks) - 1

    @property
    def tip(self):
        """The newest block's name. The same name again is the same chain, all the way down."""
        return self._names[-1]

    def mine(self, n: int = 1):
        assert self._open is None, "a block is held open: close it before mining another"
        for _ in range(n):
            self._add([])

    @contextlib.contextmanager
    def block(self):
        """Hold the next block open. Whatever is accepted inside goes into that one block, each transaction checked
        after those before it. Left empty, it is no block at all.

        While it is open, a transaction in it is found by `get_tx`, `spender` and `outputs_to` at the height the
        block will have, and `height` is still the height of the block before.
        """
        assert self._open is None, "a block is held open already"
        self._open, self._together = [], {}
        try:
            yield
        finally:
            filled, self._open, self._together = self._open, None, {}
            if filled:
                self._add(filled)

    def look(self):
        """The block after a look of the keeper's software. Here it is a block held open like any other. On a node it
        also takes what waits of the keeper's in the mempool (node_chain.py); the model has nothing that waits."""
        return self.block()

    def keepers_node(self) -> "KeepersNode":
        """What the keeper's software sees of this chain: the same chain, through a node with relay rules."""
        return KeepersNode(self)

    def faucet(self, spk: bytes, value: int) -> Tuple[str, int, int]:
        """A coin from nothing, standing in for a mining reward."""
        self._n += 1
        tx = Tx(vin=[TxIn("00" * 32, 0xFFFFFFFF, sequence=0xFFFFFFFF)], vout=[TxOut(value, spk)], locktime=self._n)
        self._confirm(tx)
        return tx.txid, 0, value

    def submit(self, tx: Tx) -> Result:
        """Check a transaction for the next block. Accept it, or say why not."""
        reasons = []
        nxt = self.height + 1
        seen = set()
        coins = []
        for i in tx.vin:
            op = (i.txid, i.vout)
            if op in seen or op not in self.utxo:
                return Result(False, ["input is missing or already spent"])
            seen.add(op)
            coins.append(self.utxo[op])
        if sum(c["value"] for c in coins) < sum(o.value for o in tx.vout):
            reasons.append("outputs exceed inputs")
        # A lock time counted in blocks, for a transaction that has not switched it off on every input (Bitcoin Core, IsFinalTx)
        if tx.locktime and any(i.sequence != 0xFFFFFFFF for i in tx.vin):
            if tx.locktime >= LOCK_IN_SECONDS:
                reasons.append("lock times in seconds are not modelled")
            elif tx.locktime >= nxt:
                reasons.append(f"too early: its lock time allows it from block {tx.locktime + 1}, next block is {nxt}")
        # BIP68: a relative wait counted in blocks
        if tx.version >= 2:
            for i, c in zip(tx.vin, coins):
                if i.sequence & (1 << 31):
                    continue  # lock disabled for this input
                if i.sequence & (1 << 22):
                    reasons.append("time-based relative locks are not modelled")
                    continue
                need = c["height"] + (i.sequence & 0xFFFF)
                if nxt < need:
                    reasons.append(f"too early: BIP68 allows this input from block {need}, next block is {nxt}")
        # Script rules, by Bitcoin Core's interpreter
        for n, c in enumerate(coins):
            if not self.engine.ok(c["spk"], c["value"], tx, n):
                reasons.append(f"input {n}: script check failed in Bitcoin Core's interpreter")
        if reasons:
            return Result(False, reasons)
        for n, i in enumerate(tx.vin):
            del self.utxo[(i.txid, i.vout)]
        height = self._confirm(tx)
        for n, i in enumerate(tx.vin):
            self._spent_by[(i.txid, i.vout)] = (tx, n, height)
        return Result(True, [], height)

    def spender(self, txid: str, vout: int) -> Optional[Tuple[Tx, int, int]]:
        """Who spent this output: (transaction, input index, height), or None if it is unspent."""
        return self._spent_by.get((txid, vout))

    def get_tx(self, txid: str) -> Optional[Tuple[Tx, int]]:
        """A confirmed transaction and its height, or None."""
        w = self._where.get(txid)
        if w is None:
            return None
        return (self._open if w[0] > self.height else self.blocks[w[0]])[w[1]], w[0]

    def outputs_to(self, spk: bytes) -> List[Tuple[str, int, int, int]]:
        """Every confirmed output that pays this script: (txid, vout, value, height)."""
        return list(self._paid_to.get(spk, []))

    def rewind(self, height: int) -> List[Tx]:
        """A reorg, for the tests: every block above `height` is gone. Returns the transactions that were in them.

        Whatever those transactions spent is unspent again, and what they made does not exist.
        A dropped transaction can be submitted again, like any other.
        """
        assert self._open is None, "a block is held open: close it before a reorg"
        dropped = [tx for block in self.blocks[height + 1:] for tx in block]
        kept, self.blocks, self._names = self.blocks[:height + 1], [[]], self._names[:height + 1]
        self.utxo, self._spent_by, self._where, self._paid_to = {}, {}, {}, {}
        for h, block in enumerate(kept):
            if h:
                self.blocks.append([])
            for tx in block:  # checked when it was first accepted, so only the bookkeeping is done again
                self.blocks[h].append(tx)
                for n, i in enumerate(tx.vin):
                    if self.utxo.pop((i.txid, i.vout), None) is not None:
                        self._spent_by[(i.txid, i.vout)] = (tx, n, h)
                self._file(tx, h, len(self.blocks[h]) - 1)
        return dropped

    def blocks_from(self, start: int = 0) -> Iterator[Tuple[int, List[Tx]]]:
        for h in range(start, self.height + 1):
            yield h, self.blocks[h]

    def merkle_root(self, height: int) -> bytes:
        """What a block header commits to. (A real header holds this root; here it is computed.)"""
        if type(height) is not int or not 0 <= height <= self.height:
            raise ValueError(f"there is no block {height!r}")
        return merkle_root([t.txid for t in self.blocks[height]])

    def merkle_branch(self, txid: str) -> Tuple[int, int, List[bytes]]:
        """(height, index, sibling hashes): proof that a transaction is in a block."""
        h, idx = self._where[txid]
        return h, idx, merkle_branch([t.txid for t in self.blocks[h]], idx)

    # ------------------------------------------------------------ internals

    def _add(self, block: List[Tx]):
        """A new block, with a name no block had before."""
        self._named += 1
        self.blocks.append(block)
        self._names.append(self._named)

    def _confirm(self, tx: Tx) -> int:
        """Put an accepted transaction into the block that is held open, or else into a new block of its own.
        Returns the height of its block."""
        if self._open is None:
            self._add([tx])
            height, index = self.height, 0
        else:
            self._open.append(tx)
            height, index = self.height + 1, len(self._open) - 1
        self._file(tx, height, index)
        return height

    def _file(self, tx: Tx, height: int, index: int):
        """Remember where a transaction is, and what it made."""
        txid = tx.txid  # worked out once: a transaction may have thousands of outputs
        self._where[txid] = (height, index)
        for i, o in enumerate(tx.vout):
            self.utxo[(txid, i)] = {"value": o.value, "spk": o.spk, "height": height}
            self._paid_to.setdefault(o.spk, []).append((txid, i, o.value, height))


class KeepersNode:
    """The chain as the keeper's software sees it: through a node of its own, which takes a transaction from it only
    if it would pass it on. node_chain.KeepersNode is the same in front of a real node."""

    def __init__(self, chain: Chain):
        self._chain = chain

    def __getattr__(self, name):
        return getattr(self._chain, name)

    def submit(self, tx: Tx) -> Result:
        coins, together = [self._chain.utxo.get((i.txid, i.vout)) for i in tx.vin], self._chain._together
        if tx.vsize > MAX_SIZE:
            return Result(False, [f"tx-size: {tx.vsize} vbytes"])
        if None not in coins:
            fee = sum(c["value"] for c in coins) - sum(o.value for o in tx.vout)
            if fee < RELAY_FLOOR * tx.vsize:
                return Result(False, [f"min relay fee not met: {fee} sats for {tx.vsize} vbytes"])
            if any(o.value < DUST and o.spk[:1] != bytes([OP_RETURN]) for o in tx.vout):
                return Result(False, [f"dust: an output holds less than {DUST} sats"])
        row = {tx.txid}.union(*(together[i.txid] for i in tx.vin if i.txid in together))
        if len(row) > MAX_CONNECTED:
            return Result(False, [f"too-large-cluster: more than {MAX_CONNECTED} transactions in no block yet would hang together"])
        if tx.vsize + sum(self._chain.get_tx(txid)[0].vsize for txid in row - {tx.txid}) > MAX_CONNECTED_SIZE:
            return Result(False, [f"too-large-cluster: more than {MAX_CONNECTED_SIZE} vbytes in no block yet would hang together"])
        res = self._chain.submit(tx)
        if res.ok and self._chain._open is not None:
            for txid in row:
                together[txid] = row
        return res

"""btc.py: the small part of Bitcoin this prototype needs, and nothing else.

Segwit v0 only (P2WSH), ECDSA signatures, BIP143 signature hashes, and the
Merkle tree that ties a transaction to a block header.
Signing uses libsecp256k1 through the `coincurve` package.
"""
import hashlib
from dataclasses import dataclass, field
from typing import List

from coincurve import PrivateKey, PublicKey

# ---------------------------------------------------------------- hashes


def sha256(b: bytes) -> bytes:
    return hashlib.sha256(b).digest()


def dsha(b: bytes) -> bytes:
    return sha256(sha256(b))


# ---------------------------------------------------------------- keys


class Key:
    """A private key with a name, made from a seed so the demo is repeatable."""

    def __init__(self, name: str):
        self.name = name
        self._k = PrivateKey(sha256(b"receipts-demo:" + name.encode()))
        self.pub = self._k.public_key.format(compressed=True)

    def sign_hash(self, h32: bytes) -> bytes:
        """DER signature over a 32-byte hash (low-S, as Bitcoin requires)."""
        return self._k.sign(h32, hasher=None)

    def sign_msg(self, msg: bytes) -> bytes:
        return self._k.sign(sha256(msg), hasher=None)

    def secret_for(self, what: bytes) -> bytes:
        """32 bytes that only the holder of this key can work out, and the same on every run."""
        return sha256(b"receipts-demo-secret:" + self._k.secret + what)


def verify_msg(pub: bytes, sig: bytes, msg: bytes) -> bool:
    try:
        return PublicKey(pub).verify(sig, sha256(msg), hasher=None)
    except Exception:
        return False


def verify_hash(pub: bytes, sig: bytes, h32: bytes) -> bool:
    try:
        return PublicKey(pub).verify(sig, h32, hasher=None)
    except Exception:
        return False


def is_pubkey(pub: bytes) -> bool:
    """True for a compressed public key (33 bytes) that is a real point on the curve."""
    if len(pub) != 33 or pub[0] not in (2, 3):
        return False
    try:
        PublicKey(pub)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- script

OP_0 = 0x00
OP_1 = 0x51
OP_IF = 0x63
OP_ELSE = 0x67
OP_ENDIF = 0x68
OP_DROP = 0x75
OP_SIZE = 0x82
OP_EQUALVERIFY = 0x88
OP_SHA256 = 0xA8
OP_CHECKSIG = 0xAC
OP_CHECKSIGVERIFY = 0xAD
OP_CLTV = 0xB1  # OP_CHECKLOCKTIMEVERIFY
OP_CSV = 0xB2  # OP_CHECKSEQUENCEVERIFY
OP_RETURN = 0x6A


def push(data: bytes) -> bytes:
    n = len(data)
    if n == 0:
        return bytes([OP_0])
    if n < 0x4C:
        return bytes([n]) + data
    if n <= 0xFF:
        return b"\x4c" + bytes([n]) + data
    if n <= 0xFFFF:
        return b"\x4d" + n.to_bytes(2, "little") + data
    return b"\x4e" + n.to_bytes(4, "little") + data


def push_num(n: int) -> bytes:
    """Minimal script number. Only numbers from zero up: nothing here needs a negative one."""
    if n < 0:
        raise ValueError("push_num takes numbers from zero up")
    if n == 0:
        return bytes([OP_0])
    if 1 <= n <= 16:
        return bytes([OP_1 + n - 1])
    out = bytearray()
    v = n
    while v:
        out.append(v & 0xFF)
        v >>= 8
    if out[-1] & 0x80:
        out.append(0)
    return push(bytes(out))


def script(*parts) -> bytes:
    """Build a script from opcodes (int) and ready-made byte strings."""
    out = b""
    for p in parts:
        out += bytes([p]) if isinstance(p, int) else p
    return out


def p2wsh(witness_script: bytes) -> bytes:
    return b"\x00\x20" + sha256(witness_script)


def single_key_script(pub: bytes) -> bytes:
    """A plain wallet output: <pub> CHECKSIG."""
    return script(push(pub), OP_CHECKSIG)


# ---------------------------------------------------------------- bech32 (addresses, for display)

_CH = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def _polymod(values):
    gen = [0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]
    chk = 1
    for v in values:
        b = chk >> 25
        chk = (chk & 0x1FFFFFF) << 5 ^ v
        for i in range(5):
            chk ^= gen[i] if ((b >> i) & 1) else 0
    return chk


def _convertbits(data, frm, to):
    acc = bits = 0
    ret = []
    for v in data:
        acc = (acc << frm) | v
        bits += frm
        while bits >= to:
            bits -= to
            ret.append((acc >> bits) & ((1 << to) - 1))
    if bits:
        ret.append((acc << (to - bits)) & ((1 << to) - 1))
    return ret


def address(spk: bytes, hrp: str = "bcrt") -> str:
    """Bech32 address for a segwit v0 scriptPubKey."""
    assert spk[0] == 0 and spk[1] == len(spk) - 2
    data = [0] + _convertbits(spk[2:], 8, 5)
    hrp_exp = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]
    pm = _polymod(hrp_exp + data + [0] * 6) ^ 1
    chk = [(pm >> 5 * (5 - i)) & 31 for i in range(6)]
    return hrp + "1" + "".join(_CH[d] for d in data + chk)


def address_to_spk(addr: str) -> bytes:
    """The scriptPubKey behind a segwit v0 bech32 address. The reverse of address()."""
    hrp, _, rest = addr.rpartition("1")
    values = [_CH.index(c) for c in rest]
    hrp_exp = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]
    if _polymod(hrp_exp + values) != 1 or values[0] != 0:
        raise ValueError("not a segwit v0 bech32 address")
    acc = bits = 0
    prog = bytearray()
    for v in values[1:-6]:
        acc = (acc << 5) | v
        bits += 5
        while bits >= 8:
            bits -= 8
            prog.append((acc >> bits) & 0xFF)
    return bytes([0, len(prog)]) + bytes(prog)


# ---------------------------------------------------------------- transactions


def _cs(n: int) -> bytes:
    if n < 0xFD:
        return bytes([n])
    if n <= 0xFFFF:
        return b"\xfd" + n.to_bytes(2, "little")
    if n <= 0xFFFFFFFF:
        return b"\xfe" + n.to_bytes(4, "little")
    return b"\xff" + n.to_bytes(8, "little")


def _vb(b: bytes) -> bytes:
    return _cs(len(b)) + b


SEQ_FINAL = 0xFFFFFFFE  # no relative lock


@dataclass
class TxIn:
    txid: str  # as displayed (big-endian hex)
    vout: int
    sequence: int = SEQ_FINAL
    witness: List[bytes] = field(default_factory=list)
    script_sig: bytes = b""  # always empty for the segwit coins this prototype makes; real coinbases fill it

    def outpoint(self) -> bytes:
        return bytes.fromhex(self.txid)[::-1] + self.vout.to_bytes(4, "little")


@dataclass
class TxOut:
    value: int
    spk: bytes

    def ser(self) -> bytes:
        return self.value.to_bytes(8, "little") + _vb(self.spk)


@dataclass
class Tx:
    vin: List[TxIn]
    vout: List[TxOut]
    version: int = 2
    locktime: int = 0

    def ser(self, witness: bool = True) -> bytes:
        has_wit = witness and any(i.witness for i in self.vin)
        out = self.version.to_bytes(4, "little")
        if has_wit:
            out += b"\x00\x01"
        out += _cs(len(self.vin))
        for i in self.vin:
            out += i.outpoint() + _vb(i.script_sig) + i.sequence.to_bytes(4, "little")
        out += _cs(len(self.vout))
        for o in self.vout:
            out += o.ser()
        if has_wit:
            for i in self.vin:
                out += _cs(len(i.witness)) + b"".join(_vb(w) for w in i.witness)
        out += self.locktime.to_bytes(4, "little")
        return out

    @property
    def txid(self) -> str:
        return dsha(self.ser(witness=False))[::-1].hex()

    @property
    def vsize(self) -> int:
        """Virtual size in vbytes, the unit fees are charged on."""
        return (3 * len(self.ser(witness=False)) + len(self.ser()) + 3) // 4

    @property
    def is_coinbase(self) -> bool:
        """True for the transaction a miner makes to pay itself. Its outputs cannot be spent for 100 blocks."""
        return len(self.vin) == 1 and self.vin[0].txid == "00" * 32 and self.vin[0].vout == 0xFFFFFFFF



# ---------------------------------------------------------------- reading bytes back


class Reader:
    def __init__(self, b: bytes, pos: int = 0):
        self.b, self.pos = b, pos

    def take(self, n: int) -> bytes:
        if self.pos + n > len(self.b):
            raise ValueError("ran out of bytes")
        out = self.b[self.pos:self.pos + n]
        self.pos += n
        return out

    def u(self, n: int) -> int:
        return int.from_bytes(self.take(n), "little")

    def cs(self) -> int:
        first = self.u(1)
        if first < 0xFD:
            return first
        return self.u({0xFD: 2, 0xFE: 4, 0xFF: 8}[first])

    def vb(self) -> bytes:
        return self.take(self.cs())


def parse_tx(r: Reader) -> Tx:
    """Read one transaction (with or without witness data) from a Reader."""
    version = r.u(4)
    n_in = r.cs()
    segwit = False
    if n_in == 0:  # segwit marker; the next byte is the flag
        if r.u(1) != 1:
            raise ValueError("bad segwit flag")
        segwit = True
        n_in = r.cs()
    vin = []
    for _ in range(n_in):
        txid = r.take(32)[::-1].hex()
        vout = r.u(4)
        script_sig = r.vb()
        vin.append(TxIn(txid, vout, r.u(4), script_sig=script_sig))
    vout_list = []
    for _ in range(r.cs()):
        value = r.u(8)
        vout_list.append(TxOut(value, r.vb()))
    if segwit:
        for i in vin:
            i.witness = [r.vb() for _ in range(r.cs())]
    return Tx(vin=vin, vout=vout_list, version=version, locktime=r.u(4))


def tx_from_hex(h: str) -> Tx:
    r = Reader(bytes.fromhex(h))
    tx = parse_tx(r)
    if r.pos != len(r.b):
        raise ValueError("trailing bytes after the transaction")
    return tx


# ---------------------------------------------------------------- Merkle trees (txid -> block header)


def merkle_root(txids: List[str]) -> bytes:
    """Bitcoin's Merkle root over a block's txids (as displayed). Returned in internal byte order."""
    if not txids:
        return b"\x00" * 32
    level = [bytes.fromhex(t)[::-1] for t in txids]
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [dsha(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
    return level[0]


def merkle_branch(txids: List[str], index: int) -> List[bytes]:
    """The sibling hashes that link txids[index] to the root."""
    level = [bytes.fromhex(t)[::-1] for t in txids]
    branch = []
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        branch.append(level[index ^ 1])
        level = [dsha(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
        index //= 2
    return branch


def merkle_climb(txid: str, index: int, branch: List[bytes]) -> bytes:
    """Recompute the root from one txid and its branch."""
    h = bytes.fromhex(txid)[::-1]
    for sib in branch:
        h = dsha(sib + h) if index & 1 else dsha(h + sib)
        index //= 2
    return h


SIGHASH_ALL = 0x01
SIGHASH_SINGLE = 0x03
SIGHASH_ANYONECANPAY = 0x80


def sighash_v0(tx: Tx, idx: int, witness_script: bytes, amount: int, hashtype: int = SIGHASH_ALL) -> bytes:
    """BIP143 signature hash for a segwit v0 input."""
    acp = bool(hashtype & SIGHASH_ANYONECANPAY)
    base = hashtype & 0x1F
    zero = b"\x00" * 32
    h_prev = zero if acp else dsha(b"".join(i.outpoint() for i in tx.vin))
    if acp or base in (SIGHASH_SINGLE, 0x02):
        h_seq = zero
    else:
        h_seq = dsha(b"".join(i.sequence.to_bytes(4, "little") for i in tx.vin))
    if base == SIGHASH_SINGLE:
        h_out = dsha(tx.vout[idx].ser()) if idx < len(tx.vout) else zero
    elif base == 0x02:
        h_out = zero
    else:
        h_out = dsha(b"".join(o.ser() for o in tx.vout))
    i = tx.vin[idx]
    pre = (
        tx.version.to_bytes(4, "little")
        + h_prev
        + h_seq
        + i.outpoint()
        + _vb(witness_script)
        + amount.to_bytes(8, "little")
        + i.sequence.to_bytes(4, "little")
        + h_out
        + tx.locktime.to_bytes(4, "little")
        + hashtype.to_bytes(4, "little")
    )
    return dsha(pre)


def sign_input(key: Key, tx: Tx, idx: int, witness_script: bytes, amount: int, hashtype: int = SIGHASH_ALL) -> bytes:
    """A signature ready to go on the witness stack (DER + hash type byte)."""
    return key.sign_hash(sighash_v0(tx, idx, witness_script, amount, hashtype)) + bytes([hashtype])

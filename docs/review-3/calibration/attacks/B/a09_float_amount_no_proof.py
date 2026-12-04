"""a09: a keeper can sign notes that the wallet accepts and the proof checker cannot read.

wallet.check_note compares fields with Python's ==, so amount 100000.0 equals
the agreed 100000. Note.encode writes it as "amount_sats":100000.0, the
keeper signs those bytes, and the marker commits to their hash. Note.decode
(used by proof.verify_default_proof, and by anyone who receives the note as
bytes) parses 100000.0 to int 100000, re-encodes, gets different bytes, and
refuses: "note is not in its one canonical form".

So a cheating keeper who stays silent leaves the user with a DEFAULT that a
whole-chain watcher sees but that no default proof can ever carry.
"""
from world import Wallet, post_demand, WINDOW, MARKER_MIN, REFUND_WAIT
from btc import Key, TxOut, p2wsh, sha256
from chain import Chain
from keeper import Keeper
from receipts import DEFAULT, Note, build_default, htlc_claim, htlc_script, note_is_signed
from wallet import check_note
from watcher import Watcher
from proof import build_default_proof, verify_default_proof

chain = Chain()
kkey = Key("a09-keeper")
K = Keeper(kkey, WINDOW, MARKER_MIN)
kw = Wallet(chain, kkey, 2)
aw = Wallet(chain, Key("a09-alice-coins"), 4)
u = Key("a09-alice/1")
r = sha256(b"a09 release")

n, sig = K.new_deposit(u.pub, 100_000.0, sha256(r), "float")   # the keeper's software passes a float
print(f"note bytes contain: {[p for p in n.encode().split(b',') if b'amount' in p][0].decode()}")
print("wallet.check_note:", check_note(n, sig, keeper=kkey.pub, user=u.pub, amount=100_000, activate=n.activate,
                                       release=sha256(r), min_window=WINDOW) or "passes (every rule U1-U7)")
print(f"signature covers the bytes: {note_is_signed(n, sig)}")
try:
    Note.decode(n.encode())
except ValueError as e:
    print(f"Note.decode of the same bytes: refused: {e}")

hs = htlc_script(n.activate, kkey.pub, aw.key.pub, REFUND_WAIT)
tx = aw.send([TxOut(100_000, p2wsh(hs))])
claim = htlc_claim(hs, kkey, (tx.txid, 0, 100_000), K.deposit_secret(n.hash()), kw.spk)
assert chain.submit(claim).ok
k = claim.vin[0].witness[1]
marker, d = post_demand(chain, aw, n, k, marker_value=MARKER_MIN)
chain.mine(WINDOW - 1)  # the keeper stays silent
assert chain.submit(build_default(n, u, marker, aw.spk)).ok
row = [x for x in Watcher(chain, {d.txid: (n, sig)}).scan() if x["demand_txid"] == d.txid][0]
print(f"watcher with the whole chain: {row['outcome']}")
ok, why = verify_default_proof(build_default_proof(chain, n, sig, d.txid), chain.merkle_root)
print(f"default proof: {ok}: {why}")
assert row["outcome"] == DEFAULT and not ok
print("RESULT: a real default, and the proof format cannot carry it.")

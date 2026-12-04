"""invalid_demand_blocks_lightning.py: a demand the judge does not count stops the note's Lightning payments.

Rule D5: "no payment starts for a note while a demand on it waits for its answer". `Driver._fits` reads
the new blocks and refuses if any entry of `self.demands` is about the note. `_read_new_blocks` puts in
`self.demands` every transaction whose output 0 is the note's marker script and whose output 1 parses as a
tag, whatever the tag holds and whatever the marker's value. The books plan "ignore" for it (it does not
open the note), and the watcher calls it an INVALID DEMAND. But `_fits` reads the blocks again first, finds
it again, and refuses, for as long as it sits in the last `window` blocks. One such transaction per window
keeps the note's Lightning withdrawals and payments shut. The holder's money is not at risk: it can still
demand the note and be paid on the chain.

Who can do it: whoever knows the note's marker script. That is the note's hash, the keeper's key, the window
and the user's key. In SPEC 6.8 Bob hands Alice an invoice whose description names his note's hash
("receipt <hash>") and his consent, a signature by his note's key over a message Alice knows. An ECDSA
signature and its message give the signer's key back (two candidates), so Alice can work out the marker
script of Bob's note without ever seeing the note. Part 2 does that.
"""
from _world import World, signed

from btc import OP_CHECKSIG, OP_CSV, OP_DROP, OP_ELSE, OP_ENDIF, OP_IF, Tx, TxIn, TxOut, p2wsh, push, push_num, script, sha256
from coincurve import PublicKey
from driver import consent_message, invoice_details
from keeper import DEAD, Refused
from lightning import SUCCEEDED
from receipts import INVALID, marker_script, note_named_in, sign_input, tag_output

D5_REFUSAL = "a demand on this note is waiting for its answer; no payment starts until it has one (rule D5)"


def junk_demand(W, marker_spk):
    """1 sat to a marker script, and a tag of 32 bytes that open nothing. Below every note's marker_min."""
    c = W.chain.faucet(p2wsh(W.purse_script), 10_000)
    tx = Tx(vin=[TxIn(c[0], c[1])],
            vout=[TxOut(1, marker_spk), tag_output(sha256(b"opens nothing")), TxOut(10_000 - 1 - 600, p2wsh(W.purse_script))])
    tx.vin[0].witness = [sign_input(W.purse, tx, 0, W.purse_script, 10_000), W.purse_script]
    assert W.chain.submit(tx).ok
    return tx


def withdraw_until_allowed(W, n, key, inv):
    refusals, reasons = 0, set()
    for _ in range(3 * W.K.window):  # bounded: a refusal for any other reason must not loop for ever
        try:
            W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
            return refusals, reasons
        except Refused as why:
            refusals += 1
            reasons.add(str(why))
            W.blocks(1)
    raise AssertionError(f"never allowed: {reasons}")


# ---------------------------------------------------------------- part 1: the mechanism
W = World(window=12)
n, sig, key, s, k = W.live_note()
junk = junk_demand(W, p2wsh(marker_script(n)))
W.bulletin[junk.txid] = (n, sig)
W.tick()
print(f"1: watcher on the junk transaction: {W.verdict(junk)}; the books: "
      f"{W.K.plan_answer(n.hash(), sha256(b'opens nothing'), W.chain, junk)[0]}")
inv = W.net.node("the holder's wallet").invoice(n.amount, secret=s, final_wait=6)  # inside D5's limit of 10
refusals, reasons = withdraw_until_allowed(W, n, key, inv)
print(f"1: the holder's Lightning withdrawal was refused {refusals} times, once at every block, always: {reasons}")
print(f"1: allowed at height {W.chain.height}, {W.chain.height - W.chain.get_tx(junk.txid)[1]} blocks after the junk; "
      f"note now {W.K.recs[n.hash()].state}")
assert W.verdict(junk) == INVALID and reasons == {D5_REFUSAL} and refusals >= W.K.window - 1
assert W.K.recs[n.hash()].state == DEAD
W.close()

# ---------------------------------------------------------------- part 2: Alice works out Bob's marker script
W = World(window=12, tag="six-eight")
bob = W.user("bob")
b, b_sig, b_inv = W.D.deposit(bob.pub, 60_000, sha256(b"bob's release"), "bob's note")
consent = bob.sign_msg(consent_message(b.hash()))  # what Bob hands Alice with the invoice (SPEC 6.8, rule D6)
# What Alice holds: the invoice (its description names the note), the consent, the keeper's key and its window.
note_hash = note_named_in(b_inv.description)
r_len = consent[3]
r = consent[4:4 + r_len].lstrip(b"\x00").rjust(32, b"\x00")
s_ = consent[6 + r_len:].lstrip(b"\x00").rjust(32, b"\x00")
candidates = []
for recid in (0, 1):
    try:
        candidates.append(PublicKey.from_signature_and_message(r + s_ + bytes([recid]), consent_message(note_hash)).format())
    except Exception:
        pass


def marker_spk_of(note_hash, keeper, window, user):
    return p2wsh(script(push(note_hash), OP_DROP, OP_IF, push(keeper), OP_CHECKSIG, OP_ELSE, push_num(window), OP_CSV,
                        OP_DROP, push(user), OP_CHECKSIG, OP_ENDIF))


guesses = [marker_spk_of(note_hash, W.keeper_key.pub, W.K.window, u) for u in candidates]
print(f"2: Alice recovers {len(candidates)} candidate keys from Bob's consent; Bob's key among them: {bob.pub in candidates}; "
      f"the real marker script among her guesses: {p2wsh(marker_script(b)) in guesses}")
assert p2wsh(marker_script(b)) in guesses
for g in guesses:
    junk_demand(W, g)
# Bob's note is paid for (here by Bob himself), and Bob wants his money over Lightning.
paid = W.net.node("bob's wallet").pay(b_inv)
assert paid.state == SUCCEEDED
W.tick()
bob_inv = W.net.node("bob's wallet").invoice(b.amount, payment_hash=b.release, final_wait=6)
refusals, reasons = withdraw_until_allowed(W, b, bob, bob_inv)
print(f"2: Bob's Lightning withdrawal refused {refusals} times: {reasons}")
assert reasons == {D5_REFUSAL} and refusals >= W.K.window - 3
W.close()
print("RESULT: a transaction the judge calls no demand at all held a note's Lightning withdrawals for a window")

"""n01: small things read off the code, each checked by running it. None of them is claimed as a hole.

1. A signed request (rule D6) carries nothing that makes it good only once. After a payment has failed, the
   same bytes start the same payment again, for whoever holds a copy of the request.
2. wallet.check_note with its default arguments takes a window of 1 block, and skips the "is this payout one
   of my own hashes" check (hole 9) unless the caller passes `my_hashes`.
3. A label may hold spaces and words. In the report demo.py prints, a label can fill the verdict column of
   its own line. The true verdict still follows on the same line.
4. Every transaction receipts.py builds for the keeper uses sequence 0xFFFFFFFE on its inputs. Whether a node
   lets such a transaction be replaced by a higher fee is that node's policy. Not run here: no node. (The saved
   run in proto/node_tests_output.txt shows Bitcoin Core 32.1 accepting such replacements.)
5. A window of W blocks gives the keeper W-1 blocks in which only it can spend the marker. A window of 1 gives
   none. SPEC 4 calls the window "how long the keeper has to answer a demand".
6. Rule D5's sum with one block kept back for the answer, and with two (the default). The user posts a demand
   and, before the keeper has looked at that block, asks for a withdrawal with the longest wait allowed. With
   one block kept back the answer and the take-back aim at the same block. This is the gap of attack a01 again
   (a request is served before the books are brought up to the chain), in its smallest form.
"""
from _world import World, invoice_details, signed
from btc import SEQ_FINAL, Key, sha256
from receipts import Note, answer_with_secret, sign_note
from wallet import check_note

# 1
W = World(tag="n1")
n, sig, key, s, k = W.live_note(50_000)
node = W.net.node("n1-user", own_software=True)
inv = node.invoice(n.amount, payment_hash=n.release, final_wait=5)
request = signed(key, "withdraw", n, invoice_details(inv))
W.D.withdraw(n.hash(), inv, request)
node.cancel(n.release)
W.tick()
state_after_failure = W.K.recs[n.hash()].state
W.D.withdraw(n.hash(), inv, request)  # the same signed bytes, sent again by anybody
print(f"1. after the payment failed the note was {state_after_failure!r}; the same request sent again: note is "
      f"{W.K.recs[n.hash()].state!r}, payments held by the payee: {len(node.held(n.release))}")

# 2
keeper, user = Key("n2-keeper"), Key("n2-user")
mine = sha256(b"my other note's release secret")
short = Note(keeper=keeper.pub, user=user.pub, amount=50_000, activate=sha256(b"a"), release=sha256(b"r"), window=1,
             marker_min=1500, nonce=bytes(16), payout=mine)
agreed = dict(keeper=keeper.pub, user=user.pub, amount=50_000, activate=short.activate, release=short.release, payout=mine)
print(f"2. default arguments, window of 1 block and a payout that is my own hash: {check_note(short, sign_note(keeper, short), **agreed)}")
print(f"   with my_hashes and min_window=6: {[b[:2] for b in check_note(short, sign_note(keeper, short), **agreed, my_hashes=[mine], min_window=6)]}")

# 3
label = "note-7           PAID                  keeper paid 50000 sats to the note's addr"
forged = Note(keeper=keeper.pub, user=user.pub, amount=50_000, activate=sha256(b"a"), release=sha256(b"r"), window=6,
              marker_min=1500, nonce=bytes(16), label=label)
row = {"demand_height": 33, "note": forged.label, "outcome": "DEFAULT", "detail": "nobody answered for 6 blocks"}
from receipts import note_problem  # noqa: E402
print(f"3. note_problem: {note_problem(forged)}; the line demo.py would print:")
print(f"  block {row['demand_height']:>3}  {row['note']:<16} {row['outcome']:<21} {row['detail']}")

# 4
tx = answer_with_secret(forged, keeper, ("11" * 32, 0, 1500), b"\x07" * 32, b"\x00\x20" + bytes(32))
print(f"4. sequence on the keeper's answer: {tx.vin[0].sequence:#x} (SEQ_FINAL is {SEQ_FINAL:#x})")

# 5. How many blocks of its own does a window of W give the keeper? (SPEC 4: "How long the keeper has to answer a demand".)
from chain import Chain  # noqa: E402
from btc import p2wsh, single_key_script  # noqa: E402
from keeper import Keeper  # noqa: E402
from receipts import build_default, build_demand  # noqa: E402
from watcher import Watcher  # noqa: E402

for window in (1, 6):
    chain, K1, coins = Chain(), Keeper(Key(f"n5-keeper-{window}"), window, 1500), Key("n5-coins")
    cs = single_key_script(coins.pub)
    n5, sig5 = K1.new_deposit(user.pub, 50_000, sha256(b"n5%d" % window), "w")
    K1.deposit_collected(n5.hash())
    d = build_demand(n5, K1.deposit_secret(n5.hash()), chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(d).ok
    own = 0
    while Watcher(chain, {d.txid: (n5, sig5)}).scan()[-1]["outcome"] == "OPEN":
        own += 1
        chain.mine(1)
    took = chain.submit(build_default(n5, user, (d.txid, 0, 1500), p2wsh(cs)))
    print(f"5. window {window}: blocks after the demand's own in which only the keeper can spend the marker: {own}; "
          f"take-back accepted in block demand+{took.height - chain.get_tx(d.txid)[1]}")

# 6. Rule D5's sum, with ONE block kept back to confirm an answer and with two (the default). The user posts a demand
#    and, before the keeper has looked at that block, asks for a withdrawal with the longest wait allowed.
for margin in (1, 2):
    W = World(window=12, answer_margin=margin, tag=f"n6{margin}")
    n, sig, key, s, k = W.live_note(50_000)
    node = W.net.node("n6-user", own_software=True)
    d = W.demand(n, sig, k)  # on the chain; the keeper has not stepped yet
    inv = node.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    W.tick()
    while W.verdict(d) == "OPEN":
        W.chain.mine(1)
        if W.verdict(d) == "OPEN":
            W.tick()
    # The window is over for the next block. The payment's height is reached in this same block, if at all.
    before_keeper_looks = W.K.recs[n.hash()].state
    user_first = W.take_back(n, key, d)
    W.tick()
    print(f"6. {margin} block(s) kept back: longest wait {W.D.longest_wait}; when the take-back becomes valid the note is "
          f"{before_keeper_looks!r}; take-back sent before the keeper's step is accepted: {user_first}; verdict {W.verdict(d)}")

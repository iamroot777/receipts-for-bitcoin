"""a04: the owner of an old note can void a new note made from it, for the price of two fees.

A new note made by Keeper.reissue lists `voids = [(old note's address, old amount)]`.
The old note's address is spendable by the OLD note's user alone. So the old
user can pay the old address from her own coins and take the coins straight
back. That output is "an output of at least that many sats to that script":
every note made from the old one is void, by the judge and by the keeper's
own books.

reissue() takes any "user" key per new note, and SPEC 6.4 says reissue is
needed "for partial withdrawals, change, and paying others". If a new note is
made out to someone else (Bob), the old owner (Alice) can destroy Bob's note
after Bob has accepted it. Bob checked everything SPEC section 9 asks. The
keeper, following its books, answers Bob's demand VOID and keeps the money.
"""
from world import Wallet, deposit, post_demand, honest_answer, WINDOW, MARKER_MIN
from btc import Key, TxOut, sha256
from chain import Chain
from keeper import Keeper, LIVE
from receipts import VOID, spend_payout
from wallet import check_note
from watcher import Watcher

chain = Chain()
kkey = Key("a04-keeper")
K = Keeper(kkey, WINDOW, MARKER_MIN)
kw = Wallet(chain, kkey, 4)
aw = Wallet(chain, Key("a04-alice-coins"), 6)
bw = Wallet(chain, Key("a04-bob-coins"), 2)
alice_note_key, bob_note_key = Key("a04-alice/1"), Key("a04-bob/1")
r_old, r_bob = sha256(b"a04 alice release"), sha256(b"a04 bob release")

P, sigP, kP = deposit(chain, K, kkey, kw, aw, alice_note_key.pub, 100_000, sha256(r_old), "alice")
[(C, sigC)] = K.reissue(P.hash(), [{"user": bob_note_key.pub, "amount": 100_000, "release": sha256(r_bob),
                                    "label": "for bob"}])
bad = check_note(C, sigC, keeper=kkey.pub, user=bob_note_key.pub, amount=100_000, activate=P.release,
                 release=sha256(r_bob), voids=[(P.pay_spk(), P.amount)], min_window=WINDOW)
print(f"Bob checks his new note with wallet.check_note: {bad or 'all rules pass'}")
K.learn(r_old)  # Alice opens her old release secret; Bob's note is live. Alice gives Bob r_old so he can demand.
print(f"keeper's books: Alice's old note {K.recs[P.hash()].state}, Bob's note {K.recs[C.hash()].state}")
assert K.recs[C.hash()].state == LIVE

alice_before = sum(c[2] for c in aw.coins)
pay = aw.send([TxOut(P.amount, P.pay_spk())])
back = spend_payout(P, alice_note_key, (pay.txid, 0, P.amount), aw.spk)
assert chain.submit(back).ok
aw.add((back.txid, 0, back.vout[0].value))
print(f"Alice pays her OLD note's address {P.amount} sats and takes them straight back. "
      f"Cost to Alice: {alice_before - sum(c[2] for c in aw.coins)} sats in fees")

marker, d = post_demand(chain, bw, C, r_old)
plan, ans = honest_answer(chain, K, kkey, kw, C, marker, r_old)
print(f"Bob demands his note. Keeper's books plan: {plan[0]} -> Alice's round trip")
row = [r for r in Watcher(chain, {d.txid: (C, sigC)}).scan() if r["demand_txid"] == d.txid][0]
print(f"watcher: {row['outcome']}: {row['detail']}")
assert row["outcome"] == VOID
print("RESULT: Bob was never paid and never released anything. The keeper paid nothing and holds a VOID verdict.")

"""a05: a pay note ends on the payee's preimage, whatever the keeper paid the payee.

SPEC 6.5: the keeper "pays the invoice and thereby learns the secret that ends
that note." Nothing ties the payment's amount to the note's amount: U4 checks
only the hash, K6 (pay_guard) takes no amount, and the judge accepts the
preimage alone. If the payee's invoice does not fix an amount (BOLT 11 allows
invoices without one), the keeper can pay 1,000 sats against a 30,000-sat
note, learn the preimage, and answer the user's demand SETTLED.

Run on the demo's stand-in for Lightning (a hash-locked coin the payee claims
by opening the preimage). Whether the payee's real node would release the
preimage for less is a Lightning question: argued, not run.
"""
from world import Wallet, deposit, post_demand, honest_answer, lightning_pay, WINDOW, MARKER_MIN, read_secret
from btc import Key, p2wsh, sha256, single_key_script
from chain import Chain
from keeper import Keeper
from receipts import SETTLED, htlc_claim
from wallet import check_note
from watcher import Watcher

chain = Chain()
kkey = Key("a05-keeper")
K = Keeper(kkey, WINDOW, MARKER_MIN)
kw = Wallet(chain, kkey, 4)
aw = Wallet(chain, Key("a05-alice-coins"), 6)
bob = Key("a05-bob")
u1, u2, u3 = Key("a05-alice/1"), Key("a05-alice/2"), Key("a05-alice/3")
r_old, r_pay, r_chg = sha256(b"a05 old"), sha256(b"a05 pay"), sha256(b"a05 chg")
p_bob = sha256(b"a05 bob invoice preimage")

P, sigP, kP = deposit(chain, K, kkey, kw, aw, u1.pub, 100_000, sha256(r_old), "old")
(C, sigC), (Ch, sigCh) = K.reissue(P.hash(), [
    {"user": u2.pub, "amount": 30_000, "release": sha256(r_pay), "payout": sha256(p_bob), "label": "pay bob"},
    {"user": u3.pub, "amount": 70_000, "release": sha256(r_chg), "label": "change"}])
print("wallet.check_note on the pay note:",
      check_note(C, sigC, keeper=kkey.pub, user=u2.pub, amount=30_000, activate=P.release, release=sha256(r_pay),
                 payout=sha256(p_bob), voids=[(P.pay_spk(), P.amount)], min_window=WINDOW) or "passes")
K.learn(r_old)
h = K.begin_payment(C.hash())
coin, hs = lightning_pay(chain, K, kkey, kw, h, bob, 1_000)   # pay_guard approves; the amount is not its business
tx = htlc_claim(hs, bob, coin, p_bob, p2wsh(single_key_script(bob.pub)))
assert chain.submit(tx).ok
K.learn(read_secret(chain, coin))
print(f"keeper pays Bob {coin[2]} sats against a {C.amount}-sat pay note; Bob's side opens the preimage")
marker, d = post_demand(chain, aw, C, r_old)
plan, ans = honest_answer(chain, K, kkey, kw, C, marker, r_old)
row = [x for x in Watcher(chain, {d.txid: (C, sigC)}).scan() if x["demand_txid"] == d.txid][0]
print(f"Alice demands the pay note: {row['outcome']}: {row['detail']}")
assert row["outcome"] == SETTLED
print(f"RESULT: {C.amount - coin[2]} sats of Alice's note are gone, and the keeper holds a SETTLED verdict.")

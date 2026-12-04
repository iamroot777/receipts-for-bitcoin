"""a06: a NaN amount in a reissue request switches off K3 (and K10).

Keeper.reissue checks
    sum(s["amount"] for s in specs) > p.amount      (K3)
    any(s["amount"] < self.min_note for s in specs)  (K10)
Every comparison with NaN is False, and a sum containing NaN is NaN. So one
spec with amount NaN lets any other spec carry any amount.

NaN is what a keeper's own software gets if it parses the user's request with
Python's json module: json.loads accepts the bare token NaN by default.
No chain is needed: this is the keeper's books alone, then the judge.
"""
import json

from world import WINDOW, MARKER_MIN
from btc import Key, TxIn, TxOut, Tx, sha256, p2wsh, single_key_script
from keeper import Keeper, LIVE
from receipts import PAID, TRUE, judge_spend, marker_script
from wallet import check_note


class NoChain:
    def outputs_to(self, spk):
        return []

    def get_tx(self, txid):
        return None


K = Keeper(Key("a06-keeper"), WINDOW, MARKER_MIN)
took_in = paid_out = 0
u = Key("a06-user/1")
r_old = sha256(b"a06 old release")
P, _ = K.new_deposit(u.pub, 100_000, sha256(r_old), "deposit")
K.deposit_collected(P.hash())
took_in += P.amount
print(f"deposit of {P.amount} sats, note live")

request = ('[{"user": "%s", "amount": NaN, "release": "%s"},'
           ' {"user": "%s", "amount": 1000000000000, "release": "%s"}]'
           % (Key("a06-user/2").pub.hex(), sha256(b"a06 r2").hex(), Key("a06-user/3").pub.hex(), sha256(b"a06 r3").hex()))
specs = [{"user": bytes.fromhex(s["user"]), "amount": s["amount"], "release": bytes.fromhex(s["release"])}
         for s in json.loads(request)]
print(f"request as parsed by json.loads: amounts {[s['amount'] for s in specs]}")
kids = K.reissue(P.hash(), specs)
big, big_sig = kids[1]
print(f"reissue accepted: new notes of {[c.amount for c, _ in kids]} sats from a {P.amount}-sat note")
print("user's wallet check on the big note:",
      check_note(big, big_sig, keeper=K.key.pub, user=Key("a06-user/3").pub, amount=10**12, activate=P.release,
                 release=sha256(b"a06 r3"), voids=[(P.pay_spk(), P.amount)], min_window=WINDOW) or "passes")

K.learn(r_old)  # the user opens the old release secret; the new notes wake
assert K.recs[big.hash()].state == LIVE
h = K.begin_withdrawal(big.hash())
owner = K.pay_guard(h)
paid_out += big.amount  # the keeper's software pays the invoice that pay_guard approved
print(f"begin_withdrawal + pay_guard approve paying {big.amount} sats for note {owner.hex()[:12]}...")
print(f"books: took in {took_in}, paid out {paid_out}")
assert paid_out > took_in

# And on the chain: a demand on the big note is planned as "pay", and the judge accepts that payment.
K2 = Keeper(Key("a06-keeper"), WINDOW, MARKER_MIN)
P2, _ = K2.new_deposit(u.pub, 100_000, sha256(b"a06 old2"), "d2")
K2.deposit_collected(P2.hash())
kids2 = K2.reissue(P2.hash(), [{**specs[0], "release": sha256(b"x1")}, {**specs[1], "release": sha256(b"x2")}])
B2 = kids2[1][0]
print(f"demand on the big note: plan_answer says {K2.plan_answer(B2.hash(), b'a06 old2', NoChain())}")
spend = Tx(vin=[TxIn("cc" * 32, 0)], vout=[TxOut(B2.amount, B2.pay_spk())])
spend.vin[0].witness = [b"sig", TRUE, marker_script(B2)]
print(f"judge on a payment of {B2.amount} to its address: {judge_spend(B2, spend, 0, None)[0]}")
print("RESULT: K3 is bypassed; the books approve paying 10,000,000 times the deposit.")

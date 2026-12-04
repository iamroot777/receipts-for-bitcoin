"""a17: attacks that were tried and held. Each line prints what happened."""
import json

from world import Wallet, deposit, post_demand, honest_answer, WINDOW, MARKER_MIN
from btc import Key, Tx, TxIn, TxOut, sha256, sign_input
from chain import Chain
from keeper import Keeper, Refused, LIVE
from receipts import (BAD_ANSWER, FEE, SETTLED, TRUE, Note, evidence_secret, judge_spend, marker_script,
                      pay_note, answer_with_ref)
from watcher import Watcher


class NoChain:
    def outputs_to(self, spk):
        return []

    def get_tx(self, txid):
        return None


chain = Chain()
kkey = Key("a17-keeper")
K = Keeper(kkey, WINDOW, MARKER_MIN)
kw = Wallet(chain, kkey, 6)
aw = Wallet(chain, Key("a17-alice-coins"), 10)

# 1. keeper's marker spend with an extra witness item, hoping the judge says INVALID
r1 = sha256(b"a17 r1")
n1, s1, k1 = deposit(chain, K, kkey, kw, aw, Key("a17-u1").pub, 100_000, sha256(r1), "n1")
m, d = post_demand(chain, aw, n1, k1)
txid, vout, value = m
tx = Tx(vin=[TxIn(txid, vout)], vout=[TxOut(value - FEE, kw.spk)])
ms = marker_script(n1)
tx.vin[0].witness = [b"\x01", sign_input(kkey, tx, 0, ms, value), TRUE, ms]
print(f"1. keeper spend with 4 witness items: {chain.submit(tx)}")

# 2. one answer spending two markers, with a secret for only one of the notes
K.learn(r1)
n2, s2, k2 = deposit(chain, K, kkey, kw, aw, Key("a17-u2").pub, 100_000, sha256(b"a17 r2"), "n2")
m2, d2 = post_demand(chain, aw, n2, k2)
both = Tx(vin=[TxIn(m[0], m[1]), TxIn(m2[0], m2[1])],
          vout=[TxOut(m[2] + m2[2] - FEE, kw.spk), evidence_secret(r1)])
for i, (n, mk) in enumerate([(n1, m), (n2, m2)]):
    both.vin[i].witness = [sign_input(kkey, both, i, marker_script(n), mk[2]), TRUE, marker_script(n)]
print(f"2. one answer for two notes: {chain.submit(both)}")
rows = {r["note"]: r["outcome"] for r in Watcher(chain, {d.txid: (n1, s1), d2.txid: (n2, s2)}).scan()}
print(f"   verdicts: n1 {rows['n1']}, n2 {rows['n2']} (the secret only counts for its own note)")
assert rows == {"n1": SETTLED, "n2": BAD_ANSWER}

# 3. other encodings of a signed note
raw = n1.encode()
for what, alt in [("uppercase hex", raw.replace(n1.user.hex().encode(), n1.user.hex().upper().encode())),
                  ("duplicate key", raw[:-1] + b',"amount_sats":100000}'),
                  ("float amount", raw.replace(b'"amount_sats":100000', b'"amount_sats":1e5'))]:
    try:
        Note.decode(alt)
        print(f"3. {what}: ACCEPTED")
    except ValueError as e:
        print(f"3. {what}: refused ({e})")

# 4. K3 with negative and infinite amounts
Kb = Keeper(Key("a17-books"), WINDOW, MARKER_MIN)
P, _ = Kb.new_deposit(Key("a17-u3").pub, 100_000, sha256(b"a17 p"), "p")
Kb.deposit_collected(P.hash())
for amounts in ([200_000, -100_000], [float("inf"), float("-inf")], [float("inf")], [10**12, float("-inf")]):
    try:
        Kb.reissue(P.hash(), [{"user": Key("a17-c").pub, "amount": a, "release": sha256(b"%d%r" % (i, a))}
                              for i, a in enumerate(amounts)])
        print(f"4. reissue {amounts}: ACCEPTED")
    except Refused as e:
        print(f"4. reissue {amounts}: refused ({e})")

# 5. demands on an old note and the note made from it, handled in either order: one payment
for order in ("parent first", "child first"):
    Kc = Keeper(Key("a17-race"), WINDOW, MARKER_MIN)
    r_old = b"\x11" * 32
    P, _ = Kc.new_deposit(Key("a17-u4").pub, 100_000, sha256(r_old), "p")
    Kc.deposit_collected(P.hash())
    [(C, _)] = Kc.reissue(P.hash(), [{"user": Key("a17-u5").pub, "amount": 100_000, "release": sha256(b"c")}])
    plans = {}
    seq = [("P", P, Kc.deposit_secret(P.hash())), ("C", C, r_old)]
    for name, n, sec in (seq if order == "parent first" else seq[::-1]):
        plans[name] = Kc.plan_answer(n.hash(), sec, NoChain())[0]
    pays = sum(1 for v in plans.values() if v == "pay")
    print(f"5. {order}: plans {plans}, payments {pays}")
    assert pays == 1

# 6. pointer to a payment confirmed after the answer: the judge refuses it, and the books would have waited
n6, s6, k6 = deposit(chain, K, kkey, kw, aw, Key("a17-u6").pub, 100_000, sha256(b"a17 r6"), "n6")
m6, d6 = post_demand(chain, aw, n6, k6)
p6 = pay_note(n6, kw.pop(), kkey, kw.script, kw.spk)
early = answer_with_ref(n6, kkey, m6, p6.txid, 0, kw.spk)
assert chain.submit(early).ok and chain.submit(p6).ok
row6 = [r for r in Watcher(chain, {d6.txid: (n6, s6)}).scan() if r["demand_txid"] == d6.txid][0]
print(f"6. pointer to a payment confirmed after the answer: {row6['outcome']} "
      f"(correct: the payment did not exist yet; an honest keeper's books say 'wait' until it confirms)")
assert row6["outcome"] == BAD_ANSWER

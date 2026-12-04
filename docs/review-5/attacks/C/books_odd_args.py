"""Class 3. A keeper's own software calls the books with arguments nobody expected: wrong types, huge or negative numbers, hashes of
the wrong length, hashes of other notes, secrets of other notes, calls in odd order. For every call that raises something other than
Refused we compare a full snapshot of the books before and after (a half-done change is the danger), and audit after every call."""
from common import *
import copy, random, collections
from keeper import Keeper
rng = random.Random(31337)
bad_exc = collections.Counter(); partial = []; audit_bad = []; calls = 0
JUNK = [None, 0, -1, 1, 2**64, True, "x", b"", b"\x00" * 31, b"\x00" * 33, [], [1], {}, 1.5]
for run in range(600):
    kk = Key(f"odd-{run}"); K = Keeper(kk, 12, 1500)
    users = [Key(f"ou{i}") for i in range(4)]
    hs, sec = [], []                       # note hashes; secrets that exist in the world
    def fresh(): s = sha256(b"s%d-%d" % (run, len(sec))); sec.append(s); return s
    def pick_hash(): return rng.choice(hs) if hs and rng.random() < 0.8 else rng.choice(JUNK)
    def pick_secret(): return rng.choice(sec) if sec and rng.random() < 0.8 else rng.choice(JUNK)
    def snapshot(): return copy.deepcopy({k: v for k, v in K.__dict__.items() if k != "key"})
    for step in range(60):
        op = rng.choice(["dep", "coll", "reissue", "learn", "bw", "bp", "poi", "guard", "pf", "bocp", "rocp", "ocpa", "plan"])
        before = snapshot()
        try:
            calls += 1
            if op == "dep":
                s = fresh(); n, _ = K.new_deposit(rng.choice(users).pub if rng.random() < .9 else rng.choice(JUNK), rng.choice([1000, 5000, 100000, -5, 2**70, 1.0, True]), sha256(s) if rng.random() < .9 else rng.choice(JUNK)); hs.append(n.hash())
            elif op == "coll": K.deposit_collected(pick_hash())
            elif op == "reissue":
                specs = [dict(user=rng.choice(users).pub, amount=rng.choice([1000, 2000, 50000, -1, 2**70, True, 1.5, None]), release=sha256(fresh()),
                              payout=rng.choice([None, None, sha256(fresh()), rng.choice(sec) if sec else None, b"", [1], rng.choice(hs) if hs else None])) for _ in range(rng.randint(0, 3))]
                if rng.random() < .1: specs = rng.choice(JUNK)
                out = K.reissue(pick_hash(), specs)
                hs.extend(n.hash() for n, _ in out)
            elif op == "learn": K.learn(pick_secret())
            elif op == "bw": K.begin_withdrawal(pick_hash())
            elif op == "bp": K.begin_payment(pick_hash())
            elif op == "poi": K.pay_own_invoice(pick_hash())
            elif op == "guard": K.pay_guard(pick_secret())
            elif op == "pf": K.payment_failed(pick_hash())
            elif op == "bocp": K.begin_on_chain_payout(pick_hash())
            elif op == "rocp": K.record_on_chain_payment(pick_hash(), rng.choice(["aa" * 32, "", None]), rng.choice([0, 1, 255, 256, -1, None, 2**40]))
            elif op == "ocpa": K.on_chain_payout_abandoned(pick_hash())
            elif op == "plan":
                class C:  # a chain with nothing on it
                    height = 50
                    def outputs_to(self, spk): return []
                    def get_tx(self, t): return None
                from btc import Tx, TxIn, TxOut
                K.plan_answer(pick_hash(), pick_secret(), C(), Tx(vin=[TxIn("11" * 32, 0)], vout=[TxOut(1, b"")]), rng.choice([0, 3, -1]))
        except Refused:
            pass
        except Exception as e:
            bad_exc[(op, type(e).__name__)] += 1
            after = snapshot()
            if after != before: partial.append((op, type(e).__name__, str(e)[:60]))
        a = K.audit()
        if a: audit_bad.append((op, a[0][:100])); break
print("calls:", calls)
print("non-Refused exceptions by (call, type):", dict(bad_exc))
print("of those, calls that changed the books before raising:", len(partial), partial[:4])
print("runs where the books failed their own audit:", len(audit_bad), audit_bad[:3])

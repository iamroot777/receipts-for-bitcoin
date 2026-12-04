"""a02: a payout batched at output index 256 or above cannot be pointed at.

SPEC 6.3: "Keeper pays the note's address with an ordinary output, alone or
batched." SPEC 7.2: a pointer is `txid(32) vout(1)`, and receipts.evidence_ref
refuses vout > 255. A keeper that pays many withdrawals in one transaction
(normal for an exchange) and puts a note at output 256+ has paid, its books
know it (record_on_chain_payment), plan_answer tells it to point there, and it
cannot. Its options: default, or pay a second time.

Part 2 does the same for `voids`: the old note was paid at a high index, and a
demand on a note made from it cannot be answered VOID.
"""
from world import Wallet, deposit, post_demand, WINDOW, MARKER_MIN
from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256, sign_input, single_key_script
from chain import Chain
from keeper import Keeper
from receipts import (FEE, BAD_ANSWER, DEFAULT, answer_with_nothing, answer_with_ref, build_default,
                      evidence_ref, judge_spend)
from watcher import Watcher
from proof import build_default_proof, verify_default_proof

chain = Chain()
kkey = Key("a02-keeper")
K = Keeper(kkey, WINDOW, MARKER_MIN)
kw = Wallet(chain, kkey, 6, value=10_000_000)
aw = Wallet(chain, Key("a02-alice-coins"), 8)
others = p2wsh(single_key_script(Key("a02-other-customers").pub))


def batched_payout(pay_spk, amount, index):
    """One transaction paying `index` other withdrawals first, then this note at output `index`."""
    txid, vout, value = kw.pop()
    outs = [TxOut(1_000, others) for _ in range(index)] + [TxOut(amount, pay_spk)]
    change = value - sum(o.value for o in outs) - FEE
    tx = Tx(vin=[TxIn(txid, vout)], vout=outs + [TxOut(change, kw.spk)])
    tx.vin[0].witness = [sign_input(kkey, tx, 0, kw.script, value), kw.script]
    res = chain.submit(tx)
    assert res.ok, res
    kw.add((tx.txid, len(outs), change))
    return tx


# ---- part 1: the note itself was paid at output 299
u = Key("a02-alice/1")
N, sigN, kN = deposit(chain, K, kkey, kw, aw, u.pub, 100_000, sha256(b"a02 rel 1"), "batched")
K.begin_on_chain_payout(N.hash())
tx = batched_payout(N.pay_spk(), N.amount, 299)
K.record_on_chain_payment(N.hash(), tx.txid, 299)
print(f"keeper paid the note {N.amount} sats at output 299 of a {len(tx.vout)}-output batch (confirmed)")

marker, d = post_demand(chain, aw, N, kN)
plan = K.plan_answer(N.hash(), kN, chain)
print(f"plan_answer: {plan[0]} {plan[1][:16]}... vout={plan[2]}")
try:
    answer_with_ref(N, kkey, marker, plan[1], plan[2], kw.spk)
except ValueError as e:
    print(f"answer_with_ref refuses: {e}")
# The pointer cannot carry 299. Truncating it points at another output:
fake = answer_with_ref(N, kkey, marker, plan[1], plan[2] & 0xFF, kw.spk)
look = lambda t, v: (lambda g: None if g is None else (g[0].vout[v].value, g[0].vout[v].spk))(chain.get_tx(t))
print(f"pointer truncated to vout {plan[2] & 0xFF}: judge says {judge_spend(N, fake, 0, look)[0]}")
# The keeper stays silent (it believes it has paid); the window passes.
chain.mine(WINDOW - 1)
assert chain.submit(build_default(N, u, marker, aw.spk)).ok
row = [r for r in Watcher(chain, {d.txid: (N, sigN)}).scan() if r["demand_txid"] == d.txid][0]
print(f"watcher: {row['outcome']}: {row['detail']}")
ok, why = verify_default_proof(build_default_proof(chain, N, sigN, d.txid), chain.merkle_root)
print(f"default proof verifies: {ok}")
assert row["outcome"] == DEFAULT and ok

# ---- part 2: the OLD note was paid at output 256; a note made from it is demanded
u2, u3 = Key("a02-alice/2"), Key("a02-alice/3")
r_old = sha256(b"a02 rel old")
P, sigP, kP = deposit(chain, K, kkey, kw, aw, u2.pub, 100_000, sha256(r_old), "old")
[(C, sigC)] = K.reissue(P.hash(), [{"user": u3.pub, "amount": 100_000, "release": sha256(b"a02 rel new")}])
K.begin_on_chain_payout(P.hash())  # the user withdrew the old note on the chain instead (rule K8)
tx = batched_payout(P.pay_spk(), P.amount, 256)
K.record_on_chain_payment(P.hash(), tx.txid, 256)
marker, d = post_demand(chain, aw, C, r_old)  # the user opens the old secret and demands the new note
plan = K.plan_answer(C.hash(), r_old, chain)
print(f"demand on the new note: plan_answer says {plan[0]} vout={plan[2]} (the old note's payout)")
try:
    evidence_ref(plan[1], plan[2])
except ValueError as e:
    print(f"cannot encode VOID evidence: {e}")
print("RESULT: the keeper paid once and has no answer the judge accepts. Default, or pay again.")

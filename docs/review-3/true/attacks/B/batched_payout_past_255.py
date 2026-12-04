"""A keeper pays a note on the chain in a batch, at output 300, and tells its books.

Rule K7 says a payment above output 255 does not count, because no pointer can name it.
SPEC 6.3 says a keeper's batched payout must be among the first 256 outputs.
The question: if the keeper's own software breaks 6.3, do the books (which can see the
output number they are given) refuse, or do they record a payout they will never be
able to show?

Played: a keeper's own software that calls record_on_chain_payment with vout=300.
Then the user demands. The note was paid in full; the user can move the money.

    cd attacks && python3 batched_payout_past_255.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))

from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256, sign_input, single_key_script  # noqa: E402
from chain import Chain  # noqa: E402
from keeper import Keeper, Refused  # noqa: E402
from receipts import (FEE, answer_with_ref, build_default, build_demand, sign_note, spend_payout)  # noqa: E402
from watcher import Watcher  # noqa: E402

WINDOW = 6


def batch_payout(chain, coin, key, ks, pay_spk, amount, at):
    """One transaction paying `at` other withdrawals first, then this note at output number `at`."""
    others = p2wsh(single_key_script(Key("someone else's withdrawal").pub))
    outs = [TxOut(1000, others) for _ in range(at)] + [TxOut(amount, pay_spk)]
    outs.append(TxOut(coin[2] - amount - 1000 * at - FEE, p2wsh(ks)))
    tx = Tx(vin=[TxIn(coin[0], coin[1])], vout=outs)
    tx.vin[0].witness = [sign_input(key, tx, 0, ks, coin[2]), ks]
    return tx


def keeper_acts(K, chain, n, tag, demand, keeper_key, ks):
    """The keeper asks its books at every block of the window and does what they plan. Returns the plans seen."""
    plans = []
    start = chain.height
    while chain.height < start + WINDOW - 1:
        plan = K.plan_answer(n.hash(), tag, chain, demand)
        plans.append(plan[0])
        if plan[0] == "ref":
            assert chain.submit(answer_with_ref(n, keeper_key, (demand.txid, 0, 1500), plan[1], plan[2], p2wsh(ks))).ok
            break
        assert plan[0] == "wait", plan
        chain.mine(1)
    return sorted(set(plans))


def run(vout_of_payment):
    chain = Chain()
    keeper_key = Key("batch-keeper")
    K = Keeper(keeper_key, WINDOW, 1500)
    ks = single_key_script(keeper_key.pub)
    purse = Key("batch-purse")
    ps = single_key_script(purse.pub)
    out = {}

    # --- A: a plain deposit note, paid on the chain in a batch
    user = Key("batch-user")
    n, sig = K.new_deposit(user.pub, 50_000, sha256(b"\x61" * 32), "batched")
    K.deposit_collected(n.hash())
    k = K.deposit_secret(n.hash())
    K.begin_on_chain_payout(n.hash())
    pay = batch_payout(chain, chain.faucet(p2wsh(ks), 2_000_000), keeper_key, ks, n.pay_spk(), n.amount, vout_of_payment)
    assert chain.submit(pay).ok
    try:
        K.record_on_chain_payment(n.hash(), pay.txid, vout_of_payment)
        out["recorded"] = "accepted"
    except Refused as e:
        out["recorded"] = f"refused: {e}"
    out["audit_after_record"] = K.audit()
    # the user really holds the money: it can move it after one block
    chain.mine(1)
    out["user_moves_payout"] = chain.submit(spend_payout(n, user, (pay.txid, vout_of_payment, n.amount), p2wsh(ps))).ok

    demand = build_demand(n, k, chain.faucet(p2wsh(ps), 100_000), purse, ps, p2wsh(ps))
    assert chain.submit(demand).ok
    out["plans_A"] = keeper_acts(K, chain, n, k, demand, keeper_key, ks)
    chain.mine(WINDOW)
    out["takeback_A"] = chain.submit(build_default(n, user, (demand.txid, 0, 1500), p2wsh(ps))).ok
    row = [r for r in Watcher(chain, {demand.txid: (n, sig)}).scan() if r["demand_txid"] == demand.txid][0]
    out["verdict_A"] = (row["outcome"], row["detail"])

    # --- B: a note turned into a new one; the old note paid on the chain in a batch; the new one demanded
    user2 = Key("batch-user-2")
    old_secret = b"\x62" * 32
    p, psig = K.new_deposit(user2.pub, 80_000, sha256(old_secret), "old")
    K.deposit_collected(p.hash())
    [(c, csig)] = K.reissue(p.hash(), [{"user": user2.pub, "amount": 80_000, "release": sha256(b"\x63" * 32)}])
    K.begin_on_chain_payout(p.hash())  # the user asked for the old note on the chain: the new one is void (K8)
    pay2 = batch_payout(chain, chain.faucet(p2wsh(ks), 2_000_000), keeper_key, ks, p.pay_spk(), p.amount, vout_of_payment)
    assert chain.submit(pay2).ok
    K.record_on_chain_payment(p.hash(), pay2.txid, vout_of_payment)
    d2 = build_demand(c, old_secret, chain.faucet(p2wsh(ps), 100_000), purse, ps, p2wsh(ps))  # opens the old secret
    assert chain.submit(d2).ok
    out["plans_B"] = keeper_acts(K, chain, c, old_secret, d2, keeper_key, ks)
    chain.mine(WINDOW)
    out["takeback_B"] = chain.submit(build_default(c, user2, (d2.txid, 0, 1500), p2wsh(ps))).ok
    row = [r for r in Watcher(chain, {d2.txid: (c, csig)}).scan() if r["demand_txid"] == d2.txid][0]
    out["verdict_B"] = row["outcome"]
    out["audit_end"] = K.audit()
    chain.engine.p.stdin.close()
    return out


if __name__ == "__main__":
    for v in (0, 300):
        r = run(v)
        print(f"--- keeper's on-chain payout at output {v}")
        print(f"  record_on_chain_payment(..., vout={v}): {r['recorded']}; audit: {r['audit_after_record']}")
        print(f"  the user can move the payout: {r['user_moves_payout']}")
        print(f"  A, the paid note demanded: plans over the window {r['plans_A']}; take-back accepted: {r['takeback_A']}")
        print(f"  A verdict: {r['verdict_A'][0]} -- {r['verdict_A'][1]}")
        print(f"  B, the new note demanded after the old was paid: plans {r['plans_B']}; take-back accepted: {r['takeback_B']}")
        print(f"  B verdict: {r['verdict_B']}; audit at the end: {r['audit_end']}")

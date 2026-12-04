"""reorg_double_pay.py: the keeper's own software tells the books a payout can never confirm, and it can.

Driver._look_at_sent resends a transaction of the keeper's that a reorg took out of the chain. If the
chain will not take it at that moment, the driver tells the books the payout "can no longer confirm"
(on_chain_payout_abandoned), and the note is owed again. A paying answer spends the demand's marker.
If the reorg took the demand out too, the answer cannot go in at that moment. But the demand is the
user's transaction, its coin is older than the reorg, and the user can send it again whenever she likes.
The keeper's signed answer is public. Both go back in, and the keeper has paid.

Variant A, the code as it is: in between, the user withdraws the same note over Lightning.
Variant B, the proposal: in between, the user pays Bob's invoice from the note; the keeper opens k.
Either way the keeper pays the same value twice. The keeper followed every rule, and so did its software.
"""
from proposal import (DEAD, LIVE, ON_CHAIN, World, invoice_details, sha256, signed, transfer_setup)


def reorg_away_demand_and_answer(W, note, sig, tag):
    """The user demands with a coin older than the reorg; the keeper pays in its answer; a reorg takes both out."""
    coin = W.purse_coin()  # Alice's own coin, confirmed before everything that follows
    h0 = W.chain.height
    dtx = W.demand_tx(note, tag, coin)
    assert W.chain.submit(dtx).ok
    W.bulletin[dtx.txid] = (note, sig)
    W.tick()
    assert W.verdict(dtx) == "PAID" and W.K.recs[note.hash()].state == ON_CHAIN
    answer = W.chain.spender(dtx.txid, 0)[0]
    W.chain.rewind(h0)  # a miner's reorg of two blocks: the demand and the answer are gone
    W.blocks(1)
    assert W.K.recs[note.hash()].state in (LIVE, "reissued"), W.K.recs[note.hash()].state  # owed again, say the books
    assert any("can no longer confirm" in line for line in W.D.log)
    return dtx, answer


def variant_a():
    W = World(tag="ra")
    n, sig, key, s, k = W.live_note(50_000, "alice")
    dtx, answer = reorg_away_demand_and_answer(W, n, sig, k)
    # The note is owed again, says the software. Alice withdraws it over Lightning.
    inv = W.net.node("alice-wallet").invoice(n.amount, secret=s)
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    assert W.K.recs[n.hash()].state == DEAD and W.net.node("alice-wallet").settled[n.release] == n.amount
    # Then she sends her demand again, and the keeper's own answer after it.
    assert W.chain.submit(dtx).ok and W.chain.submit(answer).ok
    W.tick()
    over_ln = W.net.node("alice-wallet").settled[n.release]
    print(f"A (as built): note of {n.amount}: paid over Lightning {over_ln}, and on the chain {W.paid_to(n)}; "
          f"verdict on the old demand: {W.verdict(dtx)}; audit {W.K.audit()}")
    W.close()
    return over_ln + W.paid_to(n) - n.amount


def variant_b():
    W = World(tag="rb")
    t = transfer_setup(W)
    W.D.tell(t["a_rel"])  # step 3: Alice opens her old note's secret; the pay note wakes
    p, d = t["p_note"], t["d_note"]
    dtx, answer = reorg_away_demand_and_answer(W, p, t["p_sig"], t["a_rel"])
    # The pay note is live again, say the books. Every condition of the proposal holds. Alice asks for the transfer.
    k = W.D.pay(p.hash(), t["inv"], signed(t["a_key"], "pay", p, invoice_details(t["inv"])))
    assert W.K.recs[p.hash()].state == DEAD and W.K.recs[d.hash()].state == LIVE
    # Alice sends her demand again, and the keeper's signed answer after it.
    assert W.chain.submit(dtx).ok and W.chain.submit(answer).ok
    W.tick()
    # Bob, who holds his note, its signature and k, demands.
    bd = W.demand(d, t["d_sig"], k)
    W.tick()
    print(f"B (proposal): pay note of {p.amount}: paid to its address {W.paid_to(p)} (verdict {W.verdict(dtx)}); "
          f"Bob's note of {d.amount}: paid {W.paid_to(d)} (verdict {W.verdict(bd)}); audit {W.K.audit()}")
    W.close()
    return W.paid_to(p) + W.paid_to(d) - p.amount


def variant_c():
    """The row of the proposal's own table: "Alice demands her old note on the chain where step 3 has her
    open its secret | The keeper pays her on the chain. Her pay note is void and never wakes. k stays shut."
    """
    W = World(tag="rc")
    t = transfer_setup(W)
    a, p, c, d = t["a_note"], t["p_note"], t["c_note"], t["d_note"]
    dtx, answer = reorg_away_demand_and_answer(W, a, t["a_sig"], t["a_k"])  # Alice's old note, paid, then reorged out
    from keeper import REISSUED
    assert W.K.recs[a.hash()].state == REISSUED
    W.D.tell(t["a_rel"])  # now she opens her old secret after all: pay note and change wake
    k = W.D.pay(p.hash(), t["inv"], signed(t["a_key"], "pay", p, invoice_details(t["inv"])))
    assert W.chain.submit(dtx).ok and W.chain.submit(answer).ok
    W.tick()
    bd = W.demand(d, t["d_sig"], k)
    cd = W.demand(c, t["c_sig"], t["a_rel"])
    W.tick()
    total = W.paid_to(a) + W.paid_to(d) + W.paid_to(c)
    print(f"C (proposal's own row): old note paid on the chain {W.paid_to(a)} (verdict {W.verdict(dtx)}); Bob paid "
          f"{W.paid_to(d)} ({W.verdict(bd)}); change paid {W.paid_to(c)} ({W.verdict(cd)}); in all {total} for "
          f"{a.amount} taken in; audit {W.K.audit()}")
    W.close()
    return total - a.amount


def variant_d():
    """No reorg and no miner. The node takes the paying answer, and the reply to the keeper's software is lost.

    node_chain.broadcast catches only RpcError. A timeout of the HTTP call, or a failure of the `mine`
    that node_chain.submit does after a good broadcast, comes out of chain.submit as an exception.
    Driver._answer then calls on_chain_payout_abandoned for any exception (rule D8), although the
    transaction is in the node and will confirm. Here the model's submit accepts the answer, then raises.
    """
    W = World(tag="rd")
    t = transfer_setup(W)
    W.D.tell(t["a_rel"])
    p, d = t["p_note"], t["d_note"]
    real_submit, lost = W.chain.submit, []

    def submit_reply_lost(tx):
        res = real_submit(tx)
        if res.ok and not lost and any(o.spk == p.pay_spk() for o in tx.vout):
            lost.append(tx)
            raise TimeoutError("the node took it; the reply did not arrive")
        return res

    W.chain.submit = submit_reply_lost
    dtx = W.demand(p, t["p_sig"], t["a_rel"])
    W.tick()
    W.chain.submit = real_submit
    assert lost and W.K.recs[p.hash()].state == LIVE, W.K.recs[p.hash()].state
    W.blocks(1)
    k = W.D.pay(p.hash(), t["inv"], signed(t["a_key"], "pay", p, invoice_details(t["inv"])))
    bd = W.demand(d, t["d_sig"], k)
    W.tick()
    print(f"D (no reorg, reply lost): pay note paid on the chain {W.paid_to(p)} (verdict {W.verdict(dtx)}); Bob paid "
          f"{W.paid_to(d)} ({W.verdict(bd)}); audit {W.K.audit()}")
    W.close()
    return W.paid_to(p) + W.paid_to(d) - p.amount


if __name__ == "__main__":
    extra_a = variant_a()
    extra_b = variant_b()
    extra_c = variant_c()
    extra_d = variant_d()
    print(f"paid out more than once for the same value: variant A {extra_a} sats, variant B {extra_b} sats, "
          f"variant C {extra_c} sats, variant D {extra_d} sats")
    assert extra_a > 0 and extra_b > 0 and extra_c > 0 and extra_d > 0

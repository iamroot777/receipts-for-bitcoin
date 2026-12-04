"""A request to be paid on the chain takes away evidence that the keeper had, while the list waits for another note. A sure default, with nothing but requests.

No reorg, no miner, no late keeper. The keeper is honest, looks at every block and holds plenty. The attacker has 3,000 sats in notes.

  1. The attacker splits a note P of 2,000 sats into C1 and C2, and opens P's secret. Then it pays 2,000 sats to P's address with a coin of its own, and takes
     them back. By SPEC 7.2 C1 and C2 are VOID from now on. The keeper's books know nothing of it, and it still owes them there.
  2. It has a third note H paid over Lightning to a node of its own, with the longest wait there is, and holds the payment.
  3. Block D: a list with C1, C2, H and ten honest people. The keeper has something to show for C1 and C2 at once: a pointer at the payment to P's address.
     It pays the ten. It cannot answer yet, because H's payment is under way.
  4. H's payment runs out, the keeper pays H, and the answer is due at the look at which that is buried. Just before that look the attacker asks to be paid on the
     chain for C1. The books grant it: C1 is live, and rule D5 forbids only payments over Lightning while a demand runs. From then on C1 is "paying on
     chain", and the books say "wait" until that payment is buried (keeper.py, plan_answer, looks at the note's state before it looks at `voids`).
  5. A block or two later it asks the same for C2. That payment is not buried at the last safe block.
  6. The keeper answers with what it has. C2 is left out.

With a demand for each note the keeper answers for C1 and C2 in the block after the demand. A request can only come between that block and the keeper's look at
it. Then the note is paid in the next block and the demand is answered 4 blocks later, with the whole window left. That is run as well.
"""
from group_keeper import *
from driver_tests import invoice_details, spec_details
from receipts import pay_plain, spend_payout


def run(window, fixed=False, waits=False, ask=True, alone=False):
    W = GroupWorld(window=window, coins=8)
    W.D.no_request_while_demanded, W.D.wait_for_what_is_paid = fixed, waits
    R, spk = W.D.reorg_depth, p2wsh(W.purse_script)
    people, h, p = [W.live_note(5_000) for _ in range(10)], W.live_note(1_000), W.live_note(2_000)
    rel = [sha256(b"a19 c%d" % i + W.tag.encode()) for i in range(2)]
    specs = [{"user": p[2].pub, "amount": 1_000, "release": sha256(x)} for x in rel]
    c1, c2 = [(n, sig, p[2], x, p[3]) for (n, sig), x in zip(W.D.reissue(p[0].hash(), specs, signed(p[2], "reissue", p[0], spec_details(specs))), rel)]
    W.D.tell(p[3])
    own_coin = W.chain.faucet(spk, 100_000)
    W.tick()
    gift = pay_plain([(p[0].pay_spk(), 2_000)], own_coin, W.purse, W.purse_script, spk)  # its own money, to its own address
    assert W.chain.submit(gift).ok
    W.tick()
    assert W.chain.submit(spend_payout(p[0], p[2], (gift.txid, 0, 2_000), spk)).ok  # and back again: it costs two fees
    W.tick()
    coin = W.chain.faucet(spk, 1_000_000)
    W.blocks(R + 1)
    if alone:
        d = W.demand(c2[0], c2[1], c2[4], coin=(coin[0], coin[1], coin[2]))
        at = W.chain.height
        W.look((lambda: W.D.withdraw_on_chain(c2[0].hash(), signed(c2[2], "withdraw on chain", c2[0], []))) if ask else None)
        while W.chain.spender(d.txid, 0) is None:
            W.blocks(1)
        v = W.verdict(d)
        print(f"  window {window}, a demand for C2 alone, {'asked for before the first look' if ask else 'nothing asked'}: answered in D+{W.chain.spender(d.txid, 0)[2] - at}: {v}")
        W.close()
        return v
    own = W.net.node("its own node", own_software=True)
    inv = own.invoice(1_000, payment_hash=h[0].release, final_wait=W.D.longest_wait)
    W.D.withdraw(h[0].hash(), inv, signed(h[2], "withdraw", h[0], invoice_details(inv)))
    everybody = people + [h, c1, c2]
    g, d = W.group(everybody, coin=coin)
    at = W.chain.height
    W.tick()
    last_safe, told = at + window - R - 1, []

    def request(x, name):
        try:
            W.D.withdraw_on_chain(x[0].hash(), signed(x[2], "withdraw on chain", x[0], []))
            told.append(f"{name} in D+{W.chain.height - at}")
        except Refused as why:
            told.append(f"{name} in D+{W.chain.height - at}, refused ({str(why).split(';')[0]})")

    while W.chain.spender(d.txid, 0) is None:
        assert not W.chain.submit(g.take_back(d, spk, 600)).ok, "the window is not over"
        W.chain.mine(1)
        W.net.on_block()
        h_paid = W.K.recs[h[0].hash()].payout_at
        buried = h_paid is not None and W.chain.height - W.chain.get_tx(h_paid[0])[1] >= R
        # After a block, and before the keeper's look at it, a request can come.
        if ask and buried and not told:
            W.look(lambda: request(c1, "C1"))
        elif ask and len(told) == 1 and W.chain.height >= last_safe - R:
            W.look(lambda: request(c2, "C2"))
        else:
            W.look()
    answered = W.chain.spender(d.txid, 0)[2] - at
    W.blocks(3)
    v = {"the ten": set(W.verdicts(people, d)), "H": W.verdicts([h], d)[0], "C1": W.verdicts([c1], d)[0], "C2": W.verdicts([c2], d)[0]}
    paid = [(o[3] - at) for o in W.chain.outputs_to(c2[0].pay_spk())]
    print(f"  window {window}{', no request for a note that is demanded' if fixed else ''}{', waits for what is paid' if waits else ''}: asked for {', '.join(told) or 'nothing'}. The answer is in D+{answered}, the last safe block is "
          f"D+{window - R - 1}, the take-back is valid in D+{window}. {v}" + (f". C2 was paid in D+{paid[0]}" if paid else ""))
    assert W.K.audit() == [] and v["the ten"] == {PAID_EARLIER}
    W.close()
    return v["C2"]


for window in (20, 144, 1_008):
    assert run(window, alone=True, ask=False) == VOID and run(window, alone=True) in GOOD
    assert run(window, ask=False) == VOID
    assert run(window) == BAD_ANSWER
    assert run(window, fixed=True) == VOID

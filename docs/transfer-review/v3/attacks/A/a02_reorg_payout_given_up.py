"""a02_reorg_payout_given_up.py: a payout the keeper's software gave up on is mined after the keeper opened k.

    cd attacks && python3 a02_reorg_payout_given_up.py

TRANSFER.md, "What is not known": "Whether a reorg can hurt. The books take the keeper's word that an
on-chain payment of the pay note can no longer confirm. A keeper that says so wrongly and then opens k
pays twice." This file shows the keeper's software, as built, saying so wrongly.

driver.py, _look_at_sent (rule D7): a transaction of the keeper's that dropped out of the chain is sent
again, and "if the chain will not have it any more, and it paid a note, the books are told that the
payout can never confirm". The chain will not have the keeper's paying answer while the demand it answers
is out of the chain too. But the demand is the user's transaction. The user, or a miner, can put it back.
The keeper's old answer is then a valid transaction again, signed by the keeper, and anyone who kept a
copy can have it mined.

Part 1 is the proposal: the pay note is "live" by the proposal's own rule when k is opened.
Part 2 is the code as it is today, with no proposal: the same reorg, and the money leaves over Lightning,
or by a second payment on the chain. So the hole is in driver.py and not in TRANSFER.md. What the
proposal adds is that it relies on it, and that the second claim it makes is a deposit note with no `voids`.

One thing the chain model cannot do: it puts one transaction in a block. "The miner mines the demand and
the keeper's old answer in one block" is done here by submitting both before the keeper looks again.
Part 3 shows the other order: if the keeper sees the demand alone first, the attack fails.
"""
from proposal import (DEAD, LIVE, ON_CHAIN, Driver, Keeper, PDriver, PKeeper, Refused, World, invoice_details,
                      name_invoice, say, sha256, signed)
from btc import p2wsh
from receipts import PAID, SETTLED, spend_payout


def reorg_out(W, height):
    """A miner's reorg: every block above `height` is gone, and a longer chain of empty blocks stands in their
    place. The keeper is awake and sees the new chain when it has overtaken the old one."""
    was = W.chain.height
    dropped = W.chain.rewind(height)
    W.chain.mine(was - height + 1)
    assert W.chain.height == was + 1
    W.tick()
    return dropped


def part_1_the_proposal():
    say("Part 1. The proposal: Alice is paid on the chain for her pay note, and Bob's note wakes as well.")
    W = World()
    a, a_sig, a_key, a_s, a_k = W.live_note(50_000, "alice")  # 50,000 sats come in over Lightning
    b, b_sig, b_key, b_s, inv = W.asleep_note(50_000, "bob")  # step 1: Bob's deposit note, asleep, and its invoice
    p, p_sig, p_s, _c, _ = name_invoice(W, a, a_key, a_s, inv)  # steps 2 and 3: Alice's pay note is live
    came_in = sum(W.D.node.settled.values())
    assert came_in == 50_000 and W.K.recs[p.hash()].state == LIVE

    coin = W.coin()  # Alice's coin for a demand. It is confirmed here, below the reorg to come.
    W.blocks(1)
    below = W.chain.height
    d = W.demand(p, p_sig, a_s, coin=coin)  # Alice demands her pay note
    W.tick()  # the keeper is awake: it pays her in its answer
    assert W.verdict(d) == PAID and W.K.recs[p.hash()].state == ON_CHAIN
    answer = W.chain.spender(d.txid, 0)[0]  # the keeper's answer, read off the chain by anyone
    say(f"  1. Alice demands her pay note. The keeper pays {W.paid_to(p)} sats to its address in its answer.")
    try:
        W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
        raise AssertionError("k was opened while the pay note was being paid on the chain")
    except Refused as why:
        say(f"  2. Alice asks the keeper to pay Bob's invoice. Refused, as the proposal says: {why}")

    reorg_out(W, below)  # a miner's reorg takes out the demand and the answer
    assert W.chain.get_tx(d.txid) is None and W.chain.get_tx(answer.txid) is None
    assert W.K.recs[p.hash()].state == LIVE and any("can no longer confirm" in line for line in W.D.log)
    say("  3. A reorg takes the demand and the answer out of the chain. The keeper's software sends its answer")
    say("     again, the chain will not have it (the marker is gone), and it tells the books: " +
        [line for line in W.D.log if "can no longer confirm" in line][0])
    say(f"     The pay note is {W.K.recs[p.hash()].state} again: awake, not replaced, no payment under way.")

    k = W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))  # step 4: both rules of the proposal hold
    assert W.K.recs[p.hash()].state == DEAD and W.K.recs[b.hash()].state == LIVE and W.K.audit() == []
    say("  4. Alice asks again. Every condition of the proposal holds. The keeper opens k: the pay note ends,")
    say("     Bob's note is awake.")

    assert W.chain.submit(d).ok, "the same demand, sent again: its coin was never spent"
    assert W.chain.submit(answer).ok, "the keeper's own old answer, sent again by somebody else"
    W.tick()
    assert W.paid_to(p) == 50_000
    W.blocks(1)
    assert W.chain.submit(spend_payout(p, a_key, (answer.txid, 0, p.amount), p2wsh(W.purse_script))).ok
    say(f"  5. The demand and the keeper's old answer are mined together. {W.paid_to(p)} sats sit at the pay note's")
    say("     address, and Alice moves them: the coin is hers.")

    db = W.demand(b, b_sig, k)  # Bob holds his note, the signature and k
    W.tick()
    assert W.verdict(db) == PAID and W.paid_to(b) == 50_000
    out = W.paid_to(p) + W.paid_to(b)
    say(f"  6. Bob demands his note. The keeper pays {W.paid_to(b)} sats: it is a deposit note, awake, with no `voids`.")
    say(f"  RESULT: {came_in} sats came in for Alice's deposit. {out} sats went out for it, on the chain.")
    say(f"          The books' own audit: {W.K.audit() or 'nothing wrong'}. Verdicts: {W.verdict(d)} and {W.verdict(db)}.")
    assert out == 2 * came_in and W.K.audit() == [] and not any("broke" in line for line in W.D.log)
    W.close()


def part_2_the_code_as_it_is_today():
    say()
    say("Part 2. The code as it is today, with no proposal: the same reorg.")
    for way in ("over Lightning", "by a second demand"):
        W = World(books=Keeper, software=Driver)
        n, sig, key, s, k = W.live_note(50_000, "user")
        came_in = sum(W.D.node.settled.values())
        coin = W.coin()
        W.blocks(1)
        below = W.chain.height
        d = W.demand(n, sig, k, coin=coin)
        W.tick()
        assert W.verdict(d) == PAID
        answer = W.chain.spender(d.txid, 0)[0]
        reorg_out(W, below)
        assert W.K.recs[n.hash()].state == LIVE, "the books were told the payout can never confirm"
        lightning = 0
        if way == "over Lightning":
            wallet = W.net.node("the user's wallet")
            mine = wallet.invoice(n.amount, secret=s)
            W.D.withdraw(n.hash(), mine, signed(key, "withdraw", n, invoice_details(mine)))
            assert W.K.recs[n.hash()].state == DEAD
            lightning = wallet.settled[n.release]
        else:
            d2 = W.demand(n, sig, k)
            W.tick()
            assert W.verdict(d2) == PAID
        assert W.chain.submit(d).ok and W.chain.submit(answer).ok
        W.tick()
        out = W.paid_to(n) + lightning
        say(f"  The user is paid again {way}, then has the old demand and the old answer mined: "
            f"{came_in} sats in, {out} out. Audit: {W.K.audit() or 'nothing wrong'}.")
        assert out == 2 * came_in
        W.close()


def part_3_the_other_order():
    say()
    say("Part 3. What stops it on the model: the keeper sees the demand alone in a block before its old answer.")
    W = World()
    a, a_sig, a_key, a_s, a_k = W.live_note(50_000, "alice")
    b, b_sig, b_key, b_s, inv = W.asleep_note(50_000, "bob")
    p, p_sig, p_s, _c, _ = name_invoice(W, a, a_key, a_s, inv)
    coin = W.coin()
    W.blocks(1)
    below = W.chain.height
    d = W.demand(p, p_sig, a_s, coin=coin)
    W.tick()
    answer = W.chain.spender(d.txid, 0)[0]
    reorg_out(W, below)
    W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
    assert W.chain.submit(d).ok
    W.tick()  # the keeper looks before the old answer is in: it answers the demand with k, and the marker is spent
    assert W.verdict(d) == SETTLED and not W.chain.submit(answer).ok and W.paid_to(p) == 0
    say("  The keeper answers the demand with k. Its old answer can no longer be mined: the marker is spent.")
    say("  So the attack needs both in one block, or the old answer in mempools before the keeper's new one.")
    W.close()


def part_4_the_keeper_awake_at_every_block():
    say()
    say("Part 4. The same with the keeper awake at every block, and nothing mined together.")
    say("  It needs a keeper whose payout takes several coins. Here its coins are 12,000 sats each, as in")
    say("  driver_tests.py, a_note_bigger_than_any_one_coin_is_still_paid, where they are 30,000.")
    W = World(coin=12_000, coins=12)
    a, a_sig, a_key, a_s, a_k = W.live_note(50_000, "alice")
    b, b_sig, b_key, b_s, inv = W.asleep_note(50_000, "bob")
    p, p_sig, p_s, _c, _ = name_invoice(W, a, a_key, a_s, inv)  # Alice's old note has ended; her pay note is live
    came_in = sum(W.D.node.settled.values())
    coin = W.coin()
    W.blocks(1)
    below = W.chain.height
    d = W.demand(a, a_sig, a_k, coin=coin, marker_value=13_000)  # a demand on her OLD note, which has ended
    W.tick()
    assert W.verdict(d) == SETTLED
    shown = W.chain.spender(d.txid, 0)[0]  # the keeper shows her old release secret, and keeps the marker
    say(f"  1. Alice demands her old, ended note with a marker of 13,000 sats. The keeper shows its secret.")
    say(f"     The marker, less the fee, is now a coin of the keeper's: {shown.vout[0].value} sats, its largest.")
    txid = W.D.withdraw_on_chain(p.hash(), signed(a_key, "withdraw on chain", p, []))
    payout = W.chain.get_tx(txid)[0]
    assert (shown.txid, 0) in [(i.txid, i.vout) for i in payout.vin] and len(payout.vin) == 5
    say(f"  2. Alice asks for her pay note on the chain. The payout takes {len(payout.vin)} coins. One is that coin.")
    reorg_out(W, below)
    assert W.K.recs[p.hash()].state == LIVE and any("can no longer confirm" in line for line in W.D.log)
    say("  3. A reorg takes out the demand, the answer and the payout. The payout cannot be sent again: one of")
    say("     its coins is gone. The books are told it can never confirm. The pay note is live.")
    k = W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
    assert W.K.recs[b.hash()].state == LIVE and W.K.audit() == []
    say("  4. Alice has Bob's invoice paid from her pay note. The keeper opens k. Bob's note is awake.")
    assert W.chain.submit(d).ok
    W.tick()  # the keeper is awake, sees the demand, and answers it as before
    again = W.chain.spender(d.txid, 0)[0]
    assert again.txid == shown.txid, "the same answer, byte for byte: so the same coin exists again"
    say("  5. Alice sends the same demand again. The keeper, awake, answers it again. An answer that shows a")
    say("     secret is the same transaction every time, so the coin the old payout needs is back.")
    assert W.chain.submit(payout).ok
    W.tick()
    say(f"  6. Alice sends the keeper's old payout again. It is mined: {W.paid_to(p)} sats at the pay note's address.")
    db = W.demand(b, b_sig, k)
    W.tick()
    assert W.verdict(db) == PAID
    out = W.paid_to(p) + W.paid_to(b)
    say(f"  7. Bob demands his note and is paid {W.paid_to(b)} sats.")
    say(f"  RESULT: {came_in} sats came in. {out} went out for it. The marker cost Alice 13,000; the keeper is down "
        f"{out - came_in - shown.vout[0].value} sats and fees.")
    say(f"          Audit: {W.K.audit() or 'nothing wrong'}. Broke: {[x for x in W.D.log if 'broke' in x] or 'nothing'}.")
    assert out == 2 * came_in and W.K.audit() == []
    W.close()


if __name__ == "__main__":
    part_1_the_proposal()
    part_2_the_code_as_it_is_today()
    part_3_the_other_order()
    part_4_the_keeper_awake_at_every_block()

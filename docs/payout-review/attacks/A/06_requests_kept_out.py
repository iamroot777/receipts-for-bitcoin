"""06_requests_kept_out.py: the other side of "a request never takes what a demand may need".

A payment over Lightning that its payee holds and then lets fail costs nobody a fee. While it is under way the
proposal keeps what its note is worth out of reach of every request: no other payment over Lightning starts and no
note is paid on the chain on request. A signed request can be sent again as often as its owner likes (SPEC section
15, last paragraph).

So a user whose notes add up to about what the keeper can spend on the chain keeps every other user's request
refused for as long as it likes, for nothing. An honest user is left with a demand, which costs it a marker, and
that demand waits until the attacker's payment has run out.

The second half makes the same moves against today's software, where rule D12 sets coins aside, not value. There
eight notes of 1,000 sats are enough against a keeper with eight coins of 1,000,000.
"""
from payout import *

R = 3


def proposal():
    W = World2(window=30)  # eight coins of 1,000,000 sats
    whale, whale_sig, whale_key, whale_s, whale_k = W.live_note(amount=7_960_000)
    h, h_sig, h_key, h_s, h_k = W.live_note(amount=50_000)  # an honest user
    own = W.net.node("the whale's own node", own_software=True)
    inv = own.invoice(whale.amount, payment_hash=whale.release, final_wait=W.D.longest_wait)
    ask = signed(whale_key, "withdraw", whale, invoice_details(inv))  # signed once
    wallet = W.net.node("the honest user's wallet")
    h_inv = wallet.invoice(h.amount, secret=h_s, final_wait=3)
    refused, rounds, start = 0, 0, W.chain.height
    for rounds in range(1, 6):
        W.D.withdraw(whale.hash(), inv, ask)  # the same request again; it costs nothing
        for _ in range(W.D.longest_wait):
            for try_it in (lambda: W.D.withdraw(h.hash(), h_inv, signed(h_key, "withdraw", h, invoice_details(h_inv))),
                           lambda: W.D.withdraw_on_chain(h.hash(), signed(h_key, "withdraw on chain", h, []))):
                assert "rule 4" in raises(Refused, try_it)
                refused += 1
            W.blocks(1)
        assert W.K.recs[whale.hash()].state == LIVE, "the payment ran out; the note is owed as before"
    spent = [tx for _h, block in W.chain.blocks_from(start + 1) for tx in block]
    print(f"the proposal: for {W.chain.height - start} blocks, {rounds} payments of one note held and let fail, every "
          f"request of the honest user refused ({refused} tries); transactions the attacker paid for: {len(spent)}")
    # The honest user demands. Its payment waits for the whale's payment to run out, and is then in time.
    W.D.withdraw(whale.hash(), inv, ask)
    d = W.demand(h, h_sig, h_k)
    W.tick()
    waited = [line for line in W.D.log if "could not pay a demand" in line][-1]
    assert "rule 4" in raises(Refused, lambda: W.D.withdraw(whale.hash(), inv, ask))  # under way already
    while W.verdict(d) == OPEN:
        W.blocks(1)
    a = answer_of(W, d)[0]
    print(f"    the honest user's demand, in block {where(W, d)}: {waited[:60]}...")
    print(f"    it is answered in block {a}, {W.verdict(d)}, buried in time: {a + R < where(W, d) + h.window}. It cost "
          f"the honest user a marker of {d.vout[0].value} sats and a fee")
    W.close()
    # What the same eight notes of 1,000 sats do under the proposal: nothing.
    W = World2(window=30)
    small = [W.live_note(amount=1_000) for _ in range(8)]
    h, h_sig, h_key, h_s, h_k = W.live_note(amount=50_000)
    own = W.net.node("a node that holds", own_software=True)
    for n, sig, key, s, k in small:
        inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
        W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    W.D.withdraw_on_chain(h.hash(), signed(h_key, "withdraw on chain", h, []))
    print("    eight notes of 1,000 sats held the same way keep nobody out: the honest user is paid on the chain on request")
    W.close()


def today():
    W = World(window=30)  # eight coins of 1,000,000 sats
    small = [W.live_note(amount=1_000) for _ in range(8)]
    h, h_sig, h_key, h_s, h_k = W.live_note(amount=50_000)
    own = W.net.node("a node that holds", own_software=True)
    asks = []
    for n, sig, key, s, k in small:
        inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
        asks.append((n, inv, signed(key, "withdraw", n, invoice_details(inv))))
    wallet = W.net.node("the honest user's wallet")
    h_inv = wallet.invoice(h.amount, secret=h_s, final_wait=3)
    start, refused = W.chain.height, 0
    for rounds in range(1, 4):
        for n, inv, ask in asks:
            W.D.withdraw(n.hash(), inv, ask)
        for _ in range(W.D.longest_wait):
            for try_it in (lambda: W.D.withdraw(h.hash(), h_inv, signed(h_key, "withdraw", h, invoice_details(h_inv))),
                           lambda: W.D.withdraw_on_chain(h.hash(), signed(h_key, "withdraw on chain", h, []))):
                assert "D12" in raises(Refused, try_it)
                refused += 1
            W.blocks(1)
    spent = [tx for _h, block in W.chain.blocks_from(start + 1) for tx in block]
    print(f"today's software: eight notes of 1,000 sats, each payment held and let fail: for {W.chain.height - start} "
          f"blocks every request of the honest user refused ({refused} tries, rule D12); transactions the attacker "
          f"paid for: {len(spent)}")
    W.close()


proposal()
today()

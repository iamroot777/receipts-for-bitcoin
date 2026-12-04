"""A payment held over Lightning on a note with a long window keeps the keeper from paying a demand on a note with a short one.

Rule D12: a payment that answers a demand leaves what notes with a payment over Lightning under way may need. SPEC 12.20 says of the
users who are kept waiting: "Their way out is to demand". The project's test (a_payment_held_over_lightning_keeps_requests_waiting_
and_a_demand_gets_through) shows it with one window for every note: rule D5 ends the held payment early enough in the demand's window.
A note keeps the window it was signed with. After the operator chose a shorter window, somebody with an older note may hold its payment
for that note's longer time. No demand runs on that note. An honest user demands a newer one, for which the keeper has the money lying
there. The money is kept for the older note until the newer one's window is over.
"""
from common import *


def scene(old_window):
    W = World(window=old_window, coins=1, coin=100_000)
    f, f_sig, f_key, f_s, f_k = W.live_note(80_000)  # signed with the older window
    W.K.window = 20  # the operator's new setting, and the software started again with it, as in a_note_keeps_the_window_it_was_signed_with
    W.D = Driver(W.K, W.D.node, W.D.chain, W.D.coins)
    x, x_sig, x_key, x_s, x_k = W.live_note(50_000)  # an honest user's, with the window of today
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
    W.blocks(4)
    own = W.net.node("the first user's own node", own_software=True)
    inv = own.invoice(f.amount, payment_hash=f.release, final_wait=W.D.longest_wait_for(f.window))
    W.D.withdraw(f.hash(), inv, signed(f_key, "withdraw", f, invoice_details(inv)))
    d = W.demand(x, x_sig, x_k, coin=coin)
    demanded, held = W.chain.get_tx(d.txid)[1], 0
    W.tick()
    while W.chain.spender(d.txid, 0) is None:
        held += W.K.recs[f.hash()].state == PAYING
        W.chain.mine(1)
        if W.chain.height + 1 >= demanded + x.window and W.take_back(x, x_key, d):
            W.tick()
            break
        W.tick()
    verdict, could = W.verdict(d), W.D._can_spend()
    print(f"  the first note's window is {f.window}, the honest user's {x.window}: the payment on the first was held for {held} blocks of the demand's window; the demand on 50,000 reads {verdict}; "
          f"paid on the chain {W.paid_to(x)}; the keeper could spend {could:,} sats; audit {W.K.audit()}", flush=True)
    if verdict == DEFAULT:
        print("     the keeper's log:", W.D.log[-1])
        own.cancel(f.release)
        W.tick()
        print(f"     afterwards the first user lets the payment go: its note is {W.K.recs[f.hash()].state}, and it has lost nothing")
    W.close()
    return verdict


print(__doc__.split("\n")[0])
assert scene(20) == PAID_EARLIER
assert scene(60) == DEFAULT

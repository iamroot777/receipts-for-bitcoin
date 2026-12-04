"""A long window and one note that is larger than what the keeper has on the chain today: everybody else's requests are refused for as long as the LIST says.

The page: "Choose a window of a year, so that the keeper can say 'a demand on your note is running'. ... An honest keeper answers a group's in a few blocks,
whatever its window." It does if it can pay every note in the list. Its software answers "when it has something to show for every note that counts", or at the
last safe block, and the last safe block is the poster's to choose: up to 65,391 blocks away.

While a demand that counts has no answer, rule D12 keeps back what its note may need: no payment over Lightning starts and no note is paid on request, whoever
asks, if that would leave less. With a demand for that note alone this lasts for the note's own window at most. The window of the list is set by a stranger.

The keeper here is honest. It has most of its money in Lightning channels and 1,000,000 sats on the chain.
"""
from group_keeper import *
from driver_tests import invoice_details


def run(window, list_window, grouped):
    W = GroupWorld(window=window, coins=1, coin=1_000_000)
    whale, small = W.live_note(1_200_000), W.live_note(5_000)  # the attacker's, and a small one of the attacker's to make it a group
    users = [W.live_note(5_000) for _ in range(40)]
    W.blocks(4)
    if grouped:
        g, d = W.group([whale, small], window=list_window)
    else:
        d = W.demand(whale[0], whale[1], whale[4])
    W.tick()
    at, refused_until, asked = W.chain.get_tx(d.txid)[1], None, 0
    over = False
    for i, (n, sig, key, s, k) in enumerate(users):
        W.blocks(5 if i == 0 else window)  # five blocks later, and then a window later each time, somebody else asks to be paid over Lightning
        if W.chain.spender(d.txid, 0) is None and W.chain.height + 1 >= at + (list_window if grouped else window):
            (W.chain.submit(g.take_back(d, p2wsh(W.purse_script), 600)) if grouped else W.take_back(whale[0], whale[2], d))
            W.tick()
        inv = W.net.node(f"w{i}").invoice(n.amount, secret=s, final_wait=3)
        asked += 1
        try:
            W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
            break
        except Refused as why:
            refused_until, reason = W.chain.height, str(why)
    print(f"  {'in a list with a window of ' + format(list_window, ',') if grouped else 'alone':38} the large note has a window of {window}. Other people's withdrawals over Lightning are refused "
          f"{refused_until - at:,} blocks after the demand, and " + ("still are: " + reason if i == len(users) - 1 else f"granted {W.chain.height - at} blocks after it"))
    W.close()
    return refused_until - at if refused_until else 0, i == len(users) - 1


print("one note of 1,200,000 sats, demanded from a keeper with 1,000,000 on the chain:")
alone, still = run(30, None, False)
assert 0 < alone <= 30 and not still
group, still = run(30, 65_391, True)
assert still and group > 1_000

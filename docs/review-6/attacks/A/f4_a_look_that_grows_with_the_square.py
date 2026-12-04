"""F4. Hole 41 again, on the road of the small markers: one look of the keeper's software costs the SQUARE of
the demands that wait.

Hole 41 (THREATS section 1): "For every note that was due, the keeper's software went over every demand that
waited ... While a look runs no demand is answered." Its fix: "what has to be left for others [is worked out]
once for each payment." `a_look_costs_no_more_than_its_demands` counts signature checks.

But `Driver._show` calls `_small_coin` for every answer whose marker is too small, `_small_coin` calls
`_must_keep`, and `_must_keep` calls `_demanded`, which goes over EVERY demand that waits and asks the chain
about each. Only 32 answers get out in a look (F3), so the others are gone over again at the next look, and
the next. With D such demands waiting, one look asks the chain about D * D markers.

Needs notes whose smallest marker is under 930 sats (SPEC 12.14), as F3 does. The demands are all on ONE note
that has ended. Counted, not only timed: how often `_demanded` runs in one look, and how many markers it goes
over.
"""
import time

from world import World, signed

from btc import p2wsh
from driver import invoice_details
from receipts import build_demand


def one_look(backlog: int):
    W = World(window=16, marker_min=500)
    e, e_sig, e_key, e_s, e_k = W.live_note(50_000)
    inv = W.net.node("the attacker's wallet").invoice(e.amount, secret=e_s, final_wait=3)
    W.D.withdraw(e.hash(), inv, signed(e_key, "withdraw", e, invoice_details(inv)))  # paid: the note has ended
    with W.chain.block():
        for _ in range(backlog):
            coin = W.chain.faucet(p2wsh(W.purse_script), 2_000)
            assert W.chain.submit(build_demand(e, e_k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))).ok
    calls, gone_over, real = [0], [0], W.D._demanded

    def counted():
        calls[0] += 1
        gone_over[0] += len(W.D.demands)
        return real()
    W.D._demanded = counted
    t = time.time()
    W.look()  # ONE look of the keeper's software
    took = time.time() - t
    answered = sum(1 for line in W.D.log if line.startswith("answered a demand"))
    W.close()
    return calls[0], gone_over[0], took, answered


print("demands waiting | answered in the look | times _demanded ran | markers gone over | seconds")
rows = []
for backlog in (250, 500, 1000, 2000):
    calls, gone_over, took, answered = one_look(backlog)
    rows.append((backlog, gone_over))
    print(f"{backlog:15d} | {answered:20d} | {calls:19d} | {gone_over:17d} | {took:7.2f}")
grew = rows[-1][1] / rows[0][1]
assert grew > 40, grew  # 8 times the demands, about 64 times the work
print(f"RESULT: 8 times the demands cost {grew:.0f} times the work of one look, and the look answered 32 of them")

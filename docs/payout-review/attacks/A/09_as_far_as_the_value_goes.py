"""09_as_far_as_the_value_goes.py: the proposal says of SPEC 12.20: "A keeper with one coin can pay any number of notes,
one after another, as far as the coin's value goes", and its table says of the test that pins 12.20 today: "Paid one
after another from the change, as far as the value goes".

Part 1 is that test, more_demands_at_once_than_buried_coins_can_pay_cost_a_default of proto/driver_tests.py, with the
proposed software in place of today's: a keeper with ONE coin of 1,000,000 sats, N notes of 50,000 sats, N demands
in N blocks before the keeper looks, as the test posts them. The window is 13, the smallest the proposal allows (the
test's own 12 it refuses). The coin's value covers 19 notes. Printed: where each answer lands against the block in
which the take-back is valid. Where an answer is in the chain but not buried R deep before that block, the last
step is the reorg of hole 29.

Part 2 needs no reorg at all, and the keeper has coins to spare: 13 notes of one user, each in a withdrawal over
Lightning that the user's own node holds until it runs out, each demanded in the open. Window 25. The keeper's
transactions come a block apart, so the answer to the first demand lands one block after its take-back is valid.
The user takes that block.
"""
from payout import *

R = 3


def at_once(make, window, N, coins):
    W = make(window=window, coins=coins)
    notes = [W.live_note() for _ in range(N)]
    purse = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in notes]
    demands = [W.demand(n, sig, k, coin=c) for (n, sig, key, s, k), c in zip(notes, purse)]  # N blocks; then the keeper looks
    W.tick()
    for _ in range(window + 2 * N):
        W.blocks(1)
    rows = []
    for (n, sig, key, s, k), d in zip(notes, demands):
        a, t = answer_of(W, d)[0], where(W, d) + n.window
        rows.append((where(W, d), a, t))
    not_buried = sum(not (a is not None and a + R < t) for d, a, t in rows)
    late = sum(not (a is not None and a < t) for d, a, t in rows)
    paid = sum(W.paid_to(x[0]) == x[0].amount for x in notes)
    W.close()
    return rows, not_buried, late, paid


print("Part 1. N notes of 50,000 sats demanded in N blocks before the keeper looks. Window 13, R = 3.")
for N in (4, 5, 6, 7):
    rows, not_buried, late, paid = at_once(World2, 13, N, 1)
    print(f"    the proposal, one coin, N = {N}: {N - not_buried} answers buried in time, {not_buried - late} in the chain "
          f"but not buried in time, {late} not in the chain when the take-back is valid; paid on the chain: {paid} of {N}")
    print("        (demand, answer, take-back valid): " + " ".join(str(r) for r in rows))
for N in (4, 5, 6, 7):
    rows, not_buried, late, paid = at_once(World, 13, N, N)
    print(f"    today's software, {N} coins, N = {N}: {N - not_buried} answers buried in time, {not_buried - late} not buried "
          f"in time, {late} too late")
rows, not_buried, late, paid = at_once(World, 13, 4, 1)
print(f"    today's software, one coin, N = 4 (the pinned test at window 13): {4 - not_buried} buried in time, {late} too late")

print("Part 2. 13 withdrawals over Lightning held until they run out, 13 demands in the open, window 25. No reorg.")
for name, make in (("the proposal", World2), ("today's software", World)):
    W = make(window=25, coins=14)
    notes = [W.live_note() for _ in range(13)]
    purse = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in notes]
    W.blocks(2)
    own = W.net.node("the user's own node", own_software=True)
    S = W.chain.height
    for n, sig, key, s, k in notes:
        inv = own.invoice(n.amount, payment_hash=n.release, final_wait=min(13, W.D.longest_wait))
        W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    demands = []
    for (n, sig, key, s, k), c in zip(notes, purse):
        demands.append(W.demand(n, sig, k, coin=c))  # one block each; the keeper looks at each and waits (rule K9)
        if len(demands) < 13:
            W.tick()
    n1, sig1, key1, s1, k1 = notes[0]
    d1 = demands[0]
    take_back = build_default(n1, key1, (d1.txid, 0, d1.vout[0].value), p2wsh(W.purse_script))
    real, took = W.chain.submit, []

    def submit(tx):  # the chain is open between any two of the keeper's transactions: the first user's take-back goes in
        if not took and W.chain.spender(d1.txid, 0) is None and W.chain.height + 1 >= where(W, d1) + n1.window:
            took.append(real(take_back).ok)
        return real(tx)

    W.chain.submit = submit
    W.tick()  # the block of the 13th demand is the block at which the payments run out
    for _ in range(40):
        W.blocks(1)
    W.chain.submit = real
    verdicts = [W.verdict(d) for d in demands]
    rows = [(where(W, d), answer_of(W, d)[0], where(W, d) + 25) for d in demands]
    print(f"    {name}: the payments started at {S} and ran out at {S + 13}. (demand, marker spent, take-back valid): "
          + " ".join(str(r) for r in rows[:3]) + " ...")
    after = sum(a is not None and a >= t for _d, a, t in rows)
    print(f"        markers spent in or after the block in which the take-back was valid: {after} of 13")
    print("        verdicts: " + ", ".join(f"{verdicts.count(v)} {v}" for v in sorted(set(verdicts)))
          + f"; paid on the chain: {sum(W.paid_to(x[0]) == x[0].amount for x in notes)} of 13; the books' own check: {W.K.audit()}")
    W.close()

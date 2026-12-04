"""15_the_column_today.py: three cells of the column "Today" in the proposal's table of attacks, run against proto/ as it
stands, and one sentence of its section "What it costs". The other cells are covered by proto/driver_tests.py's own
tests or by the three scripts in docs/payout-review/found, which attacks/run_all.sh runs as well.
"""
from payout import *

R = 3

# "Many requests in a row, each spending the last one's change | Not possible: change waits to be buried"
W = World(window=12, coins=1)
a, b = W.live_note(), W.live_note()
W.D.withdraw_on_chain(a[0].hash(), signed(a[2], "withdraw on chain", a[0], []))
why = raises(Refused, lambda: W.D.withdraw_on_chain(b[0].hash(), signed(b[2], "withdraw on chain", b[0], [])))
assert "D9" in why
W.blocks(R)
W.D.withdraw_on_chain(b[0].hash(), signed(b[2], "withdraw on chain", b[0], []))
print(f"ok  today, one coin: the second request in a row is refused ({why[:60]}...), and paid {R} blocks later")
W.close()

# "A demand with a small marker on a note that ended, to tie up a large coin of the keeper's in the answer
#  | The coin the answer took is of no use until buried"
W = World(window=12, marker_min=500)
n, sig, key, s, k = W.live_note()
W.D.tell(s)
d = W.demand(n, sig, k, marker_value=500)
W.tick()
answer = answer_of(W, d)[1]
took = [W.chain.get_tx(i.txid)[0].vout[i.vout].value for i in answer.vin[1:]]
left = (answer.txid, 0, answer.vout[0].value)
assert W.verdict(d) == SETTLED and took == [1_000_000] and left in W.D.coins.coins and not W.D._deep(left)
W.blocks(R)
assert W.D._deep(left)
print(f"ok  today, a marker of 500 sats on an ended note: the answer takes a coin of {took[0]:,} sats, and what it "
      f"leaves ({left[2]:,} sats) pays nothing for {R} blocks")
W.close()

# "The same [the drain of hole 28], with a demand on a large note in place of the request | The coins set aside are not taken"
W = World(window=12)
held = [W.live_note() for _ in range(2)]
big, big_sig, big_key, big_s, big_k = W.live_note(amount=7_500_000)
coins = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in held]
for_big = W.chain.faucet(p2wsh(W.purse_script), 100_000)
W.blocks(8)
kept = []
for (n, sig, key, s, k), coin in zip(held, coins):
    dd = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))
    W.bulletin[dd.txid] = (n, sig)
    kept.append(dd)
own = W.net.node("the user's own node", own_software=True)
started = W.chain.height
for n, sig, key, s, k in held:
    inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
W.chain.rewind(started - R)
for dd in kept:
    assert W.chain.submit(dd).ok
W.chain.mine(R - 1)
W.tick()
while W.chain.height < started + W.D.longest_wait - 2:
    W.blocks(1)
on_big = W.demand(big, big_sig, big_k, coin=for_big)  # a demand on the large note, one block before the payments run out
assert W.chain.height == started + W.D.longest_wait - 1
W.tick()
assert len(W.D.coins.held) == 2 and W.K.recs[big.hash()].state == LIVE
while any(W.chain.spender(dd.txid, 0) is None for dd in kept):
    W.blocks(1)
    assert W.chain.height < started + 3 * W.K.window
W.blocks(R)
assert [W.verdict(dd) for dd in kept] == [PAID, PAID]
assert all(answer_of(W, dd)[0] + R < where(W, dd) + W.K.window for dd in kept)
print("ok  today, a demand on a large note in place of the request: the two coins set aside are not taken, and both "
      "notes are paid in their answers, buried in time")
W.close()

# "Every payment over Lightning loses R more blocks of its longest wait" (section "What it costs")
for window in (13, 20, 30):
    today = World(window=window)
    proposed = World2(window=window)
    print(f"    window {window}: longest wait today {today.D.longest_wait}, under the proposal {proposed.D.longest_wait}: "
          f"{today.D.longest_wait - proposed.D.longest_wait} blocks less, and R + 1 = {R + 1}")
    assert today.D.longest_wait - proposed.D.longest_wait == R + 1
    today.close()
    proposed.close()
print("ok  a payment over Lightning loses R + 1 blocks of its longest wait, not R")

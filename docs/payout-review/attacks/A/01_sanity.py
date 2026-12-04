"""01_sanity.py: does the reviewer's short version of the proposed software (payout.py) do what docs/PAYOUT.md says?

Not an attack. It is the check that the instrument is pointed at the proposal before anything is measured with it.
Each line printed is one sentence of the proposal, seen on the chain model.
"""
from payout import *

R = 3
W = World2(window=13)
assert W.D.longest_wait == 13 - 3 - 3 * R == 1
assert "3R + 4" in raises(Refused, lambda: World2(window=12))
print("ok  the software does not start with a window under 3R + 4, and with 13 a payment may stay locked 1 block")

# 1 and 2: a plain demand. One payment of the keeper's own, then a pointer once it is buried.
W = World2(window=20)
n, sig, key, s, k = W.live_note()
d = W.demand(n, sig, k)
dh = where(W, d)
W.tick()
pay = W.D.payment[n.hash()]
assert where(W, pay) == dh + 1 and len(pay.vin) == 1 and W.chain.spender(d.txid, 0) is None
assert all((i.txid, i.vout) != (d.txid, 0) for i in pay.vin), "the payment spends no marker"
assert W.verdict(d) == OPEN and W.K.recs[n.hash()].state == ON_CHAIN
W.blocks(R - 1)
assert W.verdict(d) == OPEN, "the payment is not buried yet: the demand waits"
W.blocks(1)
ah, answer = answer_of(W, d)
assert ah == dh + R + 2 and W.verdict(d) == PAID_EARLIER and len(answer.vin) == 1
print(f"ok  demand in block {dh}, payment in block {dh + 1}, answer with a pointer in block {ah} = demand + R + 2")
d2 = W.demand(n, sig, k)
W.tick()
assert W.verdict(d2) == PAID_EARLIER and where(W, answer_of(W, d2)[1]) == where(W, d2) + 1
print("ok  a second demand on the note is answered at once, by a pointer at the buried payment")

# the payment is put back after a reorg, and it is the same transaction; the note is never paid by another
W = World2(window=20)
n, sig, key, s, k = W.live_note()
coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
W.blocks(2)
before = W.chain.height
d = W.demand(n, sig, k, coin=coin)
W.tick()
pay = W.D.payment[n.hash()]
W.chain.rewind(before)  # the demand and the payment are gone; the demand is not sent again
W.chain.mine(3)
W.tick()
assert where(W, pay) is not None and W.D.payment[n.hash()].txid == pay.txid and W.paid_to(n) == n.amount
inv = W.net.node("the user's wallet").invoice(n.amount, secret=s, final_wait=3)
assert "paying on chain" in raises(Refused, lambda: W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv))))
print("ok  after a reorg that took the demand away for good, the same payment is back and no other road is open")

# hole 21 against the proposal: two demands, a reorg takes everything out, the user sends only the second demand again
W = World2(window=20)
n, sig, key, s, k = W.live_note()
old_1, old_2 = (W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(2))  # the user's, older than the reorg
W.blocks(1)
before = W.chain.height
d1 = W.demand(n, sig, k, coin=old_1)
W.tick()
d2 = W.demand(n, sig, k, coin=old_2)
W.tick()
assert (W.verdict(d1), W.verdict(d2)) == (OPEN, OPEN), "no pointer exists while the payment is not buried"
assert W.chain.height - before == R
W.chain.rewind(before)  # the first demand, the payment and the second demand are gone
assert W.chain.submit(d2).ok
W.chain.mine(R)
W.tick()
W.blocks(R + 2)
assert W.verdict(d2) == PAID_EARLIER and W.paid_to(n) == n.amount
assert W.chain.submit(d1).ok
W.tick()
assert W.verdict(d1) == PAID_EARLIER and W.paid_to(n) == n.amount and W.K.audit() == []
print("ok  hole 21 against the proposal: no pointer exists until the payment is buried; after the reorg the payment is "
      "back, and both demands read PAID EARLIER")

# hole 26 against the proposal: the user pays its own note's address first, and after a reorg leaves that payment out
from receipts import pay_note as plain_payment
W = World2(window=20)
n, sig, key, s, k = W.live_note()
own_coin, for_demand = (W.chain.faucet(p2wsh(W.purse_script), 200_000) for _ in range(2))
W.blocks(1)
before = W.chain.height
assert W.chain.submit(plain_payment(n, own_coin, W.purse, W.purse_script, p2wsh(W.purse_script))).ok  # the user pays itself
d = W.demand(n, sig, k, coin=for_demand)
W.tick()
assert W.K.recs[n.hash()].state == ON_CHAIN and W.paid_to(n) == 2 * n.amount, "not buried: the keeper pays the note itself"
assert W.chain.spender(d.txid, 0) is None and W.chain.height - before == R
W.chain.rewind(before)  # both payments and the demand are gone; the user sends the demand again, and not its own payment
assert W.chain.submit(d).ok
W.chain.mine(R)
W.tick()
W.blocks(R + 2)
assert W.verdict(d) == PAID_EARLIER and W.paid_to(n) == n.amount and W.K.audit() == []
print("ok  hole 26 against the proposal: the keeper pays the note itself, answers only when a payment is buried, and "
      "after the reorg points at its own")

# 3: change is spent at once, what an answer leaves only when buried
W = World2(window=20, coins=1)
a, b, c = (W.live_note() for _ in range(3))
for n, sig, key, s, k in (a, b, c):
    W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
row = [W.D.payment[x[0].hash()] for x in (a, b, c)]
assert [(i.txid, i.vout) for i in row[1].vin] == [(row[0].txid, 1)] and [(i.txid, i.vout) for i in row[2].vin] == [(row[1].txid, 1)]
assert [where(W, t) for t in row] == [W.chain.height - 2, W.chain.height - 1, W.chain.height]
print("ok  a keeper with one coin pays three notes in a row, each payment spending the last one's change")

# a small marker: a cut, then the answer with the small coin
W = World2(window=20, marker_min=500)
n, sig, key, s, k = W.live_note()
W.D.tell(s)
d = W.demand(n, sig, k, marker_value=500)
W.tick()
ah, answer = answer_of(W, d)
cut = W.chain.get_tx(answer.vin[1].txid)[0]
assert W.verdict(d) == SETTLED and len(answer.vin) == 2 and answer.vout[0].value >= 330
assert all(o.spk == W.D.coins.spk for o in cut.vout) and cut.vout[0].value == 600 + 330 - 500
left = (answer.txid, 0, answer.vout[0].value)
assert left in W.D.coins.coins and not W.D._can_spend(left)
W.blocks(R)
assert W.D._can_spend(left)
print("ok  a marker of 500 sats: the keeper cuts a coin of 430 sats and adds only that; what the answer leaves "
      "is spent only once buried")

# 4: a request must leave what a payment under way needs; a payment for a demand must too
W = World2(window=20, coins=2)  # 2,000,000 sats on the chain
x, x_sig, x_key, x_s, x_k = W.live_note(1_200_000)
big, big_sig, big_key, big_s, big_k = W.live_note(900_000)
own = W.net.node("x's own node", own_software=True)
inv = own.invoice(x.amount, payment_hash=x.release, final_wait=W.D.longest_wait)
W.D.withdraw(x.hash(), inv, signed(x_key, "withdraw", x, invoice_details(inv)))
assert "rule 4" in raises(Refused, lambda: W.D.withdraw_on_chain(big.hash(), signed(big_key, "withdraw on chain", big, [])))
d = W.demand(big, big_sig, big_k)
W.tick()
assert W.K.recs[big.hash()].state == LIVE and any("rule 4" in line for line in W.D.log), "the demand waits too"
own.cancel(x.release)
W.tick()
assert W.K.recs[big.hash()].state == ON_CHAIN and W.K.audit() == []
print("ok  with a payment over Lightning under way, a request and a demand on another note both leave what it needs")

# the two faults of 2 December, as scripted in docs/payout-review/found, against the proposal
W = World2(window=20)
held = [W.live_note() for _ in range(2)]
big, _bs, big_key, _s, _k = W.live_note(amount=7_500_000)
coins = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in held]
W.blocks(8)
kept = []
for (n, sig, key, s, k), coin in zip(held, coins):
    dd = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))
    W.bulletin[dd.txid] = (n, sig)
    kept.append(dd)
own = W.net.node("the user's own node", own_software=True)
started = W.chain.height
asked = []
for n, sig, key, s, k in held:
    inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
    ask = signed(key, "withdraw", n, invoice_details(inv))
    W.D.withdraw(n.hash(), inv, ask)
    asked.append((n, inv, ask))
for n, inv, ask in asked:
    assert "paying, not live" in raises(Refused, lambda: W.D.withdraw(n.hash(), inv, ask))
W.chain.rewind(started - R)
for dd in kept:
    assert W.chain.submit(dd).ok
W.chain.mine(R - 1)
W.tick()
while W.chain.height < started + W.D.longest_wait - 1:
    W.blocks(1)
W.D.withdraw_on_chain(big.hash(), signed(big_key, "withdraw on chain", big, []))  # it leaves 499,070 sats: enough
assert W.D.payment[big.hash()].vout[1].value == 8_000_000 - 7_500_000 - 600 or len(W.D.payment[big.hash()].vin) == 8
takes = [build_default(n, key, (dd.txid, 0, dd.vout[0].value), p2wsh(W.purse_script)) for (n, sig, key, s, k), dd in zip(held, kept)]
until = max(where(W, dd) for dd in kept) + W.K.window + 3
while any(W.chain.spender(dd.txid, 0) is None for dd in kept) and W.chain.height < until:
    for dd, tb in zip(kept, takes):
        if W.chain.spender(dd.txid, 0) is None:
            W.chain.submit(tb)
    W.blocks(1)
W.blocks(3)
assert [W.verdict(dd) for dd in kept] == [PAID_EARLIER, PAID_EARLIER] and W.K.audit() == []
for (n, sig, key, s, k), dd in zip(held, kept):
    a = answer_of(W, dd)[0]
    assert a + R < where(W, dd) + W.K.window, "the answer is buried before the take-back is valid"
print("ok  a_request_sent_twice.py against the proposal: the second copy changes nothing; the large withdrawal is paid, "
      "because it leaves enough, and its change pays both notes; both demands PAID EARLIER, buried in time")
W.close()

# a_coin_freed_one_look_early.py against the proposal, with the smallest window it allows (the script's own 10 it refuses)
W = World2(window=13, coins=2)
assert W.D.longest_wait == 1
x, x_sig, x_key, x_s, x_k = W.live_note(50_000)
y, y_sig, y_key, y_s, y_k = W.live_note(1_500_000)
coin_x, coin_y = (W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(2))
W.blocks(8)
pocket = build_demand(x, x_k, coin_x, W.purse, W.purse_script, p2wsh(W.purse_script))
W.bulletin[pocket.txid] = (x, x_sig)
on_y = build_demand(y, y_k, coin_y, W.purse, W.purse_script, p2wsh(W.purse_script))
W.bulletin[on_y.txid] = (y, y_sig)
own = W.net.node("x's own node", own_software=True)
inv = own.invoice(x.amount, payment_hash=x.release, final_wait=W.D.longest_wait)
S = W.chain.height
W.D.withdraw(x.hash(), inv, signed(x_key, "withdraw", x, invoice_details(inv)))
top = W.chain.height
W.chain.rewind(top - R)  # the demand on X, kept back, goes below the payment's start; the new fork ends where the payment fails
assert W.chain.submit(pocket).ok and W.chain.submit(on_y).ok
W.chain.mine(top + 1 - W.chain.height)
assert W.chain.height == S + W.D.longest_wait
W.tick()
d = where(W, pocket)
while W.chain.spender(pocket.txid, 0) is None and W.chain.height < d + W.K.window + 3:
    W.blocks(1)
a = answer_of(W, pocket)[0]
assert a + R < d + W.K.window, (d, a)
W.blocks(R)
assert (W.verdict(pocket), W.verdict(on_y)) == (PAID_EARLIER, PAID_EARLIER) and W.K.audit() == []
print(f"ok  a_coin_freed_one_look_early.py against the proposal: the demand on Y is paid at once from both coins and its "
      f"change pays X; X's demand in block {d}, answer in block {a}, buried before the take-back is valid in block {d + W.K.window}")
W.close()
print("\nthe short version behaves as the proposal says")

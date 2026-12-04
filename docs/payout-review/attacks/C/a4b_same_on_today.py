"""The same denial on today's code (rule D12 holds the coins instead of rule 4 counting them)."""
from pworld import *
W = World(window=30, coins=3, coin=100_000)
L = W.D.longest_wait
a, a_sig, a_key, a_s, a_k = W.live_note(amount=280_000)
bob, bob_sig, bob_key, bob_s, bob_k = W.live_note(amount=20_000)
own = W.net.node("attacker", own_software=True)
inv = own.invoice(a.amount, payment_hash=a.release, final_wait=L)
ask = signed(a_key, "withdraw", a, invoice_details(inv))
starts = refused = paid = 0
for t in range(4 * L):
    try: W.D.withdraw(a.hash(), inv, ask); starts += 1
    except Refused: pass
    try: W.D.withdraw_on_chain(bob.hash(), signed(bob_key, "withdraw on chain", bob, [])); paid += 1; break
    except Refused as why: refused += 1; last = str(why)
    W.blocks(1)
print(f"today: longest wait {L}; attacker started {starts} times; Bob refused {refused} times, paid {paid}; last: {last}")
W.close()

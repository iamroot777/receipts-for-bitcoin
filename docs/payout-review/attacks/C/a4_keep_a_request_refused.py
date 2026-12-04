"""Item 5: an attacker with one note (its own money: it gets it back at no cost) and a payee node of its own keeps an honest
user's on-chain request refused. At every block the attacker sends its signed withdrawal request again (it is refused while its
payment is under way, taken the moment the payment has failed), and holds the payment for the longest wait. Cost: Lightning fees.
Keeper: 3 coins of 100,000. Attacker's note 280,000. Honest user wants 20,000 on the chain, and asks at every block after the attacker."""
from pworld import *

W = pworld(window=30, coins=3, coin=100_000)
L = W.D.longest_wait
a, a_sig, a_key, a_s, a_k = W.live_note(amount=280_000)
bob, bob_sig, bob_key, bob_s, bob_k = W.live_note(amount=20_000)
own = W.net.node("attacker", own_software=True)
inv = own.invoice(a.amount, payment_hash=a.release, final_wait=L)
ask = signed(a_key, "withdraw", a, invoice_details(inv))
starts = refused = paid = 0
BLOCKS = 4 * L
for t in range(BLOCKS):
    try:
        W.D.withdraw(a.hash(), inv, ask); starts += 1
    except Refused:
        pass
    try:
        W.D.withdraw_on_chain(bob.hash(), signed(bob_key, "withdraw on chain", bob, [])); paid += 1; break
    except Refused as why:
        refused += 1; last = str(why)
    W.blocks(1)
print(f"longest wait {L}; over {t+1} blocks the attacker's payment was started {starts} times; Bob was refused {refused} times, paid {paid}")
print("last reason:", last)
W.close()

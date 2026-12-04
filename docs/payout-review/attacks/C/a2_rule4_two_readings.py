"""Item 4/5: rule 4 ("covers every note that has ... a demand running on it") has two readings once a demand's payment is signed
but its answer is not yet in the chain. Reading B (the note no longer counts: its money is spent) lets a request take the little
that the answer needs; reading A (it still counts) refuses every request while the answer is on its way.
One coin of 100,000, a note Y of 50,000 whose marker is small (100 sats), a request Q of 48,400.
usage: python3 a2_rule4_two_readings.py [A|B]"""
import sys
from pworld import *

reading = sys.argv[1] if len(sys.argv) > 1 else "B"
W = pworld(window=20, marker_min=100, coins=1, coin=100_000, count_paid_demands=(reading == "A"))
y, y_sig, y_key, y_s, y_k = W.live_note(amount=50_000)
q, q_sig, q_key, q_s, q_k = W.live_note(amount=48_400)
coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
W.blocks(2)
d = W.demand(y, y_sig, y_k, coin=coin, marker_value=100)
W.tick()
print("after the demand: spendable", W.D.spendable(), "| log:", W.D.log[-1])
try:
    W.D.withdraw_on_chain(q.hash(), signed(q_key, "withdraw on chain", q, []))
    print(f"reading {reading}: Q's request on the chain was PAID; spendable now {W.D.spendable()}")
except Refused as why:
    print(f"reading {reading}: Q's request was refused: {why}")
for _ in range(14):
    W.blocks(1)
    if W.chain.spender(d.txid, 0): break
for _ in range(6):
    W.blocks(1)
print("verdict on Y's demand:", W.verdict(d), "| answer in chain:", W.chain.spender(d.txid, 0) is not None)
print("log tail:", [l for l in W.D.log if "could not" in l or "waits" in l][-2:])
W.close()

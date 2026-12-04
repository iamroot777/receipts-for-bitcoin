"""F2. A payment over Lightning for a note with a long window holds back the payment for a demand on a note
with a short one, past that demand's window.

Rule D12 (SPEC section 15): "a payment that answers a demand leaves what the notes with a payment over
Lightning under way may need: their answers can fall due within a few blocks."
driver_tests.py, an_answer_on_one_note_leaves_what_payments_under_way_need: "the payment that answers the
demand waits until it leaves enough for that note."

How long it waits is the longest wait of the OTHER note's payment, which rule D5 reckons from the OTHER
note's window. With one window for every note the wait fits (the count of SPEC section 15 holds for it).
A note keeps the window it was signed with, and a keeper may sign its later notes with a longer one (hole 30,
`a_note_keeps_the_window_it_was_signed_with`). Then the wait can be longer than the whole window of the
note that is demanded.

Here: an honest user holds a note of 50,000 sats signed with a window of 20 blocks. The keeper then chooses a
window of 60 for its new notes and starts its software again, as in the project's own test. An attacker
deposits 60,000, gets a note with a window of 60, and has it paid over Lightning to a node of its own that
holds the payment (allowed for 60 - 3 - 9 = 48 blocks). The keeper holds 100,000 sats on the chain. The honest
user demands. Nobody has demanded the attacker's note. The keeper holds the demanded 50,000 the whole time
and does not pay it: it would leave less than the attacker's note "may need". After 20 blocks the honest user
takes the marker back. The attacker then takes its payment over Lightning and has lost nothing.

control: the attacker's payment is not held -> the demand is paid and answered.
"""
from world import World, signed

from driver import Driver, invoice_details
from receipts import DEFAULT


def run(hold: bool):
    W = World(window=20, coins=1, coin=100_000)
    b, b_sig, b_key, b_s, b_k = W.live_note(50_000)  # the honest user's note, window 20
    W.K.window = 60  # the operator's new setting, for the notes signed from now on
    W.D = Driver(W.K, W.D.node, W.D.chain, W.D.coins, 3, 0, 3)  # the keeper's software, started again with it
    a, a_sig, a_key, a_s, a_k = W.live_note(60_000)  # the attacker's note, window 60
    assert (b.window, a.window) == (20, 60)
    if hold:
        own = W.net.node("the attacker's own node", own_software=True)
        inv = own.invoice(a.amount, payment_hash=a.release, final_wait=W.D.longest_wait_for(a.window))
        W.D.withdraw(a.hash(), inv, signed(a_key, "withdraw", a, invoice_details(inv)))
        print(f"  the attacker's payment over Lightning is held, for up to {inv.final_wait} blocks; "
              f"the keeper could spend {W.D._can_spend()} sats on the chain")
    d = W.demand(b, b_sig, b_k)
    W.tick()
    demanded = W.chain.get_tx(d.txid)[1]
    took = False
    while not took and W.chain.spender(d.txid, 0) is None:
        W.chain.mine(1)
        took = W.take_back(b, b_key, d)  # valid only once the window of 20 blocks is over
        W.tick()
    row = W.row(d)
    print(f"  demand in block {demanded}, marker spent in block {row['answer_height']}: {row['outcome']}")
    print(f"  paid to the demanded note: {W.paid_to(b)} sats; the keeper could still spend {W.D._can_spend()} sats; "
          f"audit: {W.K.audit()}")
    held_back = [line for line in W.D.log if "could not pay a demand" in line and "D12" in line]
    print(f"  the keeper's log: 'could not pay a demand ... (rule D12)' {len(held_back)} times")
    if hold:
        print(f"  the attacker's note is still {W.K.recs[a.hash()].state!r}; no demand was ever made on it")
        own.settle(a_s)  # the attacker takes its money over Lightning: it has lost nothing
        W.tick()
        print(f"  the attacker then takes the payment: its note is {W.K.recs[a.hash()].state!r}")
    W.close()
    return row["outcome"]


print("control: the attacker's payment is not held")
control = run(False)
print("attack: the attacker's node holds the payment")
attack = run(True)
assert control != DEFAULT and attack == DEFAULT, (control, attack)
print("RESULT: DEFAULT on a demand for 50,000 sats, on a keeper that held 100,000 on the chain throughout")

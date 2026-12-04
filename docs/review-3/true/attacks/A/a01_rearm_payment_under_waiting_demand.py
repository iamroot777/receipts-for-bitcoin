"""a01: a second Lightning payment is started under a demand that is already waiting.

Rule D5 says: never start a payment that could still be open when an answer is due.
driver.py checks the invoice's wait against `longest_wait`, counted from NOW. That is only
enough if no demand on the note is already running. The driver leans on this: a note with a
waiting demand is never live outside `step`. `Driver._pay` breaks it. After it sends any
payment it calls `_look_at_payments()`, which tells the books about EVERY payment that has
ended, for any note, and does not answer demands afterwards. So between two blocks a note
can go: paying -> live -> paying again, with its demand still waiting.

The user:
  1. asks to withdraw note 1 to an invoice of its own node, which holds the payment;
  2. posts a demand on note 1. The keeper waits (rule K9);
  3. some blocks later, between two blocks: refuses the held payment, asks for any other
     payment (here a withdrawal of a second, small note to an invoice nobody knows, which
     fails at once and costs nothing), then asks to withdraw note 1 again to a second
     invoice with the longest wait the keeper allows;
  4. the new payment is still open when the window of the old demand ends. The user takes
     the marker back: DEFAULT, with a proof file that checks. Then it takes the payment too.

Four runs:
  A  the keeper's driver runs `step` at every block, as rule D7 and driver.py say;
  B  `step` after every single event, which is what World.tick does in driver_tests.py:
     there step 3 does not work, so the random attacker of driver_tests.py cannot reach it;
  C  as A, with one line added IN MEMORY (proto/ is not touched): `_pay` answers demands
     after it has looked at payments. This way in is then closed;
  D  a second way into the same state, with the line of run C still in place, run once with
     `step` at every block and once with `step` after every event as well. The keeper has
     no coin for three blocks. A paying answer that cannot be sent is told to the books
     as never sent (rule D7), so the note is live again with its demand still waiting. The
     user asks for a withdrawal with the longest wait. Coins arrive with most of the window
     left, and the keeper can only wait. (driver_tests.py shows the same shortage ending in
     PAID when the user does nothing.) So the cause is rule D5 itself, not one line.
"""
from _world import World, invoice_details, signed
from btc import sha256
from driver import Driver
from lightning import Invoice
from proof import build_default_proof, verify_default_proof


def run(step_after_every_event: bool):
    W = World(window=12, answer_margin=2, tag="a01")
    L = W.D.longest_wait
    n1, sig1, key1, s1, k1 = W.live_note(50_000)
    n2, sig2, key2, s2, k2 = W.live_note(1_000)
    mine_a, mine_b = W.net.node("user-node-a", own_software=True), W.net.node("user-node-b", own_software=True)

    inv = mine_a.invoice(n1.amount, payment_hash=n1.release, final_wait=L)
    W.D.withdraw(n1.hash(), inv, signed(key1, "withdraw", n1, invoice_details(inv)))
    W.tick()
    d = W.demand(n1, sig1, k1)
    W.tick()
    h_demand = W.chain.get_tx(d.txid)[1]
    assert W.verdict(d) == "OPEN" and W.K.recs[n1.hash()].state == "paying"
    W.blocks(3)

    # ---- between two blocks ----
    mine_a.cancel(n1.release)  # the payee refuses payment 1. It is over for good.
    if step_after_every_event:
        W.tick()
    nobody = Invoice("a node that does not exist", n2.release, n2.amount, final_wait=3)
    W.D.withdraw(n2.hash(), nobody, signed(key2, "withdraw", n2, invoice_details(nobody)))  # fails at once
    between = (W.K.recs[n1.hash()].state, W.K.recs[n2.hash()].state)
    if step_after_every_event:
        W.tick()
    inv_b = mine_b.invoice(n1.amount, payment_hash=n1.release, final_wait=L)
    try:
        W.D.withdraw(n1.hash(), inv_b, signed(key1, "withdraw", n1, invoice_details(inv_b)))
        rearmed = "yes"
    except Exception as e:
        rearmed = f"refused ({e})"
    h_rearm = W.chain.height
    # ---- blocks pass, the keeper awake at each ----
    W.tick()
    while W.verdict(d) == "OPEN":
        W.blocks(1)
    v = W.verdict(d)
    print(f"   window {W.K.window}, longest wait {L}, demand in block {h_demand}; between blocks note 1 / note 2 were {between};"
          f" second payment at height {h_rearm}: {rearmed}")
    print(f"   at height {W.chain.height} the watcher says {v}; books: note 1 is {W.K.recs[n1.hash()].state!r}; audit: {W.K.audit()}")
    if v != "OVERDUE":
        return v
    assert W.take_back(n1, key1, d)
    row = W.row(d)
    print(f"   the user takes the marker back: {row['outcome']}: {row['detail']}")
    ok, why = verify_default_proof(build_default_proof(W.chain, n1, sig1, d.txid), W.chain.merkle_root,
                                   keeper=W.keeper_key.pub)
    print(f"   default proof checks: {ok}")
    got = mine_b.settle(s1)  # and now the user takes the payment as well
    W.tick()
    print(f"   then the user takes the Lightning payment: {got} sats; books: note 1 is {W.K.recs[n1.hash()].state!r}")
    assert sha256(s1) == n1.release and got == n1.amount and ok
    return row["outcome"]


print("A. the keeper runs step() at every block (rule D7):")
a = run(step_after_every_event=False)
print("B. the keeper runs step() after every single event:")
b = run(step_after_every_event=True)
print("C. as A, with `_pay` answering demands after it has looked at payments (patched in memory only):")
original = Driver._pay


def _pay_then_answer(self, note_hash, payment_hash, inv):
    original(self, note_hash, payment_hash, inv)
    self._answer_demands()


Driver._pay = _pay_then_answer
try:
    c = run(step_after_every_event=False)
finally:
    Driver._pay = original


def run_short_of_coins(step_after_every_event: bool):
    W = World(window=12, answer_margin=2, tag="a01d")
    L = W.D.longest_wait
    n, sig, key, s, k = W.live_note(50_000)
    spare, W.D.coins.coins = W.D.coins.coins, []  # no coin on the chain for now
    d = W.demand(n, sig, k)
    W.tick()
    W.blocks(2)
    h_demand, state = W.chain.get_tx(d.txid)[1], W.K.recs[n.hash()].state
    node = W.net.node("user-node-d", own_software=True)
    inv = node.invoice(n.amount, payment_hash=n.release, final_wait=L)
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))  # between two blocks
    if step_after_every_event:
        W.tick()
    W.D.coins.coins = spare  # the coins arrive
    if step_after_every_event:
        W.tick()
    left = h_demand + W.K.window - 1 - W.chain.height
    while W.verdict(d) == "OPEN":
        W.blocks(1)
    print(f"   demand in block {h_demand}; the note was {state!r} with its demand waiting; withdrawal asked at height {h_demand + 2};"
          f" coins back with {left} blocks of the window left")
    v = W.verdict(d)
    took = v == "OVERDUE" and W.take_back(n, key, d)
    print(f"   the watcher says {v}; books: note is {W.K.recs[n.hash()].state!r}; take-back accepted: {took}; verdict {W.verdict(d)}")
    return W.verdict(d)


Driver._pay = _pay_then_answer
try:
    print("D. no coin for three blocks, then coins; `_pay` still patched as in C; step() at every block:")
    dd = run_short_of_coins(step_after_every_event=False)
    print("D. the same, with step() after every single event as well:")
    de = run_short_of_coins(step_after_every_event=True)
finally:
    Driver._pay = original
print(f"RESULT  A per block: {a}   B per event: {b}   C per block, patched: {c}   D second way in, patched: {dd}, and per event: {de}")
assert a == "DEFAULT" and b == "PAID" and c == "PAID" and dd == "DEFAULT" and de == "DEFAULT", (a, b, c, dd, de)

"""Whoever paid you can have your note paid on the chain, without ever having seen it.

The page: "Anybody can post for the others, as anybody can post a single demand." A single demand's marker is the hash of a script with the note's hash, the
window and the USER'S KEY in it. Only somebody who has the note can make one. An entry in a group's list is the activation secret and 4 bytes of the
note's hash. Whoever pays the invoice of a deposit (SPEC 6.7, receiving) has both: the payment gives the secret, and the invoice says "receipt <hash>".

So one payer who has paid many people's wallets at one keeper puts all of their notes into one list. They did not join anything. The keeper is honest: it
pays every one of them on the chain. From that moment none of them can be withdrawn over Lightning, split, or used to pay an invoice.
"""
from group_keeper import *
from driver_tests import invoice_details
from receipts import note_named_in, spend_payout

W = GroupWorld(window=30, coins=8)
VICTIMS, AMOUNT = 100, 2_000
payer = W.net.node("the payer's wallet")
victims, what_the_payer_has = [], []
for i in range(VICTIMS):
    key = W.user("victim")
    s = sha256(b"release" + key.pub)
    n, sig, inv = W.D.deposit(key.pub, AMOUNT, sha256(s), f"victim {i}")  # the victim asks its keeper for an invoice and hands it to the payer
    p = payer.pay(inv)
    victims.append((n, sig, key, s, p.secret))
    what_the_payer_has.append((inv, p.secret))  # and nothing else: not the note, not the victim's key
W.tick()
gone = victims[:20]  # these have withdrawn their notes over Lightning already, each to a wallet of their own
for n, sig, key, s, k in gone:
    inv = W.net.node(f"wallet of {n.label}").invoice(n.amount, secret=s, final_wait=3)
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
W.blocks(4)

entries = [(secret, note_named_in(inv.description)) for inv, secret in what_the_payer_has]
attacker = Key("the payer")
marker = 1_500 + 300 * (VICTIMS - 1)  # the keeper's terms are the same for everybody, and the payer's own note has them too
g = Group(W.keeper_key, attacker, 30, GRACE, entries, marker)
d = g.demand(W.chain.faucet(p2wsh(W.purse_script), 1_000_000), W.purse, W.purse_script, p2wsh(W.purse_script), round((160 + len(g.listed)) * RATE))
assert W.chain.submit(d).ok
W.tick()
live = victims[20:]
assert all(W.paid_to(n) == AMOUNT for n, *_ in live), "an honest keeper has paid them all on the chain"

refused = 0
for n, sig, key, s, k in live:
    inv = W.net.node(f"wallet of {n.label}").invoice(n.amount, secret=s, final_wait=3)
    try:
        W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    except Refused as why:
        refused, last = refused + 1, why
W.blocks(8)
answer = W.chain.spender(d.txid, 0)[0]
shown = [data for kind, data in items(one_push(answer.vout[1].spk)) if kind == EV_SECRET]
print(f"{VICTIMS} people were paid {AMOUNT:,} sats each by one payer. The payer had their invoices and the proofs of payment, and no note.")
print(f"One transaction of {d.vsize:,} vbytes, and the {len(live)} whose notes are live hold a coin on the chain. {refused} of {len(live)} withdrawals over Lightning are "
      f"refused: {last}")
print(f"The other {len(gone)} had withdrawn over Lightning. The keeper has to show how: its answer publishes {len(shown)} secrets of their payments, and whoever passed "
      "one on knows its hash")
assert refused == len(live) and set(W.verdicts(live, d)) == {PAID_EARLIER} and set(W.verdicts(gone, d)) == {SETTLED}
assert {sha256(x) for x in shown} == {n.release for n, *_ in gone} and all(W.net.node(f"wallet of {n.label}").settled.get(n.release) == AMOUNT for n, *_ in gone)

n, sig, key, s, k = live[0]
txid, vout, value, _h = W.chain.outputs_to(n.pay_spk())[0]
move = spend_payout(n, key, (txid, vout, value), p2wsh(W.purse_script)).vsize
print(f"\nTo move that coin takes {move} vbytes. What is left of {AMOUNT:,} sats, and what it cost the payer for each of them:")
for times in (1, 3, 10):
    rate = RATE * times
    cost = d.vsize * rate / VICTIMS + marker / VICTIMS
    print(f"  at {rate:5.1f} sats per vbyte: {max(0, AMOUNT - move * rate):6,.0f} sats left of {AMOUNT:,}; the payer spent {cost:5,.0f} for each")

# The fix that is proposed: the four bytes are those of the hash of the note's own marker script, which has the user's key in it. The invoice does not show them.
def name_of(note):
    return sha256(marker_script(note))[:NAME]


payers = {secret + note_hash[:NAME] for secret, note_hash in entries}
owners = {k + name_of(n) for n, _sig, _key, _s, k in victims}
fit = sum(k + name_of(n) in payers for n, _sig, _key, _s, k in victims), sum(k + name_of(n) in owners for n, _sig, _key, _s, k in victims)
print(f"\nWith the first four bytes of the hash of the note's own marker script in place of those of the note's hash: the payer's entries fit {fit[0]} of {VICTIMS} notes, the owners' {fit[1]}")
assert fit == (0, VICTIMS)

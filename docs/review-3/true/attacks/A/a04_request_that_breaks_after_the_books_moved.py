"""a04: a withdrawal request that breaks the driver after the books have been told "paying".

`Driver.withdraw` and `Driver.pay` first call `begin_withdrawal` / `begin_payment`, which
move the note to "paying". Then `_pay` checks the invoice. If a check refuses, the books are
told the payment failed. But only `Refused` is caught. Anything else that goes wrong between
"begin" and the moment the payment is on record in `self.flights` leaves the note "paying"
with no payment anywhere, and nobody will ever tell the books it failed.

Rule K9 then makes every demand on the note wait, for ever. The window runs out: DEFAULT.
The books' own audit sees nothing wrong.

The owner of a note can cause it with an invoice whose fields are of the wrong kind. The
request is signed by the note's key, as rule D6 asks, so this is a user against the keeper.
driver.py itself says a request "that cannot even be read is refused like any other: it is
text from a stranger". These can be read far enough to sign, and not far enough to pay.

A real Lightning node can fail a "pay" call for many reasons (no route, node busy). Any such
error that is not `Refused` would do the same. That part is argued, not run: there is no node.
"""
from _world import World, invoice_details, signed
from lightning import Invoice
from proof import build_default_proof, verify_default_proof

NAN = float("nan")
cases = [
    ("the wait is missing (None)", dict(final_wait=None)),
    ("the wait is text ('6')", dict(final_wait="6")),
    ("the payee is a list", dict(payee=["user-node"])),
    ("the wait is not a number (NaN)", dict(final_wait=NAN)),
]
results = []
for what, wrong in cases:
    W = World(window=12, answer_margin=2, tag="a04")
    n, sig, key, s, k = W.live_note(50_000)
    mine = W.net.node("user-node", own_software=True)
    good = mine.invoice(n.amount, payment_hash=n.release, final_wait=6)
    fields = dict(payee=good.payee, payment_hash=good.payment_hash, amount=good.amount, final_wait=good.final_wait)
    fields.update(wrong)
    inv = Invoice(**fields)
    try:
        W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
        raised = "nothing"
    except Exception as e:  # a server answers this one request with an error and carries on
        raised = f"{type(e).__name__}: {e}"
    rec = W.K.recs[n.hash()]
    flights = len(W.D.flights)
    d = W.demand(n, sig, k)
    while W.verdict(d) == "OPEN":
        W.blocks(1)
    v = W.verdict(d)
    took = v == "OVERDUE" and W.take_back(n, key, d)
    final = W.verdict(d)
    held = len(mine.held(n.release))
    proof_ok = took and verify_default_proof(build_default_proof(W.chain, n, sig, d.txid), W.chain.merkle_root,
                                             keeper=W.keeper_key.pub)[0]
    print(f"--- {what}\n   withdraw raised {raised[:70]}\n   books: note is {rec.state!r}; payments the driver watches: {flights};"
          f" payments the user's node holds: {held}; audit: {W.K.audit()}\n   watcher after the window: {v}; take-back accepted: {took};"
          f" verdict: {final}; default proof checks: {proof_ok}")
    results.append((what, final))
print("RESULT ", "; ".join(f"{w}: {v}" for w, v in results))
assert all(v == "DEFAULT" for _, v in results[:3]), results

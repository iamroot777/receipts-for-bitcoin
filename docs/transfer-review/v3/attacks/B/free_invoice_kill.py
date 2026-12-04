"""free_invoice_kill.py: the software drops a deposit invoice before the books have checked anything.

The proposal: "Before the books hear of a note that names an invoice of the keeper's own, the keeper's
Lightning node is told to drop that invoice." The books then check, and may refuse. A dropped invoice
is not given back (on LND a cancelled invoice keeps its hash; here nothing re-creates it).

Eve has no money with the keeper. She asks for a deposit note for a key of her own, which anyone may
do and which costs nothing, and never pays for it. She signs a request to turn that sleeping note into
a pay note that names Bob's invoice. The software checks her signature (D6), drops Bob's invoice at the
node, and hands the request to the books. The books refuse: her note is not live (K1). Bob's invoice
is now dead for every payer outside the keeper, and nothing in the books says so.

The proposal's own table has the costly version of this ("a stranger names it in a pay note of its own
and never goes on"), which needs a live note at least as large as Bob's. This one needs nothing, and it
works on any deposit invoice a stranger gets to see: the receive flow of SPEC 6.7 too, which has no
transfer in it.
"""
from proposal import Refused, World, sha256, signed, spec_details
from lightning import FAILED, SUCCEEDED

W = World(tag="fk")
bob = W.user("bob")
d, d_sig, inv = W.D.deposit(bob.pub, 20_000, sha256(sha256(b"bob release")), "bob")  # SPEC 6.7: Bob will be paid by Carol
eve = W.user("eve")
e, e_sig, _e_inv = W.D.deposit(eve.pub, 20_000, sha256(sha256(b"eve release")), "eve")  # free, never paid
specs = [{"user": eve.pub, "amount": 20_000, "release": sha256(b"eve pay release"), "payout": inv.payment_hash}]
try:
    W.D.reissue(e.hash(), specs, signed(eve, "reissue", e, spec_details(specs)))
    print("Eve's request was accepted (not expected)")
except Refused as why:
    print("Eve's request refused by the books:", why)
names = [h for h, r in W.K.recs.items() if r.note.payout == inv.payment_hash]
print("notes in the books that name Bob's invoice:", len(names), "| invoice still at the node:", inv.payment_hash in W.D.node.invoices)
carol = W.net.node("carol").pay(inv)
W.tick()
print("Carol pays Bob's invoice over Lightning:", carol.state, "-", carol.why, "| Bob's note:", W.K.recs[d.hash()].state)
print("Eve's cost: 0 sats; her note is still", W.K.recs[e.hash()].state)
assert carol.state == FAILED and not names
W.close()

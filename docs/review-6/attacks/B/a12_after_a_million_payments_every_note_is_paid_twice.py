"""After its node's millionth payment the keeper's software calls every payment under way failed, and pays the note again.

`LndNode.payments` asks LND for `max_payments: 1_000_000` and gives no offset. LND's list is "always oldest first" (lightning.proto, quoted
in the project's own lightning_sources.json), so the reply holds the oldest million, and a newer payment is not in it. `_look_at_payments`
reads a payment that is not in the reply as "never sent at all" and tells the books that it failed (rule D4). The note is owed again while
its payment goes through. `LndNode.settled` asks for `num_max_invoices: 1_000_000` the same way: a deposit paid after the millionth invoice
is never seen, and anybody may ask for invoices for nothing.

WHAT IS RUN HERE: the keeper's books and software and the project's own LND adapter. LND's list of payments is a stub that answers with the
oldest `max_payments` rows. That LND does so is read from its API file and not tried on a node.
"""
from common import *
from lnd_node import LndInvoice, LndNode

W = World(window=144)


class Lnd:
    """As much of the keeper's LND node as a payment needs. The payee decides when a payment is taken."""

    def __init__(self, before):
        old = {"payment_hash": "00" * 32, "status": "SUCCEEDED", "payment_preimage": "", "value_sat": "1000", "htlcs": []}
        self.rows, self.text, self.out = [old] * before, {}, 0

    def call(self, method, path, body=None, params=None, timeout=60):
        if path.startswith("/v1/payreq/"):
            return self.text
        if path == "/v1/payments":
            return {"payments": self.rows[:params["max_payments"]]}  # oldest first
        if path == "/v1/invoices":
            return {"invoices": []}
        raise AssertionError((method, path))

    def first(self, method, path, body=None, timeout=60):
        row = {"payment_hash": self.text["payment_hash"], "status": "IN_FLIGHT", "value_sat": self.text["num_satoshis"], "htlcs": []}
        self.rows.append(row)
        return row

    def taken(self, secret):
        self.rows[-1].update(status="SUCCEEDED", payment_preimage=secret.hex())
        self.out += int(self.rows[-1]["value_sat"])


print(__doc__.split("\n")[0])
for before in (0, 999_999, 1_000_000):
    n, sig, key, s, k = W.live_note(50_000)
    lnd = Lnd(before)
    node = LndNode.__new__(LndNode)
    node.name, node.rest, node.pubkey, node.learned = "keeper", lnd, "02" + "11" * 32, {}
    stand_in, W.D.node = W.D.node, node
    payee = "03" + "22" * 32
    lnd.text = {"destination": payee, "payment_hash": n.release.hex(), "num_satoshis": "50000", "num_msat": "50000000", "cltv_expiry": "40", "description": ""}
    inv = LndInvoice(payee, n.release, 50_000, "", 40, "lnbcrt...")
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))  # an ordinary withdrawal. The payment is on its way
    at_once = W.K.recs[n.hash()].state
    d = W.demand(n, sig, k)  # the user demands while its own node holds the payment
    W.look()
    lnd.taken(s)  # and then its node takes it
    W.blocks(8)
    print(f"  payments the node had made before: {before:>9,}: right after the request the books say {at_once!r}; paid over Lightning {lnd.out:,}, on the chain "
          f"{W.paid_to(n):,}, for one note of {n.amount:,}; the demand reads {W.verdict(d)}; audit {W.K.audit()}", flush=True)
    both = (lnd.out, W.paid_to(n))
    W.D.node = stand_in
assert both == (50_000, 50_000)

# The same for invoices. Anybody may ask for a deposit, and each one leaves an invoice at the keeper's node (SPEC 12.16, hole 42).
import base64


class Invoices(Lnd):
    def __init__(self, before):
        super().__init__(0)
        self.made = [{"r_hash": base64.b64encode(bytes(32)).decode(), "state": "OPEN"}] * before

    def call(self, method, path, body=None, params=None, timeout=60):
        if (method, path) == ("POST", "/v1/invoices"):
            h = sha256(base64.b64decode(body["r_preimage"]))
            self.made.append({"r_hash": base64.b64encode(h).decode(), "state": "OPEN", "value": body["value"]})
            self.text = {"destination": "02" + "11" * 32, "payment_hash": h.hex(), "num_satoshis": str(body["value"]), "num_msat": str(1000 * body["value"]),
                         "cltv_expiry": "80", "description": body["memo"]}
            return {"payment_request": "lnbcrt..."}
        if path == "/v1/invoices":
            return {"invoices": self.made[:params["num_max_invoices"]]}  # oldest first
        return super().call(method, path, body, params, timeout)


for before in (999_999, 1_000_000):
    lnd = Invoices(before)
    node = LndNode.__new__(LndNode)
    node.name, node.rest, node.pubkey, node.learned = "keeper", lnd, "02" + "11" * 32, {}
    stand_in, W.D.node = W.D.node, node
    key = W.user("user")
    n, sig, inv = W.D.deposit(key.pub, 50_000, sha256(b"r%d" % before), "deposit")
    lnd.made[-1].update(state="SETTLED", amt_paid_sat="50000")  # the user has paid
    W.blocks(5)
    print(f"  invoices the node had made before: {before:>9,}: a deposit that was paid is {W.K.recs[n.hash()].state!r} in the books five blocks later", flush=True)
    W.D.node = stand_in
assert W.K.recs[n.hash()].state == DORMANT
W.close()

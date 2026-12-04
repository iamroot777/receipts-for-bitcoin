"""lnd_invoice_two_readings.py: the driver checks an invoice's fields; LND pays the invoice's text.

With LND (proto/lnd_node.py), an invoice reaches the keeper's software as an LndInvoice: four fields
(payee, payment_hash, amount, final_wait) and the BOLT 11 text, `payment_request`. Rules D2, D3 and
D5, and the owner's signature (rule D6, `invoice_details`), look at the four fields only.
`LndNode.pay` sends LND the text only. `LndNode.payment` then looks for a payment under the hash in
the fields. Nothing checks that the fields are what the text says.

So the text can name another payee, another hash and another amount. LND pays what the text says.
The driver then finds no payment for the note's hash, calls the payment failed (rule D4, "knows of
no such payment at all"), and the note is owed again.

This runs the repository's own driver.py, keeper.py and lnd_node.py, unchanged, against a fake of
LND's REST interface, as `ln_tests.py --plumbing` does. The fake does one thing that matters: it
pays the invoice its payment_request names (its payee, its hash, and its own amount when it states
one). That is what LND's SendPaymentV2 does with a payment_request (router.proto, from memory: not
checked here, no network). No LND was run.

Two attackers:
  A. a stranger who saw one withdrawal request the note's owner signed. The signature covers the
     four fields and not the text, so the stranger puts its own invoice's text under them;
  B. the note's owner, whose text states ten times the note's amount.

Run from anywhere:  python3 attacks/lnd_invoice_two_readings.py
"""
import base64
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import world  # noqa: E402,F401  (puts proto/ on the path)

from btc import Key, p2wsh, sha256, single_key_script  # noqa: E402
from chain import Chain  # noqa: E402
from driver import Coins, Driver, invoice_details, request_message  # noqa: E402
from keeper import DEAD, LIVE, Keeper  # noqa: E402
from lnd_node import LndInvoice, LndNode  # noqa: E402


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


class FakeNetwork:
    """Payment requests and the nodes they name. Decoding a request is a lookup here: a stand-in for BOLT 11."""

    def __init__(self):
        self.requests = {}  # text -> {"dest", "hash", "amount", "cltv", "memo"}
        self.nodes = {}  # pubkey -> FakeRest
        self.n = 0

    def new_request(self, dest: str, h: bytes, amount: int, cltv: int, memo: str = "") -> str:
        self.n += 1
        text = f"lnbcrt-fake-{self.n}"
        self.requests[text] = {"dest": dest, "hash": h, "amount": amount, "cltv": cltv, "memo": memo}
        return text

    def deliver(self, text: str, amount: int):
        """A payment for this request reaches its payee. Returns the secret if the payee takes it, else None."""
        r = self.requests[text]
        payee = self.nodes.get(r["dest"])
        if payee is None:
            return None
        inv = payee.invoices.get(r["hash"])
        if inv is None or inv["state"] != "OPEN" or (r["amount"] and amount < r["amount"]):
            return None
        inv["state"], inv["amt_paid_sat"] = "SETTLED", amount
        return payee.preimages[r["hash"]]


class FakeRest:
    """The parts of LND's REST interface that lnd_node.py calls, for one node."""

    def __init__(self, net: FakeNetwork, pubkey: str):
        self.net, self.pubkey = net, pubkey
        self.invoices = {}  # hash -> {"state", "amt_paid_sat"}
        self.preimages = {}
        self.payments = []  # oldest first
        self.sent_bodies = []
        net.nodes[pubkey] = self

    def add_invoice(self, preimage: bytes, amount: int, cltv: int = 40, memo: str = "") -> str:
        h = sha256(preimage)
        self.preimages[h] = preimage
        self.invoices[h] = {"state": "OPEN", "amt_paid_sat": 0}
        return self.net.new_request(self.pubkey, h, amount, cltv, memo)

    def call(self, method, path, body=None, params=None, timeout=60):
        if (method, path) == ("GET", "/v1/getinfo"):
            return {"identity_pubkey": self.pubkey, "chains": [{"chain": "bitcoin", "network": "regtest"}]}
        if (method, path) == ("POST", "/v1/invoices"):
            pre = base64.b64decode(body["r_preimage"])
            text = self.add_invoice(pre, int(body["value"]), int(body.get("cltv_expiry", 40)), body.get("memo", ""))
            return {"r_hash": b64(sha256(pre)), "payment_request": text}
        if method == "GET" and path.startswith("/v1/payreq/"):
            import urllib.parse
            r = self.net.requests[urllib.parse.unquote(path[len("/v1/payreq/"):])]
            return {"destination": r["dest"], "payment_hash": r["hash"].hex(), "num_satoshis": str(r["amount"]),
                    "description": r["memo"], "cltv_expiry": str(r["cltv"])}
        if (method, path) == ("GET", "/v1/invoices"):
            return {"invoices": [{"r_hash": b64(h), "state": i["state"], "amt_paid_sat": str(i["amt_paid_sat"])}
                                 for h, i in self.invoices.items()]}
        if (method, path) == ("POST", "/v2/invoices/cancel"):
            h = base64.b64decode(body["payment_hash"])
            if self.invoices.get(h, {}).get("state") == "SETTLED":
                raise Exception("invoice already settled")
            if h in self.invoices:
                self.invoices[h]["state"] = "CANCELED"
            return {}
        if (method, path) == ("GET", "/v1/payments"):
            return {"payments": list(self.payments)}
        raise AssertionError(f"nothing planned for {method} {path}")

    def first(self, method, path, body=None, timeout=60):
        assert (method, path) == ("POST", "/v2/router/send"), path
        self.sent_bodies.append(dict(body))
        r = self.net.requests[body["payment_request"]]  # LND pays what the request names
        amount = r["amount"] or int(body.get("amt") or 0)
        lock = r["cltv"] + 3  # LND's padding, as ln_tests.py measured (40 asked, 43 locked)
        if body.get("cltv_limit") and lock > int(body["cltv_limit"]):
            p = {"payment_hash": r["hash"].hex(), "status": "FAILED", "value_sat": str(amount), "htlcs": [],
                 "failure_reason": "FAILURE_REASON_NO_ROUTE"}
        else:
            secret = self.net.deliver(body["payment_request"], amount)
            p = {"payment_hash": r["hash"].hex(), "value_sat": str(amount), "htlcs": [{"route": {"total_time_lock": lock}}],
                 **({"status": "SUCCEEDED", "payment_preimage": secret.hex()} if secret else
                    {"status": "FAILED", "failure_reason": "FAILURE_REASON_INCORRECT_PAYMENT_DETAILS"})}
        self.payments.append(p)
        return p


def lnd(net: FakeNetwork, pubkey: str) -> LndNode:
    """An LndNode, the repository's own class, in front of the fake. Built as ln_tests.py --plumbing builds one."""
    node = LndNode.__new__(LndNode)
    node.name, node.rest = pubkey[:8], FakeRest(net, pubkey)
    info = node.info()
    node.pubkey, node.learned = info["identity_pubkey"], {}
    return node


def pubkey_of(name: str) -> str:
    return Key(name).pub.hex()


def run(attacker: str):
    net = FakeNetwork()
    keeper_ln = lnd(net, pubkey_of("ln-keeper"))
    alice_ln = lnd(net, pubkey_of("ln-alice"))
    mallory_ln = lnd(net, pubkey_of("ln-mallory"))
    chain = Chain()
    K = Keeper(Key("ln-two-readings-keeper"), 30, 1500)
    ks = single_key_script(K.key.pub)
    coins = Coins(K.key, [chain.faucet(p2wsh(ks), 1_000_000) for _ in range(4)])
    chain.mine(30)
    D = Driver(K, keeper_ln, chain, coins)

    # Alice deposits 50,000 sats over Lightning, the ordinary way.
    alice = Key("ln-alice-note-key")
    s = sha256(b"alice's release secret")
    n, sig, dep_inv = D.deposit(alice.pub, 50_000, sha256(s), "alice")
    k = net.deliver(dep_inv.payment_request, 50_000)
    assert k is not None and sha256(k) == n.activate
    D.step()
    assert K.recs[n.hash()].state == LIVE
    took_in = keeper_ln.rest.invoices[n.activate]["amt_paid_sat"]

    # Alice's own invoice for her withdrawal, and her signed request for it.
    real_text = alice_ln.rest.add_invoice(s, 50_000, cltv=20)
    real = alice_ln.decode(real_text)
    alice_sig = alice.sign_msg(request_message("withdraw", n.hash(), invoice_details(real)))

    rounds, out = [], []
    for i in range(3):
        if attacker == "stranger":
            # Mallory saw Alice's request. Same four fields, so Alice's signature fits; Mallory's own text.
            m_secret = sha256(b"mallory %d" % i)
            text = mallory_ln.rest.add_invoice(m_secret, 50_000, cltv=20)
            forged = LndInvoice(payee=real.payee, payment_hash=real.payment_hash, amount=real.amount,
                                description=real.description, final_wait=real.final_wait, payment_request=text)
            req_sig = alice_sig
        else:
            # Alice herself: the fields say her release hash and 50,000; the text says 500,000 to an invoice of hers.
            a_secret = sha256(b"alice other %d" % i)
            text = alice_ln.rest.add_invoice(a_secret, 500_000, cltv=20)
            forged = LndInvoice(payee=real.payee, payment_hash=real.payment_hash, amount=real.amount,
                                description=real.description, final_wait=real.final_wait, payment_request=text)
            req_sig = alice_sig
        D.withdraw(n.hash(), forged, req_sig)
        D.step()
        p = keeper_ln.rest.payments[-1]
        out.append(int(p["value_sat"]) if p["status"] == "SUCCEEDED" else 0)
        rounds.append((i + 1, p["status"], int(p["value_sat"]), net.requests[text]["dest"][:10],
                       K.recs[n.hash()].state))
    paid_over_ln = sum(out)
    # And the note is still owed: Alice withdraws it for real at the end.
    D.withdraw(n.hash(), real, alice_sig)
    D.step()
    final_state = K.recs[n.hash()].state
    paid_over_ln += int(keeper_ln.rest.payments[-1]["value_sat"]) if keeper_ln.rest.payments[-1]["status"] == "SUCCEEDED" else 0
    chain.engine.p.stdin.close()
    chain.engine.p.wait(timeout=10)
    return {"took in for the note": took_in, "rounds (n, LND status, sats, paid to, note state after)": rounds,
            "note state after Alice's real withdrawal": final_state, "keeper paid out over Lightning": paid_over_ln,
            "books' audit": K.audit(), "what LND was sent, last": keeper_ln.rest.sent_bodies[-2]}


if __name__ == "__main__":
    for who in ("stranger", "owner"):
        print(f"attacker: {who}")
        for key_, value in run(who).items():
            print(f"    {key_}: {value}")
        print()

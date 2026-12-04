"""The keeper's LND node may pay 100 sats of routing fee on top of every note, whatever its size. The user owns the hop.

Rule D3: pay exactly the note's amount. `LndNode.pay` sends LND a fixed `fee_limit_sat` of 100. Whoever receives a withdrawal
chooses the way to its own node (an invoice carries the hint for a private channel, and the owner of that channel sets its fee). So
a user whose node sits behind a second node of its own is paid the note, and up to 100 sats more for passing the payment on. Splitting
a note is free, the smallest note is 1,000 sats, and a deposit over a direct channel costs nothing: 10 % for each turn, from the
keeper's own money. The books never see it, and nothing pays it back. SPEC 12.22 asks the same question for payments on the
chain only, where the fee goes to a miner and not to the user.

WHAT IS RUN HERE: the keeper's books and software, the project's own LND adapter, and the requests it makes. LND itself is a stub: it
decodes what it made, settles at once, and charges for the hop what the request's `fee_limit_sat` allows, as LND's API describes that
field ("the maximum number of satoshis that will be paid as a fee of the payment"). No LND node was run.
"""
import base64

from common import *
from lnd_node import LndInvoice, LndNode


class Lnd:
    """One LND node behind LND's REST paths: the keeper's. The other side of every payment is the user."""

    def __init__(self, pubkey, hop_fee):
        self.pubkey, self.hop_fee = pubkey, hop_fee
        self.invoices, self.payments, self.texts = {}, [], {}  # its own invoices; payments it sent; every invoice text it can read
        self.balance, self.sent = 0, []

    def made(self, payee, h, sats, memo, wait=40):
        text = f"lnbcrt{len(self.texts)}"
        self.texts[text] = {"destination": payee, "payment_hash": h.hex(), "num_satoshis": str(sats), "num_msat": str(1000 * sats),
                            "description": memo, "cltv_expiry": str(wait)}
        return text

    def call(self, method, path, body=None, params=None, timeout=60):
        if (method, path) == ("POST", "/v1/invoices"):
            s = base64.b64decode(body["r_preimage"])
            h = sha256(s)
            self.invoices[h] = {"r_hash": base64.b64encode(h).decode(), "state": "OPEN", "secret": s, "value": body["value"]}
            return {"payment_request": self.made(self.pubkey, h, body["value"], body["memo"])}
        if path.startswith("/v1/payreq/"):
            return self.texts[path.rsplit("/", 1)[1]]
        if path == "/v1/invoices":
            return {"invoices": [{k: v for k, v in i.items() if k != "secret"} for i in self.invoices.values()]}
        if path == "/v1/payments":
            return {"payments": self.payments}
        raise AssertionError((method, path))

    def first(self, method, path, body=None, timeout=60):
        assert path == "/v2/router/send"
        self.sent.append(body)
        inv = self.texts[body["payment_request"]]
        sats, fee = int(inv["num_satoshis"]), self.hop_fee
        row = {"payment_hash": inv["payment_hash"], "value_sat": str(sats), "fee_sat": "0", "htlcs": []}
        if fee > int(body["fee_limit_sat"]):
            row.update(status="FAILED", failure_reason="FAILURE_REASON_NO_ROUTE")
        else:
            self.balance -= sats + fee
            row.update(status="SUCCEEDED", payment_preimage=USER_SECRETS[bytes.fromhex(inv["payment_hash"])].hex(), fee_sat=str(fee))
        self.payments.append(row)
        return row

    def user_pays(self, text):
        """The user pays an invoice of the keeper's over a direct channel: no fee. The user learns the secret."""
        i = self.invoices[bytes.fromhex(self.texts[text]["payment_hash"])]
        i.update(state="SETTLED", amt_paid_sat=str(i["value"]))
        self.balance += i["value"]
        return i["secret"]


USER_SECRETS = {}
W = World(window=144)
keeper_lnd = Lnd("02" + "11" * 32, hop_fee=100)
node = LndNode.__new__(LndNode)
node.name, node.rest, node.pubkey, node.learned = "keeper", keeper_lnd, keeper_lnd.pubkey, {}
W.D.node = node
print(__doc__.split("\n")[0])
turns, total_in = 3, 0
for turn in range(turns):
    key = W.user("user")
    s = sha256(b"release %d" % turn + key.pub)
    n, sig, inv = W.D.deposit(key.pub, 100_000, sha256(s), f"turn {turn}")
    keeper_lnd.user_pays(inv.payment_request)
    total_in += n.amount
    W.D.step()
    secrets = [sha256(b"small %d %d" % (turn, i)) for i in range(100)]
    specs = [{"user": key.pub, "amount": 1_000, "release": sha256(x)} for x in secrets]
    kids = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
    W.D.tell(s)
    for (c, _), x in zip(kids, secrets):
        USER_SECRETS[c.release] = x
        text = keeper_lnd.made("03" + "22" * 32, c.release, c.amount, "withdrawal")
        mine = LndInvoice("03" + "22" * 32, c.release, c.amount, "withdrawal", 40, text)
        W.D.withdraw(c.hash(), mine, signed(key, "withdraw", c, invoice_details(mine)))
        assert W.K.recs[c.hash()].state == DEAD
    print(f"  turn {turn + 1}: the user deposited 100,000 and withdrew 100 notes of 1,000; the keeper's Lightning balance is {keeper_lnd.balance:,} sats")
print(f"  one request to LND for a note of 1,000 sats: {{'fee_limit_sat': {keeper_lnd.sent[-1]['fee_limit_sat']}, 'cltv_limit': {keeper_lnd.sent[-1]['cltv_limit']}, ...}}")
print(f"  in {total_in:,}, out over Lightning {total_in - keeper_lnd.balance:,}; nothing is owed any more: "
      f"{all(r.state == DEAD for r in W.K.recs.values())}; the books' audit: {W.K.audit()}")
assert keeper_lnd.balance == -turns * 10_000
W.close()

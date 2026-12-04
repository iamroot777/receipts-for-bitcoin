"""lnd_node.py: a Lightning node for the keeper's software and the tests, answered by a real LND.

lightning.py is a stand-in for Lightning, built from the specifications. This file has the methods
of its Node that the keeper's software and the tests use, in front of an LND node on regtest that
`sh proto/ln.sh start` started. It talks to LND over LND's REST interface, with the node's own TLS
certificate and its admin macaroon, both read from .node/lnd/NAME/. What each call does is taken
from LND's own API files at v0.21.8-beta, and the passages relied on are listed in
lightning_sources.json.

Where a real node differs from the stand-in, and why it matters here:

- An invoice is a BOLT 11 payment request. Its amount, its payment hash and the wait it asks for at
  the last hop are read back from LND's decoding of the request, not taken from what was asked for.
- LND pays what an invoice's text says (router.proto, payment_request), while the keeper's rules and
  the owner's signature look at its fields. So an invoice is paid only if its text, read here by the
  payer's own node, says what its fields say, to the thousandth of a sat (rule D11).
- A payment's limit on how long its money may stay locked is LND's own cltv_limit, "an optional
  maximum total time lock for the route" (router.proto). That is rule D5's longest wait, kept by
  LND itself.
- A payment is followed through LND's list of payments. Hanging up on the call that sent it does
  not cancel it: unless a payment is sent as cancelable, its loop cannot be interrupted
  (router.proto, field cancelable).
- A held invoice that nobody settles is cancelled by LND itself, some blocks before its height
  (invoices.holdexpirydelta, 18 by default in sample-lnd.conf).
- LND gives its lists a page at a time, the oldest first (lightning.proto). So it is asked for what
  came after the payment or the invoice in question, and to the end (hole 52).
- A route may cost a fee, and whoever made the invoice chose its last hops. The keeper's node pays
  the note's amount and nothing on top (hole 53), so on LND it pays over routes that cost nothing.

Regtest only. A node that does not say it is on regtest is refused.
"""
import base64
import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional, Set

from btc import sha256
from lightning import FAILED, IN_FLIGHT, SECRET_BYTES, SUCCEEDED, Invoice, LightningError, Payment

LND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".node", "lnd")
STATES = {"SUCCEEDED": SUCCEEDED, "FAILED": FAILED, "IN_FLIGHT": IN_FLIGHT, "INITIATED": IN_FLIGHT}
PAGE = 1000  # how many payments or invoices LND is asked for at a time
FEE_LIMIT = 0  # sats of fee on top of a payment. 0 is "only zero-fee routes" (router.proto, fee_limit_sat)


def b64(b: bytes) -> str:
    """Every bytes field of LND's REST interface is base64 (LND, docs/rest/websockets.md)."""
    return base64.b64encode(b).decode()


@dataclass
class LndInvoice(Invoice):
    payment_request: str = ""  # the BOLT 11 text a payer's node pays


class Rest:
    """LND's REST interface for one node: TLS with that node's own certificate, and its admin macaroon."""

    def __init__(self, name: str):
        with open(os.path.join(LND, "nodes.json")) as f:
            where = json.load(f)[name]
        self.base = f"https://127.0.0.1:{where['rest']}"
        with open(os.path.join(where["dir"], "data", "chain", "bitcoin", "regtest", "admin.macaroon"), "rb") as f:
            self.headers = {"Grpc-Metadata-macaroon": f.read().hex(), "Content-Type": "application/json"}
        self.ctx = ssl.create_default_context(cafile=os.path.join(where["dir"], "tls.cert"))
        self.ctx.check_hostname = False  # the node's own certificate is the only one trusted, and it is checked

    def _request(self, method: str, path: str, body, params) -> urllib.request.Request:
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        data = None if body is None else json.dumps(body).encode()
        return urllib.request.Request(url, data=data, method=method, headers=self.headers)

    def call(self, method: str, path: str, body=None, params=None, timeout: int = 60) -> dict:
        try:
            with urllib.request.urlopen(self._request(method, path, body, params), context=self.ctx, timeout=timeout) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            raise LightningError(f"LND refused {method} {path}: HTTP {e.code}: "
                                 f"{e.read()[:400].decode(errors='replace')}") from None
        return json.loads(raw) if raw.strip() else {}

    def first(self, method: str, path: str, body=None, timeout: int = 60) -> dict:
        """For a call whose reply is a stream of messages: the first one. Then hang up.

        Each message of a stream comes as a JSON object with a "result" field, or "error"
        (docs/rest/websockets.md).
        """
        try:
            with urllib.request.urlopen(self._request(method, path, body, None), context=self.ctx, timeout=timeout) as r:
                for line in r:
                    if not line.strip():
                        continue
                    msg = json.loads(line)
                    if "error" in msg:
                        raise LightningError(f"LND refused {method} {path}: {msg['error']}")
                    return msg.get("result", msg)
        except urllib.error.HTTPError as e:
            raise LightningError(f"LND refused {method} {path}: HTTP {e.code}: "
                                 f"{e.read()[:400].decode(errors='replace')}") from None
        raise LightningError(f"LND closed {method} {path} without a message")


class LndNode:
    """One party's LND node, with the methods of lightning.Node that the keeper's software and the tests use."""

    def __init__(self, name: str):
        self.name, self.rest = name, Rest(name)
        info = self.info()
        networks = {c.get("network") for c in info.get("chains", [])}
        if networks != {"regtest"}:
            raise SystemExit(f"LND node {name} says it is on {sorted(networks)}. This file runs on regtest only.")
        self.pubkey: str = info["identity_pubkey"]
        self.learned: Dict[bytes, bytes] = {}  # in the stand-in, secrets a node saw as a hop; not followed here
        self.added: Dict[bytes, int] = {}  # payment hash of an invoice made here -> its place in LND's list
        self.sent_after: Dict[bytes, int] = {}  # payment hash -> the place of LND's last payment before the one for it was sent

    def info(self) -> dict:
        return self.rest.call("GET", "/v1/getinfo")

    # ---------------------------------------------------------------- being paid

    def invoice(self, amount: Optional[int], secret: Optional[bytes] = None, payment_hash: Optional[bytes] = None,
                description: str = "", final_wait: Optional[int] = None) -> LndInvoice:
        """An invoice of this node. With `secret`, the node takes a payment at once; with `payment_hash` alone it
        holds the payment until `settle` or `cancel` (a hold invoice).

        `final_wait`: the wait the invoice asks for at the last hop. If it is not given, LND chooses. The
        stand-in's default of 18 blocks, from BOLT 11, is not one LND makes: v0.21.8 refused it, saying
        "CLTV delta of 18 must be greater than minimum of 24".
        """
        if (secret is None) == (payment_hash is None):
            raise LightningError("an invoice needs a secret or a payment hash, and not both")
        wait = {} if final_wait is None else {"cltv_expiry": final_wait}
        if secret is not None:
            if len(secret) != SECRET_BYTES:
                raise LightningError("a payment secret is 32 bytes")
            payment_hash = sha256(secret)
            r = self.rest.call("POST", "/v1/invoices", {"value": amount or 0, "memo": description,
                                                          "r_preimage": b64(secret), **wait})
        else:
            r = self.rest.call("POST", "/v2/invoices/hodl", {"hash": b64(payment_hash), "value": amount or 0,
                                                               "memo": description, **wait})
        self.added[payment_hash] = int(r.get("add_index") or 1)
        inv = self.decode(r["payment_request"])
        if inv.payment_hash != payment_hash or inv.payee != self.pubkey:
            raise LightningError("LND made an invoice for another hash, or another node, than was asked")
        return inv

    def decode(self, payment_request: str) -> LndInvoice:
        """What a payment request says, as this node reads it.

        Whole sats only. LND states an amount in sats and in thousandths of a sat (lightning.proto, PayReq:
        num_satoshis and num_msat), and pays the second: an invoice for a part of a sat would be paid more than
        its amount in sats says (rule D11).
        """
        d = self.rest.call("GET", "/v1/payreq/" + urllib.parse.quote(payment_request, safe=""))
        sats = int(d.get("num_satoshis") or 0)
        if d.get("num_msat") is not None and int(d["num_msat"]) != sats * 1000:
            raise LightningError("the invoice asks for a part of a sat; this software pays and makes whole sats only "
                                 "(rule D11)")
        return LndInvoice(payee=d["destination"], payment_hash=bytes.fromhex(d["payment_hash"]),
                          amount=sats or None, description=d.get("description", ""),
                          final_wait=int(d.get("cltv_expiry") or 0), payment_request=payment_request)

    def _says(self, inv: "LndInvoice"):
        """Rule D11. Refused unless the invoice's text, as this node reads it, says what its fields say."""
        read = self.decode(inv.payment_request)
        if (read.payee, read.payment_hash, read.amount, read.final_wait) != \
                (inv.payee, inv.payment_hash, inv.amount, inv.final_wait):
            raise LightningError("the invoice's text says something else than the invoice the keeper's rules were "
                                 "shown, and LND pays the text (rule D11)")

    def _list(self, path: str, rows: str, most: str, after: int, **params) -> Iterator[dict]:
        """One of LND's lists from a place on, to its end. LND gives only so many at a time, and the oldest of them
        (lightning.proto, ListPaymentsRequest and ListInvoiceRequest): asked once for a great many from the start, it
        would leave out the newest, and those are the ones that matter."""
        while True:
            reply = self.rest.call("GET", path, params={**params, "index_offset": after, most: PAGE})
            page = reply.get(rows, [])
            yield from page
            if len(page) < PAGE:
                return
            after = int(reply["last_index_offset"])

    def _invoices(self, after: int = 0) -> List[dict]:
        return list(self._list("/v1/invoices", "invoices", "num_max_invoices", after))

    def invoices_over(self, hashes: Set[bytes]) -> Dict[bytes, bool]:
        """Which of these invoices of this node are over: True for one that was paid, False for one that nobody can pay
        any more. One that is open is left out. LND cancels an invoice when its time is up."""
        first = min((self.added.get(h, 1) for h in hashes), default=1)
        rows = [(base64.b64decode(i["r_hash"]), i.get("state")) for i in self._invoices(first - 1)]
        return {h: state == "SETTLED" for h, state in rows if h in hashes and state in ("SETTLED", "CANCELED")}

    def invoice_state(self, payment_hash: bytes) -> Optional[str]:
        """OPEN, SETTLED, CANCELED or ACCEPTED (held), or None for a hash this node has no invoice for."""
        found = [i for i in self._invoices() if base64.b64decode(i["r_hash"]) == payment_hash]
        return found[-1].get("state", "OPEN") if found else None

    @property
    def settled(self) -> Dict[bytes, int]:
        """Payment hash -> sats received, for every invoice of this node that was paid."""
        return {base64.b64decode(i["r_hash"]): int(i.get("amt_paid_sat") or 0)
                for i in self._invoices() if i.get("state") == "SETTLED"}

    def held(self, payment_hash: bytes) -> List[dict]:
        """The invoice for this hash, if a payment for it waits here for a decision (state ACCEPTED)."""
        return [i for i in self._invoices() if base64.b64decode(i["r_hash"]) == payment_hash and i.get("state") == "ACCEPTED"]

    def settle(self, secret: bytes) -> int:
        """Take the payment that waits for this secret. Returns the sats taken."""
        if len(secret) != SECRET_BYTES:
            raise LightningError("a payment opens to a 32-byte secret only")
        self.rest.call("POST", "/v2/invoices/settle", {"preimage": b64(secret)})
        return self.settled.get(sha256(secret), 0)

    def cancel(self, payment_hash: bytes):
        """Refuse the payment that waits for this hash, or cancel the invoice before anything arrives."""
        self.rest.call("POST", "/v2/invoices/cancel", {"payment_hash": b64(payment_hash)})

    def drop(self, payment_hash: bytes):
        """Rule D10. Cancel an invoice of this node for good. LND fails this for an invoice that was paid, and lets
        it succeed again for one already cancelled (invoices.proto, CancelInvoice)."""
        self.cancel(payment_hash)

    # ---------------------------------------------------------------- paying

    def pay(self, inv: Invoice, amount: Optional[int] = None, longest_wait: Optional[int] = None,
            through: Optional[List[str]] = None) -> Payment:
        """Send a payment for an invoice. Returns what LND says first: it may be over already, or in flight."""
        if not isinstance(inv, LndInvoice) or not inv.payment_request:
            raise LightningError("this is not an invoice a Lightning node can pay")
        self._says(inv)  # rule D11: LND pays the text, so the text must say what the rules were shown
        # Rule D3. Nothing on top of the amount: the invoice's owner chooses the last hops, and may own one that charges.
        body = {"payment_request": inv.payment_request, "timeout_seconds": 30, "fee_limit_sat": FEE_LIMIT,
                "no_inflight_updates": False}
        if inv.amount is None:
            if not amount:
                raise LightningError("a payment needs an amount")
            body["amt"] = amount
        elif amount is not None and amount != inv.amount:
            raise LightningError("LND pays an invoice's own amount, and this invoice states another")
        if longest_wait is not None:
            body["cltv_limit"] = longest_wait
        last = self.rest.call("GET", "/v1/payments", params={"include_incomplete": "true", "reversed": "true", "max_payments": 1})
        self.sent_after[inv.payment_hash] = int(last.get("last_index_offset") or 0)
        return self._payment(self.rest.first("POST", "/v2/router/send", body), inv.payee)

    def payments(self, hashes: Set[bytes]) -> Dict[bytes, Payment]:
        """This node's latest payment for each of these hashes. One it never sent a payment for is left out.

        LND is asked for its payments since the first of these was sent, which is one request as a rule.
        """
        wanted, first = {h.hex() for h in hashes}, min((self.sent_after.get(h, 0) for h in hashes), default=0)
        latest = {p["payment_hash"]: p for p in self._list("/v1/payments", "payments", "max_payments", first, include_incomplete="true")
                  if p.get("payment_hash") in wanted}  # the oldest first, says lightning.proto: the latest counts
        return {bytes.fromhex(h): self._payment(p) for h, p in latest.items()}

    def payment(self, payment_hash: bytes) -> Optional[Payment]:
        """This node's latest payment for a hash, or None if it never sent one."""
        return self.payments({payment_hash}).get(payment_hash)

    def _payment(self, p: dict, payee: str = "") -> Payment:
        state = STATES.get(p.get("status"), IN_FLIGHT)
        h = bytes.fromhex(p["payment_hash"])
        secret = None
        if state == SUCCEEDED:  # rule D4: a success counts only with the secret in hand, and the secret must fit
            secret = bytes.fromhex(p.get("payment_preimage") or "")
            if len(secret) != SECRET_BYTES or sha256(secret) != h:
                raise LightningError("LND reports a payment succeeded with a secret that does not open its hash")
        locks = [int((a.get("route") or {}).get("total_time_lock") or 0) for a in p.get("htlcs", [])]
        return Payment(payer=self.name, payee=payee, payment_hash=h, amount=int(p.get("value_sat") or 0),
                       expiry=max(locks, default=0) or None, state=state, secret=secret,
                       why=str(p.get("failure_reason", "")) if state == FAILED else "")

    # ---------------------------------------------------------------- setting up, for the tests

    def new_address(self) -> str:
        return self.rest.call("GET", "/v1/newaddress", params={"type": "WITNESS_PUBKEY_HASH"})["address"]

    def onchain_balance(self) -> int:
        return int(self.rest.call("GET", "/v1/balance/blockchain").get("confirmed_balance") or 0)

    def peers(self) -> set:
        return {p["pub_key"] for p in self.rest.call("GET", "/v1/peers").get("peers", [])}

    def connect(self, other: "LndNode"):
        with open(os.path.join(LND, "nodes.json")) as f:
            port = json.load(f)[other.name]["p2p"]
        self.rest.call("POST", "/v1/peers", {"addr": {"pubkey": other.pubkey, "host": f"127.0.0.1:{port}"},
                                              "perm": False, "timeout": 10})

    def open_channel(self, other: "LndNode", amount: int, push: int):
        self.rest.call("POST", "/v1/channels", {"node_pubkey": b64(bytes.fromhex(other.pubkey)),
                                                 "local_funding_amount": amount, "push_sat": push, "sat_per_vbyte": 2})

    def channels(self) -> List[dict]:
        return self.rest.call("GET", "/v1/channels").get("channels", [])

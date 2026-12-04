"""lightning.py: a stand-in for Lightning, honest about what it is.

chain.py does this job for Bitcoin. This file does it for Lightning: just
enough of the real rules to run every flow, and every attack, that this
protocol's claims lean on. No node, no channels, no network.

What it models, each from the Lightning specifications (BOLT 2, 3, 4, 11):

- An invoice names a payment hash. It may name an amount, or none (BOLT 11).
- A payment is money locked to that hash until a block height. The payee
  takes it by showing the secret behind the hash, which is 32 bytes and no
  other length (BOLT 3). From that moment the payer holds the secret.
- If the payee does not take it, the payment fails when its height is
  reached and the money goes back (BOLT 2).
- An honest payee's node refuses a payment for less than the invoice asks,
  and should refuse one for more than twice as much (BOLT 4). It refuses a
  payment for a hash it does not know (BOLT 4), so a node can drop an invoice
  that nobody has paid yet.
- A payee can run its own software. It can then hold a payment and decide
  later, take it at the last moment, or take a payment of any size for a
  hash whose secret it knows. Nothing in the network stops any of that.
- Every node a payment passes through learns the secret when the payee
  takes the money (BOLT 2).

What it leaves out: channels and their balances, routes and fees, payments
in several parts, the gossip network, errors in transit, and a payee that
goes silent so that a payment has to be settled on the chain. The last one
matters here: it is the case where a payment's end can come later than its
height. `Lightning.late` stands in for it in the plainest way.

The passages of the specifications that this file rests on are listed in
lightning_sources.json, each with its words and the place they were read.
From the top of the repository,
`python3 explore/quotes.py --json proto/lightning_sources.json DIR` fetches
those places into any folder DIR and checks that the words are there.

Time is the chain's block height, read through `height()`.
"""
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set

from btc import sha256

SECRET_BYTES = 32
FINAL_WAIT = 18  # blocks a payee asks for when its invoice does not say (BOLT 11, field `c`)
IN_FLIGHT, SUCCEEDED, FAILED = "in flight", "succeeded", "failed"


class LightningError(Exception):
    """A request the node cannot carry out at all, as against a payment that fails."""


@dataclass
class Invoice:
    payee: str  # the node that will be paid
    payment_hash: bytes
    amount: Optional[int]  # sats, or None for an invoice that states no amount
    description: str = ""
    final_wait: int = FINAL_WAIT  # blocks the last hop must leave before the payment's height


@dataclass
class Payment:
    payer: str
    payee: str
    payment_hash: bytes
    amount: int
    expiry: int  # the block height at which the payment fails if nobody took it
    state: str = IN_FLIGHT
    secret: Optional[bytes] = None  # known to the payer once the payee has taken the money
    why: str = ""
    seen_by: List[str] = field(default_factory=list)  # nodes on the route: each learns the secret too


class Node:
    """One party's Lightning node: what that party can ask of it."""

    def __init__(self, net: "Lightning", name: str, own_software: bool = False):
        self.net, self.name = net, name
        self.own_software = own_software  # False: behaves as the specifications say a payee's node must
        self.known: Dict[bytes, bytes] = {}  # payment hash -> secret, for invoices this node can settle by itself
        self.invoices: Dict[bytes, Invoice] = {}
        self.settled: Dict[bytes, int] = {}  # payment hash -> sats received for it
        self.learned: Dict[bytes, bytes] = {}  # secrets this node saw pass through it as a hop on a route

    # ---------------------------------------------------------------- being paid

    def invoice(self, amount: Optional[int], secret: Optional[bytes] = None, payment_hash: Optional[bytes] = None,
                description: str = "", final_wait: int = FINAL_WAIT) -> Invoice:
        """An invoice for this node. With `secret`, the node takes a good payment at once.

        With `payment_hash` alone the node does not know the secret. It holds a payment until
        `settle` is called with the secret, or `cancel` (a "hold invoice").
        """
        if (secret is None) == (payment_hash is None):
            raise LightningError("an invoice needs a secret or a payment hash, and not both")
        if secret is not None:
            if len(secret) != SECRET_BYTES:
                raise LightningError("a payment secret is 32 bytes")
            payment_hash = sha256(secret)
            self.known[payment_hash] = secret
        if payment_hash in self.invoices:
            raise LightningError("this node already has an invoice for that hash")
        inv = Invoice(self.name, payment_hash, amount, description, final_wait)
        self.invoices[payment_hash] = inv
        return inv

    def held(self, payment_hash: bytes) -> List[Payment]:
        """Payments for this hash that have reached this node and wait for it to decide."""
        return [p for p in self.net.payments if p.payee == self.name and p.payment_hash == payment_hash
                and p.state == IN_FLIGHT and self.net.height() < p.expiry + self.net.late]

    def invoices_over(self, hashes: Set[bytes]) -> Dict[bytes, bool]:
        """Which of these invoices of this node are over: True for one that was paid, False for one that nobody can pay
        any more, because it was dropped. One that is open is left out."""
        return {h: h in self.settled for h in hashes if h in self.settled or h not in self.invoices}

    def settle(self, secret: bytes) -> int:
        """Take every payment that waits for this secret. Returns the sats taken."""
        if len(secret) != SECRET_BYTES:
            raise LightningError("a payment opens to a 32-byte secret only")
        got = 0
        for p in self.held(sha256(secret)):
            self.net._take(p, secret)
            got += p.amount
        return got

    def cancel(self, payment_hash: bytes):
        """Refuse every payment that waits for this hash. The money goes back."""
        for p in self.held(payment_hash):
            self.net._fail(p, "the payee refused it")

    def drop(self, payment_hash: bytes):
        """Cancel this node's invoice for a hash, for good. Its owner may, as long as nobody has paid it.

        A payment for it that waits here is refused. One that comes later fails, as for any hash
        the node does not know (BOLT 4). Dropping an invoice twice is no error. An invoice that was
        paid cannot be dropped. LND's CancelInvoice is described in the same words.
        """
        if payment_hash in self.settled:
            raise LightningError("that invoice was already paid")
        self.cancel(payment_hash)
        self.invoices.pop(payment_hash, None)
        self.known.pop(payment_hash, None)

    # ---------------------------------------------------------------- paying

    def pay(self, inv: Invoice, amount: Optional[int] = None, longest_wait: Optional[int] = None,
            through: Optional[List[str]] = None) -> Payment:
        """Send a payment for an invoice. It may succeed or fail at once, or stay in flight.

        longest_wait: the payer's limit, in blocks from now, on how long the money may stay locked.
        A payment that would need longer is not sent at all.
        through: nodes on the route, for the tests that need a hop to learn the secret.
        """
        amount = inv.amount if amount is None else amount
        if amount is None or amount < 1:
            raise LightningError("a payment needs an amount")
        p = Payment(self.name, inv.payee, inv.payment_hash, amount, self.net.height() + inv.final_wait,
                    seen_by=list(through or []))
        self.net.payments.append(p)
        if longest_wait is not None and inv.final_wait > longest_wait:
            self.net._fail(p, f"it could stay locked for {inv.final_wait} blocks, more than the payer allows")
            return p
        self.net._arrive(p)
        return p

    def payments(self, hashes: Set[bytes]) -> Dict[bytes, Payment]:
        """This node's latest payment for each of these hashes. One it never sent a payment for is left out."""
        return {p.payment_hash: p for p in self.net.payments if p.payer == self.name and p.payment_hash in hashes}

    def payment(self, payment_hash: bytes) -> Optional[Payment]:
        """This node's latest payment for a hash, or None."""
        return self.payments({payment_hash}).get(payment_hash)


class Lightning:
    def __init__(self, height: Callable[[], int]):
        self.height = height
        self.nodes: Dict[str, Node] = {}
        self.payments: List[Payment] = []
        self.late = 0  # blocks past its height before a payment nobody took is truly over (a payee gone silent)

    def node(self, name: str, own_software: bool = False) -> Node:
        if name not in self.nodes:
            self.nodes[name] = Node(self, name, own_software)
        return self.nodes[name]

    def _take(self, p: Payment, secret: bytes):
        assert sha256(secret) == p.payment_hash and len(secret) == SECRET_BYTES and p.state == IN_FLIGHT
        p.state, p.secret = SUCCEEDED, secret
        payee = self.nodes[p.payee]
        payee.settled[p.payment_hash] = payee.settled.get(p.payment_hash, 0) + p.amount
        for hop in p.seen_by:
            self.node(hop).learned[p.payment_hash] = secret

    def _fail(self, p: Payment, why: str):
        if p.state == IN_FLIGHT:
            p.state, p.why = FAILED, why

    def _arrive(self, p: Payment):
        """The payment reaches the payee's node. What an honest node does is fixed by BOLT 4."""
        payee = self.nodes.get(p.payee)
        inv = payee.invoices.get(p.payment_hash) if payee else None
        if inv is None:
            return self._fail(p, "the payee knows no such invoice")
        if payee.own_software:
            return  # its owner decides: it stays in flight until settle, cancel, or its height
        if p.payment_hash in payee.settled:
            return self._fail(p, "that invoice was already paid")
        if inv.amount is not None and p.amount < inv.amount:
            return self._fail(p, "less than the invoice asks")
        if inv.amount is not None and p.amount > 2 * inv.amount:
            return self._fail(p, "more than twice what the invoice asks")
        if p.payment_hash in payee.known:
            self._take(p, payee.known[p.payment_hash])
        # otherwise a hold invoice: it waits for settle or cancel

    def on_block(self):
        """Call after the chain's height has changed. Payments past their height are over."""
        for p in self.payments:
            if p.state == IN_FLIGHT and self.height() >= p.expiry + self.late:
                self._fail(p, "nobody took it before its height")

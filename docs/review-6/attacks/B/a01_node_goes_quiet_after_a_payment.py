"""The keeper's node takes a payment and then goes quiet for a moment. The keeper pays the note a second time.

Rule D8 says: a transaction that was handed to the chain with no word back counts as sent. `_hand_over` does that. But the
very next thing `_send_own` does, after the transaction has left the keeper, is to ask the node for the chain's height
(`self.sent[tx.txid] = (tx, True, self.chain.height)`). On a real node that is another question to the same node that just
stopped answering. If it fails, the error leaves `_send_own` before the books hear where the note was paid, and whoever called
it tells the books that nothing was sent (`on_chain_payout_abandoned`). The note is owed again while its payment is on its way.
"""
from common import *


class Node:
    """The keeper's node, seen from the keeper's software. It takes the transaction `which` picks, and then does not answer
    for `quiet` more calls (the hand-over itself included, if `no_word`)."""

    def __init__(self, real, which, no_word):
        self.real, self.which, self.no_word, self.down, self.fired = real, which, no_word, False, False

    def _ask(self):
        if self.down:
            raise ConnectionError("the node does not answer")

    def submit(self, tx):
        self._ask()
        res = self.real.submit(tx)
        if not self.fired and self.which(tx):
            self.fired = self.down = True
            if self.no_word:
                raise ConnectionError("the connection broke before the node's reply")
        return res

    def __getattr__(self, name):
        self._ask()
        return getattr(self.real, name)


def a_demand(no_word):
    """Nobody attacks here. A user demands a note once, and an honest keeper is awake at every block."""
    W = World(window=20)
    n, sig, key, s, k = W.live_note(50_000)
    other, o_sig, o_key, o_s, o_k = W.live_note(80_000)
    W.blocks(4)
    d = W.demand(n, sig, k)
    d2 = W.demand(other, o_sig, o_k)
    real = W.D.chain
    W.D.chain = Node(real, lambda tx: any(o.spk == n.pay_spk() for o in tx.vout), no_word)
    W.look()  # the look in which both notes are due: the node takes the payment, and then is quiet
    quiet_log = list(W.D.log)
    states = [W.K.recs[x.hash()].state for x in (n, other)]
    W.D.chain = real  # the node answers again. The keeper's software was never stopped and lost nothing
    paid_after_one = [W.paid_to(x) for x in (n, other)]
    W.blocks(8)
    print(f"  a demand, reply {'lost' if no_word else 'given'}: after that look the chain holds {paid_after_one} sats for the two notes, and the books say {states}")
    print("    ", [l for l in quiet_log if 'broke' in l])
    for x, dd in ((n, d), (other, d2)):
        print(f"     {x.label}: {x.amount} sats owed, {W.paid_to(x)} paid on the chain, verdict {W.verdict(dd)}; {payments_of(W, x)}")
    print("     the books' own audit:", W.K.audit())
    assert W.paid_to(n) == 2 * n.amount and W.paid_to(other) == 2 * other.amount
    W.close()


def a_request():
    """The same for a request to be paid on the chain, and then the user takes the second payment over Lightning."""
    W = World(window=20)
    n, sig, key, s, k = W.live_note(50_000)
    real = W.D.chain
    W.D.chain = Node(real, lambda tx: any(o.spk == n.pay_spk() for o in tx.vout), True)
    try:
        W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
    except ConnectionError as why:
        print(f"  a request: the user is told: {type(why).__name__}: {why}; the books say the note is {W.K.recs[n.hash()].state}")
    W.D.chain = real
    W.blocks(1)
    wallet = W.net.node("the user's wallet")
    inv = wallet.invoice(n.amount, secret=s, final_wait=3)
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    print(f"     paid on the chain {W.paid_to(n)}, and over Lightning {wallet.settled.get(n.release)}, for one note of {n.amount}; audit {W.K.audit()}")
    assert W.paid_to(n) == n.amount and wallet.settled == {n.release: n.amount}
    W.close()


print(__doc__.split("\n")[0])
a_demand(no_word=True)
a_demand(no_word=False)
a_request()
print("the keeper paid the same note twice in every one of these, and its own audit finds nothing wrong")

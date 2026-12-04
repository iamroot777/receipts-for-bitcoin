"""lightning_no_word_back.py: a Lightning payment handed to the node with no word back is called failed.

ARGUED, NOT RUN ON A NODE. What is run here is the keeper's software against the project's own
stand-in for Lightning, with one thing added by this script: the keeper's node takes the request
to pay, the reply is lost, and the node lists the payment only after the keeper's software has
asked for it once. Whether LND can do that (a request that waits behind a lock for longer than
lnd_node.py's 60 seconds) is not shown here.

Rule D8 says of the chain: "A transaction that was handed to the chain, with no word back, counts
as sent." Hole 20 was that mistake. On the Lightning side the code does the opposite. driver._pay
catches the failure and asks the node once; rule D4 then counts "knows of no such payment at all"
as "failed", and the note is owed again while the payment may still go out.

    cd DIR/attacks && python3 lightning_no_word_back.py
"""
import fuzz_variants

ns = fuzz_variants.load("base")
World, signed = ns["World"], ns["signed"]
from driver import invoice_details  # noqa: E402
from keeper import LIVE, Refused  # noqa: E402
from lightning import SUCCEEDED  # noqa: E402


def main():
    W = World(window=30)
    n, sig, key, s, k = W.live_note(50_000)
    own = W.net.node("the user's own node", own_software=True)
    inv = own.invoice(n.amount, payment_hash=n.release, final_wait=6)
    node, real_pay, waiting = W.D.node, W.D.node.pay, []

    def taken_and_no_word_back(inv, amount=None, longest_wait=None, through=None):
        waiting.append((inv, amount, longest_wait))  # the node has the request, and has not acted on it yet
        raise TimeoutError("no word back from the Lightning node")

    node.pay = taken_and_no_word_back
    try:
        W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    except Refused as why:
        print("the keeper's software:", why)
    node.pay = real_pay
    assert W.K.recs[n.hash()].state == LIVE and W.D.flights == {}
    print(f"the node listed no such payment, so the note is {W.K.recs[n.hash()].state!r} again and nothing is watched")
    real_pay(*waiting[0])  # the node gets to the request
    assert own.held(n.release), "the payment is out, and the user's node holds it"
    W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
    assert own.settle(s) == n.amount
    W.blocks(1)
    over_lightning = sum(p.amount for p in W.net.payments if p.payer == "keeper" and p.state == SUCCEEDED)
    print(f"a deposit of {n.amount} sats: paid {W.paid_to(n)} on the chain and {over_lightning} over Lightning; "
          f"books audit {W.K.audit()}")
    assert W.paid_to(n) == n.amount and over_lightning == n.amount
    W.close()


if __name__ == "__main__":
    main()

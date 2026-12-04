"""Class 1. The edge of rule D5, with the demand posted in the first block it can be (the block after the payment starts), the
payee holding to the last block, and the answer margin cut: does an honest awake keeper still get an answer in before the take-back?
(The stock tests post the demand two blocks later because the model mines a block for the coin that funds it.)"""
from common import *
for margin in (2, 1, 0, -1):
    W = World(window=12, answer_margin=margin, reorg_depth=0)
    n, sig, key, s, k = W.live_note()
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)         # fund the demand beforehand: no block between payment and demand
    payee = W.net.node("payee", own_software=True)
    inv = payee.invoice(n.amount, payment_hash=sha256(b"p" * 32), final_wait=W.D.longest_wait)
    specs = [{"user": key.pub, "amount": n.amount, "release": sha256(b"r" * 32), "payout": inv.payment_hash}]
    [(note, nsig)] = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
    W.D.tell(s)
    W.D.pay(note.hash(), inv, signed(key, "pay", note, invoice_details(inv)))
    d = W.demand(note, nsig, s, coin=coin); W.tick()
    verdict = W.verdict(d)
    while verdict == OPEN:
        W.blocks(1); verdict = W.verdict(d)
    print(f"answer_margin={margin:2d} longest_wait={W.D.longest_wait:2d}: verdict {verdict}; user could take back: {W.take_back(note, key, d) if verdict in (OVERDUE, DEFAULT) else False}")

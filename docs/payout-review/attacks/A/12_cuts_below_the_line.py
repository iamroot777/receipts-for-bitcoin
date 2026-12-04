"""12_cuts_below_the_line.py: demands on other notes leave a note without money at the moment it is due.

Rule 4 of the proposal keeps back, for every note with a payment over Lightning under way or a demand running, "its
amount, the fee, and a small allowance for its answer". It holds requests to that line, and payments for demands.
It does not hold the keeper's own cuts to it: the small coins the keeper cuts off for answers whose marker is too
small to carry them (SPEC 12.14). A demand on a note that has ENDED needs an answer too, and that note is in nobody's
count.

A keeper with eight coins of 1,000,000 sats (and, at the end, the same with one coin), whose notes ask for a marker
of at least 500 sats (an answer costs 600 and must leave 330).

  1. A user starts a withdrawal of note X (50,000 sats) over Lightning, to its own node, and holds it.
  2. It asks for its large note to be paid on the chain. The request is granted to the sat: it leaves 52,460 sats,
     and X needs 52,130 kept back.
  3. It demands X in the open. The keeper waits for the payment over Lightning (rule K9).
  4. It posts three demands, with markers of 500 sats, on a note of its own that ended long ago. The keeper answers
     each with the secret. Each answer needs a cut: 600 sats of fee and a coin of 430 sats. Each demand costs the
     user 500 sats and its own fee, and costs the keeper 700.
  5. The payment over Lightning runs out. X needs 50,930 sats in coins the keeper can spend. It has less.

No reorg. The same moves are made against today's software.
"""
from payout import *

R = 3


def play(name, W, coins):
    x, x_sig, x_key, x_s, x_k = W.live_note(50_000)
    big, big_sig, big_key, big_s, big_k = W.live_note(coins * 1_000_000 - 53_060)  # the most that rule 4 lets out
    e, e_sig, e_key, e_s, e_k = W.live_note(1_000)
    W.D.tell(e_s)  # note e has ended: the keeper holds its secret
    purse = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(4)]
    W.blocks(R + 1)
    own = W.net.node("the user's own node", own_software=True)
    inv = own.invoice(x.amount, payment_hash=x.release, final_wait=W.D.longest_wait)
    W.D.withdraw(x.hash(), inv, signed(x_key, "withdraw", x, invoice_details(inv)))  # step 1
    try:
        W.D.withdraw_on_chain(big.hash(), signed(big_key, "withdraw on chain", big, []))  # step 2
        print(f"{name}: the large note ({big.amount:,} sats) is paid on request")
    except Refused as why:
        print(f"{name}: the request for the large note is refused: {why}")
    W.tick()
    if hasattr(W.D, "_could_spend"):
        line = W.D._could_spend()
        print(f"    after that request the keeper can spend {line:,} sats, and rule 4 keeps {W.D._must_leave(None):,} back for note X")
    dx = W.demand(x, x_sig, x_k, coin=purse[0], marker_value=1500)  # step 3: a marker that carries its own answer
    W.tick()
    junk = []
    for coin in purse[1:]:  # step 4
        junk.append(W.demand(e, e_sig, e_k, coin=coin, marker_value=500))
        W.tick()
    if hasattr(W.D, "_could_spend"):
        print(f"    after three answers on the ended note the keeper can spend {W.D._could_spend()} sats; "
              f"note X needs {x.amount + 600 + 330}")
    take_back = build_default(x, x_key, (dx.txid, 0, dx.vout[0].value), p2wsh(W.purse_script))
    until = where(W, dx) + x.window + 2
    while W.chain.height < until and W.chain.spender(dx.txid, 0) is None:
        W.chain.submit(take_back)  # the user tries at every block
        W.blocks(1)
    import receipts
    usual, receipts.FEE = receipts.FEE, 200  # a marker of 500 sats pays a small fee; the model has no fee rule
    junk_back = [build_default(e, e_key, (d.txid, 0, d.vout[0].value), p2wsh(W.purse_script)) for d in junk]
    receipts.FEE = usual
    for _ in range(x.window + 6):  # the same user tries to take the small markers back too, at every block
        for d, tb in zip(junk, junk_back):
            if W.chain.spender(d.txid, 0) is None:
                W.chain.submit(tb)
        W.blocks(1)
    if hasattr(W.D, "_could_spend"):
        print(f"    with everything those answers left buried, the keeper can spend {W.D._could_spend():,} sats: "
              f"{(line - W.D._could_spend()) // 3} sats less for each of the three demands")
    print(f"    X: {W.verdict(dx)}, {W.paid_to(x)} sats at its address. The three demands on the ended note: "
          f"{[W.verdict(d) for d in junk]}. The books' own check: {W.K.audit()}")
    last = [line for line in W.D.log if "could not" in line]
    if last:
        print(f"    the keeper's log, last refusal: {last[-1]}")
    W.close()


for coins in (8, 1):
    play(f"the proposal, {coins} coins", World2(window=20, coins=coins, marker_min=500), coins)
    play(f"today's software, {coins} coins", World(window=20, coins=coins, marker_min=500), coins)

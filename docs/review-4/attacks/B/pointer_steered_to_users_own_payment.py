"""pointer_steered_to_users_own_payment.py: the keeper points at the user's payment and not at its own.

Hole 21's fix ties an answer to the keeper's own payout (rule D7, the ride), because a reorg can take a
payment away and leave the answer pointing at nothing. THREATS.md says that for a payment by somebody else
the keeper can do neither. Here the keeper HAS its own payout, and still points at somebody else's:
`Keeper.plan_answer` returns the first output to the note's address that `chain.outputs_to` lists, and the
user's own payment comes first because the user made it first.

Steps: the user pays its own note's address from its own coin (S), then asks the keeper for an on-chain
withdrawal (the keeper pays P; it does not look at the address first, and S is not its money anyway), then
demands. The keeper's answer points at S, with no ride. A reorg takes S, P, the demand and the answer away.
The user spends S's coin elsewhere, sends the demand and the keeper's answer again, and not S. The keeper
sends P again. The answer it signed points at nothing: a bad answer, for good, on a note it paid.
"""
from _world import World, signed

from btc import Tx, TxIn, TxOut, p2wsh, sign_input
from receipts import BAD_ANSWER

W = World(window=12)
n, sig, key, s, k = W.live_note(amount=50_000)
coin_s = W.chain.faucet(p2wsh(W.purse_script), 60_000)  # the user's own coins, older than the reorg
coin_d = W.chain.faucet(p2wsh(W.purse_script), 100_000)
fork = W.chain.height


def from_purse(coin, outs):
    tx = Tx(vin=[TxIn(coin[0], coin[1])], vout=outs)
    tx.vin[0].witness = [sign_input(W.purse, tx, 0, W.purse_script, coin[2]), W.purse_script]
    return tx


S = from_purse(coin_s, [TxOut(n.amount, n.pay_spk()), TxOut(coin_s[2] - n.amount - 600, p2wsh(W.purse_script))])
assert W.chain.submit(S).ok
P = W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
W.tick()
d = W.demand(n, sig, k, coin=coin_d)
W.tick()
ans = W.chain.spender(d.txid, 0)[0]
pointer = ans.vout[1].spk[7:39].hex()
print(f"S (the user's own payment) in block {W.chain.get_tx(S.txid)[1]}, the keeper's payout P in block "
      f"{W.chain.get_tx(P)[1]}; the answer points at {'S' if pointer == S.txid else 'P' if pointer == P else pointer}, "
      f"and spends {len(ans.vin)} input(s): {W.verdict(d)}")
W.chain.rewind(fork)
keep = from_purse(coin_s, [TxOut(coin_s[2] - 600, p2wsh(W.purse_script))])  # S can never come back now
assert W.chain.submit(keep).ok and W.chain.submit(d).ok and W.chain.submit(ans).ok
W.tick()
W.blocks(2)
row = W.row(d)
print(f"after a reorg of 4 blocks: P in chain again: {W.chain.get_tx(P) is not None}, paid to the note: {W.paid_to(n)}; "
      f"S in chain: {W.chain.get_tx(S.txid) is not None}")
print(f"verdict: {row['outcome']}: {row['detail']}")
print(f"keeper's audit: {W.K.audit()}; its log: {W.D.log[-2:]}")
assert row["outcome"] == BAD_ANSWER and W.paid_to(n) == n.amount
W.close()
print("RESULT: a bad answer signed by an honest keeper that paid the note; its own payout was there to point at")

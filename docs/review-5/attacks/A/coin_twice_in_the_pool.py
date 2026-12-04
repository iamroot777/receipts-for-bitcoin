"""coin_twice_in_the_pool.py: one coin of the keeper's ends up twice in its list of coins, and a note cannot be paid.

Run on the chain model, with the project's own World from driver_tests.py (copied, not changed).
One reorg, two blocks deep, and the new fork is taller than the old one, as on Bitcoin.

The keeper's coins are a plain list (driver.Coins.coins). Two places add to it without looking:

  driver._answer        self.coins.add((tx.txid, 0, ...))   the coin an answer leaves the keeper
  driver._pay_again     self.coins.add((tx.txid, 1, ...))   the change of a payout made again

Signatures here are deterministic, so an answer built twice from the same marker is the same
transaction, with the same id. If the first copy dropped out of the chain with its demand, and the
user sends the demand again, the keeper builds the same answer again and adds its coin again.

The user chooses how large that coin is: it is the marker less the fee. A marker larger than
every coin the keeper holds makes it the keeper's largest coin, twice. From then on any payment
that no single coin covers takes "the fewest large ones": the same coin twice. A transaction with
one input twice is refused by the chain. Every coin in it is still good, so the keeper's software
puts both back and tries the same thing at the next block, for ever.

    cd DIR/attacks && python3 coin_twice_in_the_pool.py
"""
import fuzz_variants

ns = fuzz_variants.load("base")
World, signed = ns["World"], ns["signed"]
from btc import p2wsh  # noqa: E402
from receipts import DEFAULT, OPEN, OVERDUE, PAID_EARLIER  # noqa: E402


def watch_refusals(W):
    """Every transaction the chain refuses from here on, so that what the keeper built can be looked at."""
    real, refused = W.chain.submit, []

    def submit(tx):
        res = real(tx)
        if not res.ok:
            refused.append(tx)
        return res

    W.chain.submit = submit
    return refused


def starve(W, m, m_sig, m_key, m_k):
    """Demand note m and let its window pass. Returns once the default is on the chain."""
    refused = watch_refusals(W)
    dm = W.demand(m, m_sig, m_k)
    W.tick()
    real = {c[:2]: c[2] for c in W.D.coins.coins if W.D._on_chain(c)}
    print(f"a note of {m.amount} sats is demanded; the keeper holds {sum(real.values())} sats in {len(real)} coins "
          f"that are on the chain and unspent")
    assert sum(real.values()) > m.amount + 10_000
    while W.verdict(dm) == OPEN:
        W.blocks(1)
    print(f"after the window: {W.verdict(dm)}; note is {W.K.recs[m.hash()].state!r}; paid to it: {W.paid_to(m)} sats")
    assert W.verdict(dm) == OVERDUE and W.paid_to(m) == 0
    twice = [tx for tx in refused if len({(i.txid, i.vout) for i in tx.vin}) < len(tx.vin)]
    print(f"the keeper tried {len(refused)} times; {len(twice)} of those transactions spend one coin twice")
    assert refused and len(twice) == len(refused)
    assert W.take_back(m, m_key, dm) and W.verdict(dm) == DEFAULT
    print(f"the user takes the marker back: {W.verdict(dm)}, on a keeper that was awake at every block and held the money")


def free_of_charge():
    """The same end by the other door, and it costs the attacker nothing: the change of a payout made again, twice.

    The keeper holds one coin much larger than its others. Coin sizes are public (THREATS, hole 25).
    Two reorgs, of 3 blocks and of 1 block, each with a taller new fork.
    """
    print()
    print("The other door: the change of a payout that is made again after each of two reorgs")
    W = World(window=12)
    W.give_the_keeper(5_000_000)
    W.blocks(4)
    n, sig, key, s, k = W.live_note(1_000_000)  # one sat more than a 1,000,000 coin can pay: the large coin pays it
    before = W.chain.height
    d = W.demand(n, sig, k)
    W.tick()
    tip = W.chain.height
    first_depth = tip - before
    assert first_depth <= W.D.reorg_depth
    W.chain.rewind(before)  # the demand and the paying answer are gone, and the demand is never sent again
    W.chain.mine(tip - before + 1)
    W.tick()  # the keeper pays the note again, by a plain payment from the same coin
    assert W.paid_to(n) == n.amount
    again = W.K.recs[n.hash()].payout_at[0]
    tip = W.chain.height
    W.chain.rewind(tip - 1)  # a reorg of one block takes that payment away
    W.chain.mine(2)
    W.tick()  # and the keeper makes it once more: the same transaction, and its change is added once more
    copies = [c for c in W.D.coins.coins if c[:2] == (again, 1)]
    print(f"reorgs of {first_depth} and 1 blocks: note paid {W.paid_to(n)} sats; the keeper's list holds the change of "
          f"that payment, {copies[0][2]} sats, {len(copies)} times")
    assert W.paid_to(n) == n.amount and len(copies) == 2
    W.blocks(4)
    m, m_sig, m_key, m_s, m_k = W.live_note(4_500_000)
    starve(W, m, m_sig, m_key, m_k)
    W.close()


def main():
    W = World(window=12)  # eight coins of 1,000,000 sats, built for reorgs of 3 blocks
    # A note of Mallory's that the keeper has paid on the chain, long enough ago to be buried.
    n, sig, key, s, k = W.live_note(50_000)
    W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
    mallory_coin = W.chain.faucet(p2wsh(W.purse_script), 2_000_000)
    W.blocks(4)
    before = W.chain.height

    # Mallory demands the paid note, with a marker larger than any coin the keeper holds.
    d = W.demand(n, sig, k, marker_value=1_100_000, coin=mallory_coin)
    W.tick()
    answer = W.chain.spender(d.txid, 0)[0]
    assert W.verdict(d) == PAID_EARLIER
    print(f"demand with a marker of 1,100,000 sats: {W.verdict(d)}; the answer leaves the keeper a coin of "
          f"{answer.vout[0].value} sats")

    # A reorg of two blocks. The new fork is one block taller, and the demand is not in it.
    tip = W.chain.height
    assert tip - before <= W.D.reorg_depth
    W.chain.rewind(before)
    W.chain.mine(tip - before + 1)
    W.tick()
    assert W.chain.get_tx(d.txid) is None and W.chain.get_tx(answer.txid) is None
    # Mallory sends the same demand again. The keeper answers it again: the same transaction.
    assert W.chain.submit(d).ok
    W.tick()
    again = W.chain.spender(d.txid, 0)[0]
    assert again.txid == answer.txid and W.verdict(d) == PAID_EARLIER
    copies = [c for c in W.D.coins.coins if c[:2] == (answer.txid, 0)]
    print(f"after a reorg of {tip - before} blocks and the same demand again: the keeper's list holds that coin "
          f"{len(copies)} times")
    assert len(copies) == 2

    # Somebody holds a note that no single coin of the keeper's covers, and demands it.
    W.blocks(4)
    m, m_sig, m_key, m_s, m_k = W.live_note(1_500_000)
    starve(W, m, m_sig, m_key, m_k)
    W.close()
    free_of_charge()


if __name__ == "__main__":
    main()

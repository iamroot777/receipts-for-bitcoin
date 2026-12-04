"""today_small_marker_freeze.py: the column "Today" of PAYOUT.md, row "A demand with a small marker on a note that
ended, to tie up a large coin of the keeper's in the answer", says of today's code: "The coin the answer took is
of no use until buried." Run against today's driver, it is of no use for good, after one reorg of the kind the
software is built for, and the user can do it again with each coin.

Today's keeper (proto/driver.py) answers a demand whose marker is too small with the smallest of its coins that
covers the shortfall (Coins.take, one=True). Its coins here are 1,000,000 sats each. A reorg takes the demand and
the answer out; the user does not send the demand again. The answer's own coin does not exist, and the coin it
spent is in `Coins.spent` for good (rule D7: it never comes back, because the answer could). Next round the user
sends the old demand again: the keeper, which forgot the old answer when the chain refused it, answers afresh
with its next large coin.
"""
import sys

from proposal import today_world, world

proposal = "--proposal" in sys.argv
W, g = (world if proposal else today_world)(window=13, marker_min=100, coins=3)
R = W.D.reorg_depth


def usable():
    """Sats the keeper's software will ever pay with again: coins it lists, not spent by it, in the chain."""
    return sum(c[2] for c in W.D.coins.coins if c[:2] not in W.D.coins.spent and W.D._on_chain(c))


n, sig, key, s, k = W.live_note()
W.D.tell(s)  # the note ended: the keeper holds its release secret
print("driver:", type(W.D).__name__, "| usable at the start:", usable())
for round_ in range(3):
    coin = W.chain.faucet(g["p2wsh"](W.purse_script), 100_000)
    W.blocks(R + 1)
    d = g["build_demand"](n, k, coin, W.purse, W.purse_script, g["p2wsh"](W.purse_script), marker_value=100)
    W.bulletin[d.txid] = (n, sig)
    t = W.chain.height
    assert W.chain.submit(d).ok
    W.tick()
    sp = W.chain.spender(d.txid, 0)
    ins = [W.chain.get_tx(i.txid)[0].vout[i.vout].value for i in sp[0].vin] if sp else None
    W.chain.rewind(t)  # the demand and the answer out
    W.chain.mine(2)  # one block longer; the user keeps the demand back
    W.tick()
    W.blocks(R + 2)
    print(f"round {round_ + 1}: the answer spent {ins}; reorg; the demand kept back; {R + 2} blocks later the keeper "
          f"can use {usable()} sats")
W.close()

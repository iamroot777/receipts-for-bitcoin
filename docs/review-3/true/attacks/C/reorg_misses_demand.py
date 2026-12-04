"""Attack: a demand that lands in a block that REPLACES an already-read block is never seen by the keeper's software.

driver.Driver._read_new_blocks reads blocks_from(read_to + 1) and then sets read_to = h. Nothing lowers read_to
when the chain reorganises (NodeChain._sync forgets the dropped blocks; the driver does not). So a demand that
confirms in a replacement block at a height the driver has already read is never answered, though the keeper is
awake at every block. Then the user takes the marker back: DEFAULT, signed off by the watcher.

Control run: the same demand with no reorg is answered.  Run: python3 attacks/reorg_misses_demand.py
"""
from _world import ReorgChain, World  # noqa: F401  (also puts proto/ on sys.path)

WINDOW = 10


def scenario(with_reorg: bool):
    w = World(window=WINDOW, chain_cls=ReorgChain, tag="reorg" + str(with_reorg))
    n, sig, ukey, rel, act = w.live_note()
    coin = w.purse_coin()                        # the user's funding coin, confirmed before the fork point
    fork = w.chain.height
    if with_reorg:
        w.chain.faucet(b"\x00\x14" + b"\x11" * 20, 5000)   # fork A, block fork+1: some unrelated transaction
        w.tick()                                           # the keeper is awake and reads block fork+1
        w.chain.reorg_to(fork)                             # fork B wins: block fork+1 is replaced
    d = w.demand_tx(n, act, coin)
    assert w.chain.submit(d).ok                            # the demand confirms in the replacement block fork+1
    w.bulletin[d.txid] = (n, sig)
    w.tick()
    answered = w.chain.spender(d.txid, 0) is not None
    for _ in range(WINDOW):                                # the keeper is awake at every block
        w.blocks(1)
        if w.chain.spender(d.txid, 0) is not None:
            break
    tb = None
    if w.chain.spender(d.txid, 0) is None:
        tb = w.take_back(n, ukey, d)
    out = w.verdict(d)
    print(f"  reorg={with_reorg}: keeper answered right away={answered}; demand at height {w.chain.get_tx(d.txid)[1]}; "
          f"driver.read_to={w.D.read_to}; take-back={'accepted' if tb and tb.ok else 'n/a'}; verdict={out[0]}")
    w.close()
    return out[0]


print("control (no reorg):")
c = scenario(False)
print("with a one-block reorg that moves the demand into an already-read height:")
r = scenario(True)
assert c != "DEFAULT" and r == "DEFAULT", (c, r)
print("RESULT: honest, awake keeper is put in DEFAULT by a reorg it never noticed")

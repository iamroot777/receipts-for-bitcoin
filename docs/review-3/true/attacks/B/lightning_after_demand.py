"""Rule D5 says: never start a payment that could still be open when an answer is due.
driver.py checks a payment's wait against `longest_wait` counted from NOW. It does not look
at a demand on the same note that is already running.

Can a note be owed (LIVE) while a demand on it is already running? Yes: when the keeper's
paying answer could not be sent (driver.py, D7: no coin right now, or the chain refused it),
the books are told "never sent" and the note is LIVE again, with the demand still open.

Played: the user. It demands; the keeper is out of coins for two blocks; the user then asks,
with a signature, for the note to be withdrawn over Lightning to its own node, with the
longest wait D5 allows, and holds the payment to the end. The keeper's coins come back one
block later, in good time for an on-chain answer.

Control: the same, without the Lightning request.

    cd attacks && python3 lightning_after_demand.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))

from btc import Key, p2wsh, sha256, single_key_script  # noqa: E402
from chain import Chain  # noqa: E402
from driver import Coins, Driver, invoice_details, request_message  # noqa: E402
from keeper import Keeper  # noqa: E402
from lightning import SUCCEEDED, Lightning  # noqa: E402
from receipts import OPEN, build_default, build_demand  # noqa: E402
from watcher import Watcher  # noqa: E402

WINDOW = 12


def run(user_asks_for_lightning):
    chain = Chain()
    net = Lightning(lambda: chain.height)
    kk = Key("d5-keeper")
    K = Keeper(kk, WINDOW, 1500)
    ks = single_key_script(kk.pub)
    coins = Coins(kk, [chain.faucet(p2wsh(ks), 1_000_000) for _ in range(4)])
    D = Driver(K, net.node("keeper"), chain, coins, answer_margin=2, settle_margin=0)
    purse = Key("d5-purse")
    ps = single_key_script(purse.pub)
    bulletin = {}

    def tick():
        seen = None
        while seen != chain.height:
            seen = chain.height
            net.on_block()
            D.step()

    user = Key("d5-user")
    s = sha256(b"d5 release")
    n, sig, inv = D.deposit(user.pub, 50_000, sha256(s), "d5 note")
    assert net.node("user-wallet").pay(inv).state == SUCCEEDED
    tick()
    k = D.activation_secret(n.hash())

    spare, coins.coins = coins.coins, []  # the keeper is out of on-chain coins for a moment
    d = build_demand(n, k, chain.faucet(p2wsh(ps), 100_000), purse, ps, p2wsh(ps))
    assert chain.submit(d).ok
    bulletin[d.txid] = (n, sig)
    h_d = chain.height
    tick()
    for _ in range(2):
        chain.mine(1)
        tick()
    print(f"  demand at block {h_d}; at block {chain.height} the books say the note is {K.recs[n.hash()].state!r}; "
          f"log: {D.log[-1]!r}")

    if user_asks_for_lightning:
        mine = net.node("the user's own node", own_software=True)
        lninv = mine.invoice(n.amount, payment_hash=n.release, final_wait=D.longest_wait)
        D.withdraw(n.hash(), lninv, user.sign_msg(request_message("withdraw", n.hash(), invoice_details(lninv))))
        p = net.node("keeper").payment(n.release)
        print(f"  user asks for a Lightning withdrawal with a wait of {lninv.final_wait} (D5 allows {D.longest_wait}): "
              f"accepted; payment locked until block {p.expiry}; the take-back opens at block {h_d + WINDOW}")

    coins.coins = spare  # the coins are back, long before the window ends
    chain.mine(1)
    print(f"  coins back at block {chain.height}")
    tick()
    while [r for r in Watcher(chain, bulletin).scan() if r["demand_txid"] == d.txid][0]["outcome"] == OPEN:
        chain.mine(1)
        tick()
    took = chain.submit(build_default(n, user, (d.txid, 0, d.vout[0].value), p2wsh(ps))).ok
    row = [r for r in Watcher(chain, bulletin).scan() if r["demand_txid"] == d.txid][0]
    print(f"  at block {chain.height}: user's take-back accepted: {took}; watcher: {row['outcome']}; "
          f"books: {K.recs[n.hash()].state!r}; audit {K.audit()}")
    chain.engine.p.stdin.close()


if __name__ == "__main__":
    print("--- control: no Lightning request")
    run(False)
    print("--- attack: the user asks for a Lightning withdrawal while its own demand is running, and holds it")
    run(True)

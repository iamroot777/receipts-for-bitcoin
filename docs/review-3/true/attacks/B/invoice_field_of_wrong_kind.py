"""A withdrawal request whose invoice has a field of the wrong kind.

driver.withdraw calls the books' begin_withdrawal (the note becomes 'paying') and only then checks
the invoice in _pay. If a check refuses (Refused), _pay tells the books the payment failed and the
note is owed again. If a check raises anything else, nothing tells the books, and no payment is
registered for the driver to watch. driver.py says a request "that cannot even be read is refused
like any other: it is text from a stranger".

Played: the note's own user, signing its own request (rule D6 is met), with an invoice whose
final_wait is None, or the text "10". Control: an invoice with final_wait 11, which D5 refuses.

    cd attacks && python3 invoice_field_of_wrong_kind.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))

from btc import Key, p2wsh, sha256, single_key_script  # noqa: E402
from chain import Chain  # noqa: E402
from driver import Coins, Driver, invoice_details, request_message  # noqa: E402
from keeper import Keeper  # noqa: E402
from lightning import SUCCEEDED, Invoice, Lightning  # noqa: E402
from receipts import OPEN, build_default, build_demand  # noqa: E402
from watcher import Watcher  # noqa: E402

WINDOW = 12


def run(final_wait):
    chain = Chain()
    net = Lightning(lambda: chain.height)
    kk = Key("iv-keeper")
    K = Keeper(kk, WINDOW, 1500)
    ks = single_key_script(kk.pub)
    D = Driver(K, net.node("keeper"), chain, Coins(kk, [chain.faucet(p2wsh(ks), 1_000_000) for _ in range(4)]))
    purse = Key("iv-purse")
    ps = single_key_script(purse.pub)

    def tick():
        seen = None
        while seen != chain.height:
            seen = chain.height
            net.on_block()
            D.step()

    user = Key("iv-user")
    s = sha256(b"iv release")
    n, sig, inv = D.deposit(user.pub, 50_000, sha256(s), "iv note")
    assert net.node("iv-wallet").pay(inv).state == SUCCEEDED
    tick()
    k = D.activation_secret(n.hash())

    bad = Invoice("iv-wallet", n.release, n.amount, final_wait=final_wait)
    try:
        D.withdraw(n.hash(), bad, user.sign_msg(request_message("withdraw", n.hash(), invoice_details(bad))))
        what = "accepted"
    except Exception as e:
        what = f"{type(e).__name__}: {e}"
    r = K.recs[n.hash()]
    print(f"  withdraw with final_wait={final_wait!r}: {what}")
    print(f"  books: state={r.state!r} paying={'release hash' if r.paying == n.release else r.paying} "
          f"guarded={r.guarded}; payments the driver watches: {len(D.flights)}; keeper's payments sent: "
          f"{len([p for p in net.payments if p.payer == 'keeper'])}; audit {K.audit()}")
    d = build_demand(n, k, chain.faucet(p2wsh(ps), 100_000), purse, ps, p2wsh(ps))
    assert chain.submit(d).ok
    bulletin = {d.txid: (n, sig)}
    plans = set()
    while Watcher(chain, bulletin).judge(d, chain.get_tx(d.txid)[1])["outcome"] == OPEN:
        tick()
        plans.add(K.plan_answer(n.hash(), k, chain, d)[0])
        chain.mine(1)
    tick()
    took = chain.submit(build_default(n, user, (d.txid, 0, 1500), p2wsh(ps))).ok
    row = Watcher(chain, bulletin).judge(d, chain.get_tx(d.txid)[1])
    print(f"  demand: plans {sorted(plans)}; take-back accepted: {took}; watcher: {row['outcome']}")
    chain.engine.p.stdin.close()


if __name__ == "__main__":
    for fw in (11, None, "10"):
        print(f"--- invoice final_wait = {fw!r}")
        run(fw)

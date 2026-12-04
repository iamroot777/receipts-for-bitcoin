"""One demand whose marker is smaller than the answer's fee, against a keeper whose marker_min allows it.

The answer builders in receipts.py pay the marker's value minus the fee back to the keeper. Below
the fee that output is negative, and serialising it raises OverflowError. driver._answer_demands
does not catch it, and does not drop the demand, so the same demand raises again at every block.
Demands are answered in the order they were read: every demand read after the bad one is never
reached.

The precondition is the keeper's own setting: marker_min below the fee its answers pay (here 500
against the demo's flat 600). SPEC 12.14 already says a marker can stop paying for its answer when
fees rise; what is shown here is what the keeper's software then does to everyone else's demands.

Played: user A, whose note was already settled (it told the keeper its release secret), posts a
demand with the smallest marker allowed. Then user B, whose note is owed, demands in the ordinary way.

    cd attacks && python3 small_marker_stops_all_answers.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))

from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256, sign_input, single_key_script  # noqa: E402
from chain import Chain  # noqa: E402
from driver import Coins, Driver  # noqa: E402
from keeper import Keeper  # noqa: E402
from lightning import SUCCEEDED, Lightning  # noqa: E402
from receipts import FALSE, FEE, OPEN, build_default, build_demand, marker_script  # noqa: E402
from watcher import Watcher  # noqa: E402

WINDOW, MARKER_MIN = 12, 500


def main():
    chain = Chain()
    net = Lightning(lambda: chain.height)
    kk = Key("sm-keeper")
    K = Keeper(kk, WINDOW, MARKER_MIN)
    ks = single_key_script(kk.pub)
    D = Driver(K, net.node("keeper"), chain, Coins(kk, [chain.faucet(p2wsh(ks), 1_000_000) for _ in range(4)]))
    purse = Key("sm-purse")
    ps = single_key_script(purse.pub)
    bulletin = {}
    errors = []

    def tick():
        seen = None
        while seen != chain.height:
            seen = chain.height
            net.on_block()
            try:
                D.step()
            except Exception as e:
                errors.append(f"{type(e).__name__}: {e}")

    def live(name):
        u = Key(name)
        s = sha256(name.encode())
        n, sig, inv = D.deposit(u.pub, 50_000, sha256(s), name)
        assert net.node(name + "-wallet").pay(inv).state == SUCCEEDED
        tick()
        return n, sig, u, s, D.activation_secret(n.hash())

    def demand(n, sig, k, marker):
        d = build_demand(n, k, chain.faucet(p2wsh(ps), 100_000), purse, ps, p2wsh(ps), marker_value=marker)
        assert chain.submit(d).ok
        bulletin[d.txid] = (n, sig)
        return d

    def verdict(d):
        return [r for r in Watcher(chain, bulletin).scan() if r["demand_txid"] == d.txid][0]["outcome"]

    a, asig, au, asec, ak = live("user A")
    D.tell(asec)  # A's note ends: the keeper holds its release secret
    b, bsig, bu, bsec, bk = live("user B")
    print(f"  keeper: marker_min {MARKER_MIN}, answer fee {FEE}; A's note is {K.recs[a.hash()].state!r}, "
          f"B's is {K.recs[b.hash()].state!r}")
    da = demand(a, asig, ak, MARKER_MIN)
    db = demand(b, bsig, bk, 5_000)  # B pays a generous marker
    print(f"  A's demand valid to the watcher: {verdict(da)}; B's: {verdict(db)}")
    while verdict(db) == OPEN:
        chain.mine(1)
        tick()
    print(f"  the keeper's step raised {len(errors)} times over the window; first: {errors[0] if errors else None}")
    # build_default also takes the flat fee from the marker, so A builds its take-back by hand with a fee of 100
    ta_tx = Tx(vin=[TxIn(da.txid, 0, WINDOW)], vout=[TxOut(MARKER_MIN - 100, p2wsh(ps))])
    ta_tx.vin[0].witness = [sign_input(au, ta_tx, 0, marker_script(a), MARKER_MIN), FALSE, marker_script(a)]
    ta = chain.submit(ta_tx).ok
    tb = chain.submit(build_default(b, bu, (db.txid, 0, 5_000), p2wsh(ps))).ok
    print(f"  take-backs accepted: A {ta}, B {tb}")
    print(f"  watcher: A {verdict(da)} (a note the keeper had ended), B {verdict(db)} (a note the keeper would have paid)")
    print(f"  books: A {K.recs[a.hash()].state!r}, B {K.recs[b.hash()].state!r}; audit {K.audit()}")
    chain.engine.p.stdin.close()


if __name__ == "__main__":
    main()

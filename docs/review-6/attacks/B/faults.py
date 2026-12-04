"""Every call that the keeper's software makes to its chain or to its Lightning node fails, one at a time, in several scenes.

Two kinds of failure: that call alone, or that call and every one after it until the look or the request is over. A `submit` or
a `pay` that fails was carried out all the same ("no word back"). What must hold: no note is paid twice, the books' audit finds
nothing, and once the node is back every demand gets a verdict that clears the keeper.

    python3 faults.py          the software as it is
    python3 faults.py patched  with the hole of a01 closed (the height is asked before the transaction is handed over)
"""
from common import *
import driver as D_
from driver_tests import GOOD


def patch_a01():
    def send_own(self, tx, coins):
        height = self.chain.height
        res = self._hand_over(tx)
        if res is not None and not res.ok:
            raise Refused(f"the chain did not take a transaction of the keeper's own: {res}")
        self.coins.spend(coins)
        self.coins.add((tx.txid, len(tx.vout) - 1, tx.vout[-1].value), own=True)
        self.sent[tx.txid] = (tx, True, height)
    Driver._send_own = send_own


class Faulty:
    def __init__(self, real, plan, name):
        object.__setattr__(self, "_s", dict(real=real, plan=plan, name=name))

    def __getattr__(self, name):
        s = self._s
        got = getattr(s["real"], name)
        if callable(got):
            def call(*a, **kw):
                if name in ("submit", "pay", "invoice", "drop"):  # carried out, and the reply is lost
                    if s["plan"].down:
                        raise ConnectionError("down")
                    out = got(*a, **kw)
                    s["plan"].ask(f"{s['name']}.{name}")
                    return out
                s["plan"].ask(f"{s['name']}.{name}")
                return got(*a, **kw)
            return call
        s["plan"].ask(f"{s['name']}.{name}")
        return got


class Plan:
    def __init__(self, k, stays):
        self.k, self.stays, self.n, self.down, self.failed = k, stays, 0, False, None

    def ask(self, what):
        self.n += 1
        if self.down or self.n == self.k:
            self.failed = self.failed or what
            self.down = self.stays
            raise ConnectionError(f"no reply to {what}")


def with_faults(W, k, stays, act):
    plan, chain, node = Plan(k, stays), W.D.chain, W.D.node
    W.D.chain, W.D.node = Faulty(chain, plan, "chain"), Faulty(node, plan, "node")
    try:
        act()
    except (Refused, ConnectionError, LightningError):
        pass
    finally:
        W.D.chain, W.D.node = chain, node
    return plan


def checks(W, notes, demands, reorg):
    """After the failure: some blocks, a reorg as deep as the keeper is built for, that leaves out what it put there, more blocks."""
    W.blocks(1)
    if reorg:
        top = W.chain.height
        dropped = W.chain.rewind(top - 3)
        for tx in dropped:
            if any((i.txid, i.vout) for i in tx.vin) and any(tx.txid == d.txid for _n, d in demands):
                W.chain.submit(tx)
        W.chain.mine(top + 1 - W.chain.height)
        W.tick()
    W.blocks(12)
    wrong = []
    for n, own_wallet in notes:
        on_chain = sum(v for txid, vout, v, h in W.chain.outputs_to(n.pay_spk()))
        over_ln = sum(p.amount for p in W.net.payments if p.payer == "keeper" and p.state == SUCCEEDED and p.payment_hash in n.settle_hashes())
        if on_chain + over_ln > n.amount:
            wrong.append(f"{n.label or 'a note'} of {n.amount} had {on_chain} paid on the chain and {over_ln} over Lightning")
    for n, d in demands:
        v = W.verdict(d)
        if v not in GOOD:
            wrong.append(f"a demand on {n.label or 'a note'} reads {v}")
    wrong += W.K.audit()
    lost = [tx for tx in W.D.coins.own if W.chain.get_tx(tx[0]) is None]
    if lost:
        wrong.append(f"{len(lost)} coin(s) of the keeper's own making are nowhere, and nobody hands them over again")
    return wrong


def scene_demand(k, stays, reorg):
    W = World(window=30, coins=2)
    n, sig, key, s, kk = W.live_note(50_000)
    W.blocks(3)
    d = W.demand(n, sig, kk)
    plan = with_faults(W, k, stays, W.look)
    return W, plan, checks(W, [(n, None)], [(n, d)], reorg)


def scene_small_marker(k, stays, reorg):
    W = World(window=30, coins=2, marker_min=100)
    n, sig, key, s, kk = W.live_note(50_000)
    W.D.tell(s)
    W.blocks(3)
    d = W.demand(n, sig, kk, marker_value=100)
    plan = with_faults(W, k, stays, W.look)
    return W, plan, checks(W, [(n, None)], [(n, d)], reorg)


def scene_request(k, stays, reorg):
    W = World(window=30, coins=2)
    n, sig, key, s, kk = W.live_note(50_000)
    W.blocks(3)
    ask = signed(key, "withdraw on chain", n, [])
    plan = with_faults(W, k, stays, lambda: W.D.withdraw_on_chain(n.hash(), ask))
    W.blocks(1)
    try:  # whatever the user was told, it tries the other road
        inv = W.net.node("w").invoice(n.amount, secret=s, final_wait=3)
        W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    except Refused:
        pass
    d = W.demand(n, sig, kk)
    return W, plan, checks(W, [(n, None)], [(n, d)], reorg)


def scene_lightning(k, stays, reorg):
    W = World(window=30, coins=2)
    n, sig, key, s, kk = W.live_note(50_000)
    W.blocks(3)
    inv = W.net.node("w").invoice(n.amount, secret=s, final_wait=3)
    plan = with_faults(W, k, stays, lambda: W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv))))
    W.blocks(1)
    try:
        W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
    except Refused:
        pass
    d = W.demand(n, sig, kk)
    return W, plan, checks(W, [(n, None)], [(n, d)], reorg)


def scene_lightning_look(k, stays, reorg):
    """The payment runs out, its demand waits, and the look in which both meet is the one that fails."""
    W = World(window=30, coins=2)
    n, sig, key, s, kk = W.live_note(50_000)
    W.blocks(3)
    own = W.net.node("own", own_software=True)
    inv = own.invoice(n.amount, payment_hash=n.release, final_wait=3)
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    d = W.demand(n, sig, kk)
    W.tick()
    own.cancel(n.release)
    plan = with_faults(W, k, stays, W.look)
    return W, plan, checks(W, [(n, None)], [(n, d)], reorg)


def scene_inside(k, stays, reorg):
    W = World(window=30, coins=2)
    a, a_sig, a_key, a_s, a_k = W.live_note(60_000)
    bob, b_s = W.user("bob"), sha256(b"bob's release")
    b, b_sig, inv = W.D.deposit(bob.pub, 60_000, sha256(b_s), "bob's")
    specs = [{"user": a_key.pub, "amount": 60_000, "release": sha256(b"p" * 32), "payout": inv.payment_hash, "label": "pays bob",
              "consent": bob.sign_msg(consent_message(b.hash()))}]
    plan = with_faults(W, k, stays, lambda: W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs))))
    outside = W.net.node("outside").pay(inv)
    W.tick()
    notes, demands = [(a, None), (b, None)], []
    if W.K.recs[a.hash()].state == LIVE and outside.state != SUCCEEDED and W.K.recs[b.hash()].state == DORMANT:
        try:  # asked again
            W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
        except Refused as why:
            plan.failed += f" (asked again: {why})"
    demands.append((a, W.demand(a, a_sig, a_k)))
    if outside.state == SUCCEEDED:
        demands.append((b, W.demand(b, b_sig, outside.secret)))
    return W, plan, checks(W, notes, demands, reorg)


if __name__ == "__main__":
    if "patched" in sys.argv:
        patch_a01()
    print(__doc__.split("\n")[0], "(the hole of a01 is closed)" if "patched" in sys.argv else "(the software as it is)")
    for scene in (scene_demand, scene_small_marker, scene_request, scene_lightning, scene_lightning_look, scene_inside):
        for reorg in (False, True):
            W, plan, wrong = scene(10 ** 9, False, reorg)
            calls = plan.n
            W.close()
            assert not wrong, (scene.__name__, "with no fault", wrong)
            bad = {}
            for k in range(1, calls + 1):
                for stays in (False, True):
                    W, plan, wrong = scene(k, stays, reorg)
                    if wrong:
                        bad.setdefault((plan.failed, "and all after it" if stays else "alone"), []).append(wrong)
                    W.close()
            print(f"  {scene.__name__}{' + a reorg of 3 blocks' if reorg else ''}: {calls} calls, {2 * calls} failures tried, {sum(map(len, bad.values()))} went wrong", flush=True)
            for (what, kind), w in bad.items():
                print(f"     {what} {kind}: {w[0][:2]}" + (f" (and {len(w) - 1} more)" if len(w) > 1 else ""), flush=True)

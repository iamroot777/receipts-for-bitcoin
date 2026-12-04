"""reorg_fuzz.py: the driver's random attacker, with the two moves it lacks: reorgs, and re-sending any transaction
anyone ever saw, at any later time. Oracle: nothing is paid twice (counted on the current chain + Lightning), books
audit clean, and an honest keeper that is awake never reads OVERDUE / DEFAULT / BAD ANSWER.

    cd DIR/proto && python3 ../attacks/reorg_fuzz.py [runs] [seed]
"""
import os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))
from btc import Key, p2wsh, sha256, single_key_script
from chain import Chain
from driver import Coins, Driver, consent_message, invoice_details, request_message, spec_details
from keeper import Keeper, Refused
from lightning import IN_FLIGHT, SUCCEEDED, FAILED, Lightning, LightningError
from receipts import (BAD_ANSWER, DEFAULT, OVERDUE, PAID, PAID_EARLIER, SETTLED, VOID, build_default, build_demand)
from watcher import Watcher

REALISTIC = bool(os.environ.get('REALISTIC'))
VERBOSE = bool(os.environ.get('VERBOSE'))
GOOD = (PAID, PAID_EARLIER, SETTLED, VOID)


class World:
    def __init__(self, window=12, marker_min=1500, tag="w", coin=1_000_000, coins=8, answer_margin=2):
        self.chain = Chain()
        self.net = Lightning(lambda: self.chain.height)
        self.keeper_key = Key(tag + "-keeper")
        self.K = Keeper(self.keeper_key, window, marker_min)
        ks = single_key_script(self.keeper_key.pub)
        cs = Coins(self.keeper_key, [self.chain.faucet(p2wsh(ks), coin) for _ in range(coins)])
        self.chain.mine(window)
        self.D = Driver(self.K, self.net.node("keeper"), self.chain, cs, answer_margin, 0)
        self.purse = Key(tag + "-purse")
        self.purse_script = single_key_script(self.purse.pub)
        self.bulletin = {}
        self.n = 0
        self.seen = []  # every transaction that was ever accepted, in order
        real = self.chain.submit
        def spy(tx):
            r = real(tx)
            if r.ok:
                self.seen.append(tx)
            return r
        self.chain.submit = spy
        real_rewind = self.chain.rewind
        def rw(h):
            dropped = real_rewind(h)
            return dropped
        self.chain.rewind = rw

    def tick(self):
        seen = None
        while seen != self.chain.height:
            seen = self.chain.height
            self.net.on_block()
            self.D.step()

    def blocks(self, n=1):
        for _ in range(n):
            self.chain.mine(1)
            self.tick()

    def user(self, name):
        self.n += 1
        return Key(f"{name}-{self.n}")

    def demand(self, n, sig, tag_secret, marker_value=None, coin=None):
        coin = coin or self.chain.faucet(p2wsh(self.purse_script), 100_000)
        tx = build_demand(n, tag_secret, coin, self.purse, self.purse_script, p2wsh(self.purse_script), marker_value=marker_value)
        r = self.chain.submit(tx)
        assert r.ok, r
        self.bulletin[tx.txid] = (n, sig)
        return tx


def signed(key, verb, h, details):
    return key.sign_msg(request_message(verb, h, details))


def one(rng, steps):
    W = World(window=rng.choice([8, 12, 20]), tag=f"rf{rng.randrange(10**9)}")
    keeper_node, crowd = W.net.node("keeper"), W.net.node("crowd", own_software=True)
    first_block = W.chain.height
    mine, demands, held, cnt = {}, [], [], [0]
    nseen = [0]

    def fresh(t):
        cnt[0] += 1
        return sha256(b"%s %d" % (t, cnt[0]))

    def check(where):
        first = {}
        for h, r in W.K.recs.items():
            first[h] = first[r.note.parent] if r.note.parent is not None else h
        def top(h):
            d = first[h]
            payer = W.K.named.get(W.K.recs[d].note.activate)
            return top(payer) if payer is not None and W.K.recs[d].note.activate in W.K.secrets else d
        root = {h: top(h) for h in W.K.recs}
        paid = {}
        for p in W.net.payments:
            if p.payer == "keeper" and p.state == SUCCEEDED:
                fn = [h for h, r in W.K.recs.items() if r.paying == p.payment_hash or p.payment_hash in r.note.settle_hashes()]
                assert fn, "keeper paid an invoice no note names"
                paid[root[fn[0]]] = paid.get(root[fn[0]], 0) + p.amount
        address, on_chain = {r.note.pay_spk(): h for h, r in W.K.recs.items()}, {}
        for _h, block in W.chain.blocks_from(first_block):
            for tx in block:
                to = [(address[o.spk], o.value) for o in tx.vout if o.spk in address]
                if to and any((g := W.chain.get_tx(i.txid)) is not None and g[0].vout[i.vout].spk == W.D.coins.spk for i in tx.vin):
                    for h, v in to:
                        on_chain[h] = on_chain.get(h, 0) + v
        for h, r in W.K.recs.items():
            sats = max(on_chain.get(h, 0), r.note.amount if r.payout_at is not None else 0)
            if sats:
                paid[root[h]] = paid.get(root[h], 0) + sats
        for h, r in W.K.recs.items():
            if r.note.parent is None:
                came = keeper_node.settled.get(r.note.activate, 0)
                assert paid.get(h, 0) <= came, f"[{where}] deposit brought {came}, paid out {paid.get(h)}"
        bad = W.K.audit()
        assert not bad, f"[{where}] audit: {bad[0]}"
        broke = [l for l in W.D.log if "broke" in l]
        assert not broke, f"[{where}] software {broke[0]}"
        j = Watcher(W.chain, W.bulletin)
        for d, h in demands:
            g = W.chain.get_tx(d.txid)
            if g is None:
                continue
            row = j.judge(d, g[1])
            if row["outcome"] in (DEFAULT, BAD_ANSWER, OVERDUE):
                rec = W.K.recs[bytes.fromhex(row["note_hash"])]
                raise AssertionError(f"[{where}] honest keeper got {row['outcome']}: {row['detail']} | note state={rec.state}")

    for step in range(steps):
        move = rng.choice(["deposit", "deposit", "reissue", "reissue", "tell", "withdraw", "pay", "decide",
                           "on chain", "demand", "demand", "demand", "blocks", "reorg", "reorg", "resend", "resend",
                           "late demand"])
        h = rng.choice(list(mine)) if mine else None
        try:
            if move == "deposit":
                key, s = W.user("u"), fresh(b"release")
                n, sig, inv = W.D.deposit(key.pub, rng.randint(1_000, 60_000), sha256(s), "d")
                p = crowd.pay(inv)
                mine[n.hash()] = dict(note=n, sig=sig, key=key, release=s, tag=p.secret, payout=None, coin=None)
            elif move == "reissue" and h:
                parts, left = [], mine[h]["note"].amount
                for _i in range(rng.randint(1, 3)):
                    a = rng.randint(1_000, max(1_000, left))
                    left = max(0, left - a)
                    ps = fresh(b"payee") if rng.random() < 0.5 else None
                    parts.append((a, fresh(b"release"), ps))
                specs = [{"user": mine[h]["key"].pub, "amount": a, "release": sha256(s), "payout": sha256(ps) if ps else None} for a, s, ps in parts]
                kids = W.D.reissue(h, specs, signed(mine[h]["key"], "reissue", h, spec_details(specs)))
                for (c, csig), (a, s, ps) in zip(kids, parts):
                    mine[c.hash()] = dict(note=c, sig=csig, key=mine[h]["key"], release=s, tag=mine[h]["release"], payout=ps, coin=None)
            elif move == "tell" and h:
                W.D.tell(rng.choice([mine[h]["release"]] + ([mine[h]["payout"]] if mine[h]["payout"] else [])))
            elif move in ("withdraw", "pay") and h:
                m = mine[h]; n = m["note"]
                secret = m["release"] if move == "withdraw" else m["payout"]
                if secret is None:
                    continue
                wait = rng.choice([1, 3, W.D.longest_wait])
                inv = crowd.invoice(n.amount, payment_hash=sha256(secret), final_wait=wait)
                held.append(secret)
                (W.D.withdraw if move == "withdraw" else W.D.pay)(h, inv, signed(m["key"], move, h, invoice_details(inv)))
            elif move == "decide" and held:
                s = held.pop(rng.randrange(len(held)))
                crowd.settle(s) if rng.random() < 0.6 else crowd.cancel(sha256(s))
            elif move == "on chain" and h:
                W.D.withdraw_on_chain(h, signed(mine[h]["key"], "withdraw on chain", h, []))
            elif move == "demand" and h:
                m = mine[h]
                if m["tag"] is not None and len(m["tag"]) == 32:
                    old = W.chain.faucet(p2wsh(W.purse_script), 100_000)
                    for _ in range(rng.randint(0, 2)):
                        W.chain.mine(1)
                    demands.append((W.demand(m["note"], m["sig"], m["tag"], coin=old), h))
            elif move == "late demand" and h:
                # the user holds a demand ready (older coin) and posts it only after a reorg or a delay
                pass
            elif move == "blocks":
                W.blocks(rng.randint(1, 3))
            elif move == "reorg":
                depth = rng.randint(1, max(1, W.K.window - 1))
                depth = min(depth, W.chain.height - first_block)
                if depth > 0:
                    old_tip = W.chain.height
                    W.chain.rewind(W.chain.height - depth)
                    # who sends what first: any subset, any order, of everything ever seen
                    pool = list(W.seen)
                    rng.shuffle(pool)
                    for tx in pool[: rng.randint(0, 12)]:
                        W.chain.submit(tx)
                    if REALISTIC:
                        while W.chain.height < old_tip:
                            W.blocks(1)
            elif move == "resend" and W.seen:
                for tx in rng.sample(W.seen, min(len(W.seen), rng.randint(1, 6))):
                    W.chain.submit(tx)
            elif move == "stranger" and h:
                W.chain.faucet(mine[h]["note"].pay_spk(), mine[h]["note"].amount)
        except (Refused, LightningError):
            pass
        # the keeper is awake at every block
        if VERBOSE:
            print(f"step {step} move={move} h_before_tick={W.chain.height}")
        W.tick()
        if VERBOSE:
            for tx in W.seen[nseen[0]:]:
                tag = []
                for i in tx.vin:
                    pass
                outs = [(o.value, o.spk.hex()[:8]) for o in tx.vout]
                print(f"    tx {tx.txid[:8]} at h={W.chain.get_tx(tx.txid)[1] if W.chain.get_tx(tx.txid) else None} ins={[(i.txid[:8], i.vout) for i in tx.vin]} outs={len(tx.vout)}")
            nseen[0] = len(W.seen)
            print("    states", {k.hex()[:6]: r.state for k, r in W.K.recs.items()}, "height", W.chain.height)
        # demands: rebuild list of those that are in the chain (resent ones return)
        check(f"step {step} {move}")
    return W, mine, demands


if __name__ == "__main__":
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    rng = random.Random(seed)
    fails = 0
    for r in range(runs):
        s = rng.randrange(10**9)
        try:
            W, mine, demands = one(random.Random(s), random.Random(s).randint(15, 70))
            W.chain.engine.p.stdin.close()
        except AssertionError as e:
            fails += 1
            print(f"run {r} seed {s}: FAIL {str(e)[:300]}")
        except Exception as e:
            fails += 1
            import traceback
            print(f"run {r} seed {s}: ERROR {type(e).__name__}: {e}")
            traceback.print_exc()
    print(f"{runs} runs, {fails} failures")

"""fuzz_gap.py with a node and a Lightning node that now and then do not answer, with the hole of a01 closed (or not: "asis01").

A random attacker with what the project's own lacks: requests that reach the keeper between a block and its look, blocks that
hold several people's transactions and the keeper's together, a row limit small enough to be reached, several demands at once.

One round is one block. In it: some requests, the keeper's look at the block before, some more requests, and what users and
strangers hand to the miner. Then the block is closed. Or a reorg, never deeper than the keeper is built for, one block longer.

    python3 fuzz_gap.py RUNS SEED [poor] [leaves_out] [row=N] [pay=N] [asis]

asis: the software as it is. Without it, the gap of a02 (a demanded note that is asleep counts for nothing) is patched, so that
the attacker can look for something else behind it.
"""
import random
import traceback

from common import *
import chain as chain_module
import driver as driver_module
from driver_tests import GOOD
from faults import Faulty, Plan, patch_a01


def patch_a02():
    original = Driver._may_need

    def may_need(self, note_hash, paid=False, markers=()):
        rec = self.K.recs[note_hash]
        need = original(self, note_hash, paid, markers)
        if rec.state == DORMANT and not paid and markers:  # a demand that a watcher counts waits on it
            need += rec.note.amount + FEE + driver_module.DUST
        return need
    Driver._may_need = may_need


FAULTS, FAILED_CALLS = 0.12, {}


class AtHandOver(Plan):
    """Fails at the first transaction or payment that is handed over (later = 0), or at the first question after it (1)."""

    def __init__(self, later, stays):
        super().__init__(10 ** 9, stays)
        self.later, self.armed = later, False

    def ask(self, what):
        if not self.failed and not self.armed and what in ("chain.submit", "node.pay", "node.drop"):
            self.armed = True
            if self.later:
                return
            self.k = self.n + 1
        elif self.armed and self.later and not self.failed:
            self.k = self.n + 1
        super().ask(what)


class Wrong(AssertionError):
    pass


def once(rng, rounds, poor=False, leaves_out=False, count_spare=True, trace=None):
    log = trace if trace is not None else []
    window = rng.choice([13, 14, 16, 20, 30])
    W = World(window=window, tag=f"gap{rng.randrange(10 ** 12)}", marker_min=rng.choice([1500, 500, 100]),
              coins=rng.choice([1, 2, 3]) if poor else rng.choice([1, 2, 8]),
              coin=rng.choice([40_000, 70_000, 110_000]) if poor else 20_000_000)
    R, spk = W.D.reorg_depth, p2wsh(W.purse_script)
    keeper_node, crowd, wallet = W.net.node("keeper"), W.net.node("crowd", own_software=True), W.net.node("an honest wallet")
    mine, unpaid, held, demands, pockets, seen, keepers, excused = {}, [], [], [], [], {}, set(), set()
    cnt = [0]
    split = pay_plain([(spk, 100_000)] * 120, W.chain.faucet(spk, 13_000_000), W.purse, W.purse_script, spk)
    assert W.chain.submit(split).ok
    coins = [(split.txid, i, 100_000) for i in range(120)]
    W.blocks(R + 1)
    first_block = W.chain.height
    min_spare = [10 ** 9]

    def fresh(tag):
        cnt[0] += 1
        return sha256(b"%s %d" % (tag, cnt[0]))

    def in_chain(tx):
        return W.chain.get_tx(tx.txid) is not None

    def signs(h, verb, details):
        return mine[h]["key"].sign_msg(request_message(verb, h, details))

    def means():
        """What the keeper can spend now, and what every note with a demand in a block or a payment under way may need."""
        have = [v for txid, vout, v, height in W.chain.outputs_to(W.D.coins.spk)
                if v > 250 and W.chain.spender(txid, vout) is None and (txid, vout) not in W.D.coins.spent
                and ((txid, vout) in W.D.coins.own or (W.chain.height - height >= R))]
        waiting = {}
        for d, dh in demands:
            got = W.chain.get_tx(d.txid)
            if got is not None and got[1] <= W.chain.height and W.chain.spender(d.txid, 0) is None \
                    and Watcher(W.chain, W.bulletin).judge(d, got[1])["outcome"] in (OPEN, OVERDUE):
                waiting.setdefault(dh, []).append(d.vout[0].value)

        def need(h):
            r = W.K.recs[h]
            over = r.payout_at is not None or any(x in W.K.secrets for x in r.note.settle_hashes())
            p = W.K.recs.get(r.note.parent)
            over = over or p is not None and p.payout_at is not None  # the note it replaced was paid: void
            return (0 if over else r.note.amount + 930) + sum(s < 930 for s in waiting.get(h, [])) * 1_860
        flying = set(W.D.flights)
        return (sum(have) - 250 * (len(have) - 1) if have else 0), sum(need(h) for h in flying | set(waiting))

    def faulty(f):
        if rng.random() >= FAULTS:
            return f()
        plan, ch, nd = Plan(rng.randint(1, 60), rng.random() < 0.5), W.D.chain, W.D.node
        if rng.random() < 0.6:  # the reply to a hand-over is the one that is lost, or the question right after it
            plan = AtHandOver(rng.choice([0, 1]), rng.random() < 0.5)
        W.D.chain, W.D.node = Faulty(ch, plan, "chain"), Faulty(nd, plan, "node")
        try:
            return f()
        except ConnectionError as why:
            raise Refused(f"broke: {why}") from None
        finally:
            W.D.chain, W.D.node = ch, nd
            if plan.failed:
                FAILED_CALLS[plan.failed] = FAILED_CALLS.get(plan.failed, 0) + 1
                log.append(f"      FAULT at {plan.failed}{' and after' if plan.stays else ''}")

    def request(what, f):
        before = means() if poor else None
        faulty(f)
        log.append(f"      granted: {what}")
        if poor and what.startswith(("withdraw", "pay", "on chain")):
            left, need = means()
            if left < need:
                raise Wrong(f"a request was granted ({what}) and left {left} sats where {need} may be needed (before it: {before})")

    def user_request():
        h = rng.choice(list(mine)) if mine else None
        what = rng.choice(["deposit", "deposit", "pay deposit", "reissue", "reissue", "tell", "withdraw", "withdraw", "pay", "on chain",
                           "on chain", "inside", "pay a user", "decide", "decide"])
        try:
            if what == "deposit":
                key, s = W.user("u"), fresh(b"release")
                n, sig, inv = W.D.deposit(key.pub, rng.randint(1_000, 60_000), sha256(s), f"n{cnt[0]}")
                mine[n.hash()] = dict(note=n, sig=sig, key=key, release=s, tag=None, payout=None, inside=None)
                if rng.random() < 0.8:
                    p = crowd.pay(inv)
                    mine[n.hash()]["tag"] = p.secret
                else:
                    unpaid.append((inv, n.hash()))
                log.append(f"      deposit {n.label} {n.amount}")
            elif what == "pay deposit" and unpaid:
                inv, nh = unpaid.pop(rng.randrange(len(unpaid)))
                p = crowd.pay(inv)
                if p.state == SUCCEEDED:
                    mine[nh]["tag"] = p.secret
                    log.append(f"      paid the deposit {mine[nh]['note'].label}")
            elif what == "reissue" and h:
                parts, left = [], mine[h]["note"].amount
                for _ in range(rng.randint(1, 3)):
                    if left < 1_000:
                        break
                    a = rng.randint(1_000, left)
                    left -= a
                    parts.append((a, fresh(b"release"), fresh(b"payee") if rng.random() < 0.4 else None, None))
                if unpaid and parts and rng.random() < 0.5:
                    inv, dh = rng.choice(unpaid)
                    parts[-1] = (mine[dh]["note"].amount, parts[-1][1], None, (inv, dh))
                specs = [{"user": mine[h]["key"].pub, "amount": a, "release": sha256(s), "label": f"c{cnt[0]}-{i}",
                          "payout": to[0].payment_hash if to else sha256(ps) if ps else None,
                          "consent": mine[to[1]]["key"].sign_msg(consent_message(to[1])) if to else None}
                         for i, (a, s, ps, to) in enumerate(parts)]
                kids = faulty(lambda: W.D.reissue(h, specs, signs(h, "reissue", spec_details(specs))))
                for (c, csig), (a, s, ps, to) in zip(kids, parts):
                    mine[c.hash()] = dict(note=c, sig=csig, key=mine[h]["key"], release=s, tag=mine[h]["release"], payout=ps, inside=to)
                log.append(f"      reissued {mine[h]['note'].label} into {[(c.label, c.amount) for c, _ in kids]}")
            elif what == "tell" and h:
                W.D.tell(rng.choice([mine[h]["release"]] + ([mine[h]["payout"]] if mine[h]["payout"] else [])))
                log.append(f"      told a secret of {mine[h]['note'].label}")
            elif what in ("withdraw", "pay") and h:
                m = mine[h]
                n, secret = m["note"], m["release"] if what == "withdraw" else m["payout"]
                if secret is None:
                    return
                wait = rng.choice([1, 2, W.D.longest_wait, W.D.longest_wait])
                if rng.random() < 0.3 and what == "withdraw":
                    inv = wallet.invoice(n.amount, secret=secret, final_wait=wait)
                else:
                    inv = crowd.invoice(n.amount, payment_hash=sha256(secret), final_wait=wait)
                    held.append(secret)
                request(f"{what} {n.label} {n.amount} wait {wait}", lambda: (W.D.withdraw if what == "withdraw" else W.D.pay)(
                    h, inv, signs(h, what, invoice_details(inv))))
            elif what == "on chain" and h:
                request(f"on chain {mine[h]['note'].label} {mine[h]['note'].amount}", lambda: W.D.withdraw_on_chain(
                    h, signs(h, "withdraw on chain", [c.hex() for c in W.K.recs[h].children])))
            elif what == "inside" and h and mine[h]["inside"]:
                inv, dh = mine[h]["inside"]
                W.D.pay(h, inv, signs(h, "pay", invoice_details(inv)))
                mine[dh]["tag"] = W.D.proof_of_payment(h)
                log.append(f"      {mine[h]['note'].label} paid {mine[dh]['note'].label} inside")
            elif what == "decide" and held:
                secret = held.pop(rng.randrange(len(held)))
                crowd.settle(secret) if rng.random() < 0.6 else crowd.cancel(sha256(secret))
        except (Refused, LightningError) as why:
            if not isinstance(why, (Refused, LightningError)):
                raise

    def make_demand(h, pocket=False):
        m = mine[h]
        if m["tag"] is None or not coins:
            return None
        value = rng.choice([m["note"].marker_min, m["note"].marker_min, 1_500, 5_000])
        tx = build_demand(m["note"], m["tag"], coins.pop(), W.purse, W.purse_script, spk, marker_value=max(value, m["note"].marker_min))
        W.bulletin[tx.txid] = (m["note"], m["sig"])
        return tx

    def user_txs():
        for _ in range(rng.choice([0, 0, 1, 1, 2, 4])):
            h = rng.choice(list(mine)) if mine else None
            what = rng.choice(["demand", "demand", "demand", "take back", "take back", "stranger", "again", "pocket"])
            if what == "demand" and h:
                tx = make_demand(h)
                if tx is not None and W.chain.submit(tx).ok:
                    demands.append((tx, h))
                    log.append(f"      demand on {mine[h]['note'].label} marker {tx.vout[0].value}")
            elif what == "pocket" and h:
                tx = make_demand(h)
                if tx is not None:
                    pockets.append((tx, h))
            elif what == "take back" and demands:
                d, dh = rng.choice(demands)
                if in_chain(d) and W.take_back(mine[dh]["note"], mine[dh]["key"], d):
                    log.append(f"      take-back on {mine[dh]['note'].label}")
            elif what == "stranger" and h:
                W.chain.faucet(mine[h]["note"].pay_spk(), mine[h]["note"].amount)
                log.append(f"      a stranger pays {mine[h]['note'].label}")
            elif what == "again":
                gone = [tx for tx in seen.values() if not in_chain(tx)]
                if gone:
                    W.chain.submit(rng.choice(gone))

    def remember():
        for _h, block in W.chain.blocks_from(max(0, W.chain.height - 2 * R - 2)):
            for tx in block:
                if not tx.is_coinbase:
                    seen[tx.txid] = tx
        keepers.update(W.D.sent)

    def reorg(depth, first=None):
        if W.chain.height - depth <= first_block:
            return
        if not leaves_out and first is None:
            W.tick()  # the keeper has looked at the newest block before a fork takes it away, and what it handed over is in a block
        remember()
        top = W.chain.height
        old = [[tx for tx in block if not tx.is_coinbase] for _h, block in W.chain.blocks_from(top - depth + 1)]
        W.chain.rewind(top - depth)
        log.append(f"      REORG of {depth}")
        for place, block in enumerate(old + [[]]):
            before = W.chain.height
            with W.chain.block():
                if place == 0:
                    for tx, ph in ([first] if first else []) + [p for p in pockets if rng.random() < 0.7]:
                        if W.chain.submit(tx).ok:
                            demands.append((tx, ph))
                            log.append(f"        a kept-back demand on {mine[ph]['note'].label} goes in low")
                            if (tx, ph) in pockets:
                                pockets.remove((tx, ph))
                for tx in block:
                    if leaves_out:
                        if rng.random() < 0.6:
                            W.chain.submit(tx)
                    elif tx.txid in keepers:
                        for d, dh in demands:
                            if in_chain(d) and any((i.txid, i.vout) == (d.txid, 0) for i in tx.vin) and rng.random() < 0.5:
                                W.take_back(mine[dh]["note"], mine[dh]["key"], d)  # goes in only where it is valid already
                        W.chain.submit(tx)
                    elif rng.random() < 0.8:
                        W.chain.submit(tx)
            if W.chain.height == before:
                W.chain.mine(1)

    def check():
        first = {}
        for h, r in W.K.recs.items():
            first[h] = first[r.note.parent] if r.note.parent is not None else h

        def top(h):
            d = first[h]
            payer = W.K.named.get(W.K.recs[d].note.activate)
            return top(payer) if payer is not None and W.K.recs[d].note.activate in W.K.secrets else d
        paid = {}
        for p in W.net.payments:
            if p.payer == "keeper" and p.state == SUCCEEDED:
                h = [h for h, r in W.K.recs.items() if p.payment_hash in r.note.settle_hashes()][0]
                paid[top(h)] = paid.get(top(h), 0) + p.amount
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
                paid[top(h)] = paid.get(top(h), 0) + sats
        for h, r in W.K.recs.items():
            if r.note.parent is None and paid.get(h, 0) > keeper_node.settled.get(r.note.activate, 0):
                raise Wrong(f"deposit {r.note.label} brought in {keeper_node.settled.get(r.note.activate, 0)} and had {paid[h]} paid out")
        wrong = W.K.audit()
        if wrong:
            raise Wrong(f"audit: {wrong[0]}")
        if poor:
            have, need = means()
            if have < need:
                excused.update(d.txid for d, _dh in demands if in_chain(d) and W.chain.spender(d.txid, 0) is None)
        judge = Watcher(W.chain, W.bulletin)
        for d, dh in demands:
            if not in_chain(d) or d.txid in excused:
                continue
            row = judge.judge(d, W.chain.get_tx(d.txid)[1])
            o = row["outcome"]
            if o == BAD_ANSWER or o in (DEFAULT, OVERDUE) and not leaves_out:
                raise Wrong(f"{o} on {mine[dh]['note'].label} (window {mine[dh]['note'].window}, demanded in {row['demand_height']}): {row['detail']}")
            if o in GOOD and not leaves_out:
                spare = row["demand_height"] + mine[dh]["note"].window - (row["answer_height"] + R) - 1
                min_spare[0] = min(min_spare[0], spare)
                if count_spare and spare < 1:
                    raise Wrong(f"answered with {spare} blocks to spare: {mine[dh]['note'].label} window {window} demanded in {row['demand_height']} answered in {row['answer_height']}")

    def round_():
        before = W.chain.height
        log.append(f"   look at block {before}")
        with W.chain.look():
            for _ in range(rng.choice([0, 0, 1, 2, 4])):
                user_request()  # between the block and the look
            try:
                faulty(W.D.step)
            except Refused:
                pass
            for _ in range(rng.choice([0, 0, 1, 2, 4])):
                user_request()  # after the look, before the next block
            user_txs()
        if W.chain.height == before:
            W.chain.mine(1)
        W.net.on_block()
        remember()
        check()

    try:
        for _ in range(rounds):
            round_()
            if rng.random() < 0.12 and mine:
                # the squeeze: a demand kept back, a payment held to its last block, the demand put below its start
                if not leaves_out:
                    W.tick()
                    check()
                h = rng.choice(list(mine))
                m, first = mine[h], None
                if rng.random() < 0.5 and m["tag"] is not None and W.K.recs[h].state == LIVE and coins:
                    try:
                        inv = crowd.invoice(m["note"].amount, payment_hash=m["note"].release, final_wait=W.D.longest_wait)
                        tx = make_demand(h)
                        W.D.withdraw(h, inv, signs(h, "withdraw", invoice_details(inv)))
                        first = (tx, h)
                        log.append(f"      SQUEEZE on {m['note'].label}")
                    except (Refused, LightningError):
                        pass
                reorg(rng.randint(1, R) if first is None else R, first)
                W.net.on_block()
                check()
        for secret in held:
            if rng.random() < 0.5:
                try:
                    crowd.settle(secret)
                except LightningError:
                    pass
        if poor:
            W.tick()
            W.give_the_keeper(100_000_000)
            W.net.on_block()
        for _ in range(W.K.window + R + 3):
            before = W.chain.height
            W.look()
            if W.chain.height == before:
                W.chain.mine(1)
            W.net.on_block()
            check()
        for h in list(mine):  # the endgame: every note is demanded
            tx = make_demand(h)
            if tx is not None and W.chain.submit(tx).ok:
                demands.append((tx, h))
                W.tick()
        for _ in range(R + 6):
            W.blocks(1)
        check()
        judged = [(d, dh, Watcher(W.chain, W.bulletin).judge(d, W.chain.get_tx(d.txid)[1])) for d, dh in demands if in_chain(d)]
        for d, dh, row in judged:
            if not row["outcome"].startswith("INVALID") and row["outcome"] not in GOOD and d.txid not in excused and not leaves_out:
                raise Wrong(f"after everything settled a demand on {mine[dh]['note'].label} reads {row['outcome']}: {row['detail']}")
            if row["outcome"] in (OPEN, OVERDUE) and d.txid not in excused:
                raise Wrong(f"after everything settled a demand on {mine[dh]['note'].label} is still {row['outcome']}")
        return len(judged), min_spare[0]
    finally:
        W.close()


if __name__ == "__main__":
    args = sys.argv[1:]
    runs, seed = int(args[0]), int(args[1])
    opts = args[2:]
    for o in opts:
        if o.startswith("row="):
            chain_module.MAX_CONNECTED = int(o[4:])
        if o.startswith("pay="):
            driver_module.MAX_POINTER_VOUT = int(o[4:]) - 1
    if "asis" not in opts:
        patch_a02()
    if "asis01" not in opts:
        patch_a01()
    total, spare, found = 0, 10 ** 9, {}
    for i in range(runs):
        trace = []
        rng = random.Random(f"{seed}-{i}")
        try:
            j, s = once(rng, rng.randint(8, 45), poor="poor" in opts, leaves_out="leaves_out" in opts,
                        count_spare=False, trace=trace)
            total, spare = total + j, min(spare, s)
        except Wrong as why:
            kind = str(why).split(" ")[0:3]
            found.setdefault(" ".join(kind), []).append((i, str(why)))
            if len(found[" ".join(kind)]) == 1:
                print(f"run {i}: {why}", flush=True)
                if "trace" in opts:
                    print("\n".join(trace[-60:]))
        except Exception as why:
            print(f"run {i} broke: {type(why).__name__}: {why}", flush=True)
            traceback.print_exc()
            break
        if i % 100 == 99:
            print(f"   {i + 1} runs: {total} demands judged, tightest {spare}; wrong so far: { {k: len(v) for k, v in found.items()} }", flush=True)
    print(f"{runs} runs, seed {seed}, {opts}: {total} demands judged, tightest {spare}; wrong: { {k: len(v) for k, v in found.items()} }")
    print("failed calls:", dict(sorted(FAILED_CALLS.items())))

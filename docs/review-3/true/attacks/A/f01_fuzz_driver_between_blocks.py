"""f01: the random attacker of proto/driver_tests.py, with the keeper stepping at every BLOCK only.

driver_tests.py lets the keeper's driver run `step` after every single move of the attacker
(World.tick). Rule D7 and driver.py say `step` runs when a block arrives. Here the keeper
steps after every new block, and never between two requests that arrive inside one block
interval. The watcher looks at every demand after every block.

The moves are those of driver_tests.py, copied, plus:
  - "refuse and ask again": a payee refuses a payment it holds; before the next block its user
    asks for some other payment, and then asks again for the note whose payment was refused.
    The attacker keeps one small live note of its own for that other payment;
  - with --held: "hold" (a withdrawal to an invoice its payee holds, with the longest wait)
    and "demand a paying note";
  - with --early: one deposit in five shows its release secret to the keeper before asking
    for the note, and "tell early" shows a secret no note uses yet (attack a03).

    python3 f01_fuzz_driver_between_blocks.py [runs] [seed] [--held] [--fix-rearm] [--early] [--no-audit]

--held       more payments held by their payee and more demands on notes that are being paid. Without it the
             attacker almost never reaches the state attack a01 needs, and finds nothing.
--early      secrets shown before their notes exist (see above).
--no-audit   does not ask the books for their own audit, to see what else a run shows.
--fix-rearm  patches a COPY of the behaviour in memory (not proto/): after `_pay` has looked at payments it also
             answers demands. That closes the first way into attack a01 (its run C), so the run shows what else,
             if anything, the per-block keeper gets wrong. It does not close a01's second way in (run D), which
             needs a keeper without coins and which this attacker never sets up.

It prints how many runs failed, by kind, and always exits 0: a failure is a finding, not an error of the script.
"""
import random
import sys

from _world import World, invoice_details, request_message, spec_details
from btc import Key, p2wsh, sha256
from driver import Driver
from keeper import Refused
from lightning import IN_FLIGHT, SUCCEEDED, Invoice, LightningError
from receipts import BAD_ANSWER, DEFAULT, OVERDUE, PAID, PAID_EARLIER, SETTLED, VOID
from watcher import Watcher

GOOD = (PAID, PAID_EARLIER, SETTLED, VOID)
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
RUNS = int(ARGS[0]) if ARGS else 300
SEED = int(ARGS[1]) if len(ARGS) > 1 else 2026
EARLY = "--early" in sys.argv

if "--fix-rearm" in sys.argv:
    _pay = Driver._pay

    def _pay_then_answer(self, note_hash, payment_hash, inv):
        _pay(self, note_hash, payment_hash, inv)
        self._answer_demands()
    Driver._pay = _pay_then_answer


class BlockWorld(World):
    """The keeper steps whenever a block arrives, whoever made the block.

    After every such step the watcher looks at every demand posted so far. A late answer reads as PAID
    (SPEC 12.15), so a demand that stood OVERDUE for a while would be missed by a look at the end.
    """
    watch = None

    def tick(self):
        super().tick()
        judge = Watcher(self.chain, self.bulletin)
        for d in self.watch or []:
            row = judge.judge(d, self.chain.get_tx(d.txid)[1])
            assert row["outcome"] not in (DEFAULT, BAD_ANSWER, OVERDUE), f"VERDICT: {row['outcome']}: {row['detail'][:60]}"

    def demand(self, n, sig, tag_secret):
        from receipts import build_demand
        coin = self.chain.faucet(p2wsh(self.purse_script), 100_000)
        self.tick()
        tx = build_demand(n, tag_secret, coin, self.purse, self.purse_script, p2wsh(self.purse_script))
        assert self.chain.submit(tx).ok
        self.bulletin[tx.txid] = (n, sig)
        self.watch.append(tx)
        self.tick()
        return tx

    def take_back(self, n, user_key, demand_tx):
        ok = super().take_back(n, user_key, demand_tx)
        if ok:
            self.tick()
        return ok


def once(rng, steps, log):
    W = BlockWorld(window=rng.choice([8, 12, 20, 30]), answer_margin=2, tag=f"f{rng.randrange(10 ** 9)}")
    W.watch = []
    keeper_node = W.net.node("keeper")
    crowds = [W.net.node(f"crowd{i}", own_software=True) for i in range(3)]
    honest = W.net.node("an honest wallet")
    mine, unpaid, held, demands, count = {}, [], [], [], [0]
    spare, _sig, spare_key, _s, _k = W.live_note(1_000)  # a small live note the attacker keeps, for "refuse and ask again"

    def fresh(tag):
        count[0] += 1
        return sha256(b"%s %d" % (tag, count[0]))

    def owner_signs(h, verb, details):
        return mine[h]["key"].sign_msg(request_message(verb, h, details))

    def check():
        root = {}
        for h, r in W.K.recs.items():
            root[h] = root[r.note.parent] if r.note.parent is not None else h
        paid = {}
        for p in W.net.payments:
            if p.payer == "keeper" and p.state == SUCCEEDED:
                for_note = [h for h, r in W.K.recs.items() if p.payment_hash in r.note.settle_hashes()]
                assert for_note, "the keeper paid an invoice that no note of its own names"
                paid[root[for_note[0]]] = paid.get(root[for_note[0]], 0) + p.amount
        for h, r in W.K.recs.items():
            if r.payout_at is not None:
                paid[root[h]] = paid.get(root[h], 0) + r.note.amount
        for h, r in W.K.recs.items():
            if r.note.parent is None:
                came_in = keeper_node.settled.get(r.note.activate, 0)
                assert paid.get(h, 0) <= came_in, f"MONEY: a deposit that brought in {came_in} sats has had {paid.get(h, 0)} paid out"
        wrong = [] if "--no-audit" in sys.argv else W.K.audit()
        assert not wrong, f"AUDIT: {wrong[0]}"
        judge = Watcher(W.chain, W.bulletin)
        for d, h in demands:
            row = judge.judge(d, W.chain.get_tx(d.txid)[1])
            assert row["outcome"] not in (DEFAULT, BAD_ANSWER, OVERDUE), f"VERDICT: {row['outcome']}: {row['detail'][:60]}"

    def ask(h, move, node=None, wait=None):
        m = mine[h]
        n, secret = m["note"], (m["release"] if move == "withdraw" else m["payout"])
        if secret is None:
            return
        amount = n.amount if node or rng.random() > 0.1 else rng.choice([None, n.amount + 1, n.amount - 1])
        wait = wait or rng.choice([1, 3, W.D.longest_wait, W.D.longest_wait, W.D.longest_wait + 1])
        if node is None and rng.random() < 0.35 and move == "withdraw":
            inv = honest.invoice(amount, secret=secret, final_wait=wait)
        else:
            inv = (node or rng.choice(crowds)).invoice(amount, payment_hash=sha256(secret), final_wait=wait)
            held.append((secret, h))
        (W.D.withdraw if move == "withdraw" else W.D.pay)(h, inv, owner_signs(h, move, invoice_details(inv)))

    moves = ["deposit", "deposit", "pay deposit", "reissue", "reissue", "tell", "withdraw", "withdraw", "pay", "pay",
             "decide", "decide", "refuse and ask again", "on chain", "demand", "demand", "demand", "blocks", "blocks",
             "blocks", "take back", "stranger"] + (["tell early"] if EARLY else [])
    if "--held" in sys.argv:  # more payments held by their payee, more demands on notes that are being paid
        moves += ["hold", "hold", "hold", "demand a paying note", "demand a paying note", "refuse and ask again",
                  "refuse and ask again", "blocks", "blocks"]
    for _ in range(steps):
        move = rng.choice(moves)
        h = rng.choice(list(mine)) if mine else None
        log.append(move)
        try:
            if move == "deposit":
                key, s = W.user("fz-user"), fresh(b"release")
                if EARLY and rng.random() < 0.2:
                    W.D.tell(s)
                n, sig, inv = W.D.deposit(key.pub, rng.randint(1_000, 60_000), sha256(s), "d")
                mine[n.hash()] = dict(note=n, sig=sig, key=key, release=s, tag=None, payout=None)
                if rng.random() < 0.75:
                    p = crowds[0].pay(inv)
                    mine[n.hash()]["tag"] = p.secret
                else:
                    unpaid.append((inv, n.hash()))
            elif move == "pay deposit" and unpaid:
                inv, nh = unpaid.pop(rng.randrange(len(unpaid)))
                p = crowds[0].pay(inv)
                if p.state == SUCCEEDED:
                    mine[nh]["tag"] = p.secret
            elif move == "reissue" and h:
                parts, left = [], mine[h]["note"].amount
                for _i in range(rng.randint(1, 3)):
                    a = rng.randint(1_000, max(1_000, left))
                    left = max(0, left - a)
                    parts.append((a, fresh(b"release"), fresh(b"payee") if rng.random() < 0.5 else None))
                specs = [{"user": mine[h]["key"].pub, "amount": a, "release": sha256(s),
                          "payout": sha256(ps) if ps else None} for a, s, ps in parts]
                kids = W.D.reissue(h, specs, owner_signs(h, "reissue", spec_details(specs)))
                for (c, csig), (a, s, ps) in zip(kids, parts):
                    mine[c.hash()] = dict(note=c, sig=csig, key=mine[h]["key"], release=s, tag=mine[h]["release"], payout=ps)
            elif move == "tell" and h:
                W.D.tell(rng.choice([mine[h]["release"]] + ([mine[h]["payout"]] if mine[h]["payout"] else [])))
            elif move == "tell early":
                W.D.tell(fresh(b"release"))
            elif move == "refuse and ask again":
                # A payee refuses a payment it holds. Before the next block its user asks for some other payment
                # (to a node that does not exist: it fails at once), and then asks again for the note whose
                # payment was refused, with an invoice of a node that has none for that hash yet.
                paying = [x for x in mine if W.K.recs[x].state == "paying" and x in W.D.flights]
                if not paying:
                    continue
                x = rng.choice(paying)
                payment_hash = W.D.flights[x]
                for c in crowds:
                    c.cancel(payment_hash)
                ghost = Invoice("nobody at all", spare.release, spare.amount, final_wait=1)
                W.D.withdraw(spare.hash(), ghost, spare_key.sign_msg(request_message("withdraw", spare.hash(), invoice_details(ghost))))
                crowds.append(W.net.node(f"crowd{len(crowds)}", own_software=True))
                again = "withdraw" if payment_hash == mine[x]["note"].release else "pay"
                before = len(held)
                ask(x, again, node=crowds[-1], wait=rng.choice([3, W.D.longest_wait]))
                del held[before:]  # this payment its payee keeps holding: no "decide" move touches it
            elif move in ("withdraw", "pay") and h:
                ask(h, move)
            elif move == "hold":
                lives = [y for y in mine if W.K.recs[y].state == "live"]
                if lives:
                    crowds.append(W.net.node(f"crowd{len(crowds)}", own_software=True))
                    ask(rng.choice(lives), "withdraw", node=crowds[-1], wait=W.D.longest_wait)
            elif move == "demand a paying note":
                paying = [x for x in mine if W.K.recs[x].state == "paying" and mine[x]["tag"] is not None]
                if paying:
                    x = rng.choice(paying)
                    demands.append((W.demand(mine[x]["note"], mine[x]["sig"], mine[x]["tag"]), x))
            elif move == "decide" and held:
                secret, _x = held.pop(rng.randrange(len(held)))
                for c in crowds:
                    (c.settle(secret) if rng.random() < 0.6 else c.cancel(sha256(secret)))
            elif move == "on chain" and h:
                W.D.withdraw_on_chain(h, owner_signs(h, "withdraw on chain", []))
                W.tick()  # the payout made a block
            elif move == "demand" and h:
                m = mine[h]
                tag = m["tag"] if m["tag"] is not None and rng.random() < 0.95 else fresh(b"guess")
                demands.append((W.demand(m["note"], m["sig"], tag), h))
            elif move == "blocks":
                W.blocks(rng.randint(1, 3))
            elif move == "take back" and demands:
                d, dh = rng.choice(demands)
                W.take_back(mine[dh]["note"], mine[dh]["key"], d)
            elif move == "stranger" and h:
                W.chain.faucet(mine[h]["note"].pay_spk(), mine[h]["note"].amount)
                W.tick()
        except (Refused, LightningError):
            pass
        check()
    for secret, _x in held:
        for c in crowds:
            try:
                if rng.random() < 0.5:
                    c.settle(secret)
            except LightningError:
                pass
    W.tick()
    W.blocks(max(W.K.window, 80) + 2)
    for h, m in mine.items():
        if m["tag"] is not None:
            demands.append((W.demand(m["note"], m["sig"], m["tag"]), h))
    W.blocks(2)
    check()
    judge, judged = Watcher(W.chain, W.bulletin), 0
    for d, h in demands:
        row = judge.judge(d, W.chain.get_tx(d.txid)[1])
        if row["outcome"].startswith("INVALID"):
            continue
        judged += 1
        assert row["outcome"] in GOOD, f"END: {row['outcome']}: {row['detail'][:60]}"
    assert not any(p.state == IN_FLIGHT for p in W.net.payments if p.payer == "keeper"), "END: a payment is still in flight"
    W.chain.engine.p.stdin.close()
    W.chain.engine.p.wait(timeout=10)
    return judged


rng = random.Random(SEED)
kinds, judged, first = {}, 0, {}
for run in range(RUNS):
    log = []
    try:
        judged += once(rng, rng.randint(10, 70), log)
    except AssertionError as e:
        kind = str(e).split(":")[0] + ": " + str(e).split(":")[1].strip()[:40]
        kinds[kind] = kinds.get(kind, 0) + 1
        first.setdefault(kind, (run, str(e), log[-6:]))
print(f"{RUNS} random attacks, seed {SEED}, flags {[a for a in sys.argv[1:] if a.startswith('--')]}: {judged} demands judged in the runs that ended clean")
for kind, n in sorted(kinds.items(), key=lambda kv: -kv[1]):
    run, text, tail = first[kind]
    print(f"  {n:4d} runs failed with  {kind}\n         first: run {run}: {text[:110]}\n         last moves: {tail}")
if not kinds:
    print("  no run failed")

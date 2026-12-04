"""a04_random_attacker.py: the random attacker of proto/driver_tests.py, let loose on the proposal.

    cd attacks && python3 a04_random_attacker.py [runs] [seed]

The attacker is every user, every payee and every stranger, as in driver_tests.py. It can now also do what
the proposal allows: ask for a pay note that names an invoice of the keeper's own, ask to have it paid,
pay such an invoice from outside before and after, open the payee's release secret early, and all of that
in any order with everything the attacker could do before. There are no reorgs here (a02 has those).

Checked after every move, as in driver_tests.py: for each deposit that came in over Lightning, no more has
gone out than came in, counting every note made from it AND every deposit note that was paid for from
inside with a note made from it. The books pass their own audit. The keeper's software broke on nothing.
No demand a watcher would count stands unanswered or reads as a default.

First the attacker is shown to have teeth: each condition of the proposal is taken out in turn, and the
attacker has to notice. Then the proposal runs with every condition in place.
"""
import random
import sys

from proposal import (DEAD, DORMANT, LIVE, Key, PDriver, PKeeper, Refused, World, invoice_details, request_message, say,
                      sha256, spec_details)
from lightning import IN_FLIGHT, SUCCEEDED, LightningError
from receipts import BAD_ANSWER, DEFAULT, OVERDUE, PAID, PAID_EARLIER, SETTLED, VOID
from watcher import Watcher

GOOD = (PAID, PAID_EARLIER, SETTLED, VOID)


class Caught(AssertionError):
    pass


def attack_once(rng: random.Random, steps: int, books=PKeeper, software=PDriver, stats=None):
    W = World(window=rng.choice([8, 12, 20, 30]), answer_margin=2, tag=f"fz{rng.randrange(10 ** 9)}",
              books=books, software=software)
    keeper_node, crowd = W.net.node("keeper"), W.net.node("crowd", own_software=True)
    honest_wallet = W.net.node("an honest wallet")
    mine = {}  # note hash -> what its user knows: note, sig, key, release secret, tag secret, payout secret, inside
    unpaid = []  # (invoice, note hash) of deposits not paid yet; a named one stays here, so the crowd still tries it
    held = []  # secrets of payments the crowd is holding as payee
    demands = []  # (demand tx, note hash)
    paid_inside = {}  # deposit note hash -> the pay note that paid for it from inside
    count = [0]
    stats = stats if stats is not None else {}

    def bump(what):
        stats[what] = stats.get(what, 0) + 1

    def fresh(tag):
        count[0] += 1
        return sha256(b"%s %d" % (tag, count[0]))

    def owner_signs(h, verb, details, wrong=False):
        key = Key("a stranger") if wrong else mine[h]["key"]
        return key.sign_msg(request_message(verb, h, details))

    def root_of(h):
        r = W.K.recs[h]
        if r.note.parent is not None:
            return root_of(r.note.parent)
        return root_of(paid_inside[h]) if h in paid_inside else h

    def check():
        paid = {}
        for p in W.net.payments:
            if p.payer == "keeper" and p.state == SUCCEEDED:
                for_note = [h for h, r in W.K.recs.items() if r.paying == p.payment_hash or p.payment_hash in r.note.settle_hashes()]
                if not for_note:
                    raise Caught("the keeper paid an invoice that no note of its own names")
                paid[root_of(for_note[0])] = paid.get(root_of(for_note[0]), 0) + p.amount
        for h, r in W.K.recs.items():
            if r.payout_at is not None:
                paid[root_of(h)] = paid.get(root_of(h), 0) + r.note.amount
        took_in = paid_out = 0
        for h, r in W.K.recs.items():
            if r.note.parent is None and h not in paid_inside:
                came_in = keeper_node.settled.get(r.note.activate, 0)
                took_in, paid_out = took_in + came_in, paid_out + paid.get(h, 0)
                if paid.get(h, 0) > came_in:
                    raise Caught(f"money: a deposit that brought in {came_in} sats has had {paid.get(h, 0)} paid out for it")
        wrong = W.K.audit()
        if wrong:
            raise Caught(f"audit: {wrong[0]}")
        broke = [line for line in W.D.log if "broke" in line]
        if broke:
            raise Caught(f"software: {broke[0]}")
        judge = Watcher(W.chain, W.bulletin)
        for d, h in demands:
            row = judge.judge(d, W.chain.get_tx(d.txid)[1])
            if row["outcome"] in (DEFAULT, BAD_ANSWER, OVERDUE):
                raise Caught(f"verdict: an honest keeper that was awake got {row['outcome']}: {row['detail']}")
        return took_in, paid_out

    for _ in range(steps):
        move = rng.choice(["deposit", "deposit", "deposit", "pay deposit", "reissue", "name", "name", "name", "name",
                           "pay inside", "pay inside", "pay inside", "pay inside", "tell", "withdraw", "withdraw", "pay",
                           "decide", "decide", "on chain", "demand", "demand", "demand", "blocks", "blocks", "take back",
                           "stranger", "early"])
        h = rng.choice(list(mine)) if mine else None
        try:
            if move == "deposit":
                key, s = W.user("fz-user"), fresh(b"release")
                n, sig, inv = W.D.deposit(key.pub, rng.choice([5_000, 5_000, 20_000, rng.randint(1_000, 60_000)]), sha256(s), "d")
                mine[n.hash()] = dict(note=n, sig=sig, key=key, release=s, tag=None, payout=None, inside=None)
                if rng.random() < 0.5:
                    p = crowd.pay(inv)
                    mine[n.hash()]["tag"] = p.secret
                else:
                    unpaid.append((inv, n.hash()))
            elif move == "pay deposit" and unpaid:
                inv, nh = rng.choice(unpaid)  # paid from outside, whether or not a pay note names it by now
                p = crowd.pay(inv)
                if p.state == SUCCEEDED:
                    mine[nh]["tag"] = p.secret
                    bump("deposits paid from outside")
            elif move == "name" and h and unpaid:
                inv, nh = rng.choice(unpaid)
                fits = [x for x, m in mine.items() if m["note"].amount >= inv.amount and x != nh]
                awake = [x for x in fits if W.K.recs[x].state == LIVE]
                h = rng.choice(awake) if awake and rng.random() < 0.8 else (rng.choice(fits) if fits else h)
                old = mine[h]["note"]
                amount = inv.amount if rng.random() < 0.9 else rng.choice([inv.amount - 1, inv.amount + 1, old.amount])
                parts = [(amount, fresh(b"release"), None, (inv, nh))]
                if old.amount - amount >= 1_000 and rng.random() < 0.7:
                    parts.append((old.amount - amount, fresh(b"release"), None, None))
                if rng.random() < 0.1:  # the same invoice a second time in one request
                    parts.append((amount, fresh(b"release"), None, (inv, nh)))
                specs = [{"user": mine[h]["key"].pub, "amount": a, "release": sha256(s),
                          "payout": ins[0].payment_hash if ins else None} for a, s, _ps, ins in parts]
                kids = W.D.reissue(h, specs, owner_signs(h, "reissue", spec_details(specs), wrong=rng.random() < 0.05))
                for (c, csig), (a, s, _ps, ins) in zip(kids, parts):
                    mine[c.hash()] = dict(note=c, sig=csig, key=mine[h]["key"], release=s, tag=mine[h]["release"],
                                          payout=None, inside=ins)
                bump("pay notes that name an invoice of the keeper's own")
                if rng.random() < 0.7:
                    W.D.tell(mine[h]["release"])  # step 3 of the proposal: the old secret is opened, the pay note wakes
            elif move == "pay inside":
                named = [x for x, m in mine.items() if m["inside"]]
                if named:
                    c = rng.choice(named)
                    inv, nh = mine[c]["inside"]
                    before = W.K.recs[c].state
                    try:
                        k = W.D.pay(c, inv, owner_signs(c, "pay", invoice_details(inv), wrong=rng.random() < 0.05))
                    except Refused as why:
                        bump("  inside payment refused: " + str(why).split(";")[0][:70])
                        raise
                    if k is not None and sha256(k) == inv.payment_hash:
                        paid_inside[nh] = c
                        mine[nh]["tag"] = k
                        mine[c]["payout"] = k
                        bump("invoices paid from inside")
                        if W.K.recs[nh].state != LIVE:
                            raise Caught(f"payer: a pay note that was {before} ended by k and the deposit note is "
                                         f"{W.K.recs[nh].state}: the payer lost its value and the payee was not paid")
            elif move == "reissue" and h:
                parts, left = [], mine[h]["note"].amount
                for _i in range(rng.randint(1, 3)):
                    a = rng.randint(1_000, max(1_000, left)) if rng.random() < 0.9 else left + rng.randint(1, 5)
                    left = max(0, left - a)
                    s, ps = fresh(b"release"), (fresh(b"payee") if rng.random() < 0.4 else None)
                    parts.append((a, s, ps))
                specs = [{"user": mine[h]["key"].pub, "amount": a, "release": sha256(s),
                          "payout": sha256(ps) if ps else None} for a, s, ps in parts]
                kids = W.D.reissue(h, specs, owner_signs(h, "reissue", spec_details(specs), wrong=rng.random() < 0.1))
                for (c, csig), (a, s, ps) in zip(kids, parts):
                    mine[c.hash()] = dict(note=c, sig=csig, key=mine[h]["key"], release=s, tag=mine[h]["release"],
                                          payout=ps, inside=None)
            elif move == "tell" and h:
                W.D.tell(rng.choice([mine[h]["release"]] + ([mine[h]["payout"]] if mine[h]["payout"] else [])))
            elif move == "early" and unpaid:
                W.D.tell(mine[rng.choice(unpaid)[1]]["release"])  # a payee opens its own release secret before it is paid
            elif move in ("withdraw", "pay") and h:
                m = mine[h]
                n, secret = m["note"], (m["release"] if move == "withdraw" else m["payout"])
                if secret is None:
                    continue
                roll = rng.random()
                amount = n.amount if roll > 0.2 else rng.choice([None, n.amount + 1, n.amount - 1, 2 * n.amount, 1])
                wait = rng.choice([1, 3, W.D.longest_wait, W.D.longest_wait, W.D.longest_wait + 1, 18, 80])
                if rng.random() < 0.35 and move == "withdraw":
                    inv = honest_wallet.invoice(amount, secret=fresh(b"wrong") if rng.random() < 0.1 else secret, final_wait=wait)
                else:
                    wrong_hash = rng.random() < 0.1
                    inv = crowd.invoice(amount, payment_hash=sha256(fresh(b"wrong") if wrong_hash else secret), final_wait=wait)
                    if not wrong_hash:
                        held.append(secret)
                sig = owner_signs(h, move, invoice_details(inv), wrong=rng.random() < 0.05)
                (W.D.withdraw if move == "withdraw" else W.D.pay)(h, inv, sig)
            elif move == "decide" and held:
                secret = held.pop(rng.randrange(len(held)))
                if rng.random() < 0.6:
                    crowd.settle(secret)
                else:
                    crowd.cancel(sha256(secret))
            elif move == "on chain" and h:
                W.D.withdraw_on_chain(h, owner_signs(h, "withdraw on chain", [], wrong=rng.random() < 0.05))
            elif move == "demand" and h:
                m = mine[h]
                tag = m["tag"] if m["tag"] is not None and rng.random() < 0.95 else fresh(b"guess")
                if len(tag) == 32:
                    demands.append((W.demand(m["note"], m["sig"], tag), h))
            elif move == "blocks":
                W.blocks(rng.randint(1, 3))
            elif move == "take back" and demands:
                d, dh = rng.choice(demands)
                took = W.take_back(mine[dh]["note"], mine[dh]["key"], d)
                valid = Watcher(W.chain, W.bulletin).judge(d, W.chain.get_tx(d.txid)[1])["outcome"]
                if took and valid in (DEFAULT,):
                    raise Caught("verdict: a user took its marker back from a keeper that was awake")
            elif move == "stranger" and h:
                W.chain.faucet(mine[h]["note"].pay_spk(), mine[h]["note"].amount)  # someone pays a note's address
        except (Refused, LightningError):
            pass
        except Caught:
            W.close()
            raise
        try:
            W.tick()
            check()
        except Caught:
            W.close()
            raise

    try:
        for secret in held:
            if rng.random() < 0.5:
                try:
                    crowd.settle(secret)
                except LightningError:
                    pass
        W.tick()
        W.blocks(max(W.K.window, 80) + 2)
        for h, m in mine.items():
            if m["tag"] is not None and len(m["tag"]) == 32:
                demands.append((W.demand(m["note"], m["sig"], m["tag"]), h))
                W.tick()
        W.blocks(2)
        took_in, paid_out = check()
        judge, judged = Watcher(W.chain, W.bulletin), 0
        for d, h in demands:
            row = judge.judge(d, W.chain.get_tx(d.txid)[1])
            if row["outcome"].startswith("INVALID"):
                continue
            judged += 1
            if row["outcome"] not in GOOD:
                raise Caught(f"verdict: after everything settled a demand reads {row['outcome']}: {row['detail']}")
        if any(p.state == IN_FLIGHT for p in W.net.payments if p.payer == "keeper"):
            raise Caught("a payment of the keeper's is still in flight long after any window")
        # every deposit note that was paid for from inside ends up paid, or settled: Bob is never left out
        for nh, c in paid_inside.items():
            if W.K.recs[nh].state == DORMANT:
                raise Caught("a deposit that was paid for from inside is asleep")
    finally:
        W.close()
    stats["demands judged"] = stats.get("demands judged", 0) + judged
    return took_in, paid_out


def mutant(**switches):
    """The proposal with one condition taken out."""
    books = type("Books", (PKeeper,), {k: v for k, v in switches.items() if hasattr(PKeeper, k)})
    software = type("Software", (PDriver,), {k: v for k, v in switches.items() if hasattr(PDriver, k) and not hasattr(PKeeper, k)})
    return books, software


def teeth(seed: int, most: int = 400):
    say("Does the attacker notice when a condition of the proposal is taken out?")
    all_noticed = True
    for name, switches in [("the deposit note is asleep and has not ended", dict(need_asleep=False)),
                           ("the two notes are for the same amount", dict(need_same_amount=False)),
                           ("no other note names that invoice", dict(need_only_one=False)),
                           ("the pay note is live when the secret is opened", dict(need_live=False)),
                           ("the node drops the invoice before the books hear of the note", dict(drop_first=False))]:
        books, software = mutant(**switches)
        rng, why = random.Random(seed), None
        for i in range(most):
            try:
                attack_once(rng, rng.randint(10, 70), books, software)
            except Caught as e:
                why = f"noticed in run {i + 1}: {e}"
                break
        all_noticed = all_noticed and why is not None
        say(f"  without \"{name}\": {why or 'NOT NOTICED in %d runs' % most}")
    return all_noticed


def campaign(title: str, runs: int, seed: int, books=PKeeper, software=PDriver) -> bool:
    rng, stats, total_in, total_out = random.Random(seed), {}, 0, 0
    try:
        for i in range(runs):
            took_in, paid_out = attack_once(rng, rng.randint(10, 70), books, software, stats=stats)
            total_in, total_out = total_in + took_in, total_out + paid_out
    except Caught as e:
        say(f"{title}: BEATEN in run {i + 1} (seed {seed}): {e}")
        return False
    say(f"{title}: {runs} random attacks, seed {seed}. Nothing was noticed.")
    for what in sorted(stats):
        say(f"  {stats[what]:>6}  {what}")
    say(f"  the keeper took in {total_in} sats over Lightning and paid out {total_out}")
    return True


if __name__ == "__main__":
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 20261201
    noticed = teeth(seed)
    say()
    held = campaign("The proposal, every condition in place", runs, seed)
    say()
    # Not a condition of the proposal: rule D5's second half, which the software as built applies to every payment.
    _books, no_wait = mutant(wait_for_demands=False)
    also = campaign("The same, and an inside payment does not wait for a demand on the pay note to be answered",
                    runs, seed + 1, PKeeper, no_wait)
    sys.exit(0 if noticed and held and also else 1)

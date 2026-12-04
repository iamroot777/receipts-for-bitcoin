"""a05_random_attacker_on_the_books.py: the random attacker of proto/tests.py, against the books with the proposal's rule.

    cd attacks && python3 a05_random_attacker_on_the_books.py [runs] [seed]

a04 goes through the keeper's software. This one calls the books directly, as tests.py does, so it can do
what the software never would: any call in any order, on any note, with payouts that are sent and not yet
confirmed, and payouts that are replaced away for good before they confirm. The attacker is every user and
payee, and the keeper's own software calling the books in an order nobody expected, wherever the books can
tell. What the books cannot tell stays honest, as in tests.py: a deposit is called collected only when it
was, a payment failed only when it did, a payout abandoned only when it truly can no longer confirm.

Checked after every step: for each deposit that was collected, no more went out than came in, counting the
notes made from it and every deposit note paid for from inside by a note made from it. And the books pass
their own audit.
"""
import random
import sys

from proposal import DORMANT, LIVE, Key, PKeeper, Refused, say, sha256
from btc import Tx, TxIn, TxOut, p2wsh
from receipts import MAX_POINTER_VOUT, SECRET_BYTES, marker_script, tag_output


class Caught(AssertionError):
    pass


class LooseChain:
    """As in tests.py: outputs appear only when confirm() is called, so the attacker can act in between."""

    def __init__(self):
        self.confirmed, self.pending, self.known, self.n = {}, [], set(), 0

    def broadcast(self, spk, value, vout=0):
        self.n += 1
        txid = sha256(b"tx%d" % self.n).hex()
        self.pending.append((txid, spk, value, vout))
        return txid

    def confirm(self):
        for txid, spk, value, vout in self.pending:
            self.confirmed.setdefault(spk, []).append((txid, vout, value, self.n))
            self.known.add(txid)
        self.pending = []

    def drop(self, txid) -> bool:
        left = [t for t in self.pending if t[0] != txid]
        dropped, self.pending = len(left) != len(self.pending), left
        return dropped

    def outputs_to(self, spk):
        return list(self.confirmed.get(spk, []))

    def get_tx(self, txid):
        return (None, 0) if txid in self.known else None


def demand_for(n, secret) -> Tx:
    return Tx(vin=[TxIn("dd" * 32, 0)], vout=[TxOut(n.marker_min, p2wsh(marker_script(n))), tag_output(secret)])


def attack_once(rng: random.Random, steps: int, books=PKeeper, stats=None):
    K, chain = books(Key("fuzz-keeper"), 6, 1500), LooseChain()
    notes, act, rel, pay = {}, {}, {}, {}  # hash -> note / activation secret / release secret / payout secret
    unpaid = set()  # deposits signed for and not collected, and not paid for from inside
    inside = {}  # pay note hash -> the deposit note it names
    paid_inside = {}  # deposit note hash -> the pay note that paid for it
    paid = {}  # root deposit -> sats paid out for it and everything that hangs from it
    flights = []
    sent = {}
    count = [0]
    stats = stats if stats is not None else {}

    def bump(what):
        stats[what] = stats.get(what, 0) + 1

    def secret(tag):
        count[0] += 1
        s = sha256(b"%s%d" % (tag, count[0]))
        return s if rng.random() < 0.9 else rng.choice([s[:31], s + b"\x00", s[:1]])

    def root_of(h):
        n = notes[h]
        if n.parent is not None:
            return root_of(n.parent)
        return root_of(paid_inside[h]) if h in paid_inside else h

    def pays(h, sats):
        paid[root_of(h)] = paid.get(root_of(h), 0) + sats

    def check_books():
        for d, sats in paid.items():
            came_in = 0 if d in unpaid else notes[d].amount
            if sats > came_in:
                raise Caught(f"money: a deposit that brought in {came_in} sats has had {sats} paid out for it")
        wrong = K.audit()
        if wrong:
            raise Caught(f"audit: {wrong[0]}")

    def demand(h):
        n = notes[h]
        if len(act[h]) != SECRET_BYTES:
            return "no demand"
        plan = K.plan_answer(h, act[h], chain, demand_for(n, act[h]))
        if plan[0] == "ignore":
            if h not in unpaid:
                raise Caught(f"the keeper ignored a demand that opens the note: {plan[1]}")
        elif plan[0] == "pay":
            txid = sent[h] = chain.broadcast(n.pay_spk(), n.amount)
            K.record_on_chain_payment(h, txid, 0)
            pays(h, n.amount)
        elif plan[0] == "secret":
            if sha256(plan[1]) not in n.settle_hashes() or len(plan[1]) != SECRET_BYTES:
                raise Caught("the keeper planned an answer the judge would reject")
        elif plan[0] == "ref":
            hits = [o for o in chain.outputs_to(n.pay_spk()) if o[:2] == plan[1:] and o[2] >= n.amount]
            hits += [o for spk, vmin in n.voids for o in chain.outputs_to(spk) if o[:2] == plan[1:] and o[2] >= vmin]
            if not hits or plan[2] > MAX_POINTER_VOUT:
                raise Caught("the keeper pointed at a payment the judge would reject")
        elif plan[0] != "wait":
            raise Caught(f"an unknown plan: {plan}")
        return plan[0]

    for _ in range(steps):
        move = rng.choice(["deposit", "deposit", "deposit", "reissue", "reissue", "open", "withdraw", "pay", "settle",
                           "settle", "demand", "demand", "demand", "payout", "confirm", "abandon", "again", "stranger",
                           "collect", "collect", "name", "name", "name", "inside", "inside", "inside", "early"])
        some = rng.choice(list(notes)) if notes else None
        try:
            if move == "deposit":
                amount, s = rng.choice([5_000, 5_000, 20_000, rng.randint(1_000, 100_000)]), secret(b"rel")
                n, _ = K.new_deposit(Key("fz").pub, amount, sha256(s), "d")
                notes[n.hash()], rel[n.hash()] = n, s
                if rng.random() < 0.55:
                    K.deposit_collected(n.hash())
                    act[n.hash()] = K.deposit_secret(n.hash())
                else:
                    unpaid.add(n.hash())
                    act[n.hash()] = sha256(b"a guess at the keeper's secret")
            elif move == "collect" and some:
                # True only of a deposit not yet collected and not named by a pay note: then the money came in.
                # (The proposal's software drops a named invoice, so no outside payment for it ever arrives.)
                named = some in inside.values()
                K.deposit_collected(some)
                if named and some in unpaid:
                    raise Caught("the books heard that a named deposit was collected from outside, and took it")
                if some in unpaid:
                    unpaid.discard(some)
                    act[some] = K.deposit_secret(some)
            elif move == "name" and some and unpaid:
                d = rng.choice(sorted(unpaid))
                fits = [x for x in notes if notes[x].amount >= notes[d].amount and x != d and K.recs[x].state == LIVE]
                some = rng.choice(fits) if fits and rng.random() < 0.8 else some
                amount = notes[d].amount if rng.random() < 0.9 else rng.choice([notes[d].amount + 1, 1_000, notes[some].amount])
                parts = [(amount, secret(b"rel"), d)]
                if notes[some].amount - amount >= 1000 and rng.random() < 0.6:
                    parts.append((notes[some].amount - amount, secret(b"rel"), None))
                if rng.random() < 0.1:
                    parts.append((amount, secret(b"rel"), d))
                kids = K.reissue(some, [{"user": Key("fz").pub, "amount": a, "release": sha256(s),
                                         "payout": notes[dd].activate if dd else None} for a, s, dd in parts])
                for (c, _), (a, s, dd) in zip(kids, parts):
                    notes[c.hash()], act[c.hash()], rel[c.hash()] = c, rel[some], s
                    if dd:
                        inside[c.hash()] = dd
                bump("pay notes that name an invoice of the keeper's own")
                if rng.random() < 0.7:
                    K.learn(rel[some])
            elif move == "inside" and some:
                c = rng.choice(sorted(inside)) if inside and rng.random() < 0.9 else some
                before = K.recs[c].state
                k = K.pay_inside(c)
                d = inside[c]
                if K.recs[d].state != LIVE or K.recs[c].state == before:
                    raise Caught(f"payer: a pay note that was {before} is {K.recs[c].state} and the deposit is {K.recs[d].state}")
                paid_inside[d] = c
                unpaid.discard(d)
                act[d] = k
                bump("invoices paid from inside")
            elif move == "early" and unpaid:
                K.learn(rel[rng.choice(sorted(unpaid))])  # a payee opens its release secret before it is paid
            elif move == "reissue" and some:
                parts, left = [], notes[some].amount
                for _ in range(rng.randint(1, 3)):
                    a = rng.randint(1000, max(1000, left)) if rng.random() < 0.9 else left + rng.randint(1, 5)
                    left = max(0, left - a)
                    parts.append((a, secret(b"rel"), secret(b"inv") if rng.random() < 0.4 else None))
                kids = K.reissue(some, [{"user": Key("fz").pub, "amount": a, "release": sha256(s),
                                         "payout": sha256(ps) if ps else None} for a, s, ps in parts])
                for (c, _), (a, s, ps) in zip(kids, parts):
                    notes[c.hash()], act[c.hash()], rel[c.hash()] = c, rel[some], s
                    if ps:
                        pay[c.hash()] = ps
            elif move == "open" and some:
                K.learn(rng.choice([rel[some]] + ([pay[some]] if some in pay else [])))
            elif move == "withdraw" and some:
                K.pay_guard(K.begin_withdrawal(some))
                flights.append((some, rel[some]))
            elif move == "pay" and some:
                h = K.begin_payment(some)  # for a note that names the keeper's own invoice too: over Lightning, as built
                K.pay_guard(h)
                if some in inside and K.recs[inside[some]].state == DORMANT:
                    raise Caught("the books let a Lightning payment through that would wake a sleeping note")
                flights.append((some, pay.get(some, b"")))  # nobody but the keeper knows k: such a payment can only fail
            elif move == "settle" and flights:
                h, s = flights.pop(rng.randrange(len(flights)))
                if len(s) == SECRET_BYTES and rng.random() < 0.6:
                    pays(h, notes[h].amount)
                    K.learn(s)
                else:
                    K.payment_failed(h)
            elif move == "demand" and some:
                demand(some)
            elif move == "payout" and some:
                K.begin_on_chain_payout(some)
                txid = sent[some] = chain.broadcast(notes[some].pay_spk(), notes[some].amount)
                K.record_on_chain_payment(some, txid, 0)
                pays(some, notes[some].amount)
            elif move == "abandon" and some in sent:
                if chain.drop(sent.pop(some)):  # it truly can no longer confirm
                    K.on_chain_payout_abandoned(some)
                    pays(some, -notes[some].amount)
            elif move == "confirm":
                chain.confirm()
            elif move == "again" and some:
                which = rng.choice(["release"] + (["payout"] if notes[some].payout else []))
                K.pay_guard(notes[some].release if which == "release" else notes[some].payout)
                if which == "payout" and some in inside and K.recs[inside[some]].state == DORMANT:
                    raise Caught("the books let a Lightning payment through that would wake a sleeping note")
                flights.append((some, rel[some] if which == "release" else pay.get(some, b"")))
            elif move == "stranger" and some:
                chain.broadcast(notes[some].pay_spk(), notes[some].amount, vout=rng.choice([0, 1, 255, 256, 300]))
        except Refused:
            pass
        for h in [h for h, r in K.recs.items() if r.state == "paying" and all(f[0] != h for f in flights)]:
            K.payment_failed(h)
        check_books()

    for h, s in flights:
        if len(s) == SECRET_BYTES and rng.random() < 0.5:
            pays(h, notes[h].amount)
            K.learn(s)
        else:
            K.payment_failed(h)
    chain.confirm()
    for _round in range(2):
        for h in list(notes):
            demand(h)
        chain.confirm()
        check_books()
    for h in notes:
        if demand(h) not in ("secret", "ref", "no demand", "ignore"):
            raise Caught("after everything settled a note is owed twice or left hanging")
    check_books()
    return sum(notes[d].amount for d in notes if notes[d].parent is None and d not in unpaid and d not in paid_inside), \
        sum(v for v in paid.values())


def campaign(title, runs, seed, books=PKeeper):
    rng, stats, total_in, total_out = random.Random(seed), {}, 0, 0
    try:
        for i in range(runs):
            a, b = attack_once(rng, rng.randint(5, 60), books, stats)
            total_in, total_out = total_in + a, total_out + b
    except Caught as e:
        return f"{title}: noticed in run {i + 1}: {e}", False
    lines = [f"{title}: {runs} random attacks, seed {seed}. Nothing was noticed."]
    lines += [f"  {stats[what]:>6}  {what}" for what in sorted(stats)]
    lines.append(f"  collected {total_in} sats in deposits and paid out {total_out}")
    return "\n".join(lines), True


if __name__ == "__main__":
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 4000
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 20261201
    say("Does the attacker notice when a condition of the proposal is taken out of the books?")
    teeth = True
    for name, switch in [("the deposit note is asleep and has not ended", "need_asleep"),
                         ("the two notes are for the same amount", "need_same_amount"),
                         ("no other note names that invoice", "need_only_one"),
                         ("the pay note is live when the secret is opened", "need_live")]:
        line, clean = campaign(f'  without "{name}"', 2000, seed, type("Books", (PKeeper,), {switch: False}))
        teeth = teeth and not clean
        say(line if not clean else f'  without "{name}": NOT NOTICED')
    say()
    line, clean = campaign("The books with the proposal's rule, every condition in place", runs, seed)
    say(line)
    sys.exit(0 if teeth and clean else 1)

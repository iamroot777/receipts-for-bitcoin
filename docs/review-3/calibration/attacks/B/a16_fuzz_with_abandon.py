"""a16: the random attacker from tests.py, with its "abandon" move actually implemented.

tests.attack_once lists "abandon" among its moves but has no branch for it, so
Keeper.on_chain_payout_abandoned is never exercised by the 4,000 runs or by
mutants.py. Here an unconfirmed on-chain payout can vanish (replaced away),
its amount is taken back out of paid_out, and the books are told. Everything
else is copied from tests.py unchanged. A failure would be a books bug; a pass
is a result too.
"""
import random

from world import WINDOW, MARKER_MIN  # noqa: F401  (sets the import path)
from btc import Key, sha256
from keeper import PAYING, ON_CHAIN, Keeper, Refused


class LooseChain:
    def __init__(self):
        self.confirmed, self.pending, self.known, self.n = {}, [], set(), 0

    def broadcast(self, spk, value):
        self.n += 1
        txid = sha256(b"tx%d" % self.n).hex()
        self.pending.append((txid, spk, value))
        return txid

    def drop(self, txid):
        self.pending = [p for p in self.pending if p[0] != txid]

    def confirm(self):
        for txid, spk, value in self.pending:
            self.confirmed.setdefault(spk, []).append((txid, 0, value, self.n))
            self.known.add(txid)
        self.pending = []

    def outputs_to(self, spk):
        return list(self.confirmed.get(spk, []))

    def get_tx(self, txid):
        return (None, 0) if txid in self.known else None


def attack_once(rng, steps):
    K, chain = Keeper(Key("fuzz-keeper"), 6, 1500), LooseChain()
    took_in = paid_out = 0
    notes, act, rel, pay = {}, {}, {}, {}
    flights, count, abandons = [], [0], [0]

    def secret(tag):
        count[0] += 1
        return sha256(b"%s%d" % (tag, count[0]))

    def check_books():
        assert paid_out <= took_in, f"the keeper paid out {paid_out} but only took in {took_in}"

    def demand(h):
        nonlocal paid_out
        n = notes[h]
        plan = K.plan_answer(h, act[h], chain)
        if plan[0] == "pay":
            txid = chain.broadcast(n.pay_spk(), n.amount)
            K.record_on_chain_payment(h, txid, 0)
            paid_out += n.amount
        elif plan[0] == "secret":
            assert sha256(plan[1]) in n.settle_hashes()
        elif plan[0] == "ref":
            hits = [o for o in chain.outputs_to(n.pay_spk()) if o[0] == plan[1] and o[2] >= n.amount]
            hits += [o for spk, vmin in n.voids for o in chain.outputs_to(spk) if o[0] == plan[1] and o[2] >= vmin]
            assert hits, "the keeper pointed at a payment the judge would reject"
        else:
            assert plan[0] == "wait", plan
        return plan[0]

    for _ in range(steps):
        move = rng.choice(["deposit", "deposit", "reissue", "reissue", "reissue", "open", "withdraw", "pay",
                           "settle", "settle", "demand", "demand", "demand", "payout", "confirm", "abandon"])
        some = rng.choice(list(notes)) if notes else None
        try:
            if move == "deposit":
                amount, s = rng.randint(1_000, 100_000), secret(b"rel")
                n, _ = K.new_deposit(Key("fz").pub, amount, sha256(s), "d")
                K.deposit_collected(n.hash())
                took_in += amount
                notes[n.hash()], act[n.hash()], rel[n.hash()] = n, K.deposit_secret(n.hash()), s
            elif move == "reissue" and some:
                parts, left = [], notes[some].amount
                for _ in range(rng.randint(1, 3)):
                    roll = rng.random()
                    if roll < 0.85:
                        a = rng.randint(1000, max(1000, left))
                    elif roll < 0.93:
                        a = left + rng.randint(1, 5)
                    else:
                        a = rng.randint(1, 999)
                    left = max(0, left - a)
                    s = secret(b"rel")
                    ps = secret(b"inv") if rng.random() < 0.4 else None
                    parts.append((a, s, ps))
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
                K.pay_guard(K.begin_payment(some))
                flights.append((some, pay[some]))
            elif move == "settle" and flights:
                h, s = flights.pop(rng.randrange(len(flights)))
                if rng.random() < 0.6:
                    paid_out += notes[h].amount
                    K.learn(s)
                else:
                    K.payment_failed(h)
            elif move == "demand" and some:
                demand(some)
            elif move == "payout" and some:
                K.begin_on_chain_payout(some)
                txid = chain.broadcast(notes[some].pay_spk(), notes[some].amount)
                K.record_on_chain_payment(some, txid, 0)
                paid_out += notes[some].amount
            elif move == "confirm":
                chain.confirm()
            elif move == "abandon":
                pend = {p[0]: p for p in chain.pending}
                cands = [h for h, r in K.recs.items() if r.state == ON_CHAIN and r.payout_at and r.payout_at[0] in pend]
                if cands:
                    h = rng.choice(cands)
                    txid = K.recs[h].payout_at[0]
                    chain.drop(txid)                 # replaced away: it can never confirm
                    paid_out -= pend[txid][2]
                    K.on_chain_payout_abandoned(h)
                    abandons[0] += 1
        except Refused:
            pass
        for h in [h for h, r in K.recs.items() if r.state == PAYING and all(f[0] != h for f in flights)]:
            K.payment_failed(h)
        check_books()

    for h, s in flights:
        if rng.random() < 0.5:
            paid_out += notes[h].amount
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
        assert demand(h) in ("secret", "ref"), "after everything settled, no note may be owed twice or left hanging"
    check_books()
    return took_in, paid_out, abandons[0]


rng = random.Random(20261201)
runs, ab, tin, tout = 6000, 0, 0, 0
for _ in range(runs):
    i, o, a = attack_once(rng, rng.randint(5, 80))
    tin, tout, ab = tin + i, tout + o, ab + a
print(f"{runs} runs, {ab} payouts abandoned; took in {tin}, paid out {tout}; no run paid out more than it took in")

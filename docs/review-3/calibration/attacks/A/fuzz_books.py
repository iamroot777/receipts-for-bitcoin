"""fuzz_books.py: a wider random attacker against keeper.py than the one in tests.py.

What it adds to tests.attack_once:
  - every planned answer is BUILT and read by receipts.judge_spend (tests.py only compares fields);
  - an on-chain payout that can never confirm is dropped and on_chain_payout_abandoned() is called
    (tests.py lists the move "abandon" and never does it);
  - strangers pay note addresses and replaced-note addresses, with any amount, at any time;
  - deposits that are never collected, and demands with a guessed tag;
  - secrets are opened for any note, in any state, including sleeping ones;
  - notes are split several levels deep.
The keeper's software is called only in the ways demo.py and tests.py call it (--misuse lifts that).

Known holes are kept OUT so that this run can find other ones: secrets are 32 bytes (a01),
output numbers are small (a02), amounts are whole numbers (a07).

    python3 fuzz_books.py [runs] [seed] [--misuse]
"""
import random
import sys

from _common import say, sha256, Key, Tx, TxIn, TxOut, Keeper, Refused
from keeper import DEAD, DORMANT, LIVE, ON_CHAIN, PAYING, REISSUED
from receipts import (PAID, PAID_EARLIER, SETTLED, TRUE, VOID, evidence_ref, evidence_secret, judge_spend,
                      marker_script)

MISUSE = "--misuse" in sys.argv
USER = Key("fz-user").pub


class Found(Exception):
    pass


class ModelChain:
    """Outputs appear when confirm() is called. A pending output can be dropped (it never confirms)."""

    def __init__(self):
        self.confirmed, self.pending, self.by_op, self.n = {}, {}, {}, 0

    def broadcast(self, spk, value, vout=0):
        self.n += 1
        txid = sha256(b"tx%d" % self.n).hex()
        self.pending[txid] = (spk, value, vout)
        return txid

    def confirm(self):
        for txid, (spk, value, vout) in self.pending.items():
            self.confirmed.setdefault(spk, []).append((txid, vout, value, self.n))
            self.by_op[(txid, vout)] = (value, spk)
        self.pending = {}

    def drop(self, txid):
        del self.pending[txid]

    def outputs_to(self, spk):
        return list(self.confirmed.get(spk, []))

    def get_tx(self, txid):
        return None

    def lookup(self, txid, vout):
        return self.by_op.get((txid, vout))


def attack_once(rng: random.Random, steps: int, trace=None):
    K, chain = Keeper(Key("fz-keeper"), 6, 1500), ModelChain()
    took_in = paid_out = 0
    notes, act, rel, pay = {}, {}, {}, {}
    flights = []            # (note hash, secret the payee would open)
    payouts = {}            # pending keeper payout txid -> note hash
    count = [0]
    log = trace if trace is not None else []

    def secret(tag):
        count[0] += 1
        return sha256(b"%s%d" % (tag, count[0]))

    def check_books(where):
        if paid_out > took_in:
            raise Found(f"{where}: the keeper paid out {paid_out} but only took in {took_in}")

    def judged(n, outs):
        tx = Tx(vin=[TxIn("cc" * 32, 0)], vout=outs)
        tx.vin[0].witness = [b"sig", TRUE, marker_script(n)]
        return judge_spend(n, tx, 0, chain.lookup)[0]

    def demand(h, final=False):
        nonlocal paid_out
        n = notes[h]
        plan = K.plan_answer(h, act[h], chain)
        log.append(("plan", n.label, plan[0]))
        if plan[0] == "pay":
            txid = chain.broadcast(n.pay_spk(), n.amount)
            K.record_on_chain_payment(h, txid, 0)
            payouts[txid] = h
            paid_out += n.amount
        elif plan[0] == "secret":
            v = judged(n, [evidence_secret(plan[1])])
            if v != SETTLED:
                raise Found(f"the keeper planned a secret the judge reads as {v}")
        elif plan[0] == "ref":
            v = judged(n, [evidence_ref(plan[1], plan[2])])
            if v not in (PAID_EARLIER, VOID):
                raise Found(f"the keeper planned a pointer the judge reads as {v}")
        elif plan[0] == "ignore":
            raise Found(f"the keeper ignores a demand whose tag opens the note: {plan}")
        elif plan[0] != "wait":
            raise Found(f"unknown plan {plan}")
        if final and plan[0] not in ("secret", "ref"):
            raise Found(f"after everything settled, note {n.label} ({K.recs[h].state}) still gets the plan {plan}")
        return plan[0]

    moves = (["deposit"] * 3 + ["sleeper"] + ["reissue"] * 5 + ["open"] * 3 + ["withdraw"] * 2 + ["pay"] * 2
             + ["settle"] * 3 + ["demand"] * 5 + ["payout"] * 2 + ["confirm"] * 2 + ["drop"] * 2 + ["stranger"] * 2
             + (["bad_failed", "bad_collected", "bad_guard"] if MISUSE else []))
    for _ in range(steps):
        move = rng.choice(moves)
        some = rng.choice(list(notes)) if notes else None
        log.append((move, notes[some].label if some else None))
        try:
            if move == "deposit":
                amount, s = rng.randint(1_000, 100_000), secret(b"rel")
                n, _ = K.new_deposit(USER, amount, sha256(s), f"d{count[0]}")
                K.deposit_collected(n.hash())
                took_in += amount
                notes[n.hash()], act[n.hash()], rel[n.hash()] = n, K.deposit_secret(n.hash()), s
            elif move == "sleeper":       # a deposit the user never pays; the attacker demands it with a guess
                s = secret(b"rel")
                n, _ = K.new_deposit(USER, rng.randint(1_000, 100_000), sha256(s), f"s{count[0]}")
                plan = K.plan_answer(n.hash(), secret(b"guess"), chain)
                if plan[0] != "ignore":
                    raise Found(f"a demand with a guessed tag on an unpaid deposit got the plan {plan}")
            elif move == "reissue" and some:
                parts, left = [], notes[some].amount
                for _ in range(rng.randint(1, 3)):
                    roll = rng.random()
                    a = rng.randint(1000, max(1000, left)) if roll < 0.85 else (
                        left + rng.randint(1, 5) if roll < 0.93 else rng.randint(1, 999))
                    left = max(0, left - a)
                    parts.append((a, secret(b"rel"), secret(b"inv") if rng.random() < 0.4 else None))
                kids = K.reissue(some, [{"user": USER, "amount": a, "release": sha256(s),
                                         "payout": sha256(ps) if ps else None, "label": f"c{count[0]}.{i}"}
                                        for i, (a, s, ps) in enumerate(parts)])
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
                payouts[txid] = some
                paid_out += notes[some].amount
            elif move == "confirm":
                chain.confirm()
                payouts.clear()
            elif move == "drop" and payouts:        # this payout can never confirm any more
                txid = rng.choice(list(payouts))
                h = payouts.pop(txid)
                chain.drop(txid)
                paid_out -= notes[h].amount
                K.on_chain_payout_abandoned(h)
            elif move == "stranger" and some:       # somebody else pays an address (their own money)
                n = notes[some]
                spk, base = rng.choice([(n.pay_spk(), n.amount)] + [(s, v) for s, v in n.voids])
                value = rng.choice([base, base, base - 1, base + 7, 1])
                chain.broadcast(spk, value, vout=rng.randint(0, 3))
                if rng.random() < 0.5:
                    chain.confirm()
                    payouts.clear()
            elif move == "bad_failed" and some:     # MISUSE: a failure notice for a payment that did not fail
                K.payment_failed(some)
            elif move == "bad_collected" and some:  # MISUSE: "deposit collected" for a note that is not a deposit
                K.deposit_collected(some)
            elif move == "bad_guard" and some:      # MISUSE: a second payment under the same guard
                hsh = rng.choice(notes[some].settle_hashes())
                K.pay_guard(hsh)
                flights.append((some, rel[some] if hsh == notes[some].release else pay[some]))
        except Refused:
            pass
        if not MISUSE:
            for h in [h for h, r in K.recs.items() if r.state == PAYING and all(f[0] != h for f in flights)]:
                K.payment_failed(h)
        check_books(move)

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
        check_books("endgame")
    for h in notes:
        demand(h, final=True)
    check_books("end")
    return took_in, paid_out


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    runs = int(args[0]) if args else 20000
    seed = int(args[1]) if len(args) > 1 else 20261201
    rng = random.Random(seed)
    total_in = total_out = 0
    found = {}
    for i in range(runs):
        trace = []
        state = rng.getstate()
        try:
            a, b = attack_once(rng, rng.randint(5, 80), trace)
            total_in, total_out = total_in + a, total_out + b
        except Found as e:
            key = str(e).split(":")[0][:60] if MISUSE else str(e)[:60]
            if key not in found:
                found[key] = (i, str(e), trace)
        except AssertionError as e:
            found.setdefault("assert " + str(e)[:50], (i, "AssertionError " + str(e), trace))
    say(f"  {runs} runs, seed {seed}, misuse={'on' if MISUSE else 'off'}: took in {total_in}, paid out {total_out}")
    if not found:
        say("  nothing found: every plan was read by the judge as planned, and the keeper never paid more than it took in")
    for key, (i, msg, trace) in found.items():
        say(f"  FOUND in run {i}: {msg}")
        say(f"    last steps: {trace[-12:]}")
    sys.exit(1 if found and not MISUSE else 0)

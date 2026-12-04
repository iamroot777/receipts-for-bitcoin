"""Stateful fuzz of keeper.py with a PER-FAMILY invariant (tests.py checks one global sum, which lets a
family that overpays hide behind one that underpays) and moves tests.py lacks: abandon (its branch is
missing in tests.py, so it never ran), deposit_collected on any note, learn() of activation secrets,
record_on_chain_payment on arbitrary notes, repeated records, payouts abandoned after confirmation is NOT used."""
import random, sys
TRACE = False
import os
OFF = os.environ.get('OFF','').split(',')
from _common import *
from keeper import DEAD, PAYING, ON_CHAIN

class LooseChain:
    def __init__(s): s.conf, s.pend, s.n = {}, [], 0
    def broadcast(s, spk, v):
        s.n += 1; t = sha256(b"tx%d" % s.n).hex(); s.pend.append((t, spk, v)); return t
    def confirm(s):
        for t, spk, v in s.pend: s.conf.setdefault(spk, []).append((t, 0, v, s.n))
        s.pend = []
    def drop(s, txid): s.pend = [p for p in s.pend if p[0] != txid]
    def outputs_to(s, spk): return list(s.conf.get(spk, []))

def run(seed, steps):
    rng = random.Random(seed)
    K, ch = Keeper(Key("fz-k"), 6, 1500), LooseChain()
    fam, root_amt, paid = {}, {}, {}      # note hash -> root hash ; root -> amount ; root -> sats paid
    notes, act, rel, pay, pend = {}, {}, {}, {}, {}   # pend: note -> (txid, family)
    flights, cnt = [], [0]
    def sec(tag): cnt[0] += 1; return sha256(b"%s%d" % (tag, cnt[0]))
    def charge(h, amt): paid[fam[h]] = paid.get(fam[h], 0) + amt; assert paid[fam[h]] <= root_amt[fam[h]], (seed, "family overpaid", paid[fam[h]], root_amt[fam[h]])
    for step in range(steps):
        mv = rng.choice([m for m in ["dep","dep","re","re","re","open","wd","pay","settle","settle","demand","demand","payout","confirm","abandon","collect","learn_act"] if m not in OFF])
        some = rng.choice(list(notes)) if notes else None
        if TRACE: print(step, mv, (K.recs[some].state, notes[some].amount, some[:3].hex()) if some else None)
        try:
            if mv == "dep":
                a, s = rng.randint(1000, 50_000), sec(b"rel")
                n, _ = K.new_deposit(Key("fz").pub, a, sha256(s)); 
                if rng.random() < .9: K.deposit_collected(n.hash())
                notes[n.hash()], act[n.hash()], rel[n.hash()] = n, K.deposit_secret(n.hash()), s
                fam[n.hash()] = n.hash(); root_amt[n.hash()] = a
            elif mv == "re" and some:
                left = notes[some].amount; parts = []
                for _ in range(rng.randint(1, 3)):
                    a = rng.randint(1000, max(1000, left)); left = max(0, left - a)
                    s = sec(b"rel"); ps = sec(b"inv") if rng.random() < .4 else None
                    parts.append((a, s, ps))
                kids = K.reissue(some, [{"user": Key("fz").pub, "amount": a, "release": sha256(s), "payout": sha256(ps) if ps else None} for a, s, ps in parts])
                for (c, _), (a, s, ps) in zip(kids, parts):
                    notes[c.hash()], act[c.hash()], rel[c.hash()] = c, rel[some], s; fam[c.hash()] = fam[some]
                    if ps: pay[c.hash()] = ps
            elif mv == "open" and some: K.learn(rng.choice([rel[some]] + ([pay[some]] if some in pay else [])))
            elif mv == "learn_act" and some: K.learn(act[some])
            elif mv == "collect" and some: K.deposit_collected(some)
            elif mv == "wd" and some: K.pay_guard(K.begin_withdrawal(some)); flights.append((some, rel[some]))
            elif mv == "pay" and some: K.pay_guard(K.begin_payment(some)); flights.append((some, pay[some]))
            elif mv == "settle" and flights:
                h, s = flights.pop(rng.randrange(len(flights)))
                if rng.random() < .6: charge(h, notes[h].amount); K.learn(s)
                else: K.payment_failed(h)
            elif mv == "demand" and some:
                plan = K.plan_answer(some, act[some], ch)
                if plan[0] == "pay":
                    t = ch.broadcast(notes[some].pay_spk(), notes[some].amount); K.record_on_chain_payment(some, t, 0)
                    pend[some] = t; charge(some, notes[some].amount)
            elif mv == "payout" and some:
                K.begin_on_chain_payout(some); t = ch.broadcast(notes[some].pay_spk(), notes[some].amount)
                K.record_on_chain_payment(some, t, 0); pend[some] = t; charge(some, notes[some].amount)
            elif mv == "rec" and some:     # keeper software calls record again / on any note
                K.record_on_chain_payment(some, sha256(b"x%d" % step).hex(), 0)
            elif mv == "abandon" and some in pend and pend[some] in [p[0] for p in ch.pend]:
                ch.drop(pend[some]); K.on_chain_payout_abandoned(some); paid[fam[some]] -= notes[some].amount; del pend[some]
            elif mv == "confirm": ch.confirm()
        except Refused: pass
        for h in [h for h, r in K.recs.items() if r.state == PAYING and all(f[0] != h for f in flights)]: K.payment_failed(h)
    return paid

import os
if os.environ.get('SEED'):
    TRACE=True; run(int(os.environ['SEED']), random.Random(int(os.environ['SEED'])).randint(8,70)); sys.exit()
bad = 0
for seed in range(int(sys.argv[1]) if len(sys.argv) > 1 else 3000):
    try: run(seed, random.Random(seed).randint(8, 70))
    except AssertionError as e:
        bad += 1
        if bad <= 5: print("VIOLATION", e)
print("runs done; violations:", bad)

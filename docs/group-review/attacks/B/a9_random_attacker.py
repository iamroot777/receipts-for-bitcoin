"""Can users, payees, strangers, posters and a miner of the first kind (SPEC 12.11) make an honest keeper late for a group? A random attacker.

    RUNS=200 SEED=1 python3 a9_random_attacker.py
    BREAK=pointer (or margin, or early) ...      the keeper with one rule broken on purpose: does the attacker notice?
    FIX=1 ...                                    the keeper with the rule of a19: a note that a demand at hand names is not paid on request. Then every answer has
                                                 to be buried with a block to spare, as rule D5 counts it, and not only in time

The keeper is the one of group_keeper.py: it looks at every block and holds far more than it owes. Lists have a window of at most 65,535 less the grace, so
the hole of a1 is not in play. Reorgs take at most 3 blocks and put one more in; every new block holds what the one it replaces held, users may hold their
own transactions back, and a demand that was signed and kept back goes into the lowest new block.

Checked after every move, for every list in the chain and every note it counts for: no default, no bad answer, no window that ran out, and an answer is
buried 3 deep before the first take-back is valid. No note is paid twice, and the books pass their own check. Tried after every move: every take-back there is.

This attacker led to a19. It found no default by itself, but in a few runs an answer had no block to spare, where the count in SPEC 15 leaves one.
"""
import os
import random
from group_keeper import *
from driver_tests import invoice_details, spec_details
from lightning import SUCCEEDED, LightningError
from receipts import pay_plain

RUNS, SEED, BREAK, FIX = int(os.environ.get("RUNS", 200)), int(os.environ.get("SEED", 1)), os.environ.get("BREAK"), os.environ.get("FIX") == "1"
SPARE, SEEN = [10 ** 9], dict(groups=0, judged=0, reorgs=0, squeezed=0, partial=0, verdicts={})
GRACE_HERE = 4


def once(rng, steps):
    W = GroupWorld(window=rng.choice([13, 14, 16, 20, 30]), tag=f"a9-{rng.randrange(10 ** 9)}")
    W.D.grace, W.D.no_request_while_demanded = GRACE_HERE, FIX
    if BREAK == "pointer":  # it points at a payment as soon as it is in a block (rule K7)
        usual = W.K.plan_answer
        W.K.plan_answer = lambda *a, buried=0: usual(*a, buried=0)
    if BREAK == "margin":  # it lets a payment over Lightning stay locked three blocks longer (rule D5)
        W.D.longest_wait_for = lambda window, usual=W.D.longest_wait_for: usual(window) + 3
        W.D.longest_wait = W.D.longest_wait_for(W.K.window)
    if BREAK == "early":  # it answers a list as soon as it has something to show for half of the notes
        W.D.half_will_do = True
    R, spk, crowd = W.D.reorg_depth, p2wsh(W.purse_script), W.net.node("crowd", own_software=True)
    wallet, judge = W.net.node("an honest wallet"), GroupWatcher(W.chain, grace=GRACE_HERE)
    mine, groups, pocket, held, keepers, first_block, singles = [], [], [], [], set(), W.chain.height, []
    coins = []

    def a_coin():
        if not coins:
            with W.chain.block():  # one block: the keeper looks at every block, so no move may make two
                split = pay_plain([(spk, 100_000)] * 30, W.chain.faucet(spk, 3_100_000), W.purse, W.purse_script, spk)
                assert W.chain.submit(split).ok
            coins.extend((split.txid, i, 100_000) for i in range(30))
            W.tick()
            W.blocks(R)
        return coins.pop()

    def new_list(some, **kw):
        g, d = W.build_group(some, coin=a_coin(), grace=GRACE_HERE, **kw)
        return g, d, some

    def some_notes():
        return rng.sample(mine, rng.randint(1, min(len(mine), 12)))

    def check():
        with W.chain.block():  # every take-back there is, in one block: the keeper looks at every block, so no move may make two
            for g, d, some in groups:
                if W.chain.get_tx(d.txid) is None:
                    continue
                counts = [x for x in some if why_it_does_not_count(x[0], x[1], d, GRACE_HERE) is None]
                for by in (False, True):
                    if W.chain.spender(d.txid, 0) is None:
                        res = W.chain.submit(g.take_back(d, spk, 300, by_anybody=by))
                        assert not res.ok or not counts, "somebody took the marker back from a keeper that was awake"
        W.tick()
        for g, d, some in groups:
            got = W.chain.get_tx(d.txid)
            if got is None:
                continue
            for x in some:
                v, why = judge.verdict(x[0], x[1], d)
                SEEN["verdicts"][v] = SEEN["verdicts"].get(v, 0) + 1
                assert v in GOOD + (OPEN, INVALID), f"an honest keeper got {v}: {why}"
                if v in GOOD:
                    SPARE[0] = min(SPARE[0], got[1] + g.window - (W.chain.spender(d.txid, 0)[2] + R) - 1)
        assert SPARE[0] >= FIX, f"an answer was buried with {SPARE[0]} blocks to spare"
        for n, *_ in mine:  # what the keeper paid for a note, on the chain and over Lightning: once at most
            on_chain = sum(not W.chain.get_tx(o[0])[0].is_coinbase for o in W.chain.outputs_to(n.pay_spk()))
            over_ln = sum(p.payer == "keeper" and p.state == SUCCEEDED and p.payment_hash == n.release for p in W.net.payments)
            assert on_chain + over_ln <= 1, "a note was paid twice"
        for d, x in singles:
            if W.chain.get_tx(d.txid) is not None:
                assert W.verdict(d) in GOOD + (OPEN,), W.verdict(d)
        assert W.K.audit() == [] and not [line for line in W.D.log if "broke" in line], (W.K.audit(), [line for line in W.D.log if "broke" in line][:1])

    def reorg(depth, first=None):
        keepers.update(W.D.sent)
        if W.chain.height - depth <= first_block + 1:
            return
        SEEN["reorgs"] += 1
        top = W.chain.height
        old = [[tx for tx in block if not tx.is_coinbase] for _h, block in W.chain.blocks_from(top - depth + 1)]
        W.chain.rewind(top - depth)
        for place, block in enumerate(old + [[]]):
            before = W.chain.height
            with W.chain.block():
                if place == 0:
                    for item in ([first] if first else []) + [p for p in list(pocket) if rng.random() < 0.7]:
                        if W.chain.submit(item[1]).ok:
                            groups.append(item)
                            if item in pocket:
                                pocket.remove(item)
                for tx in block:
                    if tx.txid in keepers or rng.random() < 0.8:
                        W.chain.submit(tx)
            if W.chain.height == before:
                W.chain.mine(1)

    moves = ["deposit"] * 3 + ["split"] * 2 + ["withdraw"] * 4 + ["decide"] * 3 + ["on chain", "group", "group", "group", "group", "single", "blocks", "blocks", "stranger",
                                                                              "reorg", "reorg", "pocket", "squeeze", "squeeze", "window", "again", "poke", "poke", "poke", "gift"]
    for _ in range(steps):
        move = rng.choice(moves)
        x = rng.choice(mine) if mine else None
        try:
            if move == "deposit":
                mine.append(W.live_note(rng.randint(1_000, 60_000)))
            elif move == "split" and x:
                n, sig, key, s, k = x
                parts, left = [], n.amount
                for _i in range(rng.randint(1, 4)):
                    if left >= 1_000:
                        a = rng.randint(1_000, left)
                        parts.append(a)
                        left -= a
                rel = [sha256(b"a9 child" + n.hash() + bytes([i])) for i in range(len(parts))]
                specs = [{"user": key.pub, "amount": a, "release": sha256(r)} for a, r in zip(parts, rel)]
                kids = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
                mine.extend((kid, ksig, key, r, s) for (kid, ksig), r in zip(kids, rel))
                if rng.random() < 0.6:
                    W.D.tell(s)  # otherwise the list will show it for the first time
            elif move == "withdraw" and x:
                n, sig, key, s, k = x
                wait = rng.choice([1, 3, W.D.longest_wait_for(n.window)])
                inv = wallet.invoice(n.amount, secret=s, final_wait=wait) if rng.random() < 0.3 else crowd.invoice(n.amount, payment_hash=n.release, final_wait=wait)
                W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
                held.append(x)
            elif move == "decide" and held:
                n, sig, key, s, k = held.pop(rng.randrange(len(held)))
                crowd.settle(s) if rng.random() < 0.4 else crowd.cancel(n.release)
            elif move == "on chain" and x:
                W.D.withdraw_on_chain(x[0].hash(), signed(x[2], "withdraw on chain", x[0], [c.hex() for c in W.K.recs[x[0].hash()].children]))
            elif move in ("group", "pocket") and x:
                some = some_notes()
                longest = max(y[0].window for y in some)
                window = rng.choice([longest, longest, longest, longest + rng.randint(0, 40), min(y[0].window for y in some)])
                junk = [(sha256(b"junk%d" % rng.randrange(10 ** 9)), bytes(32)) for _i in range(rng.choice([0, 0, 1, 5]))]
                marker = None if rng.random() < 0.9 else 1_500
                item = new_list(some, window=window, more_entries=junk, marker=marker)
                if move == "pocket":
                    pocket.append(item)
                elif W.chain.submit(item[1]).ok:
                    groups.append(item)
                    SEEN["groups"] += 1
            elif move == "single" and x:
                singles.append((W.demand(x[0], x[1], x[4], coin=a_coin()), x))
            elif move == "blocks":
                W.blocks(rng.randint(1, 4))
            elif move == "stranger" and x:
                W.chain.faucet(x[0].pay_spk(), x[0].amount)
            elif move == "gift" and x and x[0].parent is not None:  # somebody pays the address of the note that this one replaced: this one is VOID now
                old = W.K.recs[x[0].parent].note
                W.chain.faucet(old.pay_spk(), old.amount)
            elif move == "poke":  # a request about a note in a list that is open, after a block and before the keeper's look at it
                open_ones = [y for g, d, some in groups if W.chain.get_tx(d.txid) is not None and W.chain.spender(d.txid, 0) is None for y in some]
                if not open_ones:
                    continue
                n, sig, key, s, k = y = rng.choice(open_ones)

                def ask(what=rng.choice(["on chain", "on chain", "withdraw", "tell", "split"])):
                    try:
                        if what == "on chain":
                            W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, [c.hex() for c in W.K.recs[n.hash()].children]))
                        elif what == "withdraw":
                            inv = crowd.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait_for(n.window))
                            W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
                            held.append(y)
                        elif what == "tell":
                            W.D.tell(s)
                        else:
                            r = sha256(b"a9 late child" + n.hash())
                            specs = [{"user": key.pub, "amount": n.amount, "release": sha256(r)}]
                            [(kid, ksig)] = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
                            mine.append((kid, ksig, key, r, s))
                    except (Refused, LightningError):
                        pass
                W.chain.mine(1)
                W.net.on_block()
                W.look(ask)
            elif move == "window":
                W.K.window = rng.choice([13, 14, 16, 20, 30])
            elif move == "reorg":
                reorg(rng.randint(1, R))
            elif move == "again":
                gone = [item for item in groups if W.chain.get_tx(item[1].txid) is None]
                if gone:
                    W.chain.submit(rng.choice(gone)[1])
            elif move == "squeeze" and x:
                # Several notes are paid over Lightning with the longest wait there is, to a node that holds the payments to their last block or
                # refuses them one by one. A list with all of them, signed before and kept back, goes into a block below the payments' start.
                some = [y for y in some_notes() if W.K.recs[y[0].hash()].state == LIVE]
                if not some:
                    continue
                item = new_list(some, window=max(y[0].window for y in some))
                for n, sig, key, s, k in some:
                    inv = crowd.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait_for(n.window))
                    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
                    if rng.random() < 0.3:
                        held.append((n, sig, key, s, k))
                SEEN["squeezed"] += 1
                reorg(R, first=item)
        except (Refused, LightningError, AssertionError) as why:
            if isinstance(why, AssertionError):
                raise
        W.tick()
        keepers.update(W.D.sent)
        check()
        W.tick()
    for _i in range(90):
        W.blocks(1)
        check()
    for g, d, some in groups:
        if W.chain.get_tx(d.txid) is not None:
            for x in some:
                SEEN["judged"] += judge.verdict(x[0], x[1], d)[0] in GOOD
    W.close()


rng = random.Random(SEED)
for i in range(RUNS):
    state = rng.getstate()
    try:
        once(rng, rng.randint(10, 60))
    except AssertionError as why:
        print(f"run {i} of seed {SEED}: {why}")
        raise
print(f"{RUNS} random attacks, seed {SEED}: {SEEN['groups']} lists posted, {SEEN['judged']} notes with a good verdict in a list, none a default. {SEEN['reorgs']} reorgs, "
      f"the clock squeezed {SEEN['squeezed']} times. The tightest answer was buried with {SPARE[0]} block(s) to spare")

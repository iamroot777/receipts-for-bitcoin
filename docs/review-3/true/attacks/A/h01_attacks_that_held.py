"""h01: attacks that were tried and did not work. Each prints one line: HELD, or BROKE.

All on the chain model, with the keeper's driver, books and the watcher as they stand in proto/.
"paid" below is what the keeper sent out: Lightning payments that succeeded, plus what it paid
to note addresses on the chain.
"""
import json
import random

from _world import World, invoice_details, signed, spec_details
from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256, sign_input, single_key_script, tx_from_hex
from proof import DefaultProof, build_default_proof, verify_default_proof, verify_default_proof_file
from receipts import (FALSE, TRUE, Note, answer_with_nothing, build_default, build_demand, marker_script, sign_note,
                      tag_output)

RESULTS = []


def report(name, held, detail):
    RESULTS.append((name, held))
    print(f"  {'HELD ' if held else 'BROKE'} {name}: {detail}")


def paid_out(W):
    ln = sum(p.amount for p in W.net.payments if p.payer == "keeper" and p.state == "succeeded")
    chain = sum(r.note.amount for r in W.K.recs.values() if r.payout_at is not None)
    return ln + chain


def took_in(W):
    return sum(W.net.node("keeper").settled.values())


def child_of(W, n, key, release_secret, amount=None, payout=None):
    specs = [{"user": key.pub, "amount": amount or n.amount, "release": sha256(release_secret), "payout": payout}]
    [(c, csig)] = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
    return c, csig


# 1. Old note and new note demanded in one block, in both orders.
for order in ("old first", "new first"):
    W = World(tag="h1" + order[:3])
    n, sig, key, s, k = W.live_note(50_000)
    c, csig = child_of(W, n, key, b"c1" * 16)
    first, second = ((n, sig, k), (c, csig, s)) if order == "old first" else ((c, csig, s), (n, sig, k))
    d1 = W.demand(*first)
    d2 = W.demand(*second)  # both are on the chain before the keeper looks
    W.tick()
    v = (W.verdict(d1), W.verdict(d2))
    report(f"old and new note demanded together, {order}", paid_out(W) == 50_000 and "DEFAULT" not in "".join(v),
           f"verdicts {v}, paid {paid_out(W)} of {took_in(W)} taken in")

# 2. Three generations. The user pays the oldest address itself, to void the middle note, then asks for everything.
W = World(tag="h2")
g, gsig, key, gs, gk = W.live_note(50_000)
p, psig = child_of(W, g, key, b"p2" * 16)
W.D.tell(gs)
c, csig = child_of(W, p, key, b"c2" * 16)
W.chain.faucet(g.pay_spk(), g.amount)  # the user's own coin to the oldest address
W.D.tell(b"p2" * 16)
ds = [W.demand(g, gsig, gk), W.demand(p, psig, gs), W.demand(c, csig, b"p2" * 16)]
W.tick()
v = [W.verdict(d) for d in ds]
report("three generations, the oldest address paid by the user itself", paid_out(W) == 50_000 and not any("DEFAULT" in x for x in v),
       f"verdicts {v}, paid {paid_out(W)} of {took_in(W)}")

# 3. A Lightning withdrawal of the new note is held; the user voids the new note by paying the old address; then demands.
W = World(tag="h3")
n, sig, key, s, k = W.live_note(50_000)
c, csig = child_of(W, n, key, b"c3" * 16)
W.D.tell(s)
node = W.net.node("h3-user", own_software=True)
inv = node.invoice(c.amount, payment_hash=c.release, final_wait=5)
W.D.withdraw(c.hash(), inv, signed(key, "withdraw", c, invoice_details(inv)))
W.chain.faucet(n.pay_spk(), n.amount)
d = W.demand(c, csig, s)
W.tick()
v1 = W.verdict(d)
node.settle(b"c3" * 16)
W.tick()
d2 = W.demand(c, csig, s)
W.tick()
report("new note voided by its own user while its Lightning withdrawal is held", paid_out(W) == 50_000,
       f"verdicts ({v1}, {W.verdict(d2)}), paid {paid_out(W)} of {took_in(W)}")

# 4. A stranger demands a note that its owner has just turned into new notes and not yet opened.
W = World(tag="h4")
n, sig, key, s, k = W.live_note(50_000)
c, csig = child_of(W, n, key, b"c4" * 16)
d = W.demand(n, sig, k)  # anyone who holds the note, its signature and the public secret can post this
W.tick()
W.D.tell(s)
d2 = W.demand(c, csig, s)
W.tick()
to_owner = sum(v for _t, _o, v, _h in W.chain.outputs_to(n.pay_spk()))
report("a stranger demands a note between 'new notes signed' and 'secret opened'", to_owner == 50_000 and paid_out(W) == 50_000,
       f"owner paid {to_owner} on the chain at its own address; new note: {W.verdict(d2)}; keeper paid {paid_out(W)}")

# 5. Somebody changes the chooser on a witness, to turn an answer into a take-back or the reverse.
W = World(window=6, tag="h5")
ks = single_key_script(W.keeper_key.pub)
flips = []
for same_key in (False, True):
    ukey = W.keeper_key if same_key else Key("h5-user")
    kk = sha256(b"h5" + bytes([same_key]))
    n = Note(keeper=W.keeper_key.pub, user=ukey.pub, amount=50_000, activate=sha256(kk), release=sha256(b"r" + kk),
             window=6, marker_min=1500, nonce=bytes([same_key]) * 16)
    d = W.demand(n, sign_note(W.keeper_key, n), kk)
    ans = answer_with_nothing(n, W.keeper_key, (d.txid, 0, 1500), p2wsh(ks))
    ans.vin[0].witness[1] = FALSE
    flips.append(W.chain.submit(ans).ok)
    W.chain.mine(6)
    take = build_default(n, ukey, (d.txid, 0, 1500), p2wsh(ks))
    take.vin[0].witness[1] = TRUE
    flips.append(W.chain.submit(take).ok)
# Two keys: neither flip is valid Bitcoin. One key in both places (a note made out to the keeper's own key): a flipped
# take-back is accepted, and it is still that one key's own spend, so nobody gains a verdict by it.
report("the chooser on a witness changed by somebody else", flips == [False, False, False, True],
       f"accepted by the chain, [answer->take-back, take-back->answer], user and keeper with two keys: {flips[:2]}; "
       f"a note made out to the keeper's own key: {flips[2:]} (the one accepted is still that one key's own spend)")

# 6. The demand itself pays the note's address (the user pays itself), then the user also withdraws over Lightning.
W = World(tag="h6")
n, sig, key, s, k = W.live_note(50_000)
coin = W.chain.faucet(p2wsh(W.purse_script), 200_000)
dm = Tx(vin=[TxIn(coin[0], coin[1])], vout=[TxOut(1500, p2wsh(marker_script(n))), tag_output(k), TxOut(n.amount, n.pay_spk()),
                                              TxOut(coin[2] - 1500 - n.amount - 600, p2wsh(W.purse_script))])
dm.vin[0].witness = [sign_input(W.purse, dm, 0, W.purse_script, coin[2]), W.purse_script]
assert W.chain.submit(dm).ok
W.bulletin[dm.txid] = (n, sig)
W.tick()
inv = W.net.node("h6-wallet").invoice(n.amount, secret=s, final_wait=5)
W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
W.tick()
report("a demand that pays its own note's address", paid_out(W) == 50_000, f"verdict {W.verdict(dm)}, keeper paid {paid_out(W)} of {took_in(W)}")

# 7. A note to pay an invoice: the invoice is paid, then every other way out of the note is tried.
W = World(tag="h7")
n, sig, key, s, k = W.live_note(50_000)
payee = W.net.node("h7-payee", own_software=True)
ps = sha256(b"h7 payee secret")
inv = payee.invoice(50_000, payment_hash=sha256(ps), final_wait=5)
c, csig = child_of(W, n, key, b"c7" * 16, payout=inv.payment_hash)
W.D.tell(s)
W.D.pay(c.hash(), inv, signed(key, "pay", c, invoice_details(inv)))
payee.settle(ps)
W.tick()
tried = []
mine = W.net.node("h7-user", own_software=True)
inv2 = mine.invoice(50_000, payment_hash=c.release, final_wait=5)
for call in (lambda: W.D.withdraw(c.hash(), inv2, signed(key, "withdraw", c, invoice_details(inv2))),
             lambda: W.D.withdraw_on_chain(c.hash(), signed(key, "withdraw on chain", c, [])),
             lambda: child_of(W, c, key, b"g7" * 16),
             lambda: W.D.pay(c.hash(), inv, signed(key, "pay", c, invoice_details(inv)))):
    try:
        call()
        tried.append("done")
    except Exception as e:
        tried.append(type(e).__name__)
d = W.demand(c, csig, s)
W.tick()
report("a paid pay note asked for again in four ways, then demanded", paid_out(W) == 50_000 and W.verdict(d) == "SETTLED",
       f"{tried}, verdict {W.verdict(d)}, paid {paid_out(W)} of {took_in(W)}")

# 8. A demand with a marker that is too small still shows the old note's secret. Does that open a second payment?
W = World(tag="h8")
n, sig, key, s, k = W.live_note(50_000)
c, csig = child_of(W, n, key, b"c8" * 16)
coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
small = build_demand(c, s, coin, W.purse, W.purse_script, p2wsh(W.purse_script), marker_value=400)
assert W.chain.submit(small).ok
W.bulletin[small.txid] = (c, csig)
W.tick()
states = (W.K.recs[n.hash()].state, W.K.recs[c.hash()].state)
ds = [W.demand(n, sig, k), W.demand(c, csig, s)]
W.tick()
v = [W.verdict(small)] + [W.verdict(d) for d in ds]
report("a demand too small to count that still opens the old note's secret", paid_out(W) == 50_000,
       f"old/new after it: {states}, verdicts {v}, paid {paid_out(W)}")

# 9. A note made out to the keeper's own key: can a stranger get a default out of it?
W = World(window=6, tag="h9")
n, sig, inv = W.D.deposit(W.keeper_key.pub, 5_000, sha256(b"h9" * 16), "to the keeper's key")
p = W.net.node("h9-stranger").pay(inv)
W.tick()
d = W.demand(n, sig, p.secret)
W.tick()
report("a deposit note made out to the keeper's own key", W.verdict(d) == "PAID", f"verdict {W.verdict(d)}; the stranger cannot sign for that key")

# 10. The default proof: every field changed at random. Never an exception, and never a proof about something else.
W = World(window=6, tag="h10")
n, sig, key, s, k = W.live_note(50_000)
W.D.coins.coins = []  # a keeper that cannot pay: a true default
d = W.demand(n, sig, k)
W.blocks(6)
assert W.take_back(n, key, d)
proof = build_default_proof(W.chain, n, sig, d.txid)
whole = json.loads(proof.to_json())
ok0, why0 = verify_default_proof(proof, W.chain.merkle_root, keeper=W.keeper_key.pub)
assert ok0
rng = random.Random(10)
junk = [None, True, 0, -1, 1, 2 ** 31, 2 ** 64, 0.5, float("nan"), "", "00", "zz", [], [[]], {}, ["00" * 32], "\ud800"]
accepted_other, raised, tried = 0, 0, 0
core = (Note.decode(proof.note.encode()).hash(), tx_from_hex(proof.demand_tx).txid, tx_from_hex(proof.spend_tx).txid,
        proof.demand_height, proof.spend_height)
for _ in range(6000):
    m = dict(whole)
    f = rng.choice(list(m))
    how = rng.random()
    if how < 0.3:
        m[f] = rng.choice(junk)
    elif isinstance(m[f], str) and how < 0.85:
        i = rng.randrange(len(m[f]))
        m[f] = m[f][:i] + rng.choice("0123456789abcdef{}\":,x") + m[f][i + 1:]
    elif isinstance(m[f], int):
        m[f] = m[f] + rng.choice([-2, -1, 1, 2, 1000, -1000])
    else:
        m[f] = rng.choice([[], ["00" * 32], ["11" * 32] * 2, m[f]])
    tried += 1
    try:
        text = json.dumps(m)
        ok, why = verify_default_proof_file(text, W.chain.merkle_root, keeper=W.keeper_key.pub)
    except Exception:
        raised += 1
        continue
    if ok:
        q = DefaultProof.from_json(text)
        same = (Note.decode(q.note.encode()).hash(), tx_from_hex(q.demand_tx).txid, tx_from_hex(q.spend_tx).txid,
                q.demand_height, q.spend_height) == core
        accepted_other += not same
report("a default proof with fields changed at random", accepted_other == 0 and raised == 0,
       f"{tried} changed proofs: {raised} raised, {accepted_other} accepted as a proof of something else")

# 11. A note's bytes changed at random: a ValueError, or the very same note.
raw = n.encode()
bad = 0
for _ in range(20000):
    b = bytearray(raw)
    for _i in range(rng.randint(1, 3)):
        i = rng.randrange(len(b))
        roll = rng.random()
        if roll < 0.6:
            b[i] = rng.choice(b'0123456789abcdef"{}[],:nulx \\')
        elif roll < 0.8:
            del b[i]
        else:
            b.insert(i, rng.choice(b'0123456789abcdef"{}[],: '))
    try:
        got = Note.decode(bytes(b))
        bad += got.encode() != bytes(b)
    except ValueError:
        pass
    except Exception:
        bad += 1
report("a note's bytes changed at random", bad == 0, f"20000 changed notes: {bad} read wrongly or raised something else")

# 12. A signed request used a second time (rule D6 has no "once" in it): after the note was paid, and after it was replaced.
W = World(tag="h12")
n, sig, key, s, k = W.live_note(50_000)
inv = W.net.node("h12-wallet").invoice(n.amount, secret=s, final_wait=5)
w_sig = signed(key, "withdraw", n, invoice_details(inv))
W.D.withdraw(n.hash(), inv, w_sig)
W.tick()
m, msig, mkey, ms, mk = W.live_note(50_000)
c_sig = signed(mkey, "withdraw on chain", m, [])
W.D.withdraw_on_chain(m.hash(), c_sig)
W.tick()
again = []
for call in (lambda: W.D.withdraw(n.hash(), inv, w_sig), lambda: W.D.withdraw_on_chain(m.hash(), c_sig)):
    try:
        call()
        again.append("done")
    except Exception as e:
        again.append(type(e).__name__)
report("a signed request sent a second time, after it was carried out", again == ["Refused", "Refused"] and paid_out(W) == 100_000,
       f"{again}, paid {paid_out(W)} of {took_in(W)}")

# 13. Two demands on one owed note in one block, and a third later.
W = World(tag="h13")
n, sig, key, s, k = W.live_note(50_000)
d1, d2 = W.demand(n, sig, k), W.demand(n, sig, k)
W.tick()
d3 = W.demand(n, sig, k)
W.tick()
v = [W.verdict(d) for d in (d1, d2, d3)]
report("three demands on one owed note", v == ["PAID", "PAID EARLIER", "PAID EARLIER"] and paid_out(W) == 50_000, f"{v}, paid {paid_out(W)}")

# 14. The user pays its own note at output 300 of a big transaction, where no pointer can reach, and demands twice.
W = World(tag="h14")
n, sig, key, s, k = W.live_note(50_000)
coin = W.chain.faucet(p2wsh(W.purse_script), 1_000_000)
far = Tx(vin=[TxIn(coin[0], coin[1])], vout=[TxOut(1_000, p2wsh(W.purse_script))] * 300 + [TxOut(n.amount, n.pay_spk())])
far.vin[0].witness = [sign_input(W.purse, far, 0, W.purse_script, coin[2]), W.purse_script]
assert W.chain.submit(far).ok
d1 = W.demand(n, sig, k)
W.tick()
d2 = W.demand(n, sig, k)
W.tick()
v = [W.verdict(d1), W.verdict(d2)]
report("the user pays its own note at output 300, then demands twice", v == ["PAID", "PAID EARLIER"] and paid_out(W) == 50_000,
       f"{v}, keeper paid {paid_out(W)} of {took_in(W)}")

# 15. The user opens its release secret while a withdrawal is held, then refuses the payment, then demands.
W = World(tag="h15")
n, sig, key, s, k = W.live_note(50_000)
node = W.net.node("h15-user", own_software=True)
inv = node.invoice(n.amount, payment_hash=n.release, final_wait=5)
W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
W.D.tell(s)
node.cancel(n.release)
W.tick()
d = W.demand(n, sig, k)
W.tick()
report("a release secret opened while the withdrawal is held, then the payment refused", W.verdict(d) == "SETTLED" and paid_out(W) == 0,
       f"verdict {W.verdict(d)}, keeper paid {paid_out(W)}: the user gave its secret away, the keeper lost nothing")

# 16. The payee holds the keeper's payment to its very last block and then takes it; the user demanded at the start.
W = World(window=12, answer_margin=2, tag="h16")
n, sig, key, s, k = W.live_note(50_000)
node = W.net.node("h16-user", own_software=True)
inv = node.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
d = W.demand(n, sig, k)
W.tick()
last = W.net.node("keeper").payment(n.release).expiry - 1
while W.chain.height < last:
    W.blocks(1)
took = node.settle(s)
W.tick()
back = W.take_back(n, key, d)
report("a payment taken at its last block, with a demand posted when it started", W.verdict(d) == "SETTLED" and not back and paid_out(W) == 50_000,
       f"payee took {took} at height {last}; verdict {W.verdict(d)}; take-back accepted: {back}; paid {paid_out(W)}")

# 17. Windows at the edges of how a script writes a number (one byte, sign bit, two bytes, three bytes): does Bitcoin
#     enforce the very wait the note states? Checked by Bitcoin Core's interpreter and the model's BIP68 rule.
from chain import Chain  # noqa: E402

chain, coins, wkey = Chain(), Key("h17-coins"), Key("h17-user")
cs = single_key_script(coins.pub)
wrong = []
for window in (1, 2, 16, 17, 127, 128, 129, 255, 256, 32767, 32768, 65534, 65535):
    kk = sha256(b"h17-%d" % window)
    n = Note(keeper=Key("h17-keeper").pub, user=wkey.pub, amount=50_000, activate=sha256(kk), release=sha256(b"r" + kk),
             window=window, marker_min=1500, nonce=bytes(16))
    d = build_demand(n, kk, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(d).ok
    chain.mine(window - 2) if window > 1 else None
    early = chain.submit(build_default(n, wkey, (d.txid, 0, 1500), p2wsh(cs))).ok if window > 1 else False
    short = chain.submit(build_default(n, wkey, (d.txid, 0, 1500), p2wsh(cs), sequence=window - 1)).ok
    chain.mine(1) if window > 1 else None
    on_time = chain.submit(build_default(n, wkey, (d.txid, 0, 1500), p2wsh(cs)))
    if early or short or not on_time.ok or on_time.height - chain.get_tx(d.txid)[1] != window:
        wrong.append(window)
report("windows at the edges of script number encoding, 1 to 65,535", not wrong, f"13 windows tried; enforced wrongly: {wrong}")

# 18. A payee gone silent for as long as the keeper allowed for (settle_margin = the silence): taken late, or never taken.
for ending in ("taken in the last silent block", "never taken"):
    W = World(window=12, answer_margin=2, settle_margin=4, tag="h18" + ending[:3])
    W.net.late = 4
    n, sig, key, s, k = W.live_note(50_000)
    node = W.net.node("h18-user", own_software=True)
    inv = node.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    d = W.demand(n, sig, k)
    W.tick()
    over = W.net.node("keeper").payment(n.release).expiry + W.net.late
    back = []
    while W.verdict(d) == "OPEN":
        if ending.startswith("taken") and W.chain.height == over - 1:
            node.settle(s)
            W.tick()
            continue
        back.append(W.take_back(n, key, d))
        W.blocks(1)
    report(f"a payee silent for the 4 blocks the keeper allowed for, payment {ending}",
           W.verdict(d) in ("SETTLED", "PAID") and not any(back) and paid_out(W) == 50_000,
           f"longest wait {W.D.longest_wait}; verdict {W.verdict(d)}; take-back ever accepted: {any(back)}; paid {paid_out(W)}")

print(f"\n{sum(h for _n, h in RESULTS)} of {len(RESULTS)} held")

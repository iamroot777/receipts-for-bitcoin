"""The reviewer's keeper for groups, tried where nobody cheats, so that a failure elsewhere is not its own. And some odd lists that did it no harm."""
from group_keeper import *

# 1. A group of 40 live notes: paid in the next block with one transaction, answered with one pointer.
W = GroupWorld(window=20, coins=8)
notes = [W.live_note(5_000) for _ in range(40)]
W.blocks(4)
g, d = W.group(notes)
at = W.chain.height
W.tick()
assert all(W.chain.outputs_to(x[0].pay_spk())[0][3] == at + 1 for x in notes), "paid in the next block"
W.blocks(6)
assert W.verdicts(notes, d) == [PAID_EARLIER] * 40 and W.K.audit() == []
spend, _i, when = W.chain.spender(d.txid, 0)
print(f"40 live notes: demand in block {at}, paid in {at + 1}, answered in {when} with {spend.vsize} vbytes, all {PAID_EARLIER}")

# 2. Some ended over Lightning, some live, one split into two: a note, and the notes made from it, in one list.
from driver_tests import invoice_details, spec_details  # noqa: E402
W = GroupWorld(window=20, coins=8)
ended, live, old = [W.live_note(5_000) for _ in range(3)], [W.live_note(5_000) for _ in range(3)], W.live_note(50_000)
for n, sig, key, s, k in ended:
    inv = W.net.node(f"wallet of {n.label}").invoice(n.amount, secret=s, final_wait=3)
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
rel = [sha256(b"child%d" % i) for i in range(2)]
specs = [{"user": old[2].pub, "amount": 25_000, "release": sha256(x)} for x in rel]
kids = [(n, sig, old[2], x, old[3]) for (n, sig), x in zip(W.D.reissue(old[0].hash(), specs, signed(old[2], "reissue", old[0], spec_details(specs))), rel)]
W.blocks(4)
everybody = ended + live + [old] + kids
g, d = W.group(everybody)  # the old note's release secret is shown here for the first time: it ends the old note and wakes the two new ones
W.tick()
W.blocks(6)
print("ended, live, the split note, its two children:", W.verdicts(everybody, d), "|", W.D.log[-1])
assert all(v in GOOD for v in W.verdicts(everybody, d)) and W.K.audit() == [] and W.paid_to(old[0]) == 0

# 3. The old note is paid on the chain, and then its children are demanded by a group: VOID, and only if the judge looks for `voids`.
W = GroupWorld(window=20, coins=8)
old = W.live_note(50_000)
specs = [{"user": old[2].pub, "amount": 25_000, "release": sha256(x)} for x in rel]
kids = [(n, sig, old[2], x, old[3]) for (n, sig), x in zip(W.D.reissue(old[0].hash(), specs, signed(old[2], "reissue", old[0], spec_details(specs))), rel)]
W.blocks(4)
W.group([old])
W.tick()
g, d = W.group(kids)
W.tick()
W.blocks(6)
print("the old note was paid on the chain, its children demanded:", W.verdicts(kids, d), "| a judge that looks for the note's address alone:",
      [GroupWatcher(W.chain, voids=False).verdict(x[0], x[1], d)[0] for x in kids])
assert W.verdicts(kids, d) == [VOID] * 2 and W.K.audit() == []

# 4. A note the keeper cannot pay, put into a group of honest people. It answers at the last safe block with what it has.
W = GroupWorld(window=20, coins=1, coin=1_000_000)
honest, whale = [W.live_note(5_000) for _ in range(10)], W.live_note(50_000_000)
W.blocks(4)
g, d = W.group(honest + [whale])
at = W.chain.height
W.tick()
assert all(W.paid_to(x[0]) == 5_000 for x in honest)
W.blocks(25)
when = W.chain.spender(d.txid, 0)[2]
print(f"ten honest notes and one that the keeper cannot pay: answered {when - at} blocks after the demand, the window is 20:", sorted(set(W.verdicts(honest, d))), W.verdicts([whale], d))
assert W.verdicts(honest, d) == [PAID_EARLIER] * 10 and W.verdicts([whale], d) == [BAD_ANSWER] and when + 3 < at + 20

# 5. A poster's key that is no key, and a demand whose other outputs pay two of the notes in its own list.
W = GroupWorld(window=20, coins=8)
notes = [W.live_note(5_000) for _ in range(6)]
W.blocks(4)


class NoKey:
    pub = b"\x05" + bytes(32)


g, d = W.build_group(notes, poster=NoKey())
coin = W.chain.faucet(p2wsh(W.purse_script), 1_000_000)
d = Tx(vin=[TxIn(coin[0], coin[1])], vout=d.vout[:2] + [TxOut(x[0].amount, x[0].pay_spk()) for x in notes[:2]] + [TxOut(900_000, p2wsh(W.purse_script))])
d.vin[0].witness = [sign_input(W.purse, d, 0, W.purse_script, coin[2]), W.purse_script]
assert W.chain.submit(d).ok
at = W.chain.height
W.blocks(6)
print(f"a poster's key that is no key, and outputs that pay two of the notes: answered {W.chain.spender(d.txid, 0)[2] - at} blocks after the demand, {sorted(set(W.verdicts(notes, d)))}")
assert set(W.verdicts(notes, d)) == {PAID_EARLIER} and W.K.audit() == []

# 6. The same list posted twice in one block, and a demand for one of its notes alone beside it.
W = GroupWorld(window=20, coins=8)
notes = [W.live_note(5_000) for _ in range(6)]
W.blocks(4)
with W.chain.block():
    _g, one = W.group(notes)
    _g, two = W.group(notes)
    alone = W.demand(notes[0][0], notes[0][1], notes[0][4])
W.blocks(6)
print("the same list twice and a demand for one of its notes:", set(W.verdicts(notes, one)), set(W.verdicts(notes, two)), W.verdict(alone), "and each note is paid",
      {len(W.chain.outputs_to(x[0].pay_spk())) for x in notes}, "time")
assert set(W.verdicts(notes, one) + W.verdicts(notes, two) + [W.verdict(alone)]) == {PAID_EARLIER} and all(len(W.chain.outputs_to(x[0].pay_spk())) == 1 for x in notes)

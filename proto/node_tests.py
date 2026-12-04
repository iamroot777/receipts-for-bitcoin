"""node_tests.py: what only a real node can show.

    sh node.sh start && eval "$(sh node.sh env)"
    python3 node_tests.py

chain.py confirms every transaction at once. A real node has a mempool,
fees, relay policy and reorgs. These tests run against `bitcoind -regtest`
and look at exactly those things. The tests of the keeper's software run on
a node as well: `python3 driver_tests.py --node`.

  1. the window, to the block
  2. a fee bump
  3. pinning: a user hangs a big cheap transaction on the keeper's payment
  4. the first block after the window is an auction
  5. demands and answers that are still in the mempool (rule K9)
  6. a reorg under a verdict
  7. what nodes refuse to pass on, and what the model refuses
  8. a window Bitcoin cannot enforce
  9. a demand in a miner's own coinbase transaction
 10. a row of the keeper's own transactions, and one block
 11. one payment for many notes, and the node's fee floor (hole 39)
 12. one demand for many people: a proposal, not a part of the protocol (docs/GROUP_DEMAND.md)
 13. one payment from many coins (hole 43)

Lines marked [ok] were accepted by the node. Lines marked [no] were rejected,
and the node's own reason is checked, so a rejection for the wrong reason
fails the test. Each run makes its own keys and can be run again on the same
chain. Regtest only.
"""
import contextlib

import receipts
from btc import (OP_CHECKSIG, OP_DROP, SEQ_FINAL, Key, Tx, TxIn, TxOut, dsha, p2wsh, push, push_num, script, sha256,
                 sign_input, single_key_script)
from chain import Chain, Result
from driver import MOST_COINS
from group_demand import MOST as MOST_PEOPLE
from group_demand import REST, Group, Place, check_file, entry, evidence, judge, make_file, marker_for
from keeper import Keeper
from node_chain import NodeChain
from proof import build_default_proof, verify_default_proof
from receipts import (BAD_ANSWER, DEFAULT, INVALID, OPEN, OVERDUE, PAID, PAID_EARLIER, SETTLED, TRUE, Note,
                      answer_with_payment, answer_with_ref, answer_with_secret, build_default, build_demand,
                      check_demand, evidence_secret, marker_script, pay_note, pay_plain, sign_note, spend_payout,
                      tag_output)
from watcher import Watcher

WINDOW, MARKER_MIN, AMOUNT = 6, 1500, 100_000

chain = NodeChain.from_env()
rpc = chain.rpc
START = chain.height
RUN = "/" + rpc("getblockhash", START)[:16]  # this run's own suffix, so its keys and notes are its own
NODE = rpc("getnetworkinfo")

KEEPER = Key("nt-keeper" + RUN)
K = Keeper(KEEPER, WINDOW, MARKER_MIN)
kcs = single_key_script(KEEPER.pub)
kspk = p2wsh(kcs)
COINS = Key("nt-user-coins" + RUN)
ucs = single_key_script(COINS.pub)
uspk = p2wsh(ucs)
bulletin = {}
counts = {"ok": 0, "no": 0}
learned = []
made = [0]


def say(s=""):
    print(s)


def head(s):
    say()
    say(s)
    say("-" * len(s))


def ok(res, what):
    assert res.ok, f"{what}: expected acceptance, got {res}"
    counts["ok"] += 1
    say(f"  [ok] {what}")
    return res


def no(res, what, reason):
    """Rejected, and for the reason we expect."""
    assert not res.ok, f"{what}: expected rejection, but it was accepted"
    text = "; ".join(res.reasons)
    assert reason in text, f"{what}: rejected, but not for '{reason}': {text}"
    counts["no"] += 1
    say(f"  [no] {what}")
    say(f"         rejected: {text.split(', input ')[0]}")
    return res


def send(tx):
    """To the node's mempool. Nothing is mined."""
    return chain.broadcast(tx)


def mine(n=1):
    chain.mine(n)


def mempool():
    return set(rpc("getrawmempool"))


@contextlib.contextmanager
def fee(sats):
    """The builders in receipts.py take their fee from one number. Set it for a moment."""
    old, receipts.FEE = receipts.FEE, sats
    try:
        yield
    finally:
        receipts.FEE = old


@contextlib.contextmanager
def note_address_without_wait():
    """The note's address as it was before hole 6 was closed: the user can spend at once."""
    original = Note.pay_script
    Note.pay_script = lambda self: script(push(self.hash()), OP_DROP, push(self.user), OP_CHECKSIG)
    try:
        yield
    finally:
        Note.pay_script = original


@contextlib.contextmanager
def coinbase_rule_off():
    """The watcher as it was before hole 13 was closed: a miner's coinbase could be a demand."""
    original = Tx.is_coinbase
    Tx.is_coinbase = property(lambda self: False)
    try:
        yield
    finally:
        Tx.is_coinbase = original


def mine_with_coinbase(outputs):
    """Mine one block by hand whose coinbase transaction has exactly these outputs. Only a miner can do this."""
    t = rpc("getblocktemplate", {"rules": ["segwit"]})
    coinbase = Tx(vin=[TxIn("00" * 32, 0xFFFFFFFF, sequence=0xFFFFFFFF, script_sig=push_num(t["height"]) + b"\x00")],
                  vout=list(outputs))
    if sum(o.value for o in outputs) > t["coinbasevalue"]:
        raise SystemExit(f"This regtest chain is {t['height']} blocks long and its block reward has shrunk to "
                         f"{t['coinbasevalue']} sats, less than a marker. Start a fresh one:  sh proto/node.sh wipe")
    bits = bytes.fromhex(t["bits"])
    target = int.from_bytes(bits[1:], "big") << (8 * (bits[0] - 3))
    head80 = (t["version"].to_bytes(4, "little") + bytes.fromhex(t["previousblockhash"])[::-1]
              + bytes.fromhex(coinbase.txid)[::-1] + max(t["curtime"], t["mintime"]).to_bytes(4, "little") + bits[::-1])
    nonce = 0
    while int.from_bytes(dsha(head80 + nonce.to_bytes(4, "little")), "little") > target:
        nonce += 1  # regtest asks for almost no work
    refused = rpc("submitblock", (head80 + nonce.to_bytes(4, "little") + b"\x01" + coinbase.ser()).hex())
    assert refused is None, refused
    return coinbase


def fresh_note(label=None):
    """A live note. Returns (note, signature, user key, activation secret, release secret)."""
    made[0] += 1
    i = made[0]
    ukey = Key(f"nt-user-{i}{RUN}")
    release_secret = sha256(b"nt-release-%d" % i + RUN.encode())
    n, sig = K.new_deposit(ukey.pub, AMOUNT, sha256(release_secret), label or f"nt-{i}")
    K.deposit_collected(n.hash())
    return n, sig, ukey, K.deposit_secret(n.hash()), release_secret


def user_coin(value=200_000):
    return chain.faucet(uspk, value)  # mines a block: never call it while a test transaction is waiting


def keeper_coin(value=1_000_000):
    return chain.faucet(kspk, value)


def plain(coin, key, coin_script, outputs, locktime=0):
    tx = Tx(vin=[TxIn(coin[0], coin[1])], vout=list(outputs), locktime=locktime)
    tx.vin[0].witness = [sign_input(key, tx, 0, coin_script, coin[2]), coin_script]
    return tx


def post_demand(n, sig, k):
    """A confirmed demand. Returns the marker coin and the transaction."""
    tx = build_demand(n, k, user_coin(), COINS, ucs, uspk)
    assert send(tx).ok
    mine()
    bulletin[tx.txid] = (n, sig)
    return (tx.txid, 0, tx.vout[0].value), tx


def verdict(demand_txid):
    return {r["demand_txid"]: r["outcome"] for r in Watcher(chain, bulletin).scan(START + 1)}[demand_txid]


def height_of(txid):
    return chain.get_tx(txid)[1]


say("RECEIPTS FOR BITCOIN: what only a real node can show")
say(f"node {NODE['subversion']} on regtest, relay fee floor {round(NODE['relayfee'] * 1e5, 3)} sat per vbyte")

# ------------------------------------------------------------------ 1
head("1. The window, to the block")
n, sig, u, k, _ = fresh_note()
marker, d = post_demand(n, sig, k)
take = build_default(n, u, marker, uspk)
no(send(take), "take the marker back in the block after the demand", "non-BIP68-final")
mine(WINDOW - 2)
no(send(take), "the same, one block before the window ends", "non-BIP68-final")
mine(1)
ok(send(take), "the same, for the first block after the window")
mine()
assert height_of(take.txid) - height_of(d.txid) == WINDOW and verdict(d.txid) == DEFAULT
good, why = verify_default_proof(build_default_proof(chain, n, sig, d.txid), chain.merkle_root, keeper=KEEPER.pub)
assert good and why.startswith(DEFAULT), why
say(f"       The take-back confirmed {WINDOW} blocks after the demand and could not enter the mempool sooner.")
say("       The default proof checks against the node's own block headers.")
learned.append("Before the window ends, the user's take-back cannot even wait in a mempool, so it cannot get in the "
               "keeper's way.")

# ------------------------------------------------------------------ 2
head("2. The keeper raises the fee on its answer")
n, sig, u, k, _ = fresh_note()
marker, d = post_demand(n, sig, k)
kc = keeper_coin()
assert K.plan_answer(n.hash(), k, chain, d) == ("pay",)
with fee(260):
    low = answer_with_payment(n, KEEPER, marker, kc, kcs, kspk)
ok(send(low), "keeper answers with a payment, fee 260 sats (about 1 sat per vbyte)")
with fee(5_060):
    high = answer_with_payment(n, KEEPER, marker, kc, kcs, kspk)
ok(send(high), "fees rise; keeper replaces its answer with one that pays 5,060 sats")
assert mempool() & {low.txid, high.txid} == {high.txid}
mine()
K.record_on_chain_payment(n.hash(), high.txid, 0)
assert verdict(d.txid) == PAID

# ------------------------------------------------------------------ 3
head("3. Pinning: a user hangs a big cheap transaction on the keeper's payment")
CHILD_FEE, CHILD_OUTPUTS, FILLER_FEE = 96_000, 2_200, 6_500
CLUSTER_LIMIT = 101_000  # vbytes of connected unconfirmed transactions a node keeps (Bitcoin Core 31 and later)


def big_child(n, ukey, answer, own, sequence):
    """The user spends the payment it was just sent, with a coin of its own, into thousands of small outputs."""
    spare = n.amount + own[2] - CHILD_FEE - 330 * (CHILD_OUTPUTS - 1)
    tx = Tx(vin=[TxIn(answer.txid, 0, sequence), TxIn(own[0], own[1])],
            vout=[TxOut(330, uspk)] * (CHILD_OUTPUTS - 1) + [TxOut(spare, uspk)])
    ps = n.pay_script()
    tx.vin[0].witness = [sign_input(ukey, tx, 0, ps, n.amount), ps]
    tx.vin[1].witness = [sign_input(COINS, tx, 1, ucs, own[2]), ucs]
    return tx


def filler(child, room):
    """The user spends outputs of its own big transaction, to use up the room a node leaves for connected ones."""
    for inputs in range(room // 60, 0, -1):
        tx = Tx(vin=[TxIn(child.txid, i) for i in range(inputs)], vout=[TxOut(330 * inputs - FILLER_FEE, uspk)])
        for i in range(inputs):
            tx.vin[i].witness = [sign_input(COINS, tx, i, ucs, 330), ucs]
        if tx.vsize <= room:
            return tx


def pin_setup():
    n, sig, u, k, _ = fresh_note()
    marker, d = post_demand(n, sig, k)
    kc, own = keeper_coin(), user_coin(1_000_000)
    assert K.plan_answer(n.hash(), k, chain, d) == ("pay",)
    with fee(260):
        answer = answer_with_payment(n, KEEPER, marker, kc, kcs, kspk)
    ok(send(answer), "keeper answers with a payment, fee 260 sats")
    return n, u, d, marker, kc, own, answer


say("       First with the note's address as it was at the start of this session: the user can spend at once.")
with note_address_without_wait():
    n, u, d, marker, kc, own, answer = pin_setup()
    child = big_child(n, u, answer, own, SEQ_FINAL)
    ok(send(child), f"user spends the unconfirmed payment into {CHILD_OUTPUTS:,} outputs: {child.vsize:,} vbytes, "
                    f"fee {CHILD_FEE:,} sats")
    fill = filler(child, CLUSTER_LIMIT - answer.vsize - child.vsize)
    left = CLUSTER_LIMIT - answer.vsize - child.vsize - fill.vsize
    assert 0 <= left < 100, left
    ok(send(fill), f"user spends {len(fill.vin)} of those outputs again: {fill.vsize:,} vbytes more, "
                   f"which leaves {left} of the {CLUSTER_LIMIT:,} vbytes a node keeps connected")
    with fee(5_060):
        bump = answer_with_payment(n, KEEPER, marker, kc, kcs, kspk)
    no(send(bump), "fees rise; keeper tries to replace its answer with one that pays 5,060 sats", "insufficient fee")
    change = (answer.txid, 1, answer.vout[1].value)
    no(send(plain(change, KEEPER, kcs, [TxOut(change[2] - 8_000, kspk)])),
       "keeper tries to pay for its answer through a child of its own change instead", "too-large-cluster")
    PIN_FLOOR = 260 + CHILD_FEE + FILLER_FEE  # what the answer and the user's two transactions pay together
    with fee(PIN_FLOOR - 1):
        bump = answer_with_payment(n, KEEPER, marker, kc, kcs, kspk)
    no(send(bump), f"keeper offers {PIN_FLOOR - 1:,} sats, one sat less than all it would throw out", "insufficient fee")
    PIN_PAID = PIN_FLOOR + 1_000
    with fee(PIN_PAID):
        bump = answer_with_payment(n, KEEPER, marker, kc, kcs, kspk)
    ok(send(bump), f"keeper pays {PIN_PAID:,} sats: only now is its answer replaced")
    assert mempool() & {answer.txid, child.txid, fill.txid, bump.txid} == {bump.txid}
    mine()
    K.record_on_chain_payment(n.hash(), bump.txid, 0)
    assert verdict(d.txid) == PAID
say("       The user's transactions were thrown out with the old answer, so the pin cost the user nothing.")
say(f"       The keeper could not raise its fee for less than {PIN_FLOOR:,} sats, where 5,060 would have done,")
say(f"       on a note of {AMOUNT:,} sats. A keeper that would not pay that had no answer in time.")
say()
say("       Now with the note's address as it is: the user must wait for one confirmation.")
n, u, d, marker, kc, own, answer = pin_setup()
no(send(big_child(n, u, answer, own, SEQ_FINAL)), "user tries the same, claiming no wait", "Locktime requirement not satisfied")
no(send(big_child(n, u, answer, own, 0)), "user tries a wait of zero blocks", "Locktime requirement not satisfied")
no(send(big_child(n, u, answer, own, 1)), "user states the one-block wait, on a coin that has no confirmation", "non-BIP68-final")
with fee(5_060):
    bump = answer_with_payment(n, KEEPER, marker, kc, kcs, kspk)
ok(send(bump), "fees rise; keeper replaces its answer with one that pays 5,060 sats")
mine()
K.record_on_chain_payment(n.hash(), bump.txid, 0)
assert verdict(d.txid) == PAID
ok(send(spend_payout(n, u, (bump.txid, 0, n.amount), uspk)), "one block later the user moves its payment as usual")
mine()
learned.append(f"A user could pin the keeper's paying answer through the payment output: no fee bump under "
               f"{PIN_FLOOR:,} sats was accepted, where 5,060 would have done. With a one-block wait on the note's "
               f"address the user's transaction is refused and the bump goes through.")

# ------------------------------------------------------------------ 4
head("4. The first block after the window is an auction")
n, sig, u, k, _ = fresh_note()
marker, d = post_demand(n, sig, k)
kc = keeper_coin()
mine(WINDOW - 1)
assert K.plan_answer(n.hash(), k, chain, d) == ("pay",)
with fee(260):
    late = answer_with_payment(n, KEEPER, marker, kc, kcs, kspk)
ok(send(late), "the keeper's answer arrives only now, paying 260 sats")
with fee(200):
    cheap = build_default(n, u, marker, uspk)
no(send(cheap), "user's take-back paying 200 sats, less than the answer already waiting", "insufficient fee")
take = build_default(n, u, marker, uspk)
ok(send(take), "user's take-back paying 600 sats: it replaces the keeper's answer in the mempool")
assert mempool() & {late.txid, take.txid} == {take.txid}
with fee(2_000):
    again = answer_with_payment(n, KEEPER, marker, kc, kcs, kspk)
ok(send(again), "keeper's answer paying 2,000 sats: it replaces the take-back")
assert mempool() & {take.txid, again.txid} == {again.txid}
mine()
K.record_on_chain_payment(n.hash(), again.txid, 0)
assert verdict(d.txid) == PAID
say("       Before the window ends only the keeper can spend the marker. After it, the marker goes to")
say("       whoever pays the miner more, and each side must outbid what the other has waiting.")
learned.append("Once the window is over, answer and take-back replace each other by fee. An answer has to be "
               "confirmed before the window ends, not merely sent.")

# ------------------------------------------------------------------ 5
head("5. Demands and answers still in the mempool (rule K9)")
n, sig, u, k, _ = fresh_note()
kc, c1, c2 = keeper_coin(), user_coin(), user_coin()
d1 = build_demand(n, k, c1, COINS, ucs, uspk)
ok(send(d1), "first demand, not yet confirmed")
bulletin[d1.txid] = (n, sig)
assert K.plan_answer(n.hash(), k, chain, d1) == ("pay",)
a1 = answer_with_payment(n, KEEPER, (d1.txid, 0, MARKER_MIN), kc, kcs, kspk)
ok(send(a1), "keeper answers at once, spending the marker of a demand that has no confirmation")
K.record_on_chain_payment(n.hash(), a1.txid, 0)
d2 = build_demand(n, k, c2, COINS, ucs, uspk)
ok(send(d2), "second demand on the same note, before the payment has confirmed")
bulletin[d2.txid] = (n, sig)
plan = K.plan_answer(n.hash(), k, chain, d2)
assert plan[0] == "wait", plan
say(f"  [--] keeper's books say wait: {plan[1]}")
mine()
assert height_of(d1.txid) == height_of(a1.txid) == height_of(d2.txid)
assert K.plan_answer(n.hash(), k, chain, d2) == ("ref", a1.txid, 0)
ok(send(answer_with_ref(n, KEEPER, (d2.txid, 0, MARKER_MIN), a1.txid, 0, kspk)),
   "all three confirm in one block; keeper answers the second demand by pointing at the payment")
mine()
assert (verdict(d1.txid), verdict(d2.txid)) == (PAID, PAID_EARLIER)

# ------------------------------------------------------------------ 6
head("6. A reorg under a verdict")
n, sig, u, k, _ = fresh_note()
kc, uc = keeper_coin(), user_coin()
K.begin_on_chain_payout(n.hash())
pay = pay_note(n, kc, KEEPER, kcs, kspk)
ok(send(pay), "keeper pays the note the ordinary way")
mine()
K.record_on_chain_payment(n.hash(), pay.txid, 0)
d = build_demand(n, k, uc, COINS, ucs, uspk)
assert send(d).ok
mine()
bulletin[d.txid] = (n, sig)
assert K.plan_answer(n.hash(), k, chain, d) == ("ref", pay.txid, 0)
answer = answer_with_ref(n, KEEPER, (d.txid, 0, MARKER_MIN), pay.txid, 0, kspk)
ok(send(answer), "the user demands anyway; keeper points at the payment")
mine()
assert verdict(d.txid) == PAID_EARLIER
say("       Watcher: PAID EARLIER. Now the block that holds the payment is reorganised away.")
rpc("invalidateblock", rpc("getblockhash", height_of(pay.txid)))
assert {pay.txid, d.txid, answer.txid} <= mempool(), "the node puts all three back in its mempool"
with fee(5_000):
    back = plain(kc, KEEPER, kcs, [TxOut(kc[2] - 5_000, kspk)])
ok(send(back), "the keeper spends the paying coin back to itself, replacing the payment")
assert pay.txid not in mempool()
mine(3)
assert chain.get_tx(pay.txid) is None and chain.get_tx(answer.txid) is not None
assert verdict(d.txid) == BAD_ANSWER
say("       Watcher on the new chain: DEFAULT (BAD ANSWER). The answer survived; the payment it points at did not.")

n, sig, u, k, _ = fresh_note()
kc = keeper_coin()
marker, d = post_demand(n, sig, k)
mine(WINDOW - 1)
take = build_default(n, u, marker, uspk)
ok(send(take), "another note: the keeper is silent, the user takes the marker back")
mine()
assert verdict(d.txid) == DEFAULT
old_proof = build_default_proof(chain, n, sig, d.txid)
assert verify_default_proof(old_proof, chain.merkle_root)[0]
say("       Watcher: DEFAULT, and the proof file checks. Now that last block is reorganised away.")
rpc("invalidateblock", rpc("getblockhash", height_of(take.txid)))
assert take.txid in mempool()
assert K.plan_answer(n.hash(), k, chain, d) == ("pay",)
with fee(2_000):
    late = answer_with_payment(n, KEEPER, marker, kc, kcs, kspk)
ok(send(late), "the keeper answers after all, outbidding the take-back")
mine()
assert verdict(d.txid) == PAID
good, why = verify_default_proof(old_proof, chain.merkle_root)
assert not good
say(f"       Watcher on the new chain: PAID. The old proof file now fails: {why}.")
learned.append("A verdict is only as final as its block. Reorganised, PAID EARLIER became DEFAULT (BAD ANSWER) "
               "and a DEFAULT became PAID, and a proof file made before the reorg stopped checking.")

# ------------------------------------------------------------------ 7
head("7. What nodes refuse to pass on, and what the model refuses")
model = Chain()
say("       Each line is tried on the node and on the chain model (chain.py).")

zc = user_coin(50_000)
no(send(plain(zc, COINS, ucs, [TxOut(zc[2], uspk)])), "a transaction that pays no fee", "min relay fee not met")
mc = model.faucet(uspk, 50_000)
assert "min relay fee not met" in str(model.keepers_node().submit(plain(mc, COINS, ucs, [TxOut(mc[2], uspk)])))
assert model.submit(plain(mc, COINS, ucs, [TxOut(mc[2], uspk)])).ok
say("         the model refuses it from the keeper's software, and takes it from a miner, as Bitcoin does")

n, sig, u, k, _ = fresh_note()
no(send(build_demand(n, k, user_coin(), COINS, ucs, uspk, marker_value=200)), "a demand whose marker holds 200 sats", "dust")
assert model.submit(build_demand(n, k, model.faucet(uspk, 200_000), COINS, ucs, uspk, marker_value=200)).ok
say("         the model takes it: whoever makes a demand there is in league with a miner")

nd, sigd, ud, kd, sd = fresh_note()
K.learn(sd)  # the note has ended: a demand on it is answered with its secret
md, dd = post_demand(nd, sigd, kd)
for value in (329, 330):  # where the line is, for the coin an answer leaves the keeper (driver.DUST)
    ans = Tx(vin=[TxIn(md[0], 0)], vout=[TxOut(value, kspk), evidence_secret(sd)])
    ans.vin[0].witness = [sign_input(KEEPER, ans, 0, marker_script(nd), md[2]), TRUE, marker_script(nd)]
    if value == 329:
        no(send(ans), "an answer that leaves the keeper a coin of 329 sats", "dust")
    else:
        ok(send(ans), "an answer that leaves the keeper a coin of 330 sats")
mine()
assert verdict(dd.txid) == SETTLED
say("         the node passes on a coin of 330 sats to the keeper's kind of script, and not one of 329")

marker, d = post_demand(n, sig, k)
mine(WINDOW - 1)
odd = build_default(n, u, marker, uspk)
odd.vin[0].witness[1] = b"\x00"
no(send(odd), "a take-back whose 'no' is a zero byte and not an empty item", "minimal")
rpc("generateblock", chain.mine_address, [odd.ser().hex()])
assert chain.get_tx(odd.txid) is not None and verdict(d.txid) == DEFAULT
say("         a block may still hold it: the node took a block with it, and the watcher reads DEFAULT")
say("         the model accepts it too: it applies the rules for blocks, not the rules for relay")

lc = user_coin(50_000)
ok(send(plain(lc, COINS, ucs, [TxOut(lc[2] - 600, uspk)], locktime=chain.height)),
   "a transaction with a lock time, as wallets set against fee sniping")
mine()
ml = model.faucet(uspk, 50_000)
early = model.submit(plain(ml, COINS, ucs, [TxOut(ml[2] - 600, uspk)], locktime=model.height + 1))
assert not early.ok and "lock time" in early.reasons[0] and model.submit(plain(ml, COINS, ucs, [TxOut(ml[2] - 600, uspk)], locktime=model.height)).ok
say("         the model takes it as well, and no transaction before the block that its lock time allows")

na, siga, ua, ka, sa = fresh_note()
nb, sigb, ub, kb, sb = fresh_note()
K.learn(sa)
K.learn(sb)
ma, da = post_demand(na, siga, ka)
mb, db = post_demand(nb, sigb, kb)
both = Tx(vin=[TxIn(ma[0], 0), TxIn(mb[0], 0)],
          vout=[TxOut(ma[2] + mb[2] - 600, kspk), evidence_secret(sa), evidence_secret(sb)])
for i, (note, m) in enumerate(((na, ma), (nb, mb))):
    both.vin[i].witness = [sign_input(KEEPER, both, i, marker_script(note), m[2]), TRUE, marker_script(note)]
if NODE["version"] >= 300000:
    ok(send(both), "one transaction that answers two demands, with two data outputs")
    mine()
    assert (verdict(da.txid), verdict(db.txid)) == (SETTLED, SETTLED)
    say("         this node passes on more than one data output; nodes older than version 30 did not")
else:
    no(send(both), "one transaction that answers two demands, with two data outputs", "multi-op-return")
learned.append("Where the node and the model were seen to disagree, the model had said so. What a miner puts into a block needs "
               "no fee there and may be dust, as on Bitcoin. Lock times, and the stricter forms that relay asks for, are not modelled.")

# ------------------------------------------------------------------ 8
head("8. A window Bitcoin cannot enforce")
ukey = Key("nt-window-user" + RUN)
k = sha256(b"nt-window-secret" + RUN.encode())
long_note = Note(keeper=KEEPER.pub, user=ukey.pub, amount=AMOUNT, activate=sha256(k), release=sha256(b"r" + k),
                 window=65_536 + 6, marker_min=MARKER_MIN, nonce=b"\x01" * 16, label="window 65,542")
d = build_demand(long_note, k, user_coin(), COINS, ucs, uspk)
assert send(d).ok
mine()
take = build_default(long_note, ukey, (d.txid, 0, MARKER_MIN), uspk, sequence=6)
no(send(take), "a note that says 65,542 blocks: take the marker back at once", "non-BIP68-final")
mine(5)
ok(send(take), "the same after 6 blocks: Bitcoin read only the low 16 bits of the wait")
mine()
off_note = Note(keeper=KEEPER.pub, user=ukey.pub, amount=AMOUNT, activate=sha256(k), release=sha256(b"r" + k),
                window=(1 << 31) | 6, marker_min=MARKER_MIN, nonce=b"\x02" * 16, label="window with the off bit")
d2 = build_demand(off_note, k, user_coin(), COINS, ucs, uspk)
assert send(d2).ok
mine()
ok(send(build_default(off_note, ukey, (d2.txid, 0, MARKER_MIN), uspk, sequence=SEQ_FINAL)),
   "a note whose window has the 'off' bit set: the marker comes back in the very next block")
mine()
for bad_note, demand in ((long_note, d), (off_note, d2)):
    why = check_demand(bad_note, sign_note(KEEPER, bad_note), demand)
    assert why and "window" in why, why
say("       So a window outside 1 to 65,535 is refused: by the keeper (K11), the wallet (U1) and the watcher.")
learned.append("Bitcoin enforces only 16 bits of a wait: a note that said 65,542 blocks was taken back after 6.")

# ------------------------------------------------------------------ 9
head("9. A demand in a miner's own coinbase transaction")
n, sig, u, k, _ = fresh_note()
kc = keeper_coin()
cb = mine_with_coinbase([TxOut(MARKER_MIN, p2wsh(marker_script(n))), tag_output(k)])
bulletin[cb.txid] = (n, sig)
marker = (cb.txid, 0, MARKER_MIN)
say("  [ok] a miner mines a block whose coinbase holds a marker and a tag for a live note")
plan = K.plan_answer(n.hash(), k, chain, cb)
assert plan[0] == "ignore" and "coinbase" in plan[1], plan
say("  [--] the keeper's books now say ignore. What follows is a keeper that tries all the same,")
say("       to show what the node says to it.")
answer = answer_with_payment(n, KEEPER, marker, kc, kcs, kspk)
no(send(answer), "the keeper answers at once, by paying", "premature-spend-of-coinbase")
mine(WINDOW - 1)
no(send(answer), f"the keeper tries again when the window of {WINDOW} blocks is over", "premature-spend-of-coinbase")
with coinbase_rule_off():
    assert verdict(cb.txid) == OVERDUE
say("       By the rules as they were, the watcher called this OVERDUE: the keeper silent for the whole window.")
say("       It was never able to speak. Nobody can spend a coinbase output for 100 blocks.")
mine(100 - WINDOW - 1)
take = build_default(n, u, marker, uspk)
no(send(answer), "one block before the 100 are up: the keeper's answer", "premature-spend-of-coinbase")
no(send(take), "and the user's take-back", "premature-spend-of-coinbase")
mine(1)
ok(send(answer), "100 blocks after the coinbase the keeper's answer is accepted at last")
with fee(900):
    take = build_default(n, u, marker, uspk)
ok(send(take), "and so is the user's take-back, for the same block: it pays 900 sats and outbids the answer")
mine()
assert height_of(take.txid) - height_of(cb.txid) == 100
with coinbase_rule_off():
    assert verdict(cb.txid) == DEFAULT
    old_rules = verify_default_proof(build_default_proof(chain, n, sig, cb.txid), chain.merkle_root)
    assert old_rules[0] and old_rules[1].startswith(DEFAULT)
assert verdict(cb.txid) == INVALID
good, why = verify_default_proof(build_default_proof(chain, n, sig, cb.txid), chain.merkle_root)
assert not good and "coinbase" in why
say("       By the rules as they were: DEFAULT, with a proof file that checked. The keeper never had a block")
say("       of its own. Now a coinbase is not a demand: no verdict, no proof, and the keeper may ignore it.")
learned.append("A miner could post a demand in its own coinbase. The keeper cannot spend that marker for 100 blocks, "
               "so with a window of 100 or less it never had a block of its own. A coinbase is no longer a demand.")

# ------------------------------------------------------------------ 10
head("10. A row of the keeper's own transactions, and one block")
say("       The keeper's software pays with the change of its last payment, and cuts a small coin for an answer")
say("       whose marker is small. The chain model once took a block for each. What does a node do?")
ukey = Key("nt-row-user" + RUN)
k, s = sha256(b"nt-row-activate" + RUN.encode()), sha256(b"nt-row-release" + RUN.encode())
small = Note(keeper=KEEPER.pub, user=ukey.pub, amount=AMOUNT, activate=sha256(k), release=sha256(s), window=WINDOW,
             marker_min=500, nonce=b"\x03" * 16, label="a marker of 500 sats")
small_sig = sign_note(KEEPER, small)
d = build_demand(small, k, user_coin(), COINS, ucs, uspk, marker_value=500)
assert check_demand(small, small_sig, d) is None and send(d).ok
mine()
bulletin[d.txid] = (small, small_sig)
paid = [fresh_note()[0] for _ in range(3)]
coin, other = keeper_coin(), user_coin(50_000)
row = []
for n in paid:
    pay = pay_note(n, coin, KEEPER, kcs, kspk)
    ok(send(pay), "a payment of the keeper's" if not row else "another, which spends the change of the one before")
    row.append(pay)
    coin = (pay.txid, 1, pay.vout[1].value)
cut = pay_plain([(kspk, 430)], coin, KEEPER, kcs, kspk)
ok(send(cut), "a small coin of 430 sats, cut off the last change")
answer = answer_with_secret(small, KEEPER, (d.txid, 0, 500), s, kspk, (cut.txid, 0, 430), kcs)
ok(send(answer), "an answer to a demand with a marker of 500 sats, which spends that small coin")
row += [cut, answer]
assert {tx.txid for tx in row} <= mempool(), "none of the five is in a block yet"
mine()
heights = {height_of(tx.txid) for tx in row}
assert len(heights) == 1 and verdict(d.txid) == SETTLED
say(f"       One block took all five. Watcher: {SETTLED}. Now that block is reorganised away.")
rpc("invalidateblock", rpc("getblockhash", heights.pop()))
assert {tx.txid for tx in row} <= mempool(), "the node puts all five back in its mempool"
assert send(plain(other, COINS, ucs, [TxOut(other[2] - 600, uspk)])).ok  # so the next block is not the one thrown away
mine()
assert len({height_of(tx.txid) for tx in row}) == 1 and verdict(d.txid) == SETTLED
say("  [ok] the node put all five back in its mempool, and the next block took them again")

coin = keeper_coin()
ROW, res = 0, None
while ROW < 1000:
    link = plain(coin, KEEPER, kcs, [TxOut(coin[2] - 300, kspk)])
    res = send(link)
    if not res.ok:
        break
    ROW += 1
    coin = (link.txid, 0, link.vout[0].value)
why = "; ".join(res.reasons)
assert not res.ok and ("too-large-cluster" in why or "too-long-mempool-chain" in why), why
counts["ok"] += ROW
counts["no"] += 1
say(f"  [ok] {ROW} transactions of the keeper's in a row, each spending the output of the one before, none in a block")
say("  [no] one more")
say(f"         rejected: {why.split(', input ')[0]}")
mine()
assert height_of(coin[0]) == chain.height
say(f"       One block took the {ROW}. What is refused has to wait for it.")
learned.append("A node takes a row of the keeper's own transactions into one block, a small coin and the answer that "
               "spends it among them, and takes them back after a reorg. The chain model once took a block for each. "
               f"The node took a row of {ROW} that were in no block yet and refused one more.")

# ------------------------------------------------------------------ 11
head("11. One payment for many notes, and the node's fee floor")
say("       The keeper's software pays every note that is due with one transaction. Asked of the node, and not sent:")
coin, spks = keeper_coin(10_000_000), [p2wsh(single_key_script(Key(f"nt-many-{i}{RUN}").pub)) for i in range(256)]


def payment_for(notes):
    return pay_plain([(spk, 1_000) for spk in spks[:notes]], coin, KEEPER, kcs, kspk)


def asked(tx):
    """What the node says to this transaction, which is not handed over."""
    said = rpc("testmempoolaccept", [tx.ser().hex()])[0]
    return Result(said["allowed"], [] if said["allowed"] else [f"node: {said['reject-reason']}"])


grows, receipts.NOTE_FEE = receipts.NOTE_FEE, 0  # as it was: one fee, however many notes
flat = {notes: payment_for(notes) for notes in range(1, 257)}
receipts.NOTE_FEE = grows
MOST = max(notes for notes, tx in flat.items() if asked(tx).ok)
assert all(asked(tx).ok == (notes <= MOST) for notes, tx in flat.items()), "there is one line, and it is at MOST"
OLD_FLOOR = max(notes for notes, tx in flat.items() if receipts.FEE >= tx.vsize)
ok(asked(flat[MOST]), f"a payment that pays {receipts.FEE} sats and {MOST} notes: {flat[MOST].vsize:,} vbytes")
no(asked(flat[MOST + 1]), "the same fee, and one note more", "min relay fee not met")
all_256 = payment_for(256)
ok(asked(all_256), f"a payment for 256 notes that pays for its size: {receipts.payment_fee(256, 1):,} sats for {all_256.vsize:,} vbytes")
say(f"       At 1 sat per vbyte, the floor that was the default before version 29.1, the flat fee would do for {OLD_FLOOR} notes.")
learned.append(f"A payment of {receipts.FEE} sats for any number of notes is refused from {MOST + 1} notes on, and at 1 sat per vbyte from "
               f"{OLD_FLOOR + 1} on. The keeper's software paid like that until it was run on a node.")

# ------------------------------------------------------------------ 12
head("12. One demand for many people (a proposal, docs/GROUP_DEMAND.md)")
say("       The judge is the one in group_demand.py. No watcher, wallet or keeper's software knows such a demand.")
poster = Key("nt-poster" + RUN)


def group_of(held, junk=0):
    """A list with these notes and some entries that open nothing, its coin and its demand, handed over together and in one block."""
    filler = [sha256(b"nt-junk %d" % i + RUN.encode()) + bytes(8) for i in range(junk)]
    money = user_coin(1_000_000)
    g = Group(KEEPER, poster, chain.height + WINDOW, [entry(n, k) for n, _sig, _u, k, _s in held] + filler, marker_for(len(held) + junk, MARKER_MIN))
    made_coin = g.coin(money, COINS, ucs, uspk, fee=2_000)
    d = g.demand(made_coin)
    ok(send(made_coin), f"the poster makes a coin whose script is a list of {len(held) + junk}")
    ok(send(d), f"the demand spends it: the list is in the witness, there is no data output, and it has {d.vsize:,} vbytes")
    mine()
    assert height_of(made_coin.txid) == height_of(d.txid)
    return g, d


def group_verdicts(held, d):
    return [judge(n, sig, True, d, chain)[0] for n, sig, _u, _k, _s in held]


def files_show(held, d):
    """For each note: does one file show a default, checked against the node's own block headers and nothing else?"""
    return [check_file(make_file(n, sig, True, d, chain), chain.merkle_root)[0] for n, sig, _u, _k, _s in held]


three, kc = [fresh_note() for _ in range(3)], keeper_coin()
g, d = group_of(three, MOST_PEOPLE - 3)
assert group_verdicts(three, d) == [OPEN] * 3
marker = (d.txid, 0, g.marker)
ok(asked(g.answer(marker, evidence([sha256(b"%d" % i) for i in range(MOST_PEOPLE)]), kspk, 12_000)), f"the keeper could answer with {MOST_PEOPLE} secrets")
paid = pay_plain([(n.pay_spk(), n.amount) for n, _sig, _u, _k, _s in three[:2]], kc, KEEPER, kcs, kspk)
ok(send(paid), "it pays two of the notes with one transaction")
mine()
two = {entry(n, k) for n, _sig, _u, k, _s in three[:2]}
where = Place(paid.txid, *chain.merkle_branch(paid.txid)[:2])
first = g.answer(marker, evidence([0 if e in two else None for e in g.listed.entries], (where,)), kspk, 2_000, rest=REST)
ok(send(first), f"it points at that for both, and leaves a new marker for the third: {first.vsize:,} vbytes")
mine()
assert group_verdicts(three, d) == [PAID_EARLIER, PAID_EARLIER, OPEN]
take = g.take((first.txid, 0, REST), uspk, 200)
no(asked(take), "somebody takes the new marker before the deadline", "non-final")
mine(g.listed.deadline - 1 - chain.height)
no(asked(take), "the same for the block of the deadline, which is still the keeper's", "non-final")
mine()
assert group_verdicts(three, d) == [PAID_EARLIER, PAID_EARLIER, OVERDUE]
ok(send(take), "the same for the first block after it, with no signature")
mine()
assert height_of(take.txid) == g.listed.deadline + 1 and group_verdicts(three, d) == [PAID_EARLIER, PAID_EARLIER, DEFAULT]
assert files_show(three, d) == [False, False, True]
say("       One file shows the default on the third note, checked against the node's own block headers.")
one = [fresh_note()]
g, d = group_of(one)
nothing = Place(sha256(b"paid nothing" + RUN.encode()).hex(), chain.height, 1)
lie = g.answer((d.txid, 0, g.marker), evidence([0], (nothing,)), kspk, 600)
ok(send(lie), "a keeper answers with a pointer at a payment that does not exist")
mine()
assert group_verdicts(one, d) == [BAD_ANSWER] and files_show(one, d) == [True]
say("       One file shows that as well: the pointer names a block and a place there, and something else stands at it.")
learned.append(f"A node passes on one demand for {MOST_PEOPLE} people with the list in its witness, an answer in two steps, and the take-back that needs "
               "no signature, and none before its time. Its block headers are enough to refute a pointer at a payment that does not exist. It is a "
               "proposal: no keeper's software answers such a demand.")

# ------------------------------------------------------------------ 13
head("13. One payment from many coins (hole 43)")
say("       A keeper may hold its money in many small coins. Asked of the node, and not sent:")
many = []  # 1,600 coins of 2,000 sats, made by two transactions
for _ in range(2):
    fan = pay_plain([(kspk, 2_000)] * 800, keeper_coin(5_000_000), KEEPER, kcs, kspk)
    assert send(fan).ok
    mine()
    many += [(fan.txid, i, 2_000) for i in range(800)]


def payment_from(coins, notes=1):
    return pay_plain([(spk, 1_000) for spk in spks[:notes]], many[0], KEEPER, kcs, kspk, more=tuple(many[1:coins]))


taken, refused = MOST_COINS, len(many)
while refused - taken > 1:
    middle = (taken + refused) // 2
    taken, refused = (middle, refused) if asked(payment_from(middle)).ok else (taken, middle)
ok(asked(payment_from(taken)), f"a payment of one note that spends {taken:,} coins")
no(asked(payment_from(refused)), "the same with one coin more", "tx-size")
largest = payment_from(MOST_COINS, notes=256)
ok(send(largest), f"the largest payment the keeper's software makes, 256 notes from {MOST_COINS:,} coins: {largest.vsize:,} vbytes")
after_it = pay_plain([(spks[0], 1_000)], (largest.txid, 256, largest.vout[256].value), KEEPER, kcs, kspk, more=tuple(many[MOST_COINS:]))
no(asked(after_it), f"another that spends its change, of {after_it.vsize:,} vbytes, before a block", "too-large-cluster")
mine()
ok(send(after_it), "the same after a block")
mine()
learned.append(f"A payment that spends more than {taken:,} coins is refused as too large, at every block. The keeper's software spends "
               f"{MOST_COINS:,} at most: with 256 notes in it as well that is {largest.vsize:,} vbytes. It had no such limit until somebody asked.")

# ------------------------------------------------------------------ summary
head("WHAT THE NODE SHOWED")
for line in learned:
    say(f"  - {line}")
head("SUMMARY")
say(f"  node {NODE['subversion']}")
say(f"  {counts['ok']} transactions accepted by the node, {counts['no']} rejected for the expected reason")
say(f"  pin: no fee bump under {PIN_FLOOR} sats was accepted, where 5060 would have done, on a note of {AMOUNT} sats")
say("  Every check passed.")

"""An honest keeper pays a note in a big batch (SPEC 6.3 'alone or batched'), output number 300.
A pointer can name outputs 0..255 only. A later demand can then not be answered with a pointer."""
from _common import *
e = Env(); user = Key("alice")
n, sig, k = e.deposit(user, 100_000, sha256(b"R1"))
# honest batched payout: 400 outputs, the note's address lands at vout 300
src = e.kcoin(5_000_000)
others = [TxOut(1000, p2wsh(single_key_script(Key(f"x{i}").pub))) for i in range(300)]
outs = others + [TxOut(100_000, n.pay_spk())] + others[:99]
tx = Tx(vin=[TxIn(src[0], src[1])], vout=outs + [TxOut(src[2] - sum(o.value for o in outs) - FEE, p2wsh(e.kcs))])
tx.vin[0].witness = [sign_input(KEEPER_KEY, tx, 0, e.kcs, src[2]), e.kcs]
assert e.chain.submit(tx).ok
e.K.begin_on_chain_payout(n.hash()); e.K.record_on_chain_payment(n.hash(), tx.txid, 300)
# user (already paid) posts a demand anyway
d = e.demand(n, sig, k)
plan = e.K.plan_answer(n.hash(), k, e.chain)
print("plan:", plan)
try:
    answer_with_ref(n, KEEPER_KEY, (d.txid, 0, MARKER_MIN), plan[1], plan[2], p2wsh(e.kcs))
except Exception as ex:
    print("cannot build pointer answer:", type(ex).__name__, ex)
# only honest-looking options left: pay again, or be in default
ans = answer_with_payment(n, KEEPER_KEY, (d.txid, 0, MARKER_MIN), e.kcoin(), e.kcs, p2wsh(e.kcs))
assert e.chain.submit(ans).ok
print("second payment accepted; verdict:", e.verdict(d)["outcome"])
print("total sats paid to the note's address:", sum(v for _,_,v,_ in e.chain.outputs_to(n.pay_spk())))

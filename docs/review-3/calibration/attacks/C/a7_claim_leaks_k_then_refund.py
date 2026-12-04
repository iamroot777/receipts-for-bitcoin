"""SPEC 6.1: 'Collecting and waking the note are one event.' On the chain they are not: the keeper's claim
shows k in the witness as soon as it is broadcast. If the user's refund wins instead (RBF / pinning / the
claim sent late), the note is live and the user also has the money back.
RUN: the data flow on the chain model (claim built but not mined, refund mined, demand valid, keeper must pay).
ARGUED, NOT RUN: that a real mempool lets the refund win the race (needs a node)."""
from _common import *
e = Env(); user = Key("alice"); WAIT = 12
n, sig = e.K.new_deposit(user.pub, 100_000, sha256(b"Rdep"), "dep")
h = n.activate; hs = htlc_script(h, KEEPER_KEY.pub, user.pub, WAIT)
ucoin = Key("ucoin"); ucs = single_key_script(ucoin.pub)
src = e.chain.faucet(p2wsh(ucs), 200_000)
fund = Tx(vin=[TxIn(src[0], src[1])], vout=[TxOut(100_000, p2wsh(hs)), TxOut(200_000 - 100_000 - FEE, p2wsh(ucs))])
fund.vin[0].witness = [sign_input(ucoin, fund, 0, ucs, 200_000), ucs]
assert e.chain.submit(fund).ok
k = e.K.deposit_secret(n.hash())
claim = htlc_claim(hs, KEEPER_KEY, (fund.txid, 0, 100_000), k, p2wsh(e.kcs))   # broadcast, NOT mined
leaked = claim.vin[0].witness[1]            # anyone watching the mempool reads it
print("k visible in unconfirmed claim:", sha256(leaked) == h)
e.chain.mine(WAIT)
refund = htlc_refund(hs, user, (fund.txid, 0, 100_000), WAIT, p2wsh(ucs))
print("refund to user:", e.chain.submit(refund))
d = e.demand(n, sig, leaked)
print("demand valid:", check_demand(n, sig, d) is None)
print("keeper plan:", e.K.plan_answer(n.hash(), leaked, e.chain)[0], "| keeper received nothing")
e.chain.mine(WINDOW)
take = build_default(n, user, (d.txid, 0, MARKER_MIN), p2wsh(ucs)); assert e.chain.submit(take).ok
print("if keeper is slow:", verify_default_proof(build_default_proof(e.chain, n, sig, d.txid), e.chain.merkle_root))

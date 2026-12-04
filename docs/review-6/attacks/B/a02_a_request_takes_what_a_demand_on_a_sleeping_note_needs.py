"""Rule D12: a request leaves nothing for a demand, in a block, on a note that the books still have asleep.

`_may_need` reckons a payment only for a note that is live, reissued or paying. A note is asleep in the books until
its activation secret reaches them, and for two kinds of note the demand itself is what brings it:
  - a note made from another: its tag is the old note's release secret, which the user need not have told the keeper;
  - a deposit that was paid since the keeper last looked.
`withdraw_on_chain` and `withdraw` read the new blocks and see the demand, know that a watcher counts it, and reckon 0 sats.
The request is granted and takes the money. The demand was in a block before the request came, and the keeper held enough.
"""
from common import *


def scene(kind):
    W = World(window=20, coins=1)  # one coin of 1,000,000
    b, b_sig, b_key, b_s, b_k = W.live_note(700_000)
    if kind == "live":  # the control: the note is awake in the books when its demand is mined. The rule works
        a, a_sig, a_key, a_s, tag = W.live_note(400_000)
    elif kind == "made from another note":
        old, o_sig, a_key, o_s, o_k = W.live_note(400_000)
        specs = [{"user": a_key.pub, "amount": 400_000, "release": sha256(b"the new release" + a_key.pub)}]
        [(a, a_sig)] = W.D.reissue(old.hash(), specs, signed(a_key, "reissue", old, spec_details(specs)))
        tag = o_s  # the old note's release secret wakes the new note, and ends the old one. Only the demand will show it
    W.blocks(5)
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
    W.tick()
    if kind == "a deposit paid since the last look":
        a_key, a_s = W.user("user"), sha256(b"release of a")
        a, a_sig, inv = W.D.deposit(a_key.pub, 400_000, sha256(a_s), "a")
        p = W.net.node("a wallet").pay(inv)  # the keeper's node has the money, and the payer the secret
        assert p.state == SUCCEEDED
        tag = p.secret
    d = W.demand(a, a_sig, tag, coin=coin)  # mined. A watcher counts it: OPEN
    state, verdict = W.K.recs[a.hash()].state, W.verdict(d)
    try:  # the other user's request reaches the keeper before its next look
        W.D.withdraw_on_chain(b.hash(), signed(b_key, "withdraw on chain", b, []))
        said = "granted"
    except Refused as why:
        said = "refused: " + str(why)[-11:]
    print(f"  {kind}: the demand reads {verdict}, the note is {state!r} in the books; the request for 700,000 is {said}")
    W.tick()
    while W.chain.spender(d.txid, 0) is None:
        W.chain.mine(1)
        W.take_back(a, a_key, d)  # the user tries at every block
        W.tick()
        if W.chain.height > W.chain.get_tx(d.txid)[1] + 30:
            break
    short = [l for l in W.D.log if "could not pay a demand" in l][:1]
    print(f"     in the end: {W.verdict(d)}; paid on the chain: a {W.paid_to(a)}, b {W.paid_to(b)}; audit {W.K.audit()}; {short}")
    got = W.verdict(d)
    W.close()
    return got


print(__doc__.split("\n")[0])
assert scene("live") == PAID_EARLIER
assert scene("made from another note") == DEFAULT
assert scene("a deposit paid since the last look") == DEFAULT

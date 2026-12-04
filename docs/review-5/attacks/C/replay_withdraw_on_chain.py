"""Class 1 (griefing, no loss of funds). A signed 'withdraw on chain' request covers only the note hash (driver.withdraw_on_chain
signs verb, note hash and []), has no nonce, and begin_on_chain_payout accepts a REISSUED note. So a signature that was sent once and
refused (here: the keeper had no buried coin that day), or leaked, can be replayed by a stranger after the owner has turned the note into
new ones. The keeper pays the old note on the chain, K8 voids every note made from it, including Alice's pay note for Bob."""
from common import *
W = World()
a, a_sig, a_key, a_s, a_k = W.live_note(amount=100_000)
old_sig = a_key.sign_msg(request_message("withdraw on chain", a.hash(), []))      # Alice asks, the keeper cannot pay yet: refused
saved = W.D.coins.coins; W.D.coins.coins = []                                   # no coin buried deep enough, today
try: W.D.withdraw_on_chain(a.hash(), old_sig)
except Refused as e: print("first request refused:", str(e)[:60])
W.D.coins.coins = saved
print("note after the refusal:", W.K.recs[a.hash()].state)
# Alice changes her mind: she turns the note into a pay note for Bob (an outside payee) and her change.
bob_S = sha256(b"S"); 
specs = [{"user": a_key.pub, "amount": 60_000, "release": sha256(b"r1"), "payout": sha256(bob_S), "label": "pays bob"},
         {"user": a_key.pub, "amount": 40_000, "release": sha256(b"r2"), "label": "change"}]
(p, p_sig), (c, c_sig) = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
print("after reissue:", W.K.recs[a.hash()].state)
W.D.withdraw_on_chain(a.hash(), old_sig)                                         # a stranger replays the old signature
print("after the replay: old note", W.K.recs[a.hash()].state, "| paid to the old note's address:",
      sum(v for _t, _o, v, _h in W.chain.outputs_to(a.pay_spk())))
W.D.tell(a_s)                                                                   # Alice, not knowing, opens her old secret
print("pay note:", W.K.recs[p.hash()].state, "change:", W.K.recs[c.hash()].state)
d = W.demand(p, p_sig, a_s); W.blocks(2)
print("Alice's demand on the pay note reads:", W.verdict(d), "-> no payment ever reaches Bob; Alice got the 100,000 on the chain instead")

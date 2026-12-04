"""lockout.py: one user keeps every other user's requests refused, for as long as it likes, at no cost on the model.

Section 4 of the proposal: no Lightning payment starts, and no note is paid on the chain on request, unless what
the keeper can spend still covers every note with a Lightning payment under way. So a user whose notes add up to
about what the keeper holds on the chain can hold Lightning payments to its own node (rule D5 lets each stay
locked `longest_wait` blocks), and, the moment one is about to run out, cancel it and ask again with the same
signed request. Its money never leaves the keeper. A keeper that holds most of its value in channels, as a
Lightning custodian does, holds little on the chain, so "about what the keeper holds on the chain" is small.

Window 30 blocks, so a payment may stay locked 18. The keeper holds one coin of 1,000,000 sats. The attacker holds note M of 900,000; an honest user holds note H of
200,000. Every block the honest user asks for H over Lightning and on the chain. Then, to bound the finding, the
honest user demands H, and the demand is answered in time: the attacker can stall requests, not demands.
"""
import sys

from proposal import today_world, world

# --today: the same moves against today's driver (rule D12), for the column "Today"
W, g = (today_world if "--today" in sys.argv else world)(window=30, coins=1)  # proposal: longest wait 30 - 3 - 9 = 18
print("driver:", type(W.D).__name__, "| longest wait:", W.D.longest_wait)
R = W.D.reorg_depth
m, m_sig, m_key, _s, _k = W.live_note(900_000)
h, h_sig, h_key, _s, h_k = W.live_note(200_000)
own = W.net.node("the attacker's own node", own_software=True)
inv_m = own.invoice(m.amount, payment_hash=m.release, final_wait=W.D.longest_wait)
ask_m = g["signed"](m_key, "withdraw", m, g["invoice_details"](inv_m))
honest = W.net.node("an honest wallet")
inv_h = honest.invoice(h.amount, secret=_s, final_wait=W.D.longest_wait)  # _s is h's release secret
ask_h = g["signed"](h_key, "withdraw", h, g["invoice_details"](inv_h))
ask_h_chain = g["signed"](h_key, "withdraw on chain", h, [])
W.D.withdraw(m.hash(), inv_m, ask_m)
start, refused, restarts = W.chain.height, {"lightning": 0, "chain": 0}, 0
for _ in range(60):
    for how, call in (("lightning", lambda: W.D.withdraw(h.hash(), inv_h, ask_h)),
                      ("chain", lambda: W.D.withdraw_on_chain(h.hash(), ask_h_chain))):
        try:
            call()
            print("the honest request was taken:", how)
        except g["Refused"]:
            refused[how] += 1
    p = own.held(m.release)
    if p and W.chain.height + 1 >= p[0].expiry:  # one block before it runs out: cancel, and ask again at once
        own.cancel(m.release)
        try:
            W.D.withdraw(m.hash(), inv_m, ask_m)
            restarts += 1
        except g["Refused"]:
            pass  # today's driver frees the coin only when it next looks: ask again right after the block
    W.blocks(1)
    if W.K.recs[m.hash()].state == "live":
        W.D.withdraw(m.hash(), inv_m, ask_m)  # first after the block, before anybody else asks
        restarts += 1
print(f"over {W.chain.height - start} blocks: the honest user's request over Lightning refused {refused['lightning']} "
      f"times, on the chain {refused['chain']} times; the attacker restarted its payment {restarts} times; "
      f"H is {W.K.recs[h.hash()].state}; nothing left the keeper for M: {W.paid_to(m) == 0 and m.release not in W.K.secrets}")
# The way out: a demand. The attacker's next restart is refused, and H is paid once M's held payment runs out.
d = W.demand(h, h_sig, h_k)
dh = W.chain.get_tx(d.txid)[1]
W.tick()
blocked = 0
while W.chain.spender(d.txid, 0) is None and W.chain.height < dh + h.window + 1:
    p = own.held(m.release)
    if p and W.chain.height + 1 >= p[0].expiry:
        own.cancel(m.release)
        try:
            W.D.withdraw(m.hash(), inv_m, ask_m)
        except g["Refused"]:
            blocked += 1
    W.blocks(1)
W.blocks(R + 2)
print(f"then H's demand in block {dh}: verdict {W.verdict(d)}; the attacker's restarts refused while it ran: {blocked}; "
      f"audit: {W.K.audit()}")
W.close()

"""h02: does the judge read "which branch of the marker's script ran" exactly as Bitcoin does? It held.

SPEC 7.3: the second branch ran if the chooser on the witness is empty, all zeros, or "minus zero". Nodes pass on
only the plain forms; a block may hold the others. proto/tests.py tries ten forms on made-up spends and one on the
chain. Here every chooser of up to three bytes drawn from 00, 01, 80, 81, and a few long ones, is tried for real:

  for each chooser, a fresh demand on the chain model (scripts run by Bitcoin Core's interpreter);
  the keeper's spend with that chooser is sent first; if the chain refuses it, the window passes and the user's
  take-back with the same chooser is sent.

Exactly one of the two must be accepted, and the judge must name the hand that Bitcoin let through:
DEFAULT (BAD ANSWER) when the keeper's key took the marker, DEFAULT when the user's key did.
"""
from itertools import product

from _world import Key, p2wsh, sha256, single_key_script
from chain import Chain
from receipts import BAD_ANSWER, DEFAULT, Note, answer_with_nothing, build_default, build_demand, judge_spend

chain = Chain()
keeper, user, coins = Key("h02-keeper"), Key("h02-user"), Key("h02-coins")
cs = single_key_script(coins.pub)
WINDOW = 2
choosers = [bytes(c) for size in range(4) for c in product((0x00, 0x01, 0x80, 0x81), repeat=size)]
choosers += [bytes(40), bytes(39) + b"\x80", bytes(39) + b"\x01", b"\x80" + bytes(39), bytes(520), bytes(519) + b"\x80"]
wrong, keeper_took, user_took = [], 0, 0
for i, chooser in enumerate(choosers):
    k = sha256(b"h02-%d" % i)
    n = Note(keeper=keeper.pub, user=user.pub, amount=50_000, activate=sha256(k), release=sha256(b"r" + k), window=WINDOW,
             marker_min=1500, nonce=i.to_bytes(16, "big"))
    d = build_demand(n, k, chain.faucet(p2wsh(cs), 100_000), coins, cs, p2wsh(cs))
    assert chain.submit(d).ok
    marker = (d.txid, 0, 1500)
    as_keeper = answer_with_nothing(n, keeper, marker, p2wsh(cs))
    as_keeper.vin[0].witness[1] = chooser
    chain.mine(WINDOW - 1)
    as_user = build_default(n, user, marker, p2wsh(cs))
    as_user.vin[0].witness[1] = chooser
    k_ok = chain.submit(as_keeper).ok
    u_ok = False if k_ok else chain.submit(as_user).ok
    spend = chain.spender(d.txid, 0)
    verdict = judge_spend(n, spend[0], spend[1], None)[0] if spend else None
    keeper_took, user_took = keeper_took + k_ok, user_took + u_ok
    if (k_ok, u_ok, verdict) not in ((True, False, BAD_ANSWER), (False, True, DEFAULT)):
        wrong.append((chooser.hex()[:16], len(chooser), k_ok, u_ok, verdict))
print(f"  {'HELD ' if not wrong else 'BROKE'} the judge names the branch Bitcoin ran, for every chooser tried: {len(choosers)} choosers; "
      f"keeper's key let through {keeper_took} times, user's key {user_took} times; judged wrongly: {wrong}")
print(f"\n{0 if wrong else 1} of 1 held")

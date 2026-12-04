"""h_script_held.py: things tried against the marker's script that did not work, each shown to Bitcoin Core's interpreter.

The worry: a Merkle branch does not cover the witness, and the witness says which of the three paths a spend took. If
somebody could give the keeper's own answer another witness, the same transaction, with its evidence in it, would read
as a take-back: a default on every note in the list.
"""
import copy

import gjudge  # noqa: F401
from btc import Key, p2wsh, sha256, sign_input, single_key_script
from chain import Chain
from group_demand import Group, evidence_for_each
from receipts import FALSE, TRUE

WINDOW, GRACE = 6, 4
chain = Chain()
keeper, purse, poster, stranger = Key("h-keeper"), Key("h-purse"), Key("h-poster"), Key("h-stranger")
coins, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))
notes = [(sha256(b"h act %d" % i), sha256(b"h note %d" % i)) for i in range(3)]
shown = evidence_for_each([sha256(b"h rel %d" % i) for i in range(3)])
held = []


def posted(poster_key):
    g = Group(keeper, poster_key, WINDOW, GRACE, notes, 3_000)
    d = g.demand(chain.faucet(spk, 100_000), purse, coins, spk, 600)
    assert chain.submit(d).ok
    return g, d


def tried(tx, witness, what, want=False):
    t = copy.deepcopy(tx)
    t.vin[0].witness = witness
    ok = chain.submit(t).ok
    assert ok == want, what
    held.append(what)
    print(f"  [{'taken' if ok else 'refused'}] {what}")
    return t


g, d = posted(poster)
answer = g.answer(d, shown, spk, 600)
sig = answer.vin[0].witness[0]
at = chain.height
chain.mine(WINDOW + GRACE)  # both waits are over
print("the keeper's answer, which states no wait (sequence 0xfffffffe), with another witness:")
tried(answer, [FALSE, FALSE, g.script], "the keeper's answer, sent along the path that needs no signature")
tried(answer, [sig, TRUE, FALSE, g.script], "the keeper's answer with its signature, sent along the poster's path")
tried(answer, [sign_input(stranger, answer, 0, g.script, g.marker), TRUE, g.script], "a stranger's signature on the keeper's path")
tried(answer, [b"\x07", sig, TRUE, g.script], "the keeper's answer with one more thing on the stack")
chain.rewind(at)

print("the poster's key is the keeper's key, so that one signature fits two paths:")
g2, d2 = posted(keeper)
answer2 = g2.answer(d2, shown, spk, 600)
sig2 = answer2.vin[0].witness[0]
at = chain.height
chain.mine(WINDOW + GRACE)
tried(answer2, [sig2, TRUE, FALSE, g2.script], "the keeper's answer, its own signature moved to the poster's path")
chain.rewind(at)
waiting = copy.deepcopy(answer2)
waiting.vin[0].sequence = WINDOW  # an answer that states a wait, which no rule forbids and the keeper's software never makes
waiting.vin[0].witness = [sign_input(keeper, waiting, 0, g2.script, g2.marker), TRUE, g2.script]
chain.mine(WINDOW - 1)
tried(waiting, [waiting.vin[0].witness[0], TRUE, FALSE, g2.script],
      "the same once the answer states a wait of the window: taken, and it reads as a take-back", want=True)

print("\nHeld, as long as the keeper's answer states no wait. Worth a rule: a spend that states a wait is never an answer.")
print(f"{chain.engine.checks} inputs were checked by Bitcoin Core's script interpreter.")

"""found_under_proposal.py: the scripts in docs/payout-review/found/, run against attacks/proposal.py.

Each script is read as text and run with the proposed driver in its World. Two changes only: the windows are
raised to the smallest the proposal runs with that keeps the script's own assertion about the longest wait
(12 -> 13, and 10 -> 14 so that the longest wait is still 2), and `from world import *` gives the proposal's world.
Where a script assumes today's order of events, the line is
changed so that it runs, and the change is listed below. The scripts are not changed on disk.
"""
import os

from proposal import PROTO, Proposed

FOUND = os.path.join(os.path.dirname(PROTO), "docs", "payout-review", "found")
with open(os.path.join(PROTO, "driver_tests.py"), encoding="utf-8") as f:
    head = f.read().split("# ------------------------------------------------------------------ the rules of the driver")[0]

for name, swaps in (("a_request_sent_twice.py", [("World(window=12)", "World(window=13, answer_margin=3)")]),
                    ("a_coin_freed_one_look_early.py", [("World(window=10, coins=2)",
                                                         "World(window=14, coins=2, answer_margin=3)"),
                                                        # Y is paid at once under the proposal: no "could not" line
                                                        ('[line for line in W.D.log if "could not" in line][-1]',
                                                         '([line for line in W.D.log if "could not" in line] or W.D.log)[-1]')]),
                    ("reorgs_that_keep_an_answer_out.py", [("World(window=12)", "World(window=13, answer_margin=3)"),
                                                           # the answer comes R + 1 blocks after the payment now
                                                           ("    a = W.chain.spender(demand.txid, 0)[2]",
                                                            "    while W.chain.spender(demand.txid, 0) is None:\n"
                                                            "        W.blocks(1)\n"
                                                            "    a = W.chain.spender(demand.txid, 0)[2]")])):
    with open(os.path.join(FOUND, name), encoding="utf-8") as f:
        text = f.read()
    for old, new in swaps:
        assert text.count(old) == 1, (name, old)
        text = text.replace(old, new)
    assert text.count("from world import *") == 1
    text = text.replace("from world import *", "")
    g = {"__name__": "found"}
    exec(compile(head, "the head of driver_tests.py", "exec"), g)
    g["Driver"] = Proposed
    print(f"=== {name}, under the proposal")
    try:
        exec(compile(text, name, "exec"), g)
    except Exception as e:
        print("   the script stopped:", type(e).__name__, e)

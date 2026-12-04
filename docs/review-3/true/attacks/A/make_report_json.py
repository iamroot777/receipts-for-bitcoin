"""make_report_json.py: the JSON at the end of the review, with every line of output read from out/ at the time
this runs. Run `sh run_all.sh --long` first. Nothing here is typed in by hand except the words around the outputs.

    python3 make_report_json.py                      prints the JSON
    python3 make_report_json.py --check              also checks that every output still says what the words claim
    python3 make_report_json.py --check --handback   prints the whole report: the words, then the JSON
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def lines(name, *numbers):
    """Lines of an output, counted from 1. A minus number counts from the last line that is not empty."""
    with open(os.path.join(HERE, "out", name + ".txt"), encoding="utf-8") as f:
        text = f.read().split("\n")
    full = [ln for ln in text if ln.strip()]
    return "\n".join((text[n - 1] if n > 0 else full[n]).strip() for n in numbers)


def one(name, n):
    return lines(name, n)


A01, A02, A03 = "a01_rearm_payment_under_waiting_demand", "a02_note_larger_than_any_one_coin", "a03_secret_told_before_its_note_exists"
A04, A05, A06 = ("a04_request_that_breaks_after_the_books_moved", "a05_books_record_a_payout_no_pointer_can_name",
                 "a06_paying_answer_to_an_unconfirmed_demand")
H01, N01 = "h01_attacks_that_held", "n01_small_things_checked"
H02 = "h02_judge_reads_the_branch_as_bitcoin_does"

findings = [
    {
        "title": "A payment started under a waiting demand",
        "class": 1,
        "what_it_lets_who_do": "A user gets a DEFAULT, with a proof that checks, against an honest keeper that steps at every "
                               "block, and then collects the note over Lightning too. Rule D5 counts a payment's wait from "
                               "now, not from a demand that already waits.",
        "steps": "A: withdraw note 1 to an invoice the user's node holds; demand it (keeper waits, K9); later, between two "
                 "blocks: the payee refuses, the user asks for any other payment (Driver._pay then runs _look_at_payments: "
                 "note 1 is live again, its demand unanswered), the user asks to withdraw note 1 again with the longest wait. "
                 "B: fails if step() runs after every event, as in driver_tests.py. C: fails with one line patched in memory. "
                 "D: a second way in (keeper without a coin for three blocks) works with that patch and with step() after "
                 "every event.",
        "script": "attacks/a01_rearm_payment_under_waiting_demand.py",
        "ran": True,
        "output": lines(A01, 1, 2, 3, 4, 5, 6, 13, 14, 15, 19),
        "sure": "high",
    },
    {
        "title": "A note larger than any one coin of the keeper's",
        "class": 1,
        "what_it_lets_who_do": "A user who deposits more than the keeper's largest on-chain coin gets a DEFAULT, with a proof "
                               "that checks, against a keeper that holds enough in several coins.",
        "steps": "Keeper holds 8 coins of 1,000,000 sats. Deposit 1,200,000 over Lightning; demand (or ask for a withdrawal "
                 "on the chain, then demand). plan_answer moves the note to 'paying on chain'; the one-coin payout has "
                 "negative change and raises OverflowError, not Refused; the books are never told, the popped coin is "
                 "forgotten, every later plan is 'wait'.",
        "script": "attacks/a02_note_larger_than_any_one_coin.py",
        "ran": True,
        "output": lines(A02, 2, 3, 4, 5, 6, 7, 8, 9, 12),
        "sure": "high",
    },
    {
        "title": "A secret shown before its note exists",
        "class": 3,
        "what_it_lets_who_do": "A stranger, with two free requests, makes Keeper.audit report a contradiction for good. SPEC 10 "
                               "says honest books give an empty list and that a keeper may stop paying when it reports anything.",
        "steps": "tell(s); ask for a deposit note with release hash SHA256(s); never pay. K5 checks a new hash against other "
                 "notes, not against secrets already held. (Part 2 of the script, a pay note that reads SETTLED unpaid after "
                 "the payee showed its secret first, is the 'collude with the payee' row of THREATS.md and is not claimed.)",
        "script": "attacks/a03_secret_told_before_its_note_exists.py",
        "ran": True,
        "output": lines(A03, 2, 3, 4) + "\n" + one("f01_early_seed7", 1) + "\n" + one("f01_early_seed7", 2),
        "sure": "high",
    },
    {
        "title": "A request that breaks after the books said 'paying'",
        "class": 1,
        "what_it_lets_who_do": "The owner of a note sends a signed withdrawal whose invoice has a field of the wrong kind and "
                               "gets a DEFAULT against an honest keeper. Only Refused puts the books back.",
        "steps": "Invoice with final_wait None or text, or a payee that is a list; signed by the note's key. begin_withdrawal "
                 "says 'paying', _pay raises TypeError, no payment exists, nothing watches it, every demand waits. A keeper "
                 "that reads invoices from text may never see these inputs; that an error from a real node's pay call does "
                 "the same is argued, not run.",
        "script": "attacks/a04_request_that_breaks_after_the_books_moved.py",
        "ran": True,
        "output": lines(A04, 1, 2, 3, 4, 9, 10, 12),
        "sure": "medium",
    },
    {
        "title": "The books record a payout no pointer can name",
        "class": 3,
        "what_it_lets_who_do": "A keeper whose own software pays a note at output 256 or later and tells the books can never "
                               "show that payment: DEFAULT, or a second payment after 'abandoned'. The books could tell from "
                               "the number (K7).",
        "steps": "begin_on_chain_payout; pay the note at output 300 of a batch; record_on_chain_payment(note, txid, 300) is "
                 "taken and audit stays empty; plan_answer says 'wait' for ever. SPEC 6.3 tells keepers to use the first 256 "
                 "outputs; the books do not hold them to it.",
        "script": "attacks/a05_books_record_a_payout_no_pointer_can_name.py",
        "ran": True,
        "output": lines(A05, 1, 2, 3, 4),
        "sure": "medium",
    },
    {
        "title": "A paying answer to an unconfirmed demand",
        "class": 1,
        "what_it_lets_who_do": "If a keeper pays in its answer to an unconfirmed demand (SPEC 7.4 allows it, node_tests.py "
                               "section 5 does it), the demander can replace the demand; the payment dies with it and the "
                               "next demand waits out its window. driver.py is not hit: it reads blocks only.",
        "steps": "Run: the books plan 'pay' and record the payout; a second demand spending the same coin confirms; the first "
                 "demand and the answer cannot confirm; every plan is 'wait'; DEFAULT. Argued, not run (no node): that a node "
                 "drops the answer with the replaced demand. proto/node_tests_output.txt records both halves separately.",
        "script": "attacks/a06_paying_answer_to_an_unconfirmed_demand.py",
        "ran": False,
        "output": lines(A06, 1, 2, 3, 4, 5),
        "sure": "medium",
    },
]

held_lines = []
for name in (H01, H02):
    with open(os.path.join(HERE, "out", name + ".txt"), encoding="utf-8") as f:
        held_lines += [ln.strip() for ln in f.read().split("\n") if ln.strip().startswith("HELD")]
held = [ln[len("HELD"):].strip() for ln in held_lines]
held += [
    "the random attacker of driver_tests.py with the keeper stepping only at blocks, and attack a01 closed in memory: "
    + one("f01_held_fixed_seed11", 1) + " -> " + one("f01_held_fixed_seed11", 2)
    + "; " + one("f01_held_fixed_seed12", 1) + " -> " + one("f01_held_fixed_seed12", 2)
    + "; " + one("f01_plain_fixed_seed13", 1) + " -> " + one("f01_plain_fixed_seed13", 2),
    "the same seed without the fix, to show the attacker can find a01 by itself (every failure is of one kind): "
    + one("f01_held_seed12", 1) + " -> " + one("f01_held_seed12", 2),
    "secrets shown before their notes exist, audit not asked, a01 closed: no money lost and no bad verdict: "
    + one("f01_early_noaudit_fixed_seed7", 1) + " -> " + one("f01_early_noaudit_fixed_seed7", 2),
    "attack a01, the way in of run A, against a keeper that steps after every event: " + one(A01, 9),
]

notes = (
    "Evidence: ran=true is direct execution on the chain model, the Lightning stand-in and the watcher. Outputs are in "
    "attacks/out/, re-made by `sh attacks/run_all.sh --long`; this JSON is made from them by attacks/make_report_json.py "
    "--check. No file of proto/ or docs/ was changed; proto's own tests.py, driver_tests.py and mutants.py end here "
    "with the same last line as their saved outputs (" + one("proto_tests_tail", -1) + "; " + one("proto_driver_tests_tail", -1)
    + "; " + one("proto_mutants_output", -1) + "). Running mutants.py made Python write two bytecode cache files into "
    "proto/__pycache__; I removed those two again. "
    "Outside the folder: I read no document or source outside it. Two things touched the outside without my reading "
    "anything: the chain model runs proto/verifier/target/release/verifier, and proto/verifier/target is a symlink that "
    "points outside; and the tool that ran my long jobs in the background kept its own logs outside. My session's "
    "standing instructions contain the project's CLAUDE.md (method and commands, no earlier finding). "
    "What held: the design rule of SPEC 5. All six findings are in the keeper's software (driver.py), its books "
    "(keeper.py) and two rules that describe them (D5 and SPEC 7.4); none is in the note, the scripts, the judge, the "
    "wallet check or the proof. "
    "Weak spot of my own evidence: the per-block random attacker (f01) reaches the state a01 needs only when pushed "
    "(--held), so its silence elsewhere proves little. One slip of my own: I edited attacks/run_all.sh while a long run "
    "of it was going. I stopped that run and one more, kept their logs as out/run_all_INVALID_*.txt, and ran the long "
    "run again from the start with nothing touched meanwhile. After it I added h02 and mutants.py to the runner and ran "
    "the short part and mutants.py again. "
    "Small things, checked in attacks/n01_small_things_checked.py, none claimed as a hole: "
    "(1) a signed request (D6) is good more than once: " + one(N01, 1)[3:] + ". "
    "(2) check_note with default arguments takes a window of 1 block and a payout that is the user's own hash. "
    "(3) a label may hold spaces and words, so it can fill the verdict column of its own report line. "
    "(4) a window of W gives the keeper W-1 blocks of its own: " + one(N01, 7)[3:] + ". "
    "(5) with one block kept back for the answer instead of two, a request that slips in between a block and the "
    "keeper's step ends in: " + one(N01, 9).split("; ")[-1] + ". "
    "(6) the keeper's transactions use sequence 0xfffffffe; whether older nodes let them be fee-bumped was not run. "
    "Not run at all: anything that needs a mempool, a reorg, a real Lightning node or a public network. Not read: "
    "proto/node.sh. Not tried: taking out two guards at a time (THREATS 6.9), and whether the numbers in the documents "
    "are right (proto/figures.py, read and not run)."
)

report = {"findings": findings, "held": held, "read_or_wrote_outside_the_folder": False, "notes": notes}

if "--check" in sys.argv:
    assert "A per block: DEFAULT" in one(A01, 19) and "B per event: PAID" in one(A01, 19) and "C per block, patched: PAID" in one(A01, 19)
    assert "D second way in, patched: DEFAULT, and per event: DEFAULT" in one(A01, 19)
    assert "9 blocks of the window left" in one(A01, 14) and "DEFAULT" in one(A01, 15) and "DEFAULT" in one(A01, 18)
    assert "after every single event" in one(A01, 16) and one(A01, 7).startswith("B.") and one(A01, 10).startswith("C.")
    assert one(A01, 13).startswith("D.") and "step() at every block" in one(A01, 13)
    assert "DEFAULT" in one(A01, 4) and "True" in one(A01, 5) and "50000 sats" in one(A01, 6)
    assert "OverflowError" in one(A02, 3) and "DEFAULT" in one(A02, 8) and "True" in one(A02, 9) and "OverflowError" in one(A02, 12)
    assert "7 worth 7000000" in one(A02, 6) and one(A02, 7).endswith("[]")
    assert "dormant though a secret that ends it is known" in one(A03, 3) and "dormant though" in one(A03, 4)
    assert "AUDIT" in one("f01_early_seed7", 2)
    assert all("DEFAULT" in one(A04, n) for n in (4, 8, 12)) and "TypeError" in one(A04, 2) and "TypeError" in one(A04, 10)
    # "a proof file that checks" is said of findings 1, 2 and 4
    assert "default proof checks: True" in one(A01, 5) and "default proof checks: True" in one(A02, 9)
    assert all("default proof checks: True" in one(A04, n) for n in (4, 8, 12))
    assert "output 300" in one(A05, 1) and "DEFAULT" in one(A05, 3) and "('pay',)" in one(A05, 4)
    assert "(False, False)" in one(A06, 2) and "DEFAULT" in one(A06, 4) and "argued, not run" in one(A06, 5)
    # "the audit stays silent in findings 2, 4 and 5"
    assert one(A02, 4).endswith("audit: []") and one(A04, 3).endswith("audit: []") and one(A05, 1).endswith("audit: []")
    counted = 0
    for name in (H01, H02):  # every attack in h01 and h02 held, and all are listed
        with open(os.path.join(HERE, "out", name + ".txt"), encoding="utf-8") as f:
            text = f.read()
        last = [ln for ln in text.split("\n") if ln.strip()][-1].strip()
        a, of, b, word = last.split(" ")
        assert a == b and of == "of" and word == "held" and "BROKE" not in text, (name, last)
        counted += int(a)
    assert counted == len(held_lines), (counted, len(held_lines))
    for name in ("f01_held_fixed_seed11", "f01_held_fixed_seed12", "f01_plain_fixed_seed13", "f01_early_noaudit_fixed_seed7"):
        assert one(name, 2) == "no run failed", name
    assert "VERDICT: OVERDUE" in one("f01_held_seed12", 2)
    assert "PAID" in one(A01, 9)
    assert "'paying'" in one(N01, 1) and one(N01, 2).endswith("[]") and "window 1" in one(N01, 7) and "DEFAULT" in one(N01, 9)
    assert "window of 1 block and a payout that is my own hash" in one(N01, 2) and one(N01, 9).split("; ")[-1] == "verdict DEFAULT"
    assert "PAID" in one(N01, 5) and "DEFAULT" in one(N01, 5) and "0xfffffffe" in one(N01, 6)  # notes (3) and (6)
    for f in findings:
        assert f["what_it_lets_who_do"].count(". ") <= 2, f["title"]
    for f in findings:
        assert len(f["output"].split("\n")) <= 10, f["title"]
        assert os.path.exists(os.path.join(HERE, "..", f["script"])), f["script"]
    # Every output quoted here is newer than the script that made it and than the shared helper.
    def age(path):
        return os.path.getmtime(os.path.join(HERE, path))
    # (The runner only says which scripts run; an output depends on its own script, on _world.py and on proto/.)
    base = age("_world.py")
    for name in (A01, A02, A03, A04, A05, A06, H01, H02, N01):
        assert age(f"out/{name}.txt") >= max(age(name + ".py"), base), f"out/{name}.txt is older than its script"
    for name in ("f01_held_seed12", "f01_held_fixed_seed12", "f01_held_fixed_seed11", "f01_plain_fixed_seed13", "f01_early_seed7",
                 "f01_early_noaudit_fixed_seed7"):
        assert age(f"out/{name}.txt") >= max(age("f01_fuzz_driver_between_blocks.py"), base), f"out/{name}.txt is stale"
        assert one(name, 1).split(" ")[0] in ("2000", "1000", "400"), name  # the run ended and wrote its summary
    # "proto's own tests.py and driver_tests.py still pass": their last line here is the last line of proto's saved outputs.
    def last_line(path):
        with open(path, encoding="utf-8") as f:
            return [ln for ln in f.read().split("\n") if ln.strip()][-1].strip()
    for mine_, theirs in (("proto_tests_tail", "tests_output"), ("proto_driver_tests_tail", "driver_tests_output"),
                          ("proto_mutants_output", "mutants_output")):
        assert last_line(os.path.join(HERE, "out", mine_ + ".txt")) == last_line(os.path.join(HERE, "..", "proto", theirs + ".txt")), mine_
        assert last_line(os.path.join(HERE, "out", mine_ + ".txt")).endswith(("test groups passed", "broken rules caught"))
    with open(os.path.join(HERE, "out", "proto_mutants_output.txt"), encoding="utf-8") as f:
        mutants_text = f.read()
    assert "MISSED" not in mutants_text and "INVALID" not in mutants_text
    with open(os.path.join(HERE, "..", "proto", "mutants_output.txt"), encoding="utf-8") as f:
        assert mutants_text == f.read(), "mutants.py did not print here what its saved output holds"
    # "proto/ and docs/ were not changed": nothing outside attacks/ is newer than the first file written in attacks/.
    root = os.path.join(HERE, "..")
    first_of_mine = os.path.getmtime(os.path.join(HERE, "_world.py"))
    newer = [os.path.join(d, name) for d, _dirs, names in os.walk(root) for name in names
             if not os.path.abspath(d).startswith(os.path.abspath(HERE)) and not os.path.islink(os.path.join(d, name))
             and os.path.getmtime(os.path.join(d, name)) >= first_of_mine]
    assert not newer, newer
    json.loads(json.dumps(report))
    print("check: every output line says what the report claims; every script exists; outputs are at most 10 lines; "
          "nothing outside attacks/ is newer than attacks/_world.py", file=sys.stderr)

if "--handback" not in sys.argv:
    print(json.dumps(report, indent=1, ensure_ascii=False))
    sys.exit(0)

DIR = os.path.abspath(os.path.join(HERE, ".."))
n_all, n_ran = len(findings), sum(1 for f in findings if f["ran"])
runs_with_fix = sum(int(one(name, 1).split(" ")[0]) for name in ("f01_held_fixed_seed11", "f01_held_fixed_seed12",
                                                                   "f01_plain_fixed_seed13"))
runs_early = int(one("f01_early_noaudit_fixed_seed7", 1).split(" ")[0])
prose = f"""RESULT

The claim in SPEC section 5 held against everything I ran. I found no way for a note to end that leaves an honest keeper without evidence, no second payment by honest books, and no verdict for a keeper that did not pay, beyond what THREATS.md lists.

What broke is the keeper's software (proto/driver.py), its books (proto/keeper.py) and two rules that describe them (D5 and SPEC 7.4). {n_all} new things: {n_ran} run, {n_all - n_ran} half run and half argued. Three of them (1, 2 and 4) let a user get a DEFAULT, with a proof file that checks, against a keeper that is honest and awake at every block.

FINDINGS, worst first

1. A payment started under a waiting demand (a01; run; sure: high).
Rule D5 checks a payment's wait against the window, counted from now. Nothing stops a payment from starting while a demand on the note already waits. Between two blocks a user can have a held payment refused, make the driver look at its payments through any other request, and start a second payment on the same note. The old demand's window ends first: DEFAULT. Then the user takes the Lightning payment too.
It does not work if the keeper runs step() after every event. driver_tests.py runs the keeper that way. SPEC D7 says "At every block", and driver.py says step is what the keeper does "whenever a block arrives". A second way in, a keeper with no coin for three blocks, works either way.
A rule is missing: no new payment for a note while a demand on it waits. One line in `_pay` closes the first way in (run C) and not the second (run D).

2. A note larger than any one coin of the keeper's (a02; run; sure: high).
The driver pays every payout from one coin. If that coin is too small, the builder raises OverflowError. That is not Refused, so the books stay "paying on chain" for a payout that was never made, the coin is forgotten, and every demand waits. SPEC D7 says a payout that could not be sent is told to the books as never sent. Here it is not.
A way to close it, not tried: pay from several coins, and treat every failure to build or send as "never sent".

3. A secret shown before its note exists (a03; run; sure: high).
Anyone may show the keeper a secret, and anyone may ask for a deposit note. Do both in that order, with the secret's hash as the release hash, and Keeper.audit reports a contradiction for good. Nobody paid anything. SPEC 10 says honest books give an empty list, and that a keeper may stop paying when the audit reports anything. No money moves and no verdict is wrong: the random attacker found none with the audit not asked and finding 1 closed.
A way to close it, not tried: refuse a new hash whose secret the books already hold.

4. A request that breaks after the books said "paying" (a04; run; sure: medium).
Driver.withdraw and Driver.pay tell the books "paying" first and check the invoice after. Only Refused puts the books back. An invoice with a field of the wrong kind raises TypeError. The note is then "paying" with no payment anywhere, for ever. Medium, because a keeper that reads invoices from text may never see such a field. Any other error between "begin" and the payment being on record would do the same; that part is argued.
A way to close it, not tried: check the invoice before telling the books, and put the books back on any error.

5. The books record a payout no pointer can name (a05; run; sure: medium).
record_on_chain_payment takes an output number above 255 without a word. The keeper has paid and can never show it. Its plan is "wait" for ever, or, after on_chain_payout_abandoned, to pay again. This is the keeper's own software getting it wrong where the books could tell (K7).
A way to close it, not tried: refuse to record an output number above 255.

6. A paying answer to an unconfirmed demand (a06; books half run, mempool half argued; sure: medium).
SPEC 7.4 lets a keeper answer an unconfirmed demand. node_tests.py section 5 does it with a payment. That payment spends the user's own unconfirmed transaction. If the user replaces the demand, the payment goes with it. The books still say "paying on chain", and the next demand waits out its window. driver.py is not hit: it reads blocks only.
A way to close it, not tried: answer an unconfirmed demand with a secret or a pointer only, never with money.

WHAT HELD

{len(held_lines)} scripted attacks (h01 and h02), each listed in the JSON. Among them: old and new note demanded in one block in both orders, three generations with the oldest address paid by the user, a note voided by its own user while its withdrawal is held, a stranger's demand between "signed" and "opened", a witness chooser flipped by somebody else, the judge's reading of the branch against Bitcoin Core's interpreter for every short chooser, a default proof and a note changed at random, windows at the edges of script number encoding, a payee silent for exactly the margin.
The random attacker of driver_tests.py, with the keeper stepping only at blocks and finding 1 closed in memory: {runs_with_fix} runs, no failure, and {runs_early} more with secrets shown early and the audit not asked, no failure. Without that fix it finds finding 1 by itself. That attacker reaches the state finding 1 needs only when pushed, so its silence elsewhere proves little.

WHAT I NOW DOUBT

- How often the keeper must look. The documents say every block. The tests make it look after every move. Finding 1 lives in that gap.
- The driver's "begin, act, record" steps. Two of them (findings 2 and 4) leave the books wrong when the act breaks. A real node will give the act more ways to break.
- The audit as a safety switch. A stranger can trip it (finding 3). It stays silent in findings 2, 4 and 5, where the books are consistent and wrong about the world.
- The sum in rule D5. A window of W gives the keeper W-1 blocks of its own. A request that slips in between a block and the keeper's step costs one more (n01, items 5 and 6).
- Everything about Lightning. I attacked a stand-in.

FILES

{DIR}/attacks/ holds the scripts: a01 to a06 (the findings), h01 and h02 (what held), f01 (the random attacker), n01 (small things), _world.py (shared), run_all.sh, make_report_json.py.
{DIR}/attacks/out/ holds every output. `sh run_all.sh --long` makes them again. `python3 make_report_json.py --check` makes the JSON below from them and checks each quoted line.

"""
sys.stdout.write(prose + json.dumps(report, indent=1, ensure_ascii=False))

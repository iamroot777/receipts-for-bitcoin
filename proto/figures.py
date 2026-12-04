"""figures.py: hold the numbers in the documents to the outputs that produced them.

    python3 figures.py             check; say where a document disagrees, and exit 1
    python3 figures.py --write     put the numbers from the outputs into the documents
    python3 figures.py --summary   print the figures (docs/LOG.md quotes this at the end of a session)

"If a number is in a document, a command in this repository produces it."
This file makes that rule checkable. It reads the saved outputs of tests.py,
driver_tests.py (on the chain model and on a node), mutants.py, guards.py,
demo.py, node_tests.py and the data-limit run, and looks for each number in
the place where a document states it.

It also checks that the outputs agree with each other: the stand-in and the
real node must report what the model reports. And it checks that what the
documents point at is there: files, sections, holes, rules, scenes, and the
names of things in the code.

If a sentence is reworded so that its pattern below no longer matches, this
file says the figure is missing. Change the pattern in the same edit.
The log (docs/LOG.md) is history: its numbers are not checked, but what it
points at is, as in every other document.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
problems = []


def read(path):
    with open(path) as f:
        return f.read()


def output(name):
    path = os.path.join(HERE, name)
    if not os.path.exists(path):
        problems.append(f"proto/{name} is missing. Run: sh proto/run_all.sh --regtest")
        return ""
    return read(path)


def grab(text, pattern, where):
    """The numbers one line of an output states."""
    m = re.search(pattern, text, re.M)
    if not m:
        problems.append(f"{where}: no line like /{pattern}/")
        return (0,) * re.compile(pattern).groups
    return tuple(int(g) if g.isdigit() else g for g in m.groups())


def c(n):
    return f"{n:,}"


# A copy made for other people (public_copy.py) leaves some files out on purpose. Its README lists them, and only they may be missing.
NOT_HERE = re.findall(r"^- `([\w./-]+)`", (read(os.path.join(ROOT, "README.md")).split("\n## Not in this copy\n")[1:] or [""])[0]
                      .split("\n## ")[0], re.M)


def left_out(path):
    """Is this file missing here on purpose? A document may name it without its folder."""
    return any(path in (x, os.path.basename(x)) or (x.endswith("/") and path.startswith(x)) for x in NOT_HERE)


# ------------------------------------------------------------------ what the outputs say

F = {}
t = output("tests_output.txt")
(F["groups"],) = grab(t, r"^(\d+) test groups passed", "tests_output.txt")
(F["attacks"],) = grab(t, r"(\d+) random attacks", "tests_output.txt")
(F["false_proofs"],) = grab(t, r"(\d+) false proofs, all refused", "tests_output.txt")

dt = output("driver_tests_output.txt")
(F["driver_groups"],) = grab(dt, r"^(\d+) test groups passed", "driver_tests_output.txt")
F["driver_attacks"], F["driver_demands"] = grab(
    dt, r"(\d+) random attacks on the driver; (\d+) demands judged, none a default", "driver_tests_output.txt")

(F["squeezed"], F["to_spare"]) = grab(
    dt, r"the clock was squeezed (\d+) times; every answer was buried before its take-back was valid, the tightest with (\d+) block",
    "driver_tests_output.txt")

F["poor_attacks"], F["granted"], F["poor_demands"] = grab(
    dt, r"(\d+) random attacks on a keeper that holds little; (\d+) requests granted, and each left what every note under way "
    r"may need; (\d+) demands judged", "driver_tests_output.txt")

(F["afforded"],) = grab(
    dt, r"(\d+) times a demand waited when the keeper held enough for it and for all that was due before, and each time it was paid for in that look",
    "driver_tests_output.txt")

dn = output("driver_tests_node_output.txt")
F["node_groups"], F["node_core"] = grab(
    dn, r"^(\d+) test groups passed on a Bitcoin Core node, /Satoshi:(\d+\.\d+)\.\d+/, regtest", "driver_tests_node_output.txt")
F["node_attacks"], F["node_demands"] = grab(
    dn, r"(\d+) random attacks on the driver; (\d+) demands judged, none a default", "driver_tests_node_output.txt")
(F["node_attacks_out"], F["node_demands_out"]) = grab(
    dn, r"(\d+) random attacks with a miner that leaves out what it likes; (\d+) demands judged", "driver_tests_node_output.txt")
if dn and F["node_groups"] != F["driver_groups"] - 1:  # every group but the one that tests the chain model itself
    problems.append(f"driver_tests_node_output.txt: {F['node_groups']} groups on the node, {F['driver_groups']} on the model")

F["ways"], caught, F["mutants"] = grab(
    output("mutants_output.txt"),
    r"^(\d+) ways of breaking a rule, each held against every test or attacker that has to notice it: (\d+) of (\d+) caught",
    "mutants_output.txt")
if caught != F["mutants"]:
    problems.append(f"mutants_output.txt: only {caught} of {F['mutants']} were caught")

F["guards"], F["guards_needed"], F["guards_kept"] = grab(
    output("guards_output.txt"), r"^(\d+) guards: a test needs (\d+), and (\d+) stand behind another check", "guards_output.txt")

d = output("demo_output.txt")
F["ok"], F["no"] = grab(d, r"(\d+) transactions accepted, (\d+) rejected by the chain", "demo_output.txt")
(F["inputs"],) = grab(d, r"(\d+) inputs checked by Bitcoin Core", "demo_output.txt")
(F["demands"],) = grab(d, r"(\d+) demands judged", "demo_output.txt")
for key, label, unit in [("note", "note", "bytes"), ("demand", "demand", "vbytes"),
                         ("secret", "answer with a secret", "vbytes"), ("pointer", "answer with a pointer", "vbytes"),
                         ("payment", "answer with a payment", "vbytes"), ("default", "default", "vbytes"),
                         ("plain", "plain payment of one note", "vbytes"),
                         ("proof", "default proof", "bytes"), ("proof_full", "default proof, 12 levels", "bytes")]:
    (F[key],) = grab(d, rf"^  {re.escape(label)} +(\d+) {unit}$", "demo_output.txt")
F["demand_and_default"] = F["demand"] + F["default"]
F["plain_and_pointer"] = F["plain"] + F["pointer"]

for name in ("demo_mock_rpc_output.txt", "demo_regtest_output.txt"):
    other = output(name)
    same = (grab(other, r"(\d+) transactions accepted, (\d+) rejected by the chain", name)
            + grab(other, r"(\d+) demands judged", name))
    if other and same != (F["ok"], F["no"], F["demands"]):
        problems.append(f"{name} reports {same}; the model reports {(F['ok'], F['no'], F['demands'])}")
    if other and "Every verdict matches what was expected." not in other:
        problems.append(f"{name}: the run did not finish with every verdict as expected")

n = output("node_tests_output.txt")
(F["core"],) = grab(n, r"^  node /Satoshi:(\d+\.\d+)\.\d+/", "node_tests_output.txt")
F["node_ok"], F["node_no"] = grab(n, r"(\d+) transactions accepted by the node, (\d+) rejected", "node_tests_output.txt")
F["pin_floor"], F["pin_wanted"], F["pin_note"] = grab(
    n, r"pin: no fee bump under (\d+) sats was accepted, where (\d+) would have done, on a note of (\d+) sats",
    "node_tests_output.txt")
(F["row"],) = grab(n, r"The node took a row of (\d+) that were in no block yet and refused one more", "node_tests_output.txt")
F["flat"], F["flat_refused"], F["flat_refused_old"] = grab(
    n, r"A payment of (\d+) sats for any number of notes is refused from (\d+) notes on, and at 1 sat per vbyte from (\d+) on",
    "node_tests_output.txt")
F["flat_most"], F["flat_most_old"] = int(F["flat_refused"]) - 1, int(F["flat_refused_old"]) - 1
many = re.search(r"A payment that spends more than ([\d,]+) coins is refused as too large, at every block\. The keeper's software spends "
                 r"([\d,]+) at most: with 256 notes in it as well that is ([\d,]+) vbytes", n)
if n and not many:
    problems.append("node_tests_output.txt: no line about a payment that spends many coins")
F["coins_taken"], F["most_coins"], F["largest"] = many.groups() if many else ("0", "0", "0")
# Signatures vary in length from run to run, and with them these two, by one coin and by a few vbytes.
F["coins_taken"], F["largest"] = (c(round(int(F[k].replace(",", "")) / to) * to) for k, to in (("coins_taken", 10), ("largest", 1_000)))
if n and "Every check passed." not in n:
    problems.append("node_tests_output.txt: the run did not finish")
regtest_demo = output("demo_regtest_output.txt")

ln = output("ln_tests_output.txt")  # made by: sh run_all.sh --lightning, with the LND nodes of ln.sh running
(F["ln_tests"],) = grab(ln, r"^(\d+) tests passed against LND on regtest", "ln_tests_output.txt")
(F["lnd"],) = grab(ln, r"three LND nodes on regtest, at block \d+: keeper (\d+\.\d+\.\d+-beta)", "ln_tests_output.txt")
(F["ln_default_wait"],) = grab(ln, r"an LND invoice whose maker states no wait asks for (\d+) blocks", "ln_tests_output.txt")
F["ln_asked"], F["ln_locked"] = grab(
    ln, r"a payment for an invoice that asks for (\d+) blocks was locked until block \d+: (\d+) blocks after",
    "ln_tests_output.txt")
(F["ln_min_wait"],) = grab(ln, r"the wait must be greater than (\d+)", "ln_tests_output.txt")

limit = output("data_limit_output.txt")
if limit and not (re.search(r"^limit 40 bytes: the demo passes: \d+ demands judged", limit, re.M)
                  and re.search(r"^limit 39 bytes: the demo stops: .*REJECTED: node: datacarrier", limit, re.M)):
    problems.append("data_limit_output.txt does not show the demo passing at 40 bytes and stopping at 39")

gd = output("group_demand_output.txt")  # a proposal: docs/GROUP_DEMAND.md holds the two tables this prints, between marks with these names
TABLES = dict(zip(("sizes", "sats"), (t.strip("\n") for t in re.findall(r"^(?:\|.*\n)+", gd, re.M))))
(F["alone"],) = grab(gd, r"a demand of \d+ vbytes and a take-back of \d+: (\d+) for each person", "group_demand_output.txt")
F["ten"], F["fifty"] = (grab(TABLES.get("sizes", ""), rf"^\| {n} \| [^|]* \| (\d+) \| ", "group_demand_output.txt")[0] for n in (10, 50))
F["moved"], F["notes_a_block"] = grab(
    gd, r"To move the coin that pays a note takes (\d+) vbytes\..* that hang together: ([\d,]+) notes in a block", "group_demand_output.txt")
gt = output("group_tests_output.txt")
(F["group_tests"],) = grab(gt, r"^(\d+) tests passed$", "group_tests_output.txt")
if F["alone"] != F["demand_and_default"]:
    problems.append(f"group_demand_output.txt: {F['alone']} vbytes alone; the demo says {F['demand_and_default']}")

holes = re.findall(r"^\| (\d+) \| ", read(os.path.join(ROOT, "docs", "THREATS.md")), re.M)
F["holes"] = len(holes)
F["holes_new"] = len([h for h in holes if int(h) >= 6])  # holes 1 to 5 were found before the code was handed over
F["holes_two_passes"] = len([h for h in holes if 7 <= int(h) <= 14])  # the two review passes of 30 November 2026
if [int(h) for h in holes] != list(range(1, len(holes) + 1)):
    problems.append("docs/THREATS.md section 1: the holes are not numbered 1, 2, 3, ...")

# ------------------------------------------------------------------ where the documents say it

CHECKS = {
    "README.md": [
        (r"yes, ([\d,]+) inputs\. Whether a relative wait", [c(F["inputs"])]),
        (r"yes on three LND ([\d.]+-beta) nodes on regtest: (\d+) tests", [F["lnd"], F["ln_tests"]]),
        (r"yes, ([\d,]+) demands, ([\d,]+) rejected transactions", [c(F["demands"]), c(F["no"])]),
        (r"\| ([\d,]+) random attacks\. The attacker is every user and payee", [c(F["attacks"])]),
        (r"a rule is broken on purpose in (\d+) ways, each held against every test or attacker that has to notice it: "
         r"(\d+) of (\d+) are caught", [F["ways"], F["mutants"], F["mutants"]]),
        (r"([\d,]+) bytes on the model, and ([\d,]+) with Merkle branches for a block of", [c(F["proof"]), c(F["proof_full"])]),
        (r"yes on one Bitcoin Core ([\d.]+) node on regtest, and so do the tests of the keeper's software: (\d+) groups of tests and "
         r"(\d+) random attacks on it", [F["core"], F["node_groups"], F["node_attacks"]]),
        (r"(\d+) holes have been found and closed so far, (\d+) of them since this version was first written", [F["holes"], F["holes_new"]]),
        (r"Each deposit has a note of (\d+) bytes", [F["note"]]),
        (r"(\d+) vbytes for the demand and for taking the marker back: (\d+) sats when a vbyte costs one sat, and ([\d,]+) when it costs ten",
         [F["demand_and_default"], F["demand_and_default"], c(10 * F["demand_and_default"])]),
        (r"One transaction of (\d+) vbytes if it has paid and can show it", [F["secret"]]),
        (r"on LND (\d+) blocks unless its maker states a wait", [F["ln_default_wait"]]),
        (r"One demand for fifty people would cost each of them (\d+) vbytes", [F["fifty"]]),
        (r"of ([\d,]+) places where the code refuses, a test needs ([\d,]+)", [c(F["guards"]), c(F["guards_needed"])]),
        (r"([\d,]+) random attacks on the keeper's software, ([\d,]+) demands judged, none a default",
         [c(F["driver_attacks"]), c(F["driver_demands"])]),
    ],
    "docs/ROADMAP.md": [
        (r"Tested: ([\d,]+) inputs through Bitcoin Core's v26 interpreter, and the same demo on a Bitcoin Core ([\d.]+) node",
         [c(F["inputs"]), F["core"]]),
        (r"Tested: ([\d,]+) demands, ([\d,]+) rejected transactions, the same on the model and on the node",
         [c(F["demands"]), c(F["no"])]),
        (r"Tested: ([\d,]+) random attacks\. The attacker is every user and payee", [c(F["attacks"])]),
        (r"Tested: a rule is broken on purpose in (\d+) ways, each held against every test or attacker that has to notice it: "
         r"(\d+) of (\d+) are caught", [F["ways"], F["mutants"], F["mutants"]]),
        (r"Tested: ([\d,]+) false proofs refused", [c(F["false_proofs"])]),
        (r"Tested on one Bitcoin Core ([\d.]+) node on regtest: the demo, and (\d+) accepted and (\d+) rejected transactions",
         [F["core"], F["node_ok"], F["node_no"]]),
        (r"The tests of the keeper's software run there as well: (\d+) groups of tests and (\d+) random attacks",
         [F["node_groups"], F["node_attacks"]]),
        (r"\*\*Unlikely\.\*\* (\d+) have been found, (\d+) of them in this session", [F["holes"], F["holes_new"]]),
        (r"of ([\d,]+) places where the code refuses, a test needs ([\d,]+)", [c(F["guards"]), c(F["guards_needed"])]),
        (r"([\d,]+) random attacks on the keeper's software, ([\d,]+) demands judged, none a default",
         [c(F["driver_attacks"]), c(F["driver_demands"])]),
        (r"Done 30 November 2026, on Bitcoin Core ([\d.]+)\.", [F["core"]]),
        (r"Tested against three LND ([\d.]+-beta) nodes on regtest: (\d+) tests", [F["lnd"], F["ln_tests"]]),
        (r"A demand and a default are (\d+) vbytes", [F["demand_and_default"]]),
    ],
    "docs/THREATS.md": [
        (r"attacked at random \(([\d,]+) runs\)", [c(F["attacks"])]),
        (r"no fee bump under ([\d,]+) sats was accepted where ([\d,]+) would have done, on a note of ([\d,]+) sats",
         [c(F["pin_floor"]), c(F["pin_wanted"]), c(F["pin_note"])]),
        (r"\| ([\d,]+) false proofs refused \|", [c(F["false_proofs"])]),
        (r"a payment of (\d+) sats could pay (\d+) notes and not one more, and (\d+) at the floor that was the default",
         [F["flat"], F["flat_most"], F["flat_most_old"]]),
        (r"Of ([\d,]+) places where the code refuses, a test needs ([\d,]+)", [c(F["guards"]), c(F["guards_needed"])]),
    ],
    "docs/SPEC.md": [
        (r"([\d,]+) random attacks on the keeper's software, ([\d,]+) demands judged, none a default",
         [c(F["driver_attacks"]), c(F["driver_demands"])]),
        (r"the clock was squeezed (\d+) times, and the tightest answer had (\d+) block to spare", [F["squeezed"], F["to_spare"]]),
        (r"([\d,]+) random attacks on a keeper that holds little, ([\d,]+) requests granted, ([\d,]+) demands judged",
         [c(F["poor_attacks"]), c(F["granted"]), c(F["poor_demands"])]),
        (r"A demand waited ([\d,]+) times when the keeper held enough for it, and each time it was paid for in that look", [c(F["afforded"])]),
        (r"So one payment spends at most ([\d,]+) coins, the largest first", [F["most_coins"]]),
        (r"took a payment that spends some ([\d,]+) coins and refused larger ones, and it took the largest that the software makes, 256 "
         r"notes from ([\d,]+) coins, some ([\d,]+) vbytes", [F["coins_taken"], F["most_coins"], F["largest"]]),
        (r"On Bitcoin Core ([\d.]+) the saved run has (\d+) groups of tests and, with the first miner, (\d+) random attacks and "
         r"([\d,]+) demands judged there", [F["node_core"], F["node_groups"], F["node_attacks"], c(F["node_demands"])]),
        (r"A demand and a default together are (\d+) vbytes", [F["demand_and_default"]]),
        (r"would cost (\d+) vbytes for each of ten and (\d+) for each of fifty", [F["ten"], F["fifty"]]),
        (r"Three LND ([\d.]+-beta) nodes on regtest ran (\d+) tests", [F["lnd"], F["ln_tests"]]),
        (r"an invoice whose maker states no wait asks for (\d+) blocks at the last hop", [F["ln_default_wait"]]),
        (r"refuses to make one that asks for a wait of (\d+) blocks or less", [F["ln_min_wait"]]),
        (r"For an invoice that asked for (\d+) blocks, LND locked the payment for (\d+)", [F["ln_asked"], F["ln_locked"]]),
        (r"\| Note \| ([\d,]+) bytes \|", [c(F["note"])]),
        (r"\| Demand \| ([\d,]+) vbytes \|", [c(F["demand"])]),
        (r"\| Answer with a secret \| ([\d,]+) vbytes \|", [c(F["secret"])]),
        (r"\| Answer with a pointer \| ([\d,]+) vbytes \|", [c(F["pointer"])]),
        (r"\| Answer with a payment \| ([\d,]+) vbytes \|", [c(F["payment"])]),
        (r"\| Plain payment of one note \| ([\d,]+) vbytes \|", [c(F["plain"])]),
        (r"took a row of (\d+) of the keeper's transactions that were in no block yet", [F["row"]]),
        (r"\| Default \(marker taken back\) \| ([\d,]+) vbytes \|", [c(F["default"])]),
        (r"\| Default proof, one file, on the model \| ([\d,]+) bytes \|", [c(F["proof"])]),
        (r"\| Default proof, one file, with 12 levels of Merkle branch \| ([\d,]+) bytes \|", [c(F["proof_full"])]),
    ],
    "docs/PAYOUT.md": [
        (r"a plain payment of (\d+) vbytes and an answer with a pointer of (\d+), which is (\d+) in all, in place of one "
         r"answer of (\d+)", [F["plain"], F["pointer"], F["plain_and_pointer"], F["payment"]]),
        (r"took a row of (\d+) of the keeper's transactions that were in no block yet", [F["row"]]),
    ],
    "docs/GROUP_DEMAND.md": [
        (r"A demand and its take-back are (\d+) vbytes", [F["alone"]]),
        (r"With 10 people it is (\d+) vbytes for each, and with 50 it is (\d+)", [F["ten"], F["fifty"]]),
        (r"to move that coin takes (\d+) vbytes", [F["moved"]]),
        (r"takes only so much that does: ([\d,]+) notes a block", [F["notes_a_block"]]),
    ],
    "docs/TEN_MINUTES.md": [
        (r"(\d+) holes have been found in it so far", [F["holes"]]),
        (r"A demand is (\d+) vbytes, and taking the marker back (\d+)\.", [F["demand"], F["default"]]),
        (r"An answer is (\d+) vbytes with a secret, (\d+) with a pointer and (\d+) with a payment",
         [F["secret"], F["pointer"], F["payment"]]),
        (r"A payment by itself is (\d+)\.", [F["plain"]]),
        (r"A deposit's note is (\d+) bytes, kept off the chain", [F["note"]]),
        (r"an LND invoice asks for (\d+) blocks unless its maker states a wait", [F["ln_default_wait"]]),
        (r"The same demo runs on a Bitcoin Core ([\d.]+) node on regtest", [F["core"]]),
        (r"Three LND ([\d.]+-beta) nodes on regtest ran (\d+) tests", [F["lnd"], F["ln_tests"]]),
    ],
    "docs/HISTORY.md": [
        (r"Two review passes found (\d+) more holes", [F["holes_two_passes"]]),
    ],
    "docs/OUTREACH.md": [
        (r"That session found (\d+) holes", [F["holes_new"]]),
    ],
}


CHECKS = {rel: checks for rel, checks in CHECKS.items() if os.path.exists(os.path.join(ROOT, rel)) or not left_out(rel)}


def check_or_write(write: bool):
    stale = 0
    path = os.path.join(ROOT, "docs", "GROUP_DEMAND.md")
    for name, table in TABLES.items():
        text, begin, end = read(path), f"<!-- {name}:begin -->\n", f"<!-- {name}:end -->"
        if text.count(begin) != 1 or text.count(end) != 1:
            problems.append(f"docs/GROUP_DEMAND.md: the marks around its table of {name} are gone")
        elif text.split(begin)[1].split(end)[0] != table + "\n":
            stale += 1
            if write:
                with open(path, "w") as f:
                    f.write(text.split(begin)[0] + begin + table + "\n" + end + text.split(end)[1])
            else:
                problems.append(f"docs/GROUP_DEMAND.md: its table of {name} is not the one that group_demand.py prints, the outputs say otherwise")
    for rel, checks in CHECKS.items():
        path = os.path.join(ROOT, rel)
        text = read(path)
        for pattern, want in checks:
            found = list(re.finditer(pattern.replace(" ", r"\s+"), text))  # a sentence may wrap over two lines
            if len(found) != 1:
                problems.append(f"{rel}: expected one place like /{pattern}/, found {len(found)}")
                continue
            m = found[0]
            want = [str(w) for w in want]
            if list(m.groups()) == want:
                continue
            stale += 1
            if not write:
                problems.append(f"{rel}: says {' / '.join(m.groups())}, the outputs say {' / '.join(want)}:  "
                                f"\"{m.group(0)}\"")
                continue
            for i in range(len(want), 0, -1):  # from the last group back, so earlier positions stay right
                text = text[:m.start(i)] + want[i - 1] + text[m.end(i):]
        if write:
            with open(path, "w") as f:
                f.write(text)
    return stale


# ------------------------------------------------------------------ a page that says how long it takes to read

SHORT_PAGE, SHORT_WORDS = "docs/TEN_MINUTES.md", 2_000  # ten minutes, at 200 words a minute


def check_length():
    """The page for a reader with ten minutes has to stay one. Its tables and scripts count as words too."""
    words = len(read(os.path.join(ROOT, SHORT_PAGE)).split())
    if words > SHORT_WORDS:
        problems.append(f"{SHORT_PAGE} has {c(words)} words. Its title says ten minutes: {c(SHORT_WORDS)} at the most")
    return words


# ------------------------------------------------------------------ what the documents point at

DOCS = ([f for f in ("README.md", "CLAUDE.md") if os.path.exists(os.path.join(ROOT, f)) or not left_out(f)]
        + sorted("docs/" + f for f in os.listdir(os.path.join(ROOT, "docs")) if f.endswith(".md")))
NOT_OURS = {"pol.md", "bonded-pol.md", "bonded-pol-scripts.md", "23.md", "docs/NOTEBOOK.md", "bitcoin.conf"}


def check_references():
    spec = read(os.path.join(ROOT, "docs", "SPEC.md"))
    code = {f: read(os.path.join(HERE, f)) for f in os.listdir(HERE) if f.endswith((".py", ".sh"))}
    all_code = "\n".join(code.values())
    headings = {name: set(re.findall(r"^#{2,3} (\d+(?:\.\d+)?)\.? ", read(os.path.join(ROOT, "docs", name + ".md")), re.M))
                for name in ("SPEC", "THREATS", "PRIOR_ART")}
    undecided = set(re.findall(r"^(\d+)\. \*\*", spec.split("## 12. Undecided")[1].split("\n## ")[0], re.M))
    rules = set(re.findall(r"^- \*\*([KUD]\d+)\*\*", spec, re.M))
    scenes = set(re.findall(r'^head\("(\d+)\. ', code["demo.py"], re.M))
    node_sections = set(re.findall(r'^head\("(\d+)\. ', code["node_tests.py"], re.M))
    files = set()
    for base, _dirs, names in os.walk(ROOT):
        if any(part in base for part in ("/.venv", "/.node", "/target", "/__pycache__")):
            continue
        for name in names:
            files.add(os.path.relpath(os.path.join(base, name), ROOT))
    names_only = {os.path.basename(f) for f in files}
    refs = 0

    def need(ok, rel, what):
        nonlocal refs
        refs += 1
        if not ok:
            problems.append(f"{rel}: points at {what}, which is not there")

    for rel in DOCS:
        text = " ".join(read(os.path.join(ROOT, rel)).split())  # one line, so a reference may wrap
        # A link goes to the web, to a place on the same page, or to a file or folder that is here. Unlike a path that is
        # only named, a link to a file that a copy leaves out does not count as there: on GitHub it would lead nowhere.
        for target in re.findall(r"\]\(([^)\s]+)\)", text):
            if re.match(r"[a-z][a-z0-9+.-]*:|#", target):
                continue
            path = os.path.normpath(os.path.join(os.path.dirname(rel), target.split("#")[0]))
            need(path in files or os.path.isdir(os.path.join(ROOT, path)), rel, f"a link to {target}")
        for path in re.findall(r"`((?:proto|docs|archive)/[\w./-]+)`", text) + re.findall(r"`([\w-]+\.(?:py|sh|md|txt))`", text):
            if path in NOT_OURS:
                continue
            need(path.rstrip("/") in files or path in names_only or os.path.isdir(os.path.join(ROOT, path)) or left_out(path), rel, path)
        for major, minor in re.findall(r"SPEC(?:\.md)?`?,? (?:section )?(\d+)(?:\.(\d+))?", text):
            if minor and major == "12":
                need(minor in undecided, rel, f"SPEC 12.{minor}")
            else:
                need((major + "." + minor if minor else major) in headings["SPEC"], rel, f"SPEC {major}{'.' + minor if minor else ''}")
        if rel == SHORT_PAGE:  # it says at its top that a number in brackets is a section of the spec
            for group in re.findall(r"\((\d+(?:\.\d+)?(?:, \d+(?:\.\d+)?)*)\)", text):
                for number in group.split(", "):
                    major, _, minor = number.partition(".")
                    need(minor in undecided if major == "12" and minor else number in headings["SPEC"], rel, f"SPEC {number}")
        for name in ("THREATS", "PRIOR_ART"):
            for number in re.findall(name + r"(?:\.md)?`?,? section (\d+)", text):
                need(number in headings[name], rel, f"{name} section {number}")
        for a, b in re.findall(r"[Hh]oles? (\d+)(?:,? (?:to|and) (\d+))?", text):
            for number in filter(None, (a, b)):
                need(1 <= int(number) <= F["holes"], rel, f"hole {number}")
        for rule in set(re.findall(r"\b([KUD]\d+)\b", text)):
            need(rule in rules, rel, f"rule {rule}")
        if rel == "docs/SPEC.md":
            for group in re.findall(r"\(scenes? ([\d, ]+)\)", text):
                for number in re.findall(r"\d+", group):
                    need(number in scenes, rel, f"scene {number} of demo.py")
        for a, b in re.findall(r"node_tests(?:\.py|_output\.txt)`?,? sections? (\d+)(?:,? (?:to|and) (\d+))?", text):
            for number in filter(None, (a, b)):
                need(number in node_sections, rel, f"section {number} of node_tests.py")
        for module, attr in re.findall(r"`(receipts|keeper|wallet|watcher|proof|btc|chain|node_chain|driver|lightning|Keeper|Note|Watcher|Driver|Lightning)\.(\w+)(?:\(\))?`", text):
            if attr in ("py", "sh", "md", "txt"):
                continue  # a file name, checked above
            where = code.get(module + ".py", all_code)
            need(re.search(rf"^\s*(?:def|class) {attr}\b", where, re.M) is not None, rel, f"{module}.{attr}")
        for ident in set(re.findall(r"`([a-z]+(?:_[a-z0-9]+){2,})`", text)):
            need(re.search(rf"\b{ident}\b", all_code) is not None, rel, f"the name {ident}")
    return refs


def summary():
    return "\n".join([
        f"tests.py        {F['groups']} test groups; {c(F['attacks'])} random attacks; {F['false_proofs']} false proofs refused",
        f"driver_tests.py {F['driver_groups']} test groups; {c(F['driver_attacks'])} random attacks on the keeper's software, "
        f"{c(F['driver_demands'])} demands judged, none a default",
        f"                the same on Bitcoin Core {F['node_core']}: {F['node_groups']} test groups, {F['node_attacks']} random attacks, "
        f"{c(F['node_demands'])} demands judged, none a default",
        f"mutants.py      {F['ways']} ways of breaking a rule; the tests and attackers held against them catch "
        f"{F['mutants']} of {F['mutants']}",
        f"guards.py       {F['guards']} places where the code refuses; a test needs {F['guards_needed']}, and "
        f"{F['guards_kept']} are kept for a stated reason",
        f"demo.py         {F['ok']} transactions accepted, {F['no']} rejected, {F['inputs']} inputs through Bitcoin Core's "
        f"v26 interpreter, {F['demands']} demands judged",
        f"                the same counts from the stand-in and from Bitcoin Core {F['core']} on regtest",
        f"node_tests.py   {F['node_ok']} transactions accepted by the node, {F['node_no']} rejected for the expected reason",
        f"ln_tests.py     {F['ln_tests']} tests against three LND {F['lnd']} nodes on regtest",
        f"group_tests.py  {F['group_tests']} tests of a proposal, docs/GROUP_DEMAND.md",
        f"sizes           note {F['note']} bytes; demand {F['demand']}, default {F['default']}, answers "
        f"{F['secret']} / {F['pointer']} / {F['payment']} vbytes; plain payment {F['plain']}; default proof "
        f"{c(F['proof'])} bytes on the model, "
        f"{c(F['proof_full'])} with 12 levels of Merkle branch",
        f"holes           {F['holes']} listed in docs/THREATS.md, {F['holes_new']} of them found in this session",
    ])


if __name__ == "__main__":
    if "--summary" in sys.argv:
        print(summary())
    changed = check_or_write("--write" in sys.argv)
    references = check_references()
    words = check_length()
    if "--write" in sys.argv and not problems:
        print(f"  {changed} figure(s) corrected in the documents")
    if problems:
        for p in problems:
            print(f"  WRONG  {p}")
        print(f"\n{len(problems)} problem(s). The outputs are the truth: fix the documents (python3 figures.py --write),")
        print("or, if a sentence was reworded, the pattern for it in figures.py.")
        sys.exit(1)
    if "--summary" not in sys.argv and "--write" not in sys.argv:
        print(f"  ok  {sum(len(v) for v in CHECKS.values())} statements in {len(CHECKS)} documents agree with the outputs")
        print(f"  ok  {references} things the documents point at are there")
        print(f"  ok  {SHORT_PAGE} has {c(words)} words, and may have {c(SHORT_WORDS)}")

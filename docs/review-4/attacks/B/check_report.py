"""check_report.py: holds findings.json to the transcript and the code. Re-runnable.

    python3 -B check_report.py

1. findings.json is valid JSON with the fields asked for.
2. Every script it names exists here, and every line in an `output` field is in run_output.txt, the saved
   transcript of the attack scripts (a trailing "..." marks a line cut short).
3. Every file:line the text cites says what the text says it says.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
bad = []

with open(os.path.join(HERE, "findings.json")) as f:
    report = json.load(f)
if set(report) != {"findings", "held", "read_or_wrote_outside_the_folder", "notes"}:
    bad.append(f"top-level keys: {sorted(report)}")
with open(os.path.join(HERE, "run_output.txt")) as f:
    transcript = f.read()
keys = {"title", "class", "what_it_lets_who_do", "steps", "script", "ran", "output", "sure"}
for i, fd in enumerate(report["findings"], 1):
    if set(fd) != keys:
        bad.append(f"finding {i}: keys {sorted(fd)}")
    if fd["class"] not in (1, 2, 3, 4, 5) or fd["sure"] not in ("high", "medium", "low") or fd["ran"] is not True:
        bad.append(f"finding {i}: class/sure/ran")
    if not os.path.exists(os.path.join(ROOT, fd["script"])):
        bad.append(f"finding {i}: no script {fd['script']}")
    lines = fd["output"].split("\n")
    if len(lines) > 10:
        bad.append(f"finding {i}: {len(lines)} output lines")
    for line in lines:
        probe = line[:-3] if line.endswith("...") else line
        if probe.strip() not in transcript:
            bad.append(f"finding {i}: not in the transcript: {line[:80]!r}")
if not all(isinstance(h, str) for h in report["held"]):
    bad.append("held: not all text")

CITED = [  # (file, first line, last line, text that must be in those lines)
    ("proto/driver.py", 520, 521, "self.rides[plan[1]] = (tx.txid, 0, tx.vout[0].value)"),
    ("proto/driver.py", 513, 518, "ride = self._ride(plan[1])"),
    ("proto/driver.py", 513, 518, "was not accepted"),
    ("proto/driver.py", 514, 514, "if ride is not None or coin[2] > FEE:"),
    ("proto/driver.py", 514, 521, "self.rides[plan[1]] = (tx.txid, 0, tx.vout[0].value)"),
    ("proto/driver.py", 379, 379, "self.rides.setdefault(tx.txid, (tx.txid, 1, tx.vout[1].value))"),
    ("proto/driver.py", 161, 161, "self.longest_wait = books.window - answer_margin - settle_margin"),
    ("proto/driver.py", 319, 321, "no payment starts until it has one (rule D5)"),
    ("proto/driver.py", 461, 471, "if note_hash is not None and tag is not None:"),
    ("proto/driver.py", 122, 123, "self.spk = p2wsh(self.script)"),
    ("proto/driver.py", 71, 79, "be paid by a note"),
    ("proto/driver.py", 225, 225, "consent_message(payee.hash())"),
    ("proto/driver.py", 410, 459, "def _pay_again"),
    ("proto/receipts.py", 457, 460, "tx.vout[0] = TxOut(value + coin[2] - FEE, dest_spk)"),
    ("proto/receipts.py", 324, 333, "def _reads_as_true"),
    ("proto/receipts.py", 124, 159, "note is not in its one canonical form"),
    ("proto/receipts.py", 181, 217, "def note_problem"),
    ("proto/keeper.py", 527, 529, 'return ("ref", txid, vout)'),
    ("proto/keeper.py", 282, 293, "not self._parent_collected(rec)"),
    ("proto/keeper.py", 369, 382, "this note already ended: its secret is known"),
    ("proto/keeper.py", 124, 136, "def _may_name"),
    ("proto/keeper.py", 194, 206, "it is not collected from outside (rule K14)"),
    ("proto/keeper.py", 307, 338, "def pay_own_invoice"),
    ("proto/keeper.py", 399, 410, "def on_chain_payout_abandoned"),
    ("proto/proof.py", 103, 205, "def verify_default_proof"),
    ("proto/watcher.py", 37, 49, "def output_at"),
    ("proto/wallet.py", 67, 131, "def promise_or_gift"),
    ("proto/driver_tests.py", 612, 612, "W = World(marker_min=500, window=12)"),
    ("proto/node_tests_output.txt", 84, 84, "dust"),
    ("docs/THREATS.md", 115, 115, "a keeper short of old coins waits"),
    ("docs/THREATS.md", 179, 179, "For a payment by somebody else it can do neither"),
    ("docs/THREATS.md", 60, 60, "the answer to a small marker is carried by a coin of the keeper's"),
    ("docs/SPEC.md", 329, 331, "confirmed"),
]
for path, first, last, text in CITED:
    with open(os.path.join(ROOT, path)) as f:
        span = "".join(f.readlines()[first - 1:last])
    if text not in span:
        bad.append(f"{path}:{first}-{last} does not hold {text!r}")

# every file:line written in the report's text must be one of the citations checked above
words = json.dumps(report)
found = 0
for m in re.finditer(r"([a-z_]+\.(?:py|txt|md)):(\d+(?:-\d+)?(?:, \d+(?:-\d+)?)*)", words):
    path = m.group(1)
    for part in m.group(2).split(", "):  # "keeper.py:282-293, 369-382" cites two ranges of one file
        a, _, b = part.partition("-")
        first, last = int(a), int(b or a)
        found += 1
        if not any(c[0].endswith(path) and c[1] <= first and last <= c[2] for c in CITED):
            bad.append(f"a citation that is not checked: {path}:{part}")
EXPECTED_CITATIONS = 29  # counted by hand in findings.json, to catch the pattern above missing some
if found != EXPECTED_CITATIONS:
    bad.append(f"{found} file:line citations found in the report, {EXPECTED_CITATIONS} counted by hand")

print("\n".join(bad) if bad else f"report holds: {len(report['findings'])} findings, {len(report['held'])} held, "
      f"{len(CITED)} citations checked")
sys.exit(1 if bad else 0)

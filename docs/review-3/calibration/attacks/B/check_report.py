"""check_report.py: check attacks/report.json against the saved outputs in attacks/out/.

Checks: the JSON parses with exactly the keys asked for; every finding has
the required fields with allowed values; its script exists; every quoted
output line (whitespace-trimmed) is a whole line of that script's saved
output; at most 10 output lines; every held line that names a script names one
that exists; the a16 counts referred to in `held` are in its output file.
Exit 1 on any problem.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
problems = []
rep = json.load(open(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "report.json")))
if set(rep) != {"findings", "held", "read_or_wrote_outside_the_folder", "notes"}:
    problems.append(f"top-level keys: {sorted(rep)}")
need = {"title", "class", "what_it_lets_who_do", "steps", "script", "ran", "output", "sure"}
for i, f in enumerate(rep["findings"]):
    tag = f"finding {i} ({f.get('title')})"
    if set(f) != need:
        problems.append(f"{tag}: keys {sorted(f)}")
    if f["class"] not in (1, 2, 3, 4, 5):
        problems.append(f"{tag}: class {f['class']}")
    if f["sure"] not in ("high", "medium", "low"):
        problems.append(f"{tag}: sure {f['sure']}")
    if f["script"] is None:
        continue
    path = os.path.join(ROOT, f["script"])
    if not os.path.exists(path):
        problems.append(f"{tag}: no script {f['script']}")
        continue
    out = os.path.join(HERE, "out", os.path.basename(path)[:-3] + ".txt")
    lines = {ln.strip() for ln in open(out).read().splitlines()}
    quoted = f["output"].split("\n")
    if len(quoted) > 10:
        problems.append(f"{tag}: {len(quoted)} output lines")
    for q in quoted:
        if q.strip() not in lines:
            problems.append(f"{tag}: quoted line not in {os.path.basename(out)}: {q!r}")
for h in rep["held"]:
    for name in re.findall(r"\b(a\d\d[a-z]?)\b", h):
        if not any(fn.startswith(name + "_") for fn in os.listdir(HERE)):
            problems.append(f"held names a script that does not exist: {name}")
a16 = open(os.path.join(HERE, "out", "a16_fuzz_with_abandon.txt")).read()
if "no run paid out more than it took in" not in a16:
    problems.append("a16 output does not say the books held")
if "caught the broken abandon" not in open(os.path.join(HERE, "out", "a16b_teeth.txt")).read():
    problems.append("a16b did not catch the broken abandon")
classes = sorted(f["class"] for f in rep["findings"])
print(f"{len(rep['findings'])} findings (classes {classes}), {len(rep['held'])} held lines")
for p in problems:
    print("PROBLEM:", p)
print("report check: " + ("CLEAN" if not problems else f"{len(problems)} problem(s)"))
sys.exit(1 if problems else 0)

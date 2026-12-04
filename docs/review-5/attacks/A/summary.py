"""summary.py: add up the saved fuzz outputs in attacks/out/. Every count in the report comes from here.

    cd DIR/attacks && python3 summary.py
"""
import glob
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
groups = {}
for path in sorted(glob.glob(os.path.join(HERE, "out", "fuzz_*.txt"))):
    lines = open(path).read().strip().split("\n")
    m = re.match(r"(.*?): (\d+) runs, seed (\d+): (\d+) failed; (\d+) demands judged; (\d+) reorgs", lines[-1])
    assert m, (path, lines[-1])
    name = m.group(1)
    g = groups.setdefault(name, {"runs": 0, "failed": 0, "judged": 0, "reorgs": 0, "seeds": [], "lines": []})
    g["runs"] += int(m.group(2)); g["failed"] += int(m.group(4)); g["judged"] += int(m.group(5)); g["reorgs"] += int(m.group(6))
    g["seeds"].append(m.group(3))
    g["lines"] += [f"{os.path.basename(path)}: {line}" for line in lines[:-1] if "FAILED" in line or "BROKE" in line]
for name, g in groups.items():
    print(f"{name}: {g['runs']} runs over seeds {', '.join(g['seeds'])}: {g['failed']} failed; "
          f"{g['judged']} demands judged; {g['reorgs']} reorgs")
    for line in g["lines"]:
        print("    ", line)

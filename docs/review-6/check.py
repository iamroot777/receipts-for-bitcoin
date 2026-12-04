#!/usr/bin/env python3
"""check.py: the record of the sixth review pass, checked as far as a machine can.

    python3 docs/review-6/check.py            print the count, and fail if README.md does not hold it
    python3 docs/review-6/check.py --write    print it and put it into README.md

What is in this folder:

    prompt.txt                  the words every reader was given: the third pass's, with one sentence that names the reader's own folder
    predicted.json              what the agent expected, written before any reader started
    tree-as-reviewed.tar.gz     exactly the files the readers were given
    reports/X.json              each reader's reply, word for word
    attacks/X/                  the scripts that reader wrote and ran, and their outputs
    attacks/the-agent/          the agent's own script for hole 43, and what it printed on the model and on Bitcoin Core
    judged.json                 the agent's reading of every finding, with a reason for each call

A machine cannot tell whether a finding is real, so judged.json is written by hand. This file checks
that every finding of every reply is judged once and under its own title, that nothing is judged that
was not reported, and that every new one names the hole it is in docs/THREATS.md. The count in README.md
comes from here.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BEGIN, END = "<!-- count:begin -->", "<!-- count:end -->"


def load(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as f:
        return json.load(f)


def count():
    judged, lines, holes = load("judged.json"), [], {}
    with open(os.path.join(HERE, "..", "THREATS.md"), encoding="utf-8") as f:
        listed = {int(line.split("|")[1]) for line in f if line.startswith("| ") and line.split("|")[1].strip().isdigit()}
    replies = {name[:-5]: load("reports", name) for name in sorted(os.listdir(os.path.join(HERE, "reports")))
               if name.endswith(".json")}
    for extra in set(judged["readers"]) - set(replies):
        sys.exit(f"judged.json judges reader {extra}, and there is no such reply")
    total = 0
    for reader, reply in replies.items():
        found, calls = reply["reply"]["findings"], judged["readers"].get(reader, [])
        if len(found) != len(calls):
            sys.exit(f"reader {reader} has {len(found)} findings and judged.json judges {len(calls)}")
        for f, c in zip(found, calls):
            if not f["title"].startswith(c["title"]):
                sys.exit(f"reader {reader}: judged {c['title']!r} where the reply has {f['title']!r}")
            if c.get("is") not in judged["words"] or not c.get("why") or not c.get("done"):
                sys.exit(f"reader {reader}: {c['title']!r} needs a call from the list, a reason and what was done")
            if (c["is"] == "new") != (c.get("hole") in listed):
                sys.exit(f"reader {reader}: {c['title']!r} is {c['is']} and names hole {c.get('hole')}")
            if c["is"] == "new":
                holes.setdefault(c["hole"], set()).add(reader)
        new = sum(c["is"] == "new" for c in calls)
        total += new
        ran = sum(1 for f in found if f.get("ran"))
        lines.append(f"Reader {reader} ({reply['model']}): {len(found)} findings, {ran} of them run, {new} new. "
                     f"Attacks it tried that held: {len(reply['reply'].get('held', []))}.")
    lines.append("")
    lines.append(f"New things reported, counting one as often as it was found: {total}.")
    lines.append(f"Different holes: {len(holes)}. Found by all three readers: {sum(len(r) == 3 for r in holes.values())}. By two: "
                 f"{sum(len(r) == 2 for r in holes.values())}. By one: {sum(len(r) == 1 for r in holes.values())}.")
    lines.append("The milestone's rule is a pass that finds nothing new. " +
                 ("This pass found nothing new." if total == 0 else "This pass found new things, so it is not that pass."))
    return "\n".join(lines) + "\n"


def main():
    args = set(sys.argv[1:])
    if not args <= {"--write"}:
        sys.exit(__doc__)
    text = count()
    print(text, end="")
    path = os.path.join(HERE, "README.md")
    doc = open(path, encoding="utf-8").read()
    a, b = doc.index(BEGIN) + len(BEGIN), doc.index(END)
    block = "\n```\n" + text + "```\n"
    if "--write" in args:
        open(path, "w", encoding="utf-8").write(doc[:a] + block + doc[b:])
        print("README.md now holds this count")
    elif doc[a:b] != block:
        sys.exit("STALE: README.md does not hold this count. Run: python3 docs/review-6/check.py --write")
    else:
        print("ok  README.md holds this count")


if __name__ == "__main__":
    main()

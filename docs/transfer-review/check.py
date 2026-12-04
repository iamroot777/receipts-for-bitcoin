#!/usr/bin/env python3
"""check.py: the record of the attacks on docs/TRANSFER.md, checked as far as a machine can.

    python3 docs/transfer-review/check.py            print the count, and fail if README.md does not hold it
    python3 docs/transfer-review/check.py --write    print it and put it into README.md

What is in this folder:

    v1/                         the first version of the proposal: the words every reader was given, the text as
                                they read it, and each reader's reply, word for word
    v3/                         the same for the third version, with what the agent expected, written down before
                                any reader started, and the scripts each reader wrote and ran
    judged.json                 the agent's reading of every finding, with a reason for each call

A machine cannot tell whether a finding is real, so judged.json is written by hand. This file checks
that every finding of every reply is judged once and under its own title, and that nothing is judged
that was not reported. The count in README.md comes from here.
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
    judged, lines = load("judged.json"), []
    for version, what in (("v1", "The first version, on paper"), ("v3", "The third version, on paper, with the code as it was beside it")):
        folder = os.path.join(HERE, version, "reports")
        replies = {name[:-5]: load(version, "reports", name) for name in sorted(os.listdir(folder)) if name.endswith(".json")}
        for extra in set(judged[version]) - set(replies):
            sys.exit(f"judged.json judges {version} reader {extra}, and there is no such reply")
        lines.append(what)
        for reader, reply in replies.items():
            found, calls = reply["reply"]["findings"], judged[version].get(reader, [])
            if len(found) != len(calls):
                sys.exit(f"{version} reader {reader} has {len(found)} findings and judged.json judges {len(calls)}")
            for f, c in zip(found, calls):
                if not f["title"].startswith(c["title"]):
                    sys.exit(f"{version} reader {reader}: judged {c['title']!r} where the reply has {f['title']!r}")
                if c.get("is") not in judged["words"] or not c.get("why") or not c.get("done"):
                    sys.exit(f"{version} reader {reader}: {c['title']!r} needs a call from the list, a reason and what was done")
            kinds = {}
            for c in calls:
                kinds[c["is"]] = kinds.get(c["is"], 0) + 1
            ran = sum(1 for f in found if f.get("ran"))
            lines.append(f"   Reader {reader} ({reply['model']}): {len(found)} findings, {ran} of them run; "
                         + "; ".join(f"{kind}: {n}" for kind, n in sorted(kinds.items()))
                         + f". Attacks it tried that held: {len(reply['reply'].get('held', []))}.")
        lines.append("")
    return "\n".join(lines)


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
        sys.exit("STALE: README.md does not hold this count. Run: python3 docs/transfer-review/check.py --write")
    else:
        print("ok  README.md holds this count")


if __name__ == "__main__":
    main()

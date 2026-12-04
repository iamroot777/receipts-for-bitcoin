#!/usr/bin/env python3
"""check.py: the record of the attacks on the first form of docs/GROUP_DEMAND.md, checked as far as a machine can.

    python3 docs/group-review/check.py [DIR]            run reader A's scripts again, count, and fail if anything differs
    python3 docs/group-review/check.py --write [DIR]    the same, and put the count into README.md

DIR is any folder to unpack the code into. Without it a temporary folder is made and removed.
Run it with the interpreter that has the project's one library (.venv).

What is in this folder:

    tree-as-reviewed.tar.gz     exactly the files the readers had: the code as it stood, with the proposal in its first form
    prompt.txt                  the words every reader was given
    predicted.json              what the agent expected, written before any reader started
    reports/X.json              each reader's reply, word for word
    attacks/X/                  the scripts that reader wrote and ran, and what they printed (A: transcript.txt, B: last/)
    judged.json                 the agent's reading of every finding, with a reason for each call

Reader A's eight scripts are run again on the code in the archive, and must print what is saved. They take a second. Reader
B's take ten minutes of seven processors, so they are not: `sh run_all.sh` in a copy of that folder next to the archive's
`proto/` runs them. And every finding of every reply has to be judged once and under its own title. A machine cannot tell
whether a finding is real, so judged.json is written by hand.
"""
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
BEGIN, END = "<!-- count:begin -->", "<!-- count:end -->"


def load(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as f:
        return json.load(f)


def again(where: str) -> bool:
    """Run reader A's scripts on the code in the archive. True if they print what that reader saved."""
    tree = os.path.join(where, "receipts")
    shutil.rmtree(tree, ignore_errors=True)
    with tarfile.open(os.path.join(HERE, "tree-as-reviewed.tar.gz")) as tar:
        tar.extractall(where, filter="data")
    os.symlink(os.path.join(ROOT, "proto", "verifier"), os.path.join(tree, "proto", "verifier"))  # the script checker, built once
    shutil.copytree(os.path.join(HERE, "attacks", "A"), os.path.join(tree, "attacks"), dirs_exist_ok=True)
    run = subprocess.run(["sh", "run_all.sh", sys.executable], cwd=os.path.join(tree, "attacks"), capture_output=True, text=True,
                         env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    with open(os.path.join(HERE, "attacks", "A", "transcript.txt"), encoding="utf-8") as f:
        return run.returncode == 0 and run.stdout == f.read()


def count() -> str:
    judged, lines = load("judged.json"), []
    folder = os.path.join(HERE, "reports")
    replies = {name[:-5]: load("reports", name) for name in sorted(os.listdir(folder)) if name.endswith(".json")}
    if set(judged["readers"]) != set(replies):
        sys.exit(f"judged.json judges {sorted(judged['readers'])}, and the replies are {sorted(replies)}")
    things = {}
    for reader, reply in replies.items():
        found, calls, kinds = reply["reply"]["findings"], judged["readers"][reader], {}
        if len(found) != len(calls):
            sys.exit(f"reader {reader} has {len(found)} findings and judged.json judges {len(calls)}")
        for f, call in zip(found, calls):
            if not f["title"].startswith(call["title"]):
                sys.exit(f"reader {reader}: judged {call['title']!r} where the reply has {f['title']!r}")
            if call.get("is") not in judged["words"] or not call.get("why") or not call.get("done") or not call.get("thing"):
                sys.exit(f"reader {reader}: {call['title']!r} needs a call from the list, what it is about, a reason and what was done")
            kinds[call["is"]] = kinds.get(call["is"], 0) + 1
            for thing in call["thing"]:
                things.setdefault(thing, set()).add(reader)
            script = f.get("script")
            for one in (script or "").replace(" and ", " ").split():
                if not os.path.exists(os.path.join(HERE, "attacks", reader, os.path.basename(one))):
                    sys.exit(f"reader {reader}: {one} is not in attacks/{reader}/")
        lines.append(f"Reader {reader} ({reply['model']}): {len(found)} findings, {sum(1 for f in found if f.get('ran'))} of them run"
                     + "".join(f"; {kind}: {n}" for kind, n in sorted(kinds.items()))
                     + f". Attacks it tried that held: {len(reply['reply'].get('held', []))}.")
    by = [sum(1 for who in things.values() if len(who) == n) for n in (3, 2, 1)]
    lines += ["", f"Different things: {len(things)}. Named by all three readers: {by[0]}. By two: {by[1]}. By one: {by[2]}."]
    return "\n".join(lines) + "\n"


def main():
    args, write = [a for a in sys.argv[1:] if a != "--write"], "--write" in sys.argv[1:]
    if len(args) > 1 or any(a.startswith("-") for a in args):
        sys.exit(__doc__)
    where = args[0] if args else tempfile.mkdtemp(prefix="group-review-")
    os.makedirs(where, exist_ok=True)
    try:
        if not again(where):
            sys.exit("DIFFERS: reader A's scripts no longer print what attacks/A/transcript.txt holds, on the code in the archive")
    finally:
        if not args:
            shutil.rmtree(where, ignore_errors=True)
    print("ok  reader A's eight scripts print what is saved, on the code in the archive")
    text = count()
    print(text, end="")
    path = os.path.join(HERE, "README.md")
    with open(path, encoding="utf-8") as f:
        doc = f.read()
    a, b = doc.index(BEGIN) + len(BEGIN), doc.index(END)
    block = "\n```\n" + text + "```\n"
    if write:
        with open(path, "w", encoding="utf-8") as f:
            f.write(doc[:a] + block + doc[b:])
        print("README.md now holds this count")
    elif doc[a:b] != block:
        sys.exit("STALE: README.md does not hold this count. Run: python3 docs/group-review/check.py --write")
    else:
        print("ok  README.md holds this count")


if __name__ == "__main__":
    main()

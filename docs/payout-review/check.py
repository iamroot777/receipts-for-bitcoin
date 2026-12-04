#!/usr/bin/env python3
"""check.py: the record of the attacks on docs/PAYOUT.md, checked as far as a machine can.

    python3 docs/payout-review/check.py [DIR]            run it all again, and fail if anything differs
    python3 docs/payout-review/check.py --write [DIR]    the same, and put the outputs and the count where they belong

DIR is any folder to unpack the code into. Without it a temporary folder is made and removed.
Run it with the interpreter that has the project's one library (.venv).

What is in this folder:

    tree-as-reviewed.tar.gz     the code as it stood on 2 December 2026, before the proposal was built, with the
                                proposal as the readers were given it: exactly the files they had
    found/                      three scripts the agent wrote before the proposal, and what each printed. Two end
                                in a default for an honest keeper on that code. The third tests a sentence of the
                                spec. They are why the proposal was written
    prompt.txt                  the words every reader was given
    predicted.json              what the agent expected, written before any reader started
    reports/X.json              each reader's reply, word for word
    attacks/X/                  the scripts that reader wrote and ran, and their outputs
    judged.json                 the agent's reading of every finding, with a reason for each call

Two things are checked. The scripts in found/ are run again on the code in the archive, and must print
what is saved next to them. And every finding of every reply is judged once and under its own title.
A machine cannot tell whether a finding is real, so judged.json is written by hand.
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
FOUND = [("a_request_sent_twice.py", ["--once"], "a_request_sent_once_output.txt"),
         ("a_request_sent_twice.py", [], "a_request_sent_twice_output.txt"),
         ("a_coin_freed_one_look_early.py", [], "a_coin_freed_one_look_early_output.txt"),
         ("reorgs_that_keep_an_answer_out.py", [], "reorgs_that_keep_an_answer_out_output.txt")]


def load(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as f:
        return json.load(f)


def found(write: bool, where: str) -> int:
    """Run the scripts in found/ on the code in the archive. Returns how many printed something else than is saved."""
    tree = os.path.join(where, "receipts")
    shutil.rmtree(tree, ignore_errors=True)
    with tarfile.open(os.path.join(HERE, "tree-as-reviewed.tar.gz")) as tar:
        tar.extractall(where, filter="data")
    proto = os.path.join(tree, "proto")
    os.symlink(os.path.join(ROOT, "proto", "verifier"), os.path.join(proto, "verifier"))  # the script checker, built once
    differ = 0
    for script, args, saved in FOUND:
        here, theirs = os.path.join(HERE, "found", script), os.path.join(tree, "docs", "payout-review", "found", script)
        if open(here, encoding="utf-8").read() != open(theirs, encoding="utf-8").read():
            sys.exit(f"found/{script} is not the script the readers were given")
        run = subprocess.run([sys.executable, here, *args], cwd=os.path.join(HERE, "found"), capture_output=True, text=True,
                             env={**os.environ, "RECEIPTS_PROTO": proto, "PYTHONDONTWRITEBYTECODE": "1"})
        if run.returncode != 0:
            sys.exit(f"found/{script} {' '.join(args)} broke:\n{run.stderr[-2000:]}")
        path = os.path.join(HERE, "found", saved)
        if write:
            open(path, "w", encoding="utf-8").write(run.stdout)
        elif not os.path.exists(path) or open(path, encoding="utf-8").read() != run.stdout:
            differ += 1
            print(f"DIFFERS: found/{script} {' '.join(args)} no longer prints what found/{saved} holds")
    return differ


def count() -> str:
    judged, lines = load("judged.json"), []
    folder = os.path.join(HERE, "reports")
    replies = {name[:-5]: load("reports", name) for name in sorted(os.listdir(folder)) if name.endswith(".json")}
    for extra in set(judged["readers"]) - set(replies):
        sys.exit(f"judged.json judges reader {extra}, and there is no such reply")
    kinds_all = {}
    for reader, reply in replies.items():
        found_, calls = reply["reply"]["findings"], judged["readers"].get(reader, [])
        if len(found_) != len(calls):
            sys.exit(f"reader {reader} has {len(found_)} findings and judged.json judges {len(calls)}")
        for f, c in zip(found_, calls):
            if not f["title"].startswith(c["title"]):
                sys.exit(f"reader {reader}: judged {c['title']!r} where the reply has {f['title']!r}")
            if c.get("is") not in judged["words"] or not c.get("why") or not c.get("done"):
                sys.exit(f"reader {reader}: {c['title']!r} needs a call from the list, a reason and what was done")
        kinds = {}
        for c in calls:
            kinds[c["is"]] = kinds.get(c["is"], 0) + 1
            kinds_all[c["is"]] = kinds_all.get(c["is"], 0) + 1
        ran = sum(1 for f in found_ if f.get("ran"))
        lines.append(f"Reader {reader} ({reply['model']}): {len(found_)} findings, {ran} of them run"
                     + "".join(f"; {kind}: {n}" for kind, n in sorted(kinds.items()))
                     + f". Attacks it tried that held: {len(reply['reply'].get('held', []))}.")
    if not replies:
        lines.append("No reader has replied yet.")
    else:
        lines.append("")
        lines.append("All readers: " + ("; ".join(f"{kind}: {n}" for kind, n in sorted(kinds_all.items())) or "no findings") + ".")
    return "\n".join(lines) + "\n"


def main():
    args = [a for a in sys.argv[1:] if a != "--write"]
    write = "--write" in sys.argv[1:]
    if len(args) > 1 or any(a.startswith("-") for a in args):
        sys.exit(__doc__)
    where = args[0] if args else tempfile.mkdtemp(prefix="payout-review-")
    os.makedirs(where, exist_ok=True)
    try:
        differ = found(write, where)
    finally:
        if not args:
            shutil.rmtree(where, ignore_errors=True)
    if differ:
        sys.exit(f"STALE: {differ} of the scripts in found/ print something else. To keep what they print now: --write")
    print(f"ok  the {len(FOUND)} runs of the scripts in found/ print what is saved, on the code in the archive")
    text = count()
    print(text, end="")
    path = os.path.join(HERE, "README.md")
    doc = open(path, encoding="utf-8").read()
    a, b = doc.index(BEGIN) + len(BEGIN), doc.index(END)
    block = "\n```\n" + text + "```\n"
    if write:
        open(path, "w", encoding="utf-8").write(doc[:a] + block + doc[b:])
        print("README.md now holds this count")
    elif doc[a:b] != block:
        sys.exit("STALE: README.md does not hold this count. Run: python3 docs/payout-review/check.py --write")
    else:
        print("ok  README.md holds this count")


if __name__ == "__main__":
    main()

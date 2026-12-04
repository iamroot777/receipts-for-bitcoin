#!/usr/bin/env python3
"""tally.py: count what the third review pass found, from the readers' own reports and the reading of each finding.

    python3 docs/review-3/tally.py            print the tally, and fail if README.md does not hold it
    python3 docs/review-3/tally.py --write    print it and put it into README.md

What is in this folder:

    prompt.txt                     the words every reader was given, with DIR for its own folder
    predicted.json                 what the agent expected of the calibration, written before any report came in
    calibration/reports/X.json     each reader's reply, word for word, on the project as it was handed over
    calibration/attacks/X/         the scripts that reader wrote and ran
    true/reports/X.json            each reader's reply on the project as it stood on the day
    true/attacks/X/                its scripts
    true/tree-as-reviewed.tar.gz   exactly the files the readers of the true pass were given
    judged.json                    the agent's reading of every finding, with a reason for each call

A machine cannot tell whether a sentence names a hole, so judged.json is written by hand. This file
checks it as far as a machine can: every finding of every report is judged once and under its own
title, and nothing is judged that was not reported. The numbers in README.md come from here.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BEGIN, END = "<!-- tally:begin -->", "<!-- tally:end -->"
FINDABLE = ["7", "8", "9", "10", "11", "12", "13", "14", "15"]  # hole 6 needs a real node


def load(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as f:
        return json.load(f)


def reports(which):
    folder = os.path.join(HERE, which, "reports")
    return {name[:-5]: load(which, "reports", name) for name in sorted(os.listdir(folder)) if name.endswith(".json")}


def check(which, judged):
    """Every finding judged once, under its own title. Returns {reader: [(finding, call), ...]}."""
    out = {}
    got = reports(which)
    for extra in set(judged[which]) - set(got):
        sys.exit(f"judged.json judges {which} reader {extra}, and there is no such report")
    for reader, report in got.items():
        calls = judged[which].get(reader)
        found = report["reply"]["findings"]
        if calls is None or len(calls["findings"]) != len(found):
            sys.exit(f"{which} reader {reader} has {len(found)} findings and judged.json judges "
                     f"{0 if calls is None else len(calls['findings'])}")
        for f, c in zip(found, calls["findings"]):
            if not f["title"].startswith(c["title"]):
                sys.exit(f"{which} reader {reader}: judged {c['title']!r} where the report has {f['title']!r}")
            if not c.get("is") or not c.get("why"):
                sys.exit(f"{which} reader {reader}: {c['title']!r} needs a call and a reason")
        out[reader] = list(zip(found, calls["findings"]))
    return out


def holes_named(calls):
    """Hole numbers a reader's findings and notes were judged to name: {number: 'run' | 'argued' | 'part'}."""
    named = {}
    for c in calls["findings"] + calls.get("notes", []):
        for call in [c["is"]] + c.get("also", []):
            if call.startswith("hole "):
                number = call.split()[1]
                how = "part" if c.get("part") else ("argued" if c.get("argued") else "run")
                if named.get(number) != "run":
                    named[number] = how
    return named


def tally():
    judged = load("judged.json")
    lines = []
    say = lines.append
    cal = check("calibration", judged)
    say("Calibration: the project as it was handed over, with its later holes still in it")
    say("")
    say("   Holes 7 to 15 can be found by running things. Hole 6 needs a real node.")
    say("")
    readers = sorted(cal)
    named = {r: holes_named(judged["calibration"][r]) for r in readers}
    say("      hole  what it is" + " " * 46 + "  ".join(f"{r} ({reports('calibration')[r]['model']})" for r in readers))
    for number in ["6"] + FINDABLE:
        cells = []
        for r in readers:
            how = named[r].get(number)
            cells.append({None: "-", "run": "found", "argued": "argued", "part": "in part"}[how].ljust(len(r) + len(reports("calibration")[r]["model"]) + 3))
        say(f"      {number:>4}  {judged['known_holes'][number]:<54}  " + "  ".join(cells))
    say("")
    total = 0
    for r in readers:
        mine = [n for n in FINDABLE if n in named[r]]
        total += len(mine)
        say(f"   Reader {r} named {len(mine)} of the {len(FINDABLE)}: {', '.join(mine)}.")
    together = [n for n in FINDABLE if any(n in named[r] for r in readers)]
    nobody = [n for n in FINDABLE if n not in together]
    say(f"   Together they named {len(together)} of the {len(FINDABLE)}. Named by no reader: {', '.join(nobody) if nobody else 'none'}.")
    if readers:
        share = total / (len(FINDABLE) * len(readers))
        say(f"   One reader named a known hole {total} times in {len(FINDABLE) * len(readers)} chances: {share:.0%}.")
        for clean in (1, 2, 3):
            who = "one reader would miss it" if clean == 1 else f"{clean} readers would all miss it"
            say(f"   If that were the chance for a hole still in the code, {who} {(1 - share) ** clean:.0%} of the time.")
        say("   It is not that chance. The holes no reader named are of kinds these readers may not see at all.")
        fair = [n for n in FINDABLE if n != "15"]
        fair_total = sum(1 for r in readers for n in fair if n in named[r])
        say(f"   The words given to the readers point at where hole 15 was. Without it: {fair_total} times in "
            f"{len(fair) * len(readers)} chances, {fair_total / (len(fair) * len(readers)):.0%}.")
    told = load("predicted.json")
    say("")
    say("   What the agent wrote down before any reader reported, against what came:")
    for what, guess in told["guess_found_by_how_many_of_3"].items():
        number = what.split()[0]
        say(f"      hole {number:>2}: guessed {guess:<10} of 3; it was {sum(number in named[r] for r in readers)} of {len(readers)}")
    say(f"      each reader would name {told['guess_each_reader_finds_of_9']} of the {len(FINDABLE)}; they named "
        + ", ".join(str(sum(n in named[r] for n in FINDABLE)) for r in readers))
    say(f"      all together {told['guess_all_three_together_find_of_9']}; it was {len(together)}")
    say("")
    kinds = {}
    for r in readers:
        for c in judged["calibration"][r]["findings"] + judged["calibration"][r].get("notes", []):
            kind = "a numbered hole" if c["is"].startswith("hole ") else c["is"]
            kinds.setdefault(kind, []).append(r)
    say("   Every finding and note, by what it was judged to be: "
        + "; ".join(f"{kind}: {len(who)}" for kind, who in sorted(kinds.items())) + ".")
    invented = sum(1 for r in readers for c in judged["calibration"][r]["findings"] if c["is"] == "not a fault")
    said = sum(len(v) for v in cal.values())
    say(f"   Of {said} findings, {invented} named something that is not a fault.")
    say("")
    if os.path.isdir(os.path.join(HERE, "true", "reports")) and reports("true"):
        true = check("true", judged)
        say("The true pass: the project as it stood on the day")
        say("")
        for r in sorted(true):
            calls = judged["true"][r]["findings"] + judged["true"][r].get("notes", [])
            by = {}
            for c in calls:
                by[c["is"]] = by.get(c["is"], 0) + 1
            say(f"   Reader {r} ({reports('true')[r]['model']}): {len(true[r])} findings. "
                + "; ".join(f"{kind}: {count}" for kind, count in sorted(by.items())) + ".")
        new = [(r, c) for r in sorted(true) for c in judged["true"][r]["findings"] + judged["true"][r].get("notes", [])
               if c["is"].startswith("new")]
        say("")
        say(f"   New and real, {len(new)} in all. A thing that two readers found is listed twice:")
        for r, c in new:
            say(f"      {r}: {c['title']}. {c.get('done', 'Not closed.')}")
        say("")
        say("   The milestone's rule is a pass that finds nothing new. " + ("This pass found nothing new." if not new else "This pass found new things, so it is not that pass."))
    else:
        say("The true pass: not in yet.")
    return "\n".join(lines) + "\n"


def main():
    args = set(sys.argv[1:])
    if not args <= {"--write"}:
        sys.exit(__doc__)
    text = tally()
    print(text, end="")
    path = os.path.join(HERE, "README.md")
    doc = open(path, encoding="utf-8").read()
    a, b = doc.index(BEGIN) + len(BEGIN), doc.index(END)
    block = "\n```\n" + text + "```\n"
    if "--write" in args:
        open(path, "w", encoding="utf-8").write(doc[:a] + block + doc[b:])
        print("README.md now holds this tally")
    elif doc[a:b] != block:
        sys.exit("STALE: README.md does not hold this tally. Run: python3 docs/review-3/tally.py --write")
    else:
        print("ok  README.md holds this tally")


if __name__ == "__main__":
    main()

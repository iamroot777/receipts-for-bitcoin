"""guards.py: is every guard needed by a test?

    python3 guards.py                 every file listed in MODULES below (about five minutes)
    python3 guards.py driver.py       only the files named, while working on them

mutants.py breaks the rules somebody thought to list. This file takes the
rules as they stand in the code. A guard is an `if` with no `else` whose
whole body is one `raise`, one `return`, or one line that adds a reason to
a list of reasons: a place where the code refuses, or says what is wrong.
Each guard is taken out, alone, in a copy of its file, and that file's tests
are run against the copy: tests.py, or driver_tests.py for the keeper's
software and the stand-in for Lightning. Nothing in this folder is changed.

  needed      without the guard a test fails, or the tests stop with an error
  not needed  every test passes without it

A guard that is not needed is one of two things. Either a test is missing,
or the guard stands behind another check that refuses the same thing first.
The second kind is listed in REASONS below, with what stands in front of it.
This file fails if a guard is not needed and has no reason, and it fails if a
reason is listed for a guard that is needed or is no longer there.

Why an error counts here, when mutants.py calls a crash INVALID. A mutant
there is written by hand and may be broken in itself. A guard taken out
leaves code that still loads and still passes every test that does not reach
it. If the tests then stop, it is because they reached the place where the
guard was.

One at a time is all this does. Two guards that each stand behind the other
would both read as not needed.

A run of the tests that does not end in PATIENCE seconds counts as a test
that fails. Alone on a machine no run comes near that. On a machine that is
busy with much else a run could be that slow, and a guard that no test needs
would then read as needed. So run this where it has the processors to itself.
"""
import ast
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
MODULES = {"keeper.py": "tests.py", "wallet.py": "tests.py", "watcher.py": "tests.py", "receipts.py": "tests.py",
           "proof.py": "tests.py", "driver.py": "driver_tests.py", "lightning.py": "driver_tests.py",
           "group_demand.py": "group_tests.py"}
PATIENCE = 600  # seconds for one run of a test file. The longest takes about half a minute alone.

# (file, function, the guard's first line) -> what refuses the same thing before this guard is reached
REASONS = {
}


def guards(text):
    """Every guard in a file: (function it is in, its first line, first line number, last line number)."""
    lines = text.split("\n")
    found = []

    def refuses(statement) -> bool:
        """A raise, a return, or `reasons.append(...)`."""
        if isinstance(statement, (ast.Raise, ast.Return)):
            return True
        call = statement.value if isinstance(statement, ast.Expr) else None
        return isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "append"

    def walk(node, inside):
        for child in ast.iter_child_nodes(node):
            name = child.name if isinstance(child, (ast.FunctionDef, ast.ClassDef)) else inside
            if (isinstance(child, ast.If) and not child.orelse and len(child.body) == 1 and refuses(child.body[0])
                    and not lines[child.lineno - 1].lstrip().startswith("elif")):  # an elif cannot leave its chain alone
                found.append((inside, lines[child.lineno - 1].strip(), child.lineno, child.end_lineno))
            walk(child, name)

    walk(ast.parse(text), "")
    return sorted(found, key=lambda g: g[2])


def without(text, first, last):
    """The file with one guard replaced by a statement that does nothing, so what is around it still parses."""
    lines = text.split("\n")
    indent = lines[first - 1][:len(lines[first - 1]) - len(lines[first - 1].lstrip())]
    return "\n".join(lines[:first - 1] + [indent + "pass"] + lines[last:])


def tests_pass(module, text) -> bool:
    """Run the tests of one file of this folder, with this text standing in for the file."""
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, module), "w", encoding="utf-8") as f:
            f.write(text)
        code = (f"import sys, runpy; sys.path[:0] = [{tmp!r}, {HERE!r}]; "
                f"runpy.run_path({os.path.join(HERE, MODULES[module])!r}, run_name='__main__')")
        try:
            return subprocess.run([sys.executable, "-c", code], capture_output=True, cwd=tmp, timeout=PATIENCE).returncode == 0
        except subprocess.TimeoutExpired:
            return False  # the tests did not end: the guard was needed for that


def main():
    problems, total, kept = [], 0, 0
    seen = set()
    chosen = [m for m in sys.argv[1:] if m in MODULES] or list(MODULES)
    if len(chosen) != len(sys.argv[1:]) and sys.argv[1:]:
        sys.exit("name files from this list, or none: " + ", ".join(MODULES))
    for module in chosen:
        with open(os.path.join(HERE, module), encoding="utf-8") as f:
            text = f.read()
        if not tests_pass(module, text):
            sys.exit(f"{MODULES[module]} does not pass as things stand. Fix that first: sh run_all.sh")
        found = guards(text)
        with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
            passing = list(pool.map(lambda g: tests_pass(module, without(text, g[2], g[3])), found))
        names = [(module, inside, line) for inside, line, _a, _b in found]
        for key, (inside, line, first, _last), passes in zip(names, found, passing):
            total += 1
            seen.add(key)
            where = f"{module} line {first}, in {inside or 'the file'}: {line}"
            if names.count(key) > 1 and key in REASONS:
                problems.append(f"two guards read alike, so a reason cannot name one of them: {where}")
            elif passes and key not in REASONS:
                print(f"  not needed: {where}")
                problems.append(f"no test needs this guard, and no reason is given for it: {where}")
            elif not passes and key in REASONS:
                problems.append(f"a reason is given for a guard that a test does need: {where}")
            elif passes:
                kept += 1
                print(f"  kept  {module} {inside}: {line[:70]}")
                print(f"        {REASONS[key]}")
        print(f"  ok  {module}: {len(found)} guards")
    for key in sorted(k for k in set(REASONS) - seen if k[0] in chosen):
        problems.append(f"a reason is given for a guard that is not there: {key}")
    for p in problems:
        print(f"  WRONG  {p}")
    if problems:
        print(f"\n{len(problems)} problem(s). Write the missing test, or give the reason in REASONS.")
        sys.exit(1)
    if len(chosen) != len(MODULES):
        print(f"\nThese files only: {', '.join(chosen)}. {total} guards: a test needs {total - kept}.")
        return
    print(f"\n{total} guards: a test needs {total - kept}, and {kept} stand behind another check for a stated reason")


if __name__ == "__main__":
    main()

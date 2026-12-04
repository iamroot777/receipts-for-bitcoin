"""world.py: the test world of driver_tests.py, for the scripts in this folder.

Importing driver_tests.py would run every one of its tests. So this file takes everything that
stands above the first test (the World class and what it needs) and runs only that. Nothing in
proto/ is changed.

The scripts here show faults in the code as it stood on 2 December 2026, before the change that
docs/PAYOUT.md proposes. That code is kept in ../tree-as-reviewed.tar.gz. RECEIPTS_PROTO names the
proto/ folder to run against; ../check.py unpacks the archive and sets it.
"""
import os
import sys

PROTO = os.environ.get("RECEIPTS_PROTO")
if not PROTO:
    sys.exit("Set RECEIPTS_PROTO to a proto/ folder, or run: python3 docs/payout-review/check.py")
sys.path.insert(0, PROTO)
with open(os.path.join(PROTO, "driver_tests.py"), encoding="utf-8") as f:
    head = f.read().split("# ------------------------------------------------------------------ the rules of the driver")[0]
exec(compile(head, "the head of driver_tests.py", "exec"), globals())

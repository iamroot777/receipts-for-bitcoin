#!/bin/sh
# Run every attack file from the start and keep each output in out/. Stops at the first that fails.
#   sh run_all.sh            with python3 on the PATH (it needs the coincurve package)
#   PYTHON=/path/to/python3 sh run_all.sh
# The files change nothing in proto/. a04 takes about four minutes, a05 about two.
set -e
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
mkdir -p out
for f in a01_paper_table a02_reorg_payout_given_up a03_kill_a_deposit a06_a_second_payment_of_the_invoice; do
    echo "== $f"
    "$PY" "$f.py" > "out/$f.txt" 2>&1 || { cat "out/$f.txt"; echo "FAILED: $f"; exit 1; }
    tail -n 3 "out/$f.txt"
done
echo "== a04_random_attacker (5000 runs, twice, after the teeth check)"
"$PY" a04_random_attacker.py 5000 > out/a04_random_attacker.txt 2>&1 || { cat out/a04_random_attacker.txt; echo "FAILED: a04"; exit 1; }
grep -E "noticed|NOTICED|random attacks|BEATEN" out/a04_random_attacker.txt
echo "== a05_random_attacker_on_the_books (30000 runs, after the teeth check)"
"$PY" a05_random_attacker_on_the_books.py 30000 > out/a05_random_attacker_on_the_books.txt 2>&1 || { cat out/a05_random_attacker_on_the_books.txt; echo "FAILED: a05"; exit 1; }
grep -E "noticed|NOTICED|random attacks" out/a05_random_attacker_on_the_books.txt
echo "All six ran to the end. Outputs are in attacks/out/."

#!/bin/sh
# check_all.sh: run every attack script again and keep what each one printed.
#   sh check_all.sh
# Writes outputs/NAME.txt for each script and a one-line result per script to outputs/SUMMARY.txt.
# A script exits 0 only when its own asserts hold, so "ok" means the attack behaved as described.
# Touches nothing in ../proto.
cd "$(dirname "$0")"
PY=python3
export PYTHONDONTWRITEBYTECODE=1
mkdir -p outputs
: > outputs/SUMMARY.txt
for f in a[0-9][0-9]_*.py h[0-9][0-9]_*.py fuzz_teeth.py; do
    name="${f%.py}"
    if timeout 600 "$PY" "$f" > "outputs/$name.txt" 2>&1; then r=ok; else r="FAILED (exit $?)"; fi
    echo "$r  $f" | tee -a outputs/SUMMARY.txt
done

#!/bin/sh
# Long runs of fuzz_gap.py, each with its own output file.
cd "$(dirname "$0")"
PY=python3
export PYTHONDONTWRITEBYTECODE=1
timeout 580 $PY fuzz_gap.py 700 202 > out/long_rich_a.txt 2>&1 &
timeout 580 $PY fuzz_gap.py 700 212 > out/long_rich_b.txt 2>&1 &
timeout 580 $PY fuzz_gap.py 700 203 poor > out/long_poor_a.txt 2>&1 &
timeout 580 $PY fuzz_gap.py 700 213 poor > out/long_poor_b.txt 2>&1 &
timeout 580 $PY fuzz_gap.py 700 204 poor asis > out/long_poor_asis.txt 2>&1 &
timeout 580 $PY fuzz_gap.py 700 205 leaves_out > out/long_leaves_out.txt 2>&1 &
timeout 580 $PY fuzz_gap.py 700 206 row=4 pay=3 > out/long_row4.txt 2>&1 &
wait

#!/bin/sh
# Runs every script of this review from the start. Each one asserts what the report says of it, and stops if it is not so.
# Use: sh run_all.sh /path/to/python3   (the interpreter that has coincurve)
PY=${1:-python3}
cd "$(dirname "$0")" || exit 1
for s in a1_wrap a2_future_note a3_headers_only a4_list_forms a5_other_chain a6_table a7_row h_script_held; do
    echo "== $s.py"
    "$PY" "$s.py" || { echo "FAILED: $s.py"; exit 1; }
    echo
done
echo "all eight ran, and every assert in them held"

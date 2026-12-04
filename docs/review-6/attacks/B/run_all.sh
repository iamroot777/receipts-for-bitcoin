#!/bin/sh
# Every attack script once, each with its output in out/. Fails if one does not end as it says it does.
cd "$(dirname "$0")"
PY=python3
export PYTHONDONTWRITEBYTECODE=1
mkdir -p out
for f in a*.py held.py faults.py; do
    n=$(basename "$f" .py)
    if timeout 300 $PY "$f" > "out/$n.txt" 2>&1; then echo "ok      $f"; else echo "FAILED  $f"; tail -3 "out/$n.txt"; fi
done
timeout 300 $PY faults.py patched > out/faults_patched.txt 2>&1 && echo "ok      faults.py patched"
timeout 300 $PY fuzz_proof.py 60000 5 > out/fuzz_proof.txt 2>&1 && echo "ok      fuzz_proof.py"

#!/bin/sh
# Run every attack script and keep each output next to it, as attacks/out/<name>.txt
cd "$(dirname "$0")"
mkdir -p out
for f in a*.py; do
  PYTHONDONTWRITEBYTECODE=1 python3 "$f" > "out/${f%.py}.txt" 2>&1
  echo "$? $f"
done

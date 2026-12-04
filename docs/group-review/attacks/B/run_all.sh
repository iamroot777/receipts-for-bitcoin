#!/bin/sh
# Every script of this review, from the start, JOBS at a time. Outputs go to the folder "last" next to this file.
cd "$(dirname "$0")" || exit 1
PY=${PY:-python3}
export PY PYTHONDONTWRITEBYTECODE=1
mkdir -p last
gcc -O3 -march=native -pthread grind.c -o grind || echo "no grind: case 4 of a8 is not run"
{
  for f in a14 a7 a5 a8 a0 a1 a2 a3 a4 a6 a10 a11 a12 a13 a15 a16 a17 a18 a19; do echo "$f"; done
  for s in 501 502 503 504 505 506 507 508 509 510 511 512; do echo "a9_plain_$s"; echo "a9_rule_$s"; done
} | xargs -P "${JOBS:-7}" -I{} sh -c '
  case {} in
    a9_plain_*) RUNS=250 SEED=$(echo {} | cut -d_ -f3) "$PY" a9_random_attacker.py > last/{}.txt 2>&1 ;;
    a9_rule_*) FIX=1 RUNS=250 SEED=$(echo {} | cut -d_ -f3) "$PY" a9_random_attacker.py > last/{}.txt 2>&1 ;;
    *) "$PY" {}_*.py > last/{}.txt 2>&1 ;;
  esac
  echo "{} exit $?" > last/{}.status'
echo "all done"
cat last/*.status | sort -V

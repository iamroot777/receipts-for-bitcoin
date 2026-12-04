#!/bin/sh
# Runs every script in attacks/ from the start and saves each output next to it. Usage: sh run_all_attacks.sh PYTHON
set -e
PY=${1:-python3}
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
$PY smoke.py > smoke_output.txt
$PY payment_kept_out.py > payment_kept_out_output.txt
$PY demand_below_request.py > demand_below_request_output.txt
$PY demand_below_request.py --seen >> demand_below_request_output.txt
$PY demand_below_lightning.py > demand_below_lightning_output.txt
$PY demand_below_lightning.py --take >> demand_below_lightning_output.txt
$PY lockout.py > lockout_output.txt
$PY lockout.py --today >> lockout_output.txt
$PY late_and_cut.py > late_and_cut_output.txt
$PY today_small_marker_freeze.py > today_small_marker_freeze_output.txt
$PY today_small_marker_freeze.py --proposal >> today_small_marker_freeze_output.txt
$PY many_at_once.py > many_at_once_output.txt
$PY found_under_proposal.py > found_under_proposal_output.txt 2>&1
$PY fuzz.py 1000 4417 deadline > fuzz_output.txt 2>&1 || true
$PY fuzz.py 1000 99 seen >> fuzz_output.txt 2>&1 || true
$PY fuzz.py 3000 5 deadline >> fuzz_output.txt 2>&1 || true
$PY fuzz.py 3000 6 seen >> fuzz_output.txt 2>&1 || true
$PY replay.py 4417 142 > replay_4417_142_output.txt 2>&1 || true
echo "all attack scripts ran; outputs are in attacks/*_output.txt"

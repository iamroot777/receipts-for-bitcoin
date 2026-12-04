#!/bin/sh
# Runs every script of this review from the start and keeps each output in attacks/out/NAME.txt.
#   sh attacks/run_all.sh
# PYTHON names the interpreter (it needs the coincurve package). Nothing outside this folder is written.
set -e
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
mkdir -p out
run() {  # run NAME ARGS...
    name="$1"
    shift
    out="out/$(echo "$name $*" | tr ' ,' '__' | sed 's/_*$//').txt"
    if "$PY" "$name.py" "$@" > "$out" 2>&1; then
        echo "ran     $name $*   -> attacks/$out"
    else
        cat "$out"
        echo "FAILED  $name $*"
        exit 1
    fi
}
run 01_sanity
run 02_many_notes_at_once
run 03_a_row_dropped
run 03_a_row_dropped 14
run 04_one_answer_waits_behind_another
run 05_a_note_signed_before
run 06_requests_kept_out
run 07_reorgs_that_keep_the_payment_out
run 08_fuzz 2000 4417
run 08_fuzz 1000 900000 "payments first"
run 08b_does_the_random_attacker_notice unburied
run 08b_does_the_random_attacker_notice forget
run 08b_does_the_random_attacker_notice longer
run 09_as_far_as_the_value_goes
run 10_the_spare_block
run 11_what_a_file_can_show
run 12_cuts_below_the_line
run 13_fuzz_buried_in_time 2000 700000 0
run 13_fuzz_buried_in_time 3000 500000 1
run 13b_trace_a_seed 500111 1 22 35
run 13b_trace_a_seed 502412 1 23 36
run 14_a_reorg_two_blocks_deeper
run 15_the_column_today
# the three scripts the proposal cites, against today's code
for f in a_request_sent_twice a_coin_freed_one_look_early reorgs_that_keep_an_answer_out; do
    (cd ../docs/payout-review/found && RECEIPTS_PROTO="$(cd ../../../proto && pwd)" "$PY" "$f.py") > "out/found_$f.txt" 2>&1
    echo "ran     found/$f   -> attacks/out/found_$f.txt"
done
(cd ../docs/payout-review/found && RECEIPTS_PROTO="$(cd ../../../proto && pwd)" "$PY" a_request_sent_twice.py --once) > out/found_a_request_sent_twice_once.txt 2>&1
echo "ran     found/a_request_sent_twice --once   -> attacks/out/found_a_request_sent_twice_once.txt"
echo "every script ran"

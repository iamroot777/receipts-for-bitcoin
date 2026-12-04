"""check_report.py: every figure and verdict the reviewer's report quotes, held against the saved outputs in attacks/out/.

    sh attacks/run_all.sh && python3 attacks/check_report.py

Each line below is (output file, words that must be in it). It fails on the first one that is not there.
"""
import os
import sys

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
QUOTED = [
    ("01_sanity", "the short version behaves as the proposal says"),
    ("01_sanity", "a_request_sent_twice.py against the proposal: the second copy changes nothing"),
    ("01_sanity", "a_coin_freed_one_look_early.py against the proposal"),
    ("01_sanity", "ok  hole 21 against the proposal"),
    ("01_sanity", "ok  hole 26 against the proposal"),
    ("01_sanity", "ok  after a reorg that took the demand away for good, the same payment is back and no other road is open"),
    ("02_many_notes_at_once", "        24  no                 9 notes                             9 notes                   none up to 16"),
    ("02_many_notes_at_once", "        15  yes                6 notes                             6 notes                   none up to 16"),
    ("02_many_notes_at_once", "leaves the answer to note-9 out and puts the take-back in: DEFAULT"),
    ("02_many_notes_at_once", "leaves the answer to note-6 out and puts the take-back in: DEFAULT"),
    ("02_many_notes_at_once", "note-9   demand 57  payment 73  answer 73  take-back valid 81  buried in time"),
    ("03_a_row_dropped", "the answer is in block 38; the take-back is valid in block 41; buried in time: False"),
    ("03_a_row_dropped", "verdict: DEFAULT; at the note's address: 50000 sats"),
    ("03_a_row_dropped", "the answer is in block 35; the take-back is valid in block 41; buried in time: True"),
    ("03_a_row_dropped_14", "the answer is in block 39; the take-back is valid in block 43; buried in time: True"),
    ("04_one_answer_waits_behind_another", "X's demand in block 38, X paid in block 51, answered in block 55; take-back valid in block 58; buried in time: False"),
    ("04_one_answer_waits_behind_another", "verdicts: X DEFAULT, Y PAID EARLIER and PAID EARLIER; at X's address: 50000 sats"),
    ("04_one_answer_waits_behind_another", "X's demand in block 38, X paid in block 49, answered in block 53; take-back valid in block 58; buried in time: True"),
    ("04_one_answer_waits_behind_another", "verdicts: X PAID, Y PAID and PAID EARLIER"),
    ("05_a_note_signed_before", "the proposal, a note with a window of 9: demand in block 21, paid in block 25, answer in block 29, take-back valid in block 30: NOT buried in time. A reorg of 1 out and 2 in puts the take-back in. Verdict DEFAULT"),
    ("05_a_note_signed_before", "the proposal, a note with a window of 10:"),
    ("05_a_note_signed_before", "the proposal, a note with a window of 11: demand in block 23, paid in block 27, answer in block 31, take-back valid in block 34: NOT buried in time. A reorg of 3 out and 4 in puts the take-back in. Verdict DEFAULT"),
    ("05_a_note_signed_before", "the proposal, a note with a window of 12: demand in block 24, paid in block 28, answer in block 32, take-back valid in block 36: buried in time. Verdict PAID EARLIER"),
    ("05_a_note_signed_before", "today's software, a note with a window of 9: demand in block 21, paid in block 25, answer in block 25, take-back valid in block 30: buried in time. Verdict PAID"),
    ("06_requests_kept_out", "the proposal: for 90 blocks, 5 payments of one note held and let fail, every request of the honest user refused (180 tries); transactions the attacker paid for: 0"),
    ("06_requests_kept_out", "PAID EARLIER, buried in time: True. It cost the honest user a marker of 1500 sats and a fee"),
    ("06_requests_kept_out", "eight notes of 1,000 sats held the same way keep nobody out"),
    ("06_requests_kept_out", "today's software: eight notes of 1,000 sats, each payment held and let fail: for 66 blocks every request of the honest user refused (132 tries, rule D12); transactions the attacker paid for: 0"),
    ("07_reorgs_that_keep_the_payment_out", "window 13, the proposal: demand in block 28; 3 reorgs, verdict DEFAULT"),
    ("07_reorgs_that_keep_the_payment_out", "window 13, today's software: demand in block 28; 4 reorgs, verdict DEFAULT"),
    ("07_reorgs_that_keep_the_payment_out", "window 20, the proposal: demand in block 35; 4 reorgs, verdict DEFAULT"),
    ("07_reorgs_that_keep_the_payment_out", "window 20, today's software: demand in block 35; 5 reorgs, verdict DEFAULT"),
    ("07_reorgs_that_keep_the_payment_out", "payment in block 29 taken out by 3 blocks, 4 in"),
    ("08_fuzz_2000_4417", "2000 random attacks on the short version of the proposal (order of work: as found; windows 13, 14, 20, 30): 0 failed"),
    ("08_fuzz_1000_900000_payments_first", "1000 random attacks on the short version of the proposal (order of work: payments first; windows 13, 14, 20, 30): 0 failed"),
    ("08b_does_the_random_attacker_notice_unburied", "mutant 'unburied': 13 of 600 random attacks noticed it"),
    ("08b_does_the_random_attacker_notice_forget", "mutant 'forget': 29 of 600 random attacks noticed it"),
    ("08b_does_the_random_attacker_notice_longer", "mutant 'longer': 0 of 600 random attacks noticed it"),
    ("09_as_far_as_the_value_goes", "the proposal, one coin, N = 4: 4 answers buried in time"),
    ("09_as_far_as_the_value_goes", "the proposal, one coin, N = 5: 0 answers buried in time, 5 in the chain but not buried in time"),
    ("09_as_far_as_the_value_goes", "the proposal, one coin, N = 7: 0 answers buried in time, 0 in the chain but not buried in time, 7 not in the chain when the take-back is valid"),
    ("09_as_far_as_the_value_goes", "today's software, 7 coins, N = 7: 7 answers buried in time"),
    ("09_as_far_as_the_value_goes", "verdicts: 1 DEFAULT, 12 PAID EARLIER; paid on the chain: 13 of 13"),
    ("09_as_far_as_the_value_goes", "verdicts: 13 PAID; paid on the chain: 13 of 13"),
    ("09_as_far_as_the_value_goes", "the proposal: the payments started at 54 and ran out at 67. (demand, marker spent, take-back valid): (55, 80, 80) (56, 82, 81) (57, 83, 82)"),
    ("09_as_far_as_the_value_goes", "markers spent in or after the block in which the take-back was valid: 13 of 13"),
    ("09_as_far_as_the_value_goes", "markers spent in or after the block in which the take-back was valid: 0 of 13"),
    ("10_the_spare_block", "the proposal, as counted                         : S = 34, wait 8; demand 32, paid 43, answer 47, take-back valid 52; buried in time (1 to spare). A reorg of 3 blocks at the last moment does not reach it: PAID EARLIER"),
    ("10_the_spare_block", "the proposal, late                               : S = 34, wait 8; demand 32, paid 44, answer 48, take-back valid 52; buried in time (0 to spare)"),
    ("10_the_spare_block", "the proposal, small marker, cut when answer is due: S = 34, wait 8; demand 32, paid 43, answer 48, take-back valid 52; buried in time (0 to spare)"),
    ("10_the_spare_block", "the proposal, late, cut when answer is due       : S = 34, wait 8; demand 32, paid 44, answer 49, take-back valid 52; NOT buried in time. A reorg of 3 out, 4 in: DEFAULT"),
    ("10_the_spare_block", "the proposal, late, cut when first seen          : S = 34, wait 8; demand 32, paid 44, answer 48, take-back valid 52; buried in time (0 to spare)"),
    ("10_the_spare_block", "today's software, late, small marker             : S = 34, wait 12; demand 32, paid 48, answer 48, take-back valid 52; buried in time (0 to spare). A reorg of 3 blocks at the last moment does not reach it: PAID"),
    ("10_the_spare_block", "the proposal, the same, and late                  : S = 34, wait 6; demand 32, paid 44, answer 48, take-back valid 52; buried in time (0 to spare)"),
    ("11_what_a_file_can_show", "today's software: the watcher says PAID; transactions of the keeper's: [253] vbytes, 253 in all"),
    ("11_what_a_file_can_show", "the proposal: the watcher says PAID EARLIER; transactions of the keeper's: [165, 191] vbytes, 356 in all"),
    ("11_what_a_file_can_show", "a checker with headers only: this is not a default. The marker's spend reads as: NEEDS THE CHAIN"),
    ("11_what_a_file_can_show", "a checker with headers only: this is not a default. The marker's spend reads as: PAID: keeper paid 50000 sats"),
    ("12_cuts_below_the_line", "the proposal, 8 coins: the large note (7,946,940 sats) is paid on request"),
    ("12_cuts_below_the_line", "after that request the keeper can spend 52,460 sats, and rule 4 keeps 52,130 back for note X"),
    ("12_cuts_below_the_line", "with everything those answers left buried, the keeper can spend 50,360 sats: 700 sats less for each of the three demands"),
    ("12_cuts_below_the_line", "after three answers on the ended note the keeper can spend 50030 sats; note X needs 50930"),
    ("12_cuts_below_the_line", "X: DEFAULT, 0 sats at its address. The three demands on the ended note: ['SETTLED', 'SETTLED', 'SETTLED']"),
    ("12_cuts_below_the_line", "today's software, 8 coins: the request for the large note is refused"),
    ("12_cuts_below_the_line", "X: PAID, 50000 sats at its address. The three demands on the ended note: ['SETTLED', 'SETTLED', 'SETTLED']"),
    ("12_cuts_below_the_line", "X: PAID, 50000 sats at its address. The three demands on the ended note: ['SETTLED', 'SETTLED', 'DEFAULT']"),
    ("13_fuzz_buried_in_time_2000_700000_0", "2000 random attacks, at most 0 reorg(s) each, order of work 'as found': 0 runs with an answer that was not buried R deep"),
    ("13_fuzz_buried_in_time_3000_500000_1", "3000 random attacks, at most 1 reorg(s) each, order of work 'as found': 2 runs with an answer that was not buried R deep before its take-back was valid; 0 runs the attacker itself calls bad"),
    ("13_fuzz_buried_in_time_3000_500000_1", "seed 500111: window 13, 1 reorgs"),
    ("13_fuzz_buried_in_time_3000_500000_1", "seed 502412: window 13, 1 reorgs"),
    ("13b_trace_a_seed_500111_1_22_35", "seed 500111: window 13; a reorg of 3 blocks from tip 31."),
    ("13b_trace_a_seed_500111_1_22_35", "    33: ANSWER (a pointer) to demand c9241d"),
    ("13b_trace_a_seed_502412_1_23_36", "seed 502412: window 13; a reorg of 3 blocks from tip 32."),
    ("13b_trace_a_seed_502412_1_23_36", "    34: ANSWER (a pointer) to demand 740a67"),
    ("14_a_reorg_two_blocks_deeper", "the proposal: paid in block 35, demand in block 36, answer in block 39: PAID EARLIER. A reorg of 5 blocks, 6 in. The demand was taken again by the new chain: True; the old answer: True. Verdict now: DEFAULT (BAD ANSWER); at the note's address: 50000 sats"),
    ("14_a_reorg_two_blocks_deeper", "The demand was taken again by the new chain: True; the old answer: False. Verdict now: PAID EARLIER"),
    ("15_the_column_today", "ok  today, one coin: the second request in a row is refused"),
    ("15_the_column_today", "the answer takes a coin of 1,000,000 sats"),
    ("15_the_column_today", "ok  today, a demand on a large note in place of the request: the two coins set aside are not taken"),
    ("15_the_column_today", "window 20: longest wait today 12, under the proposal 8: 4 blocks less, and R + 1 = 4"),
    ("15_the_column_today", "ok  a payment over Lightning loses R + 1 blocks of its longest wait, not R"),
    ("found_a_request_sent_twice", "verdicts on the two demands: ['PAID', 'DEFAULT']"),
    ("found_a_request_sent_twice_once", "verdicts on the two demands: ['PAID', 'PAID']"),
    ("found_a_coin_freed_one_look_early", "verdict on X's demand: DEFAULT | on Y's: PAID"),
    ("found_reorgs_that_keep_an_answer_out", "reorg 3: the answer was in block 36; 3 blocks out, 4 in; the tip is 39; the take-back is in"),
    ("found_reorgs_that_keep_an_answer_out", "verdict: DEFAULT"),
]
missing = 0
for name, words in QUOTED:
    path = os.path.join(OUT, name + ".txt")
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as why:
        print(f"MISSING FILE {name}.txt: {why}")
        missing += 1
        continue
    if words not in text:
        print(f"NOT IN {name}.txt: {words}")
        missing += 1
print(f"{len(QUOTED) - missing} of {len(QUOTED)} quoted lines are in the saved outputs")
sys.exit(1 if missing else 0)

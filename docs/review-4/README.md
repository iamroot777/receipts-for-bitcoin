# The fourth review pass

Milestone M2 asks for a review pass by fresh readers that finds nothing
new. This was the fourth pass. It was made on 1 December 2026, in the
evening, on the code as it stood after the third pass and after the work on
paying another user.

Two readers, one of each of two models, were given the same words as the
third pass (`prompt.txt`, the third pass's own) and a copy of the code
(`tree-as-reviewed.tar.gz`). The third model of the earlier passes was out
of its usage limit and was not used. What the agent expected was written
down before either reader started (`predicted.json`). What the readers had in
front of them besides is in `docs/READERS.md`.

## The count

`python3 docs/review-4/check.py` prints this, and fails if a finding has no
judgement or the block below is out of date.

<!-- count:begin -->
```
Reader B (opus): 5 findings, 5 of them run, 5 new. Attacks it tried that held: 14.
Reader C (sonnet): 4 findings, 4 of them run, 4 new. Attacks it tried that held: 10.

New things reported, counting one found by both readers twice: 9.
The milestone's rule is a pass that finds nothing new. This pass found new things, so it is not that pass.
```
<!-- count:end -->

## What it says

- **It is not the clean pass.** Both readers found holes, all in the
  keeper's software, and nearly all in the code written that day for
  reorgs. The agent had guessed that is where they would be.
- **Both readers found two of the same things**, apart: a reorg that puts a
  demand before a payment started (hole 22), and an answer riding on a coin
  that is gone (hole 23).
- **None of it is in the judge, the note, the default proof or the claim of
  SPEC section 5.** Every finding is about how the keeper's software keeps
  an honest keeper from a default after a reorg or an odd choice by a user.
- **One reader wrote a random attacker with reorgs** (`attacks/C/reorg_fuzz.py`)
  and found no double payment in about 21,000 runs. Every default it found
  was one of the holes above, or the open row for a payment by somebody
  else that a reorg takes away.

Each finding was run by the agent with the reader's own script, on the files
that reader was given, and again on the code as fixed. What was done about
each is in `judged.json`, and in holes 22 to 26 of `docs/THREATS.md`.

## What it does not say

- That the fixes hold. Nobody but their author has attacked them.
- Anything about a real node beyond one check: Bitcoin Core refused an
  answer that left the keeper 329 sats and passed on one that left 330
  (`proto/node_tests.py` section 7).

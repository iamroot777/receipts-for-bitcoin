# The attacks on one demand for many people

The project's method is to attack a rule before building it. This folder is the
record of that for one proposal, `docs/GROUP_DEMAND.md`, in its first form. The
second form is made of what is in here.

Three readers, one of each of three models, were given the words in `prompt.txt`
and a copy of `tree-as-reviewed.tar.gz`: the spec, the threat list, the proposal,
the code, and the transactions of the proposal, which a Bitcoin Core node had
taken. They could run the code and write scripts of their own. They worked from
23:41 on 2 December 2026, for 15, 27 and 97 minutes. What the agent expected was
written down before any of them started (`predicted.json`). What they had in front
of them besides is in `docs/READERS.md`. It was reader B's report that brought it
out.

## The count

`python3 docs/group-review/check.py` runs reader A's scripts again, prints this,
and fails if they print something else, if a finding has no judgement, or if the
block below is out of date.

<!-- count:begin -->
```
Reader A (fable): 11 findings, 6 of them run; a better way: 1; real: 10. Attacks it tried that held: 14.
Reader B (opus): 17 findings, 17 of them run; a better way: 2; real: 15. Attacks it tried that held: 12.
Reader C (sonnet): 7 findings, 3 of them run; real: 5; real in part: 2. Attacks it tried that held: 12.

Different things: 21. Named by all three readers: 5. By two: 7. By one: 9.
```
<!-- count:end -->

## What it says

- **The first form was broken, and by its simplest number.** The marker's script
  added two waits, and Bitcoin reads 16 bits of one. With a long window anybody
  could take the marker in the demand's own block, and an honest keeper was in
  default on every note in the list. All three readers found it. The project knew
  the fault by name: it is hole 7, through another number.
- **Two of the worst need no miner and no reorg.** The first is that one. The
  second is reader B's alone: while the one answer for everybody waits for the
  slowest note, two requests at the right moment make a default of a note that
  could have been shown all along.
- **What stood in the page's own table of attacks was wrong in three places.**
  That somebody who wants a second note to fit an entry can only hope: reader B
  made one in under a minute. That a longer wait for one note harms only that one.
  That "anybody can post for the others, as anybody can post a single demand":
  whoever had paid somebody's invoice could, and with a single demand cannot.
- **Two readers had the better design.** Each found alone that the list can stand
  in a script that is shown when its coin is spent, at a quarter of the price and
  provable to somebody with headers, and that the poster needs no path of their
  own. The second form is theirs, with a deadline in place of a wait and an answer
  in steps.
- **One finding is worth more to the rest of the project than to this page.** A
  pointer that also names the block and the place can be refuted with headers
  alone. That closes the one kind of default that a file cannot show today (SPEC
  12.13). It was reader B's aside, in the last lines of a finding.
- **Three readers spent time on a mistake of the agent's.** It had changed an entry
  from 32 bytes to 36 an hour before, and packed the copy before the command that
  writes the page's table had run. Text and table disagreed.

The agent ran every script of every reader before it judged a finding. Reader A's
printed the same, byte for byte, and so did 41 of reader B's 44 saved outputs. Two
of the others differ in seconds, and one is not in that reader's run. `judged.json`
has the agent's call on each finding, and what was done.

## How the guesses did

From `predicted.json`:

- That something would change, with a chance of nine in ten: right.
- "Five to twelve real findings in all": wrong. See the count.
- A default that an honest keeper did not earn, by way of one answer that waits for
  the slowest: right, and found by two. But the worst was of another kind.
- The marker does not pay for what the keeper has to do, for some make-up of the
  list: right.
- Something is wrong with the path that needs no signature: right. It was the worst.
- No way for a cheating keeper to come out without a default on a note it did not
  pay, if each note is looked at by itself: right. But its default could not be
  shown in one file, and a judge who went by the first published note that fits an
  entry was fooled.
- A list cheaper than 36 bytes a person that is not on the page: right, by two.
- "The 4 bytes are attacked and hold": wrong, in two ways.
- No prior art found: right. They had no network.

## What it does not say

- That the second form holds. Nobody but its author has attacked it.
- That the calls are right. The agent that wrote the proposal judged the findings
  against it.
- Anything about a keeper's software for groups. Reader B wrote one, for the first
  form, and attacked it at random: 3,000 attacks, and no default but by way of the
  findings. The project has none.

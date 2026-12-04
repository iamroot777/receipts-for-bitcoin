# The sixth review pass

Milestone M2 asks for a review pass by fresh readers that finds nothing
new. This was the sixth pass. It was made on the evening of 2 December 2026,
on the code as it stood then. That day the keeper's software had changed
how it pays on the chain (`docs/PAYOUT.md`), the chain model had learned to
hold more than one transaction in a block, and the tests had run on
Bitcoin Core and LND for the first time with the new software
(`docs/BLOCKS.md`). Holes 36 to 42 had been found in that one day, by the
agent and by readers of the plan. Nobody but the agent had read the code that
came of it.

Three readers, one of each of three models, were given the words of the
earlier passes (`prompt.txt`) and a copy of the code
(`tree-as-reviewed.tar.gz`). What the agent expected was written down
before any reader started (`predicted.json`). The readers also had this project's
`CLAUDE.md` in front of them, which said where the code had changed that day. The
agent did not know that then (`docs/READERS.md`).

## The count

`python3 docs/review-6/check.py` prints this, and fails if a finding has no
judgement or the block below is out of date.

<!-- count:begin -->
```
Reader A (fable): 6 findings, 5 of them run, 5 new. Attacks it tried that held: 9.
Reader B (opus): 12 findings, 12 of them run, 12 new. Attacks it tried that held: 12.
Reader C (sonnet): 1 findings, 1 of them run, 1 new. Attacks it tried that held: 12.

New things reported, counting one as often as it was found: 18.
Different holes: 11. Found by all three readers: 1. By two: 3. By one: 7.
The milestone's rule is a pass that finds nothing new. This pass found new things, so it is not that pass.
```
<!-- count:end -->

## What it says

- **It is not the clean pass, and it is not close.** It found more than any
  pass before it: compare the count with those of `docs/review-4/` and
  `docs/review-5/`. While the readers were at work the agent found one more
  hole by itself (43), on Bitcoin Core. Its script and what it printed, on the
  code the readers were given, are in `attacks/the-agent/`.
- **One finding pays a note twice, and needs no attacker.** The keeper's node
  took a payment and gave no reply to the next question. Every note in the
  payment was paid again (hole 48). The reader found it by having every
  question to a node go unanswered in turn. Five passes and the agent's own
  tests had not done that. It is a test of the project now.
- **Six are about time and money under pressure**, and end in a default on a
  keeper that held enough, or in software that is too busy to answer: small
  markers (44, found by all three), a demand that wakes its note (45), a
  payment held on a note with another window (46), refusals that go over
  everything (47), requests that fill the row (49), and an older note with a
  longer window (50).
- **Three are in the adapters, and one is in the wallet**: a dead block kept
  (51), LND's list after a million rows (52), a fee for the user's own hop
  (53), and a wallet that forgot its own hashes (54).
- **None of it is in the note, the judge, the default proof or the claim of
  SPEC section 5.** Every reader looked there first and said so. That is true
  of the last four passes. The first two found holes there (7, and 12 to 14).
  This pass's word on it is worth less than the third's and the fourth's: its
  readers had been told where the new code was (`docs/READERS.md`).
- **Most of them were in plain sight.** The documents had the row of 64
  transactions, the fixed fee limit, the list of a million, the window of the
  day. They said what happens once. The readers asked what happens when
  somebody does it at every block.
- **Four of the eleven were found by more than one reader, apart.** So the
  readers do not simply each see a different thing. Seven were found by one
  reader alone, who worked for 57 minutes where the others took 33 and 22.

Each finding was run by the agent with the reader's own script, on the files
that reader was given, and again on the code as fixed. Four of reader B's
scripts had to be changed to go on attacking the fixed code: two did not
expect a request to be refused, and two spoke to a stub of LND that gives no
pages. What was done about each finding is in `judged.json`, in holes 44 to
54 of `docs/THREATS.md`, and in `docs/LOG.md`.

Reader B also mentioned, and did not count, that a keeper which raises its
smallest note has its own books call every older, smaller note a
contradiction. That is fixed as well.

## How the guesses did

From `predicted.json`, written before any reader started:

- Not the clean pass, with a chance of 1 in 6 for it: right.
- One to four new things from each reader: wrong. There were five, twelve and
  one.
- Most new things in `driver.py`, in paying many notes at once, rule D12's
  sums and the small coins: right for six of the eleven. The others were in
  the books, the two adapters and the wallet.
- Somebody with many small notes or many deposits can still make an honest
  user's demand late or a look long, by another road than holes 40 to 42:
  right, by three roads (44, 47 and 49).
- A reader finds that the chain model is kinder than a real chain in a way
  that hides a fault: half right. A reader found that the model's height can
  never fail to come, and a node's can (48). It was the agent who found that
  the model took a payment that no node would pass on (43).
- No two payments of one note: **wrong**, by two roads (48 and 52). No false
  answer after a reorg the software is built for: right.
- Nobody breaks the judge, the default proof, the wallet's check or the claim
  of SPEC section 5: right but for the wallet. Its check was whole, and the
  list it was given was not (54).
- At least one document says something the code does not do: right. SPEC D7
  said that as many blocks are read again as a note's window, and the code
  read as many as the keeper's window of the day.

## What it does not say

- That the fixes hold. Nobody but their author has attacked them. Among them
  is a rewrite of how the keeper's coins are shared out among the demands.
- How good the readers are. This pass was not measured on a tree with known
  faults, as the third was. It found too much for that question to matter.
- Anything about a public network, fees that move, or an LND with more than
  direct channels.

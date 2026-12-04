# The fifth review pass

Milestone M2 asks for a review pass by fresh readers that finds nothing
new. This was the fifth pass. It was made on 2 December 2026, on the code
as it stood after the fourth pass and the morning's work: rule K7 waiting
for a payment by somebody else to be buried, and reorgs in the project's
own random attacker.

Three readers, one of each of three models, were given the words of the
third and fourth passes, with one sentence added that names the reader's
own folder (`prompt.txt`), and a copy of the code
(`tree-as-reviewed.tar.gz`). What the agent expected was written down
before any reader started (`predicted.json`). What the readers had in front of
them besides is in `docs/READERS.md`.

## The count

`python3 docs/review-5/check.py` prints this, and fails if a finding has no
judgement or the block below is out of date.

<!-- count:begin -->
```
Reader A (fable): 5 findings, 3 of them run, 5 new. Attacks it tried that held: 14.
Reader B (opus): 3 findings, 3 of them run, 3 new. Attacks it tried that held: 13.
Reader C (sonnet): 4 findings, 4 of them run, 3 new. Attacks it tried that held: 9.

New things reported, counting one found by both readers twice: 11.
The milestone's rule is a pass that finds nothing new. This pass found new things, so it is not that pass.
```
<!-- count:end -->

## What it says

- **It is not the clean pass.** Every reader found new things, all in the
  keeper's software, its LND adapter and the wallet's check. One finding
  was a row that `docs/THREATS.md` already had.
- **Two readers found the same hole apart, and it is the worst one found
  so far.** The keeper's LND adapter paid an invoice's text while the
  rules, and the owner's signature, checked the invoice's fields. Anyone
  who had seen one signed request could have the keeper pay any invoice,
  again and again (hole 27, rule D11). Neither reader ran LND; LND's own
  API file says it pays what the text says.
- **Three findings are about time and coins under reorgs** (holes 28, 29
  and 33): a user who drains the keeper's buried coins at the worst moment,
  a second reorg that takes a late answer out, and one coin listed twice.
  **Two are about a reply that is lost**: one closed (hole 34), one left
  open, because closing it rests on what LND does (SPEC 12.21). **Four are
  smaller** (holes 30, 31, 32 and 35).
- **None of it is in the judge, the note, the default proof or the claim
  of SPEC section 5.**
- **One reader found a fault in the project's own random attacker**: its
  reorgs could leave the chain shorter, so that one after another they
  reached deeper than it said. Each reorg now ends one block taller than
  the chain it replaced, as on Bitcoin.

Each finding was run by the agent with the reader's own script, on the
files that reader was given, and again on the code as fixed. What was done
about each is in `judged.json`, in holes 27 to 35 of `docs/THREATS.md`, and
in `docs/LOG.md`.

## How the guesses did

From `predicted.json`, written before any reader started:

- Not the clean pass: right.
- Fewer new things than the fourth pass: wrong. There were more; compare
  the count above with `docs/review-4/README.md`.
- New things, if any, in the keeper's software and its reorg rules, in
  rule K7's buried payments, or in rule K14: half right. Most were in the
  keeper's software. The worst was in the LND adapter, which the agent did
  not name, and none was in K7 or K14.
- A reader would ask who pays when the keeper pays instead of pointing at
  somebody else's unburied payment: wrong. No reader asked.
- No reader breaks the judge, the default proof or the claim of SPEC
  section 5 where the chain is concerned: right.

## What it does not say

- That the fixes hold. Nobody but their author has attacked them.
- Anything about LND beyond its API files. Rule D11 was tested against
  replies shaped as LND's. The run of `proto/ln_tests.py` on three LND
  nodes was made before these changes. It was made again that afternoon,
  after them, with a test of rule D11 on LND itself (`docs/LOG.md`).
- That the random attacker reaches as far as it did this morning. With
  today's changes it no longer notices hole 21 by itself. `mutants.py`
  lists the rules it does notice, and fails if it stops noticing one.

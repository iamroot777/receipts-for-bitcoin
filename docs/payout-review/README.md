# The attacks on the proposal in `docs/PAYOUT.md`

The project's method is to attack a rule before building it. This folder is
the record of that for one change: how the keeper's software pays on the
chain and answers a demand.

## What was found first

On 2 December 2026 the agent read the newest rule of the keeper's software
again, rule D12, which was that morning's fix for hole 28. It wrote three
scripts. Each runs on the code as it stood, which is kept in
`tree-as-reviewed.tar.gz`, and what each printed is saved next to it in
`found/`.

- `found/a_request_sent_twice.py`: a signed request for a payment that is
  under way, sent a second time, freed the coin set aside behind the first.
  The attack of hole 28 then ended in a default again. With `--once` the
  second copy is left out, and nothing goes wrong.
- `found/a_coin_freed_one_look_early.py`: the coin behind a payment was
  freed when the payment failed, before the software had read the block
  that held a demand on the note. With two reorgs, a default.
- `found/reorgs_that_keep_an_answer_out.py`: this one is not a fault of the
  software. Reorgs that each leave the keeper's answer out end in a default,
  where SPEC 12.11 said the software survives any number of them.

The first two are holes 36 and 37 in `docs/THREATS.md`. They are in the
same part of the software as nine holes before them. So the agent did not
patch them, and wrote the proposal. `docs/PAYOUT.md` now tells what was
built. The proposal as the readers were given it is in the archive.

## Who read it

Three fresh readers, one of each of three models. A fresh reader is an agent
that had no part in the work. (This page first said that it had seen nothing of
the project but the folder it is handed. That was wrong: `docs/READERS.md`.)
Each was given the words in `prompt.txt` and a copy of
`tree-as-reviewed.tar.gz`: the spec, the threat list, the proposal, the
code as it stood without the proposal, and the three scripts. Each could
run the code and write scripts of its own. What the agent expected was
written down before any reader started (`predicted.json`).

## The count

`python3 docs/payout-review/check.py` runs the three scripts again, prints
this, and fails if a script prints something else, if a finding has no
judgement, or if the block below is out of date.

<!-- count:begin -->
```
Reader A (fable): 13 findings, 11 of them run; real: 10; real in part: 3. Attacks it tried that held: 13.
Reader B (opus): 8 findings, 6 of them run; real: 4; real in part: 3; real, and in the code as it stood: 1. Attacks it tried that held: 13.
Reader C (sonnet): 7 findings, 6 of them run; not a fault: 1; real: 5; real in part: 1. Attacks it tried that held: 11.

All readers: not a fault: 1; real: 19; real in part: 7; real, and in the code as it stood: 1.
```
<!-- count:end -->

## What it says

Each reader said the same first: it found no way to make the keeper pay a
note twice, no payment that stays stuck, and no answer of the keeper's left
false in the chain by a reorg the software is built for. Each then found
things, and the design changed for them. `docs/PAYOUT.md` tells what was
built for each finding and what was only named, in its last section.
`judged.json` has the agent's call on every finding, with what it ran.

The agent ran every script of every reader again before it judged a
finding, and then ran the scene against the built code. Reader A's scripts
printed, in the agent's run, what that reader had saved, byte for byte.

Several findings rest on one habit the chain model had: every transaction
was a block of its own. Reader A said so and had no node to ask. The agent
asked one: a Bitcoin Core node on regtest took a row of the keeper's
payments, a small coin and the answer that spends it into one block
(`proto/node_tests.py`, section 10). Two findings of that kind were first
pinned as limits and not closed. Then the chain model was changed
(`docs/BLOCKS.md`), and both were gone. `judged.json` says under each
finding what was done at the time, and what became of it after.

## How the guesses did

`predicted.json` was written before any reader started.

- No two payments of one note, no false answer: right, for the reorgs the
  software is built for. Reader A showed a false answer after a deeper
  reorg, which the proposal did not claim to survive and had not named as
  a cost.
- "Two to five real findings in all": wrong. There were several times as
  many (the count above). The places named were among them: the time
  arithmetic for several notes at once, the rule for what a request must
  leave when the keeper is short, and the small coin for an answer. What
  the keeper could spend right after a reorg was not where the fault lay:
  it was how long putting its payments back takes.
- A fee can be raised only through a child, and a node limits rows: said by
  all three readers, as guessed.
- Something the proposal says goes has to stay: right in one place. The
  proposal said a payment is sent once it is signed. The older rule had to
  stay: a transaction the chain refuses outright was never sent.
- A user can keep others' requests refused, and their way out is to
  demand: found by all three.
- "No reader finds the 'Today' column wrong": wrong. Reader B showed that
  one row said too little, and that was a hole in the code as it stood
  (hole 38). The three scripts were not found wrong.
- One chance in four that nothing changes the design: it changed in several
  places.

## What it does not say

- That the built code is sound. The readers attacked the plan, and short
  versions of it that each wrote. Nobody but its author has attacked the
  code.
- That the calls are right. The agent that wrote the proposal judged the
  findings against it. The reasons are written down so that they can be
  checked.
- Anything about a public network, a fee market or a mempool. Every script
  runs on the chain model. One node on regtest was asked one thing.
- Anything about LND. The nodes have not run the changed software.
- That three readers are many. One of each of three models read it once.

# The attacks on the proposal in `docs/TRANSFER.md`

The project's method is to attack a rule before building it. This folder is
the record of that for one rule: how one user of a keeper pays another.

Fresh readers were given the spec, the threat list and the proposal, and
were told to break it. A fresh reader is an agent that had no part in the work.
(This page first said that it had seen nothing of the project but the folder it
is handed. That was wrong: `docs/READERS.md`.) Each time there was one reader
of each of three models.

- `v1/`: the first version. Documents only, and nothing to run.
- `v3/`: the third version. The readers also had the code as it then was,
  without the proposal in it, and could try the proposal out in scripts of
  their own. Their scripts are in `v3/attacks/`.
- `judged.json`: how the agent that wrote the proposal read each finding,
  and what was done about it. Each one was checked by that agent first:
  against the text for the first version, and by running the reader's own
  script for the third.

The second version was dropped by its author before anyone read it.

Two readers of each version replied. The third reader of each broke off
before it replied: the first with an error, the second when the agent's
usage limit for that model ran out. The second one's scripts and outputs
are kept in `v3/attacks/A/`, and the agent ran two of them again, with the
same output byte for byte. They are not counted below, because there is no
reply to count. What they showed is under "What it says".

## The count

`python3 docs/transfer-review/check.py` prints this, and fails if a finding
has no judgement or the block below is out of date.

<!-- count:begin -->
```
The first version, on paper
   Reader B (opus): 3 findings, 0 of them run; real: 3. Attacks it tried that held: 14.
   Reader C (sonnet): 4 findings, 0 of them run; real: 4. Attacks it tried that held: 15.

The third version, on paper, with the code as it was beside it
   Reader B (opus): 4 findings, 4 of them run; real: 3; real, and in the code as built: 1. Attacks it tried that held: 11.
   Reader C (sonnet): 3 findings, 3 of them run; real: 2; real in part: 1. Attacks it tried that held: 13.
```
<!-- count:end -->

## What it says

- **Nobody broke the design where the judge sits.** In the third version
  no reader found a way for Alice's pay note to end without Bob's note
  waking, or for Bob to hold his note and its secret and not be able to
  force payment.
- **Every finding on the third version was real, or real in part.** They
  were about the keeper's books and software: an order of two steps, a
  second road to the same secret, a duty no wallet had been given.
- **The largest finding was not about the proposal.** A reader who was
  asked to break a design on paper found a way to make today's code pay
  twice after a reorg (hole 20 in `docs/THREATS.md`). Readers set on that
  code itself, the same day, had not.
- **The reader whose run broke off found two more things.** Another way
  into hole 20, through a coin of the keeper's that was minutes old, which
  rule D9 closes (`v3/attacks/A/a02_reorg_payout_given_up.py`). And that a
  user with a live note of the same size could kill another user's invoice
  again and again, for nothing. It proposed the fix that was built: naming
  an invoice of the keeper's own needs the payee's consent, signed by the
  key of the payee's note (rule D6, `v3/attacks/A/a03_kill_a_deposit.py`).
- **What the agent expected** is in `v3/predicted.json`, written before any
  reader started. It expected one to three findings about the two new
  rules, and none at the judge. It did not expect a hole in the code as
  built.

## What it does not say

- That the built thing is sound. It was attacked on paper. Nobody but its
  author has attacked the code.
- Anything about a Lightning node. No Lightning node has run.
- That a finding was judged rightly. The replies are kept word for word so
  that anyone can judge again.

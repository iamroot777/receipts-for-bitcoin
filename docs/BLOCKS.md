# The chain under the tests: blocks that hold what was handed over, and a real node

Status: **built on 2 December 2026**, the day it was written, after the
readers of `docs/PAYOUT.md` had done. It changes the project's instrument:
the chain model (`proto/chain.py`), and the test world around it. It
changes no rule of the note, the judge or the books. Two things came of it
that were not planned when this was written. The tests of the keeper's
software now run on a Bitcoin Core node as well as on the model. And the
first such run found a hole in the keeper's software (hole 39).

The first half below is the plan as it was written before anything was
built. The second half says what was built and what it showed. Nobody but
its author has read any of it.

## The problem

The chain model takes a block for every transaction it accepts. Its own
first lines say so: "One accepted transaction = one new block, which keeps
heights easy to follow."

A node does not. On 2 December 2026 a Bitcoin Core node on regtest took
three payments in a row, a small coin and the answer that spends it into
one block, and took them back into one block after a reorg
(`node_tests.py`, section 10).

Three things follow from the model's habit, and each has cost the project.

1. **Findings that are the model's.** Readers of the plan for paying on the
   chain found the keeper late where several of its transactions fell due
   together: payments for several notes, answers behind a payment, a small
   coin before its answer, a row of payments to put back. Two of these are
   pinned as limits and not closed, because closing them would build the
   model's habit into the software.
2. **Rules whose only reason is the model.** The keeper's software pays
   before it answers and answers the most urgent demand first. On a node
   the order of what is handed over between two blocks decides nothing.
3. **A blind attacker.** The random attacker moves only between the
   keeper's looks. One look can make many blocks, and nobody moves in them.
   A reader showed that it found none of that reader's first six findings.

## What must be true of the model

1. What is handed over between two blocks can go into the next block
   together, each transaction valid after those before it.
2. Nothing is in the chain before a block holds it. A reorg takes blocks
   away as before.
3. A row of connected transactions that are in no block yet is limited as
   the node limits it, so that the software can be tested at that limit.
4. The model stays stricter than a node nowhere else, and no kinder
   anywhere it was strict for a reason. Every broken-on-purpose version in
   `mutants.py` is still caught, and the scripts in
   `docs/payout-review/found/` still end as they did on the code as it
   stood.
5. A test can still say exactly which block holds what.

## The design

A block can be held open. While it is open, every transaction the model
accepts goes into that one block, the next one. When it is closed, it is a
block like any other, if anything is in it.

- The chain's height is the height of the last closed block.
- A transaction in the open block is found by whoever asks for it, at the
  height the block will have. Its outputs can be spent in the same block.
  A wait counted in blocks is not over for them.
- At most 64 connected transactions go into one open block: the number the
  node took (`node_tests.py`, section 10). One more is refused, with the
  node's own word for it. (As built, this holds for what the keeper's
  software hands over, and not for a miner: see below.)
- Outside an open block a transaction still gets a block of its own, as
  now. So a test that hands over a user's demand and then lets the keeper
  look reads as before.

The test world opens a block for each look of the keeper: everything the
keeper's software hands over in one look goes into one block. A test that
wants a user's transaction in the same block opens the block itself.

The keeper's software asks the chain the same questions as before and
hands transactions over the same way.

## What changes for the tests

- Heights. Wherever the keeper handed over two or more transactions in one
  look, there are fewer blocks now. Each such test is read again, not
  patched until it passes.
- The two pinned limits (`the_count_has_one_block_to_spare`, and the test
  of a row of payments that a reorg took out) should turn from
  a default into an answer in time, where the cause was a block for each
  transaction. If one does not, it is not the model's doing, and it is a
  finding.
- The random attacker moves after every block, with nothing else changed.

## How the change is checked before it is trusted

The danger of a kinder instrument is that it stops seeing faults.

1. Every broken-on-purpose version in `mutants.py` must still be caught.
   One that is no longer caught is listed with the reason: either the rule
   it breaks had no reason but the model, or the instrument went blind.
2. The scripts in `docs/payout-review/found/` and the readers' scripts in
   `docs/payout-review/attacks/` run on the code as it stood. The first
   are run on the new model against that old code: the two holes must
   still show.
3. The random attacker is asked again which broken rules it notices by
   itself, before and after.

## What it showed

Built as planned: `Chain.block` in `proto/chain.py`, and one door for a
look of the keeper in the test world (`World.look` in
`proto/driver_tests.py`).

- **Most tests did not care.** Of the 57 groups of tests of the keeper's
  software, 53 passed unchanged with every look in one block. The four
  that did not were the four that pinned the model's habit.
- **Both pinned limits were the model's.** A note whose payment stands
  third in a row that a reorg took out is answered in time at the smallest
  window (`payments_a_reorg_took_out_go_back_in_one_block`). A small coin
  for an answer costs no block, so a keeper that hears one block late is
  in time with a small marker as with a large one
  (`the_count_has_one_block_to_spare`).
- **One rule went, and came back.** Handling the demand whose window ends
  first before the others decided nothing once one block takes the answers,
  and was taken out with its test. Reading the code again the same evening,
  the agent saw what it does still decide: a keeper that holds too little
  for every demand pays first the one that can wait least. It is back, for
  that reason and with a test of it.
- **One rule kept a reason, at the limit.** The keeper hands over its
  payment before its answers. That decides something only when more
  transactions hang together than a node takes: many answers with small
  markers that are due at once fill the row, and a payment handed over after
  them waits a block (`at_the_limit_of_a_row_the_payment_goes_first`).
- **The software was run at the limit for the first time.** A 65th request
  between two blocks is refused with nothing sent and paid after the
  block. A row of 65 that a reorg took out goes back as 64 and one
  (`a_row_longer_than_a_node_takes_waits_for_a_block`). What that limit lets
  an attacker do was not looked at then. The readers of the sixth review did,
  and found holes 44 and 49 in it.
- **The instrument still sees what it saw.** Every broken-on-purpose
  version in `proto/mutants.py` is caught, the model's own limit among
  them. The three scripts in `docs/payout-review/found/`, run against the
  code as it stood with every look in one block, print what they printed
  before, byte for byte: both holes show.
- **The attackers saw no more than before.** A reader had shown that the
  random attacker found none of that reader's first six findings, and the
  agent had put that down to looks that were many blocks long. It was
  asked again which broken rules it notices by itself, on the code before
  the change and after it. The answer was the same for every rule.

So the attacker was looked at itself. It judged verdicts. An answer that
comes late reads as a good verdict until one more reorg puts the take-back
in its place, so lateness was invisible to it. Two things were changed.

- It checks what rule D5 promises: every answer is buried before the
  user's take-back is valid, with a block to spare.
- One of its moves is the worst that is known against the clock: a demand
  kept back, a payment over Lightning held to its last block, and a reorg
  that puts the demand below the payment's start. Everything else around
  that stays random. Left to chance it did not reach the limit.

With both, the tightest answer in the saved run has exactly the one block
to spare that the count in SPEC section 15 gives, and the attacker notices
by itself when either reorg margin of rule D5 is taken out, and when a
payment is pointed at before it is buried.

The first version of the sharper check failed the right code. The fault was
the attacker's: some of its moves made two blocks at once, so a keeper that
is meant to look at every block missed one. Users now hold their coins
before they demand, as they do on a chain.

**A keeper that holds little.** The attacker's keeper held far more than it
was ever asked for, and rule D12 decided nothing for it. A third kind of
random attack plays a keeper that is always nearly short. The test reckons
from the chain what every note under way may need, and holds it against
what each granted request and each payment leaves. It notices within a
hundred runs when rule D12 is off, and, with several hundred, gaps in it
that had been found only by reading.

`proto/mutants.py` lists what each kind of attack notices by itself, and
fails if it stops noticing one. Most of rules D7, D8 and D9 none of them
notices: only their own tests do. And none of them plays a crowd. Holes 40
and 41, which take hundreds of demands in one block, were found by reading.

## The same tests on a node

With one door for every look of the keeper, little was left that tied the
tests to the model. So they were run on Bitcoin Core on regtest:
`python3 driver_tests.py --node`, with `MinerChain` and `KeepersNode` in
`proto/node_chain.py`.

- **The test is the only miner.** A block holds what the test says, by
  `generateblock`, whatever waits in the node's mempool. What users and
  miners hand over goes straight into a block, by Bitcoin's own rules.
- **The keeper's software has a node.** What it hands over goes through
  the node's relay rules (`sendrawtransaction`) and waits in the mempool.
  The next block takes it: the miner is honest to the keeper, except in a
  reorg. The software sees the blocks, and its own transactions that wait.
  It does not act on what others have in the mempool.
- **The node makes the reorgs** (`invalidateblock`), and puts what they
  took out back into its mempool, as it would anywhere.

What the first run showed. DIRECT EXECUTION, on Bitcoin Core 32.1.

- All but two groups of tests passed as they were, every reorg among them.
- One of the two said only that the node is kinder than the model: a
  payment that a reorg took out waits in the mempool, so the change of it
  can pay the next note before the keeper's software has looked again.
- **The other was hole 39.** The keeper's software paid one fee for any
  number of notes. A node refused a payment for 137 notes, at every block,
  and with it every note that was due in the same look. The chain model
  had no fee rule, so it had taken any number.

Then the model was given what the node had shown it lacked. The keeper's
software sees the model through a node of its own as well
(`chain.KeepersNode`), which refuses what Bitcoin Core refuses from such
software: too low a fee for the size, an output that is dust, and the 65th
transaction in a row that is in no block yet. With that the old code fails
on the model as it did on the node. Each of the three has a
broken-on-purpose version.

## What it does not do

- A transaction that is handed over is in the next block or refused, on the
  model and in the tests on the node. A fee that has become too low, a
  block with no room, a transaction that waits for many blocks or is thrown
  out: none of that is tried.
- The limit on a row is by number and by size. The limit on size (101,000
  vbytes for what hangs together, 100,000 for one transaction) came with
  hole 43, the same evening.
- It does not make the miner an attacker in ordinary blocks. A miner that
  leaves the keeper's transactions out is still played only in a reorg.
- Lightning is the stand-in on both. The keeper's software on LND is
  `proto/ln_tests.py`.
- The adapter that `demo.py` and `ln_tests.py` use (`NodeChain`) still mines
  a block for each transaction.

## What comes after it

The sixth review pass, by readers who had made none of this, was made the
same evening (`docs/review-6/`). What the next block does not take is the
next thing a node can show about the keeper's software: fees that rise, and
a transaction that waits.

# Roadmap, kill tests, and who decides what

The order is deliberate. The cheapest test of the whole idea is a conversation
with people who run mints and wallets, not more code. Code comes first only
as far as it is needed to be taken seriously in that conversation.

## Where it stands (1 December 2026, in the first session on the owner's machine)

| Claim | Status |
| :-- | :-- |
| The scripts are valid Bitcoin | Tested: 101 inputs through Bitcoin Core's v26 interpreter, and the same demo on a Bitcoin Core 32.1 node |
| The waits work | Tested on the node, to the block. Modelled from BIP68 elsewhere |
| Attacks on the chain are rejected, cheating answers are judged right | Tested: 28 demands, 7 rejected transactions, the same on the model and on the node |
| The keeper's books cannot be drained | Tested: 4,000 random attacks. The attacker is every user and payee, and the keeper's own software calling the books wrongly where the books can tell. **Not** where they cannot: the books take the keeper's word that a deposit was collected or a payment failed |
| A missing check would be noticed | Tested: a rule is broken on purpose in 128 ways, each held against every test or attacker that has to notice it: 156 of 156 are caught. And of 219 places where the code refuses, a test needs 219. One at a time only |
| A default fits in one file a phone could check | Tested: 47 false proofs refused. **Not for every default:** an answer that points at nothing needs the chain to refute |
| It works on a real node | Tested on one Bitcoin Core 32.1 node on regtest: the demo, and 112 accepted and 24 rejected transactions in `node_tests.py`. The tests of the keeper's software run there as well: 78 groups of tests and 100 random attacks, with the node's own relay rules, mempool and reorgs (`driver_tests.py --node`). **Not on a public network**, not with fees that move, not with a transaction that waits for more than one block |
| It works over Lightning | Tested against three LND 0.21.8-beta nodes on regtest: 12 tests, with the watcher judging on Bitcoin Core (`proto/ln_tests.py`). One of them shows rule D11 holding on LND itself, and that without it the keeper's node pays a stranger's invoice (hole 27). **Not** through other nodes, not with payments in parts, not with a payment settled on the chain, not with other Lightning software, not on a public network. The keeper's software is also attacked at random against a stand-in, with a miner that leaves nothing of the keeper's out of a new fork: 1,000 random attacks on the keeper's software, 5,204 demands judged, none a default. A miner that leaves its transactions out can make it late, and does nothing worse. A reorg deeper than the software is built for can leave one of its answers false (SPEC 12.11). The random attacker moves only between the keeper's looks, and what it does not see for that is in `THREATS.md` section 6. The chain model takes what the keeper hands over between two blocks into one block (`docs/BLOCKS.md`); fees and a mempool are not modelled |
| One user of a keeper can pay another, and the payee's note cannot be undone | Built on the chain model on 1 December 2026, against the stand-in for Lightning (SPEC 6.8). Attacked on paper before it was built: `docs/TRANSFER.md`. Both random attackers pay this way, and their tests fail if they stop. Run on three LND nodes on regtest as well (`one_user_pays_another_on_a_real_node` in `ln_tests.py`). The move itself is known: a Cashu mint settles its own invoices inside its books (`PRIOR_ART.md` section 13) |
| Somebody else can run it | Tested on machines that start with nothing, made by Docker: `sh try.sh` on Debian 13 and on Ubuntu 24.04 with their own Python and Rust, on Python 3.9, and in the container that the `Dockerfile` builds, run with no network. On each the demo came out byte for byte as the saved run, and every check that needs no node passed. **Not** on macOS or Windows, not on another processor than x86-64, and nobody but the agent has tried |
| Nobody has built this | **Not found**, after a fifth search and an hour among the Cashu developers' papers. The idea of a withdrawal request as an unspent output is from 2013. See `PRIOR_ART.md` |
| A keeper would sign | **Unknown.** Nobody has been asked. Whoever is asked should hear that a note has no last day (SPEC 12.8) |
| It is free of holes | **Unlikely.** 57 have been found, 52 of them in this session. See `THREATS.md` |

## Milestones

### M0. Reproduce (an hour). Done 30 November 2026

`sh proto/run_all.sh` passes on the owner's machine. Record versions in
`LOG.md`. If it does not pass, fix that before anything else.

It passed, with the same outputs byte for byte. Two things were wrong around
it and are fixed: the script could not fail when a test failed, and the
install line in the README does not work on this machine as written.

### M1. A real node (a day)

1. `bitcoind -regtest`, then `python3 proto/demo.py --regtest`.
2. Every verdict in the demo matches. Every rejection comes from the node.
3. Then the things the model cannot show: an answer that needs a fee bump,
   an answer and a take-back racing in the mempool, a reorg under a verdict.

Done when: the demo passes on Bitcoin Core, with the version recorded, and
`THREATS.md` section 5 item 1 is rewritten from what was seen.

Done 30 November 2026, on Bitcoin Core 32.1. `sh proto/run_all.sh --regtest`
repeats all of it. The demo needed no change to pass. The three things the
model cannot show found one hole (pinning, `THREATS.md` hole 6) and put
limits on two claims (`SPEC.md` 7.4). Left over, and not part of M1 as
written: a public test network, other node software, a real fee market.
Not run either, and the first point of the page's third reader on
3 December 2026: a large, cheap spend of the marker that a keeper leaves in
mempools before the window ends, and that the take-back then has to outbid
(`THREATS.md` section 3).

### M2. Adversarial review (two days, can overlap M1)

A fresh reader attacks `SPEC.md` section 5 using `THREATS.md` section 6.
Every hole found gets a row in `THREATS.md`, a test, and where it applies a
mutant in `mutants.py`.

Done when: a full pass finds nothing new. That is evidence, not proof.

**Not done.** Two passes were made on 30 November 2026. The first found
holes 7 to 11 in `THREATS.md`. The second, by a reader who had not made the
first, found holes 12 to 14. A third was made on 1 December 2026, by fresh
readers, and found holes 16 to 19: one in the books and three in the
keeper's software, which was new that day. Each has a test, and a mutant
shows the test notices. A pass that finds nothing new is still owed, by
readers who made none of these.

The same day, readers of another document found hole 20, which the fix for
hole 18 had put in, and the agent found hole 21 while testing the fix for
that. Both are in the keeper's software and both are about reorgs.

A fourth pass was made that evening, by two fresh readers, on the code as it
then stood. It found holes 22 to 26 and two smaller things, all in how the
keeper's software meets reorgs and odd choices by users, none in the judge,
the note or the proof. The record is in `docs/review-4/`. So the count of
passes that found nothing is still none, and the newest fixes have been
attacked by nobody but their author.

A fifth pass was made on 2 December 2026, by three fresh readers, one of
each of three models. It found holes 27 to 35, and two more things left
open (`docs/review-5/`). The worst: the keeper's LND adapter paid an
invoice's text while its rules checked the invoice's fields, so anyone who
had seen one signed request could have the keeper pay any invoice. Two
readers found that one apart. The rest are in the keeper's time and coins
under reorgs, in replies that are lost, and in the wallet's check; none is
in the judge, the note or the proof. Still no pass has found nothing.

That afternoon the agent read the newest of those fixes again, rule D12,
and found two more holes in it in an hour (36 and 37). It did not patch
them. They sat in the same part of the keeper's software as nine holes
before them: the part that paid inside an answer, paid "again" after a
reorg, made answers ride on coins, and set coins aside. It wrote down a
plainer way to pay on the chain, had three fresh readers attack that on
paper, and built it with what they found (`docs/PAYOUT.md`,
`docs/payout-review/`). The readers found no way to make it pay twice, and
no false answer after a reorg it is built for. They found one more hole in
the old code (38), claims that said too much, costs that were not named,
a rule that did not reach the small coins an answer may need, and several
ways to make the keeper late on the chain model. This was not a review
pass of code: nobody but its author has attacked what was built. The
sixth pass is owed on it.

Most of those ways to be late came from one thing: the chain model took a
block for every transaction. A Bitcoin Core node on regtest took a row of
the keeper's payments, a small coin and an answer into one block
(`node_tests.py`, section 10). Two of them were pinned as limits and not
closed, because closing them would have built the model's habit into the
software. The same habit blinded the random attacker: it moves only
between the keeper's looks, and one look could be many blocks long. So
the order of work was set:

1. A chain model in which what is handed over between two blocks goes into
   one block, with a limit on rows like the node's. **Done on 2 December
   2026** (`docs/BLOCKS.md`). Neither pinned limit was left. The software
   ran at the node's limit for the first time.

   It made one more step easy: the tests of the keeper's software on a
   Bitcoin Core node (`driver_tests.py --node`), with the node's relay
   rules, mempool and reorgs. **Done the same day.** Every test passed but
   two. One only said how the chain model differs. The other was hole 39:
   a payment for many notes paid too little for its size, no node passed
   it on, and nobody in it was paid. It is in today's own change, and no
   reader of the plan could have run it.
2. Make the keeper's software simpler where that model allows it. It
   allowed less than it seemed. One rule, the most pressing demand first,
   was taken out and put back for another reason. The small coins for
   answers stay. They looked like the next
   thing to go, and are not: they are what answers a demand when fees have
   risen since its note was signed. What a keeper can do is sign no note
   that needs one on the day it is signed (SPEC 12.14). Not built.
3. Read the code through once more before anybody else does. **Done the same
   evening.** The agent found three more holes: a keeper that made one
   payment a look, so that somebody with many small notes held up everybody
   else's (40), a look whose work grew with the square of the demands (41),
   and a question to the Lightning node for every deposit nobody had paid
   (42). Holes 39 to 41 are in paying many notes at once, which the readers
   of the plan had asked for and nobody had attacked since. Hole 42 was in
   the software from the start, and five passes of readers had not named it.
4. The sixth pass, on that code. **Done the same evening** (`docs/review-6/`).
   Three fresh readers found holes 44 to 54, and the agent found hole 43 while
   they were at work. One of them pays a note twice when a reply is lost, and
   needs no attacker. Six make the keeper late or busy when somebody presses on
   it at every block. Three are in the adapters to Bitcoin Core and LND, and
   one is in the wallet. All are closed, each with a test that failed first.
   The agent read the fixes once more and found hole 55: a request that is
   refused and sent again and again kept the software reading blocks.

**What that says, as the agent reads it.** The passes found, in order, holes 7
to 11, 12 to 14, 16 to 19, 22 to 26, 27 to 35 and 44 to 54. The number does
not go down. But where they are has changed. The first two passes found some
in the note, the judge and the default proof. The last four looked there first
and found none. (What those readers had in front of them besides is in
`READERS.md`. It makes the word of the sixth pass on the core worth less than that
of the third and the fourth.) Everything since is in the keeper's software and
what it stands on: a prototype that was written in two days, that grew while it was
reviewed, and that whoever runs a keeper would write again. A clean pass over
it is not near. What the people of M3 are asked does not hang on it either:
whether they would sign such a note, and whether a default would be worth
something to them. So M3 does not wait for a clean pass. Whoever shows this to
somebody says all of it. That sentence used to end: the notes and the judge have
held for four passes, and the software has not held for one. The next part says
what became of the first half.

**3 December 2026, morning: two holes in the core.** The owner asked whether it
was done. To give an honest answer the agent read the judge, the proof and the
wallet once more and found holes 56 and 57 in them. With one character in a note's
label a keeper could have a part of all checkers throw away a true proof. And the
proof checker took a Merkle branch with a short entry in it, which would take heavy
work to use. Both lines were in front of the last four passes. They are one kind of
fault: the spec says a rule in words, and the code leaves it to a function of the
language that is wider than the words. The agent then read every place in the judge,
the watcher, the proof and the wallet where a library decides, found no third, and
says so as its own reading and no more. The design did not change. So what can be
said of the core is: no pass after the second found anything in it, and something
was there. That is what a pass that finds nothing is worth.

The same morning the agent wrote down two limits that no document spelled out, and
that somebody who is asked to sign should hear first. A keeper can never stop,
because a note has no last day (SPEC 12.8, which had listed note expiry as not
designed and said nothing of what that means). And a user who has only the wallet's
seed has nothing to demand with (SPEC section 9). Neither is closed.

The third pass was the first to be measured. The same kind of reader was
first set on the project as it was handed over, where holes are known, to
see how many it finds. The record and the count are in `docs/review-3/`.

What a pass that finds nothing is worth was tested on another file on
1 December 2026, in `explore/review-controls/README.md`. That note suggests
a way to measure it here. The same day it was tried on `proto/keeper.py`,
the code and not the spec. It found hole 15 and a list of guards that no
test needed. Both are closed: rule K13, and `proto/guards.py`, which now
fails when a guard has no test that needs it.

### M3. Ask (owner decides, see below). Next

`OUTREACH.md` has the questions and a draft post. Five answers from people
who run mints or custodial wallets are worth more than M4 to M7 together.

Ask the people who make wallets as well. A keeper has no reason to volunteer,
but a wallet can make a missing receipt visible to every user at once. The
questions for them, and the precedent, are in `OUTREACH.md`.

On 2 December 2026 the agent found that ecash mints are already tested with
small real payments, every day, by people who publish who paid
(`PRIOR_ART.md` section 15). So for mints a receipt adds less than it had
thought. The people who run those tests are now the first to ask, and
`OUTREACH.md` has the places and the questions.

On 3 December 2026 the owner said that there is nobody to ask in person, and
chose to release the project as open source and to ask in public.
`OUTREACH.md` has the steps, and what Bitcoin developers have said about work
written by an AI.

### M4. Lightning (a week)

Two or three Lightning nodes on regtest.

1. Deposit: the keeper's invoice, whose payment hash is the note's `activate`.
2. Withdraw: the user's invoice with a chosen secret, the note's `release`.
3. Pay a third party; a payment that fails; a payment that hangs.
4. Receive, with the invoice committing to the note (SPEC 12.3).

Done when: the same watcher gives the same verdicts with real payments, and
the timing rule under K9 has numbers behind it.

**Done on regtest, 1 December 2026, for steps 1 to 3. Step 4 is not done.**

- Three LND 0.21.8-beta nodes on the private regtest chain ran deposits,
  withdrawals, a payment held while a demand waits, a payee that never
  decides, and one user paying another, with the watcher as judge on
  Bitcoin Core (`proto/ln_tests.py`, `sh proto/run_all.sh --lightning`). The
  owner started the nodes himself with `sh proto/ln.sh start`, because the
  session's permission check had refused the agent running LND, and that
  was not worked around.
- Run again on 2 December 2026, after rules D11 and D12 and the larger
  margin of rule D5, on nodes with a chain of their own. A new test hands
  the keeper's node a stranger's invoice text under the fields a note's
  owner signed: it refuses, and with rule D11 taken out it paid (hole 27).
- And again that evening, after the keeper's software had changed how it
  pays on the chain (`docs/PAYOUT.md`). All of them passed. The owner had
  started the nodes.
- And on 3 December 2026, after holes 56 and 57, on the nodes the owner had
  started the day before. All of them passed.
- The timing rule has numbers from a real node, in SPEC section 15: an
  ordinary LND invoice asks for far more than the 18 blocks of BOLT 11, so a
  keeper's window has to be well over that.
- Not done: routes through other nodes, payments in parts, other Lightning
  software, a node that goes offline, and a public network.

What follows was written before the nodes ran, and is kept as it was.

- Done: the keeper's software, which did not exist (`proto/driver.py`, SPEC
  section 15), and a stand-in for Lightning built from the specifications
  (`proto/lightning.py`). Deposit, withdrawal, payment to a third party, a
  payment that fails and one that hangs all run, with the watcher as judge.
  The timing rule has its first numbers: an ordinary invoice asks for 18
  blocks, so the keeper's window has to be well over that.
- Not done: any of it on a real node. LND 0.21.8 was downloaded and its
  release checksum and signatures were checked. The command that would have
  unpacked and run it was refused by the session's permission check, and
  that was not worked around. `docs/LOG.md` has what was checked and what
  the owner can do.
- Not done: receiving from somebody else (step 4). A deposit's invoice now
  names its note in its description, and a wallet can tell from an invoice
  whether paying it buys a promise or is a gift (rule U10). What a payer who
  is not the user does with that is not designed.
- Done on the way: one user of a keeper pays another (SPEC 6.8). The payer
  pays an invoice and the payee is paid on one, as they would be over
  Lightning, and the keeper settles it inside its books. On a real node
  this leans on the node dropping an invoice for good, which was read in
  LND's interface file and not run.

### M5. Cashu (two weeks, only if M3 is encouraging)

`CASHU.md` section 5.

### M6. Make it usable

A command-line tool: issue, check, demand, answer, watch, prove, verify.
Taproot markers. A fixed binary note format. A place to publish notes. A wallet
that keeps the notes where they outlive the phone, and moves what it is paid on
the chain on at once (SPEC section 9). What a user's wallet has to be able to
do over Lightning is in SPEC 12.23, and which wallets can was not looked at. A
way to a node that does not read every block from the first (`THREATS.md`
section 5).

### M6b. The next version of the note

Two things are worked out, and neither is a part of the protocol. Both are in
`docs/GROUP_DEMAND.md`. A third is only named.

- **One demand for many people.** Three readers attacked the first form on paper
  on 3 December 2026 and broke it (`docs/group-review/`). The second form is made
  of what they found. Its transactions and its judge are built and tested, on the
  chain model and on a Bitcoin Core node. Nobody but its author has attacked the
  second form. The watcher and the keeper's software come after answers from
  people (M3).
- **A pointer that says where the payment stands.** It closes the one kind of
  default that a file cannot show today (SPEC 12.13). It would change the judge of
  a single demand, so it waits for the next version as well.
- **A last day for every note.** Without one a keeper can never stop (SPEC 12.8).
  With one, a user who is away for too long loses the claim. Which of the two people
  can live with is a question for M3, and `OUTREACH.md` asks it. Not worked out.

### M7. Write it up

One document a Bitcoin developer can read in ten minutes, with the prototype
linked. The owner posts it.

The page is written: `docs/TEN_MINUTES.md`, on 3 December 2026.
`proto/figures.py` holds its numbers to the outputs, and its length to 2,000
words. Two fresh readers went over its first form. One held every statement
against the spec and the code. The other read it as a Bitcoin developer would,
and then against the spec. They found that it said more than the spec in
places, used words that mean something else in Lightning's specifications, and
left open weaknesses out. It was written again, and a third reader went over
that form in the second reader's way. It found wordings that were wrong, and
weaknesses that the threat list has and the page had not. The page was
written a third time, and a fourth reader held that form against the code
and the saved outputs. It found six places: one wrong in a detail, and five
that said more than their source, left a condition out or had no source.
They are corrected, and nobody but its author has read the form that stands.
`docs/LOG.md` has what all of them found. With the
page came `try.sh`, which runs the demo with one command, and a
`Dockerfile` for whoever has neither Python nor Rust. The posting is the
owner's.

## Kill tests

Stop building and write down why, if any of these happens.

1. **A hole that cannot be closed without trusting someone.** The design's
   one claim is that every way a note can end leaves the keeper something to
   show (`SPEC.md` section 5). If that fails, it fails.
2. **It exists.** Someone shows a working or specified way to prove a
   custodian's refusal on today's Bitcoin. Then help them.
3. **Nobody would sign.** Operators say no, for reasons that are about the
   idea and not the prototype.
4. **It only works for amounts nobody keeps with a custodian.** If the fee
   to demand is always more than what is at stake, it is a toy.

A kill is a good result. It is recorded in the notebook and the hunt moves on.

How the four looked to the agent on 30 November 2026. The owner decides.

1. Not met. The holes found so far were closed with a script change, range
   checks, wallet checks, and tighter rules for what counts as a secret, a
   demand and a proof. None needed a trusted party. Two of them (8 and 9) are
   closed only in the user's wallet, which is a place where users make
   mistakes.
2. Not met. The nearest work found needs new opcodes and a bond
   (`PRIOR_ART.md`, section 2).
3. Not tested. This is M3.
4. Not met, not safe. A demand and a default are 353 vbytes. What that costs
   against a balance depends on fees on the day. A way to share a demand among
   many people is worked out, with real transactions and a judge
   (`docs/GROUP_DEMAND.md`). Each of fifty would pay about a twentieth of that in
   fees, and a share of the marker. No keeper's software answers it, and only its
   first form has been attacked. And a small note that is paid on the chain costs
   more to move than it did to demand.

## Who decides what

The owner decides:

- Anything public: posts, pull requests to other projects, messages to people.
- Anything that costs money or uses real bitcoin.
- Anything with a legal side.
- Whether a kill test has been met.
- What the project is called and whether it continues.

An agent working in this repository decides:

- How to build and test.
- What to attack next.
- When something it wrote is wrong.

An agent never: touches mainnet, handles real keys or seed phrases, contacts
anyone, publishes anything, or describes this work as new or proven without
the evidence in the table above.

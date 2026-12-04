# Paying on the chain: one payment of the keeper's own, and a pointer once it is buried

Status: **built on the chain model on 2 December 2026**, against the
stand-in for Lightning. Before it was built it was attacked on paper by
three fresh readers, with the words "break it". What was built differs from
what they were given wherever that attack showed it was wrong. The last
section tells where, and `docs/payout-review/` keeps the record, with the
text as they read it. Three other readers attacked the code that evening
(`docs/review-6/`), and what that changed is told at the very end. Three
LND nodes on regtest have run it (`ln_tests.py`), the same evening. Its
tests run on Bitcoin Core on regtest as well since the same
day (`driver_tests.py --node`), and the first such run found a hole that
the chain model could not show (hole 39).

It changes the keeper's software (`proto/driver.py`, SPEC section 15) and
one rule of the keeper's books (K7). It changes nothing in the judge, in a
note, in the default proof or in the wallet. Every transaction it makes is
of a kind the judge already read.

## The problem

When a demand had to be paid, the keeper's software paid inside its answer:
one transaction spent the user's marker and a coin of the keeper's, and
paid the note. A later demand on the same note was answered with a pointer
at that payment.

Many of the holes found since 1 December 2026 were in what was built around
that one transaction: holes 20, 21, 23 to 26, 28, 33 and 34 of
`docs/THREATS.md`.

- The paying answer spent a marker, so it could only be in the chain if the
  user's demand was. After a reorg the demand is the user's to send again or
  not. So the keeper paid the note "again", with a second transaction that
  spent the same coin (hole 20). For that the coin had to outlive the reorg,
  so only buried coins paid, and the change of every payment was of no use
  for a while.
- A pointer is true only while its payment is in the chain. So a pointer
  "rode": it spent a coin that the payment had made (hole 21). Which coin,
  whether it was still there, whether it was large enough, and whether
  something else might spend it were holes 23, 24, 25 and 33. A payment by
  somebody else gave nothing to ride on, so the keeper's own had to come
  first (hole 26).
- Because change was of no use until it was buried, a user could drain the
  buried coins just before an answer was due (hole 28). So a coin was set
  aside behind every payment over Lightning.
- Every one of these transactions could be handed to the chain with no word
  back, and each needed its own care (holes 20 and 34).

On the afternoon of 2 December 2026 the agent read the newest of these
rules again, and found two more faults in an hour. Each is a script that
ends in a default for an honest keeper, on the code as it stood:

- **A request sent twice freed the coin** (hole 36). A withdrawal request is
  signed once and can be sent again by anyone who saw it. The second copy
  was refused, because the note was already being paid. On its way out it
  freed every coin set aside for the note, the first payment's too. Then
  the attack of hole 28 worked as before
  (`docs/payout-review/found/a_request_sent_twice.py`).
- **The coin was freed one look too early** (hole 37). When a payment
  failed, the coin behind it was freed unless a demand on the note was
  waiting. The software asked that before it had read the newest blocks.
  If the demand and the failure came in the same look, an older demand on
  another note took the coin
  (`docs/payout-review/found/a_coin_freed_one_look_early.py`).

Both could have been patched. After the nine holes named above, they would
have been the tenth and eleventh fix to the same mechanism.

## Why this part kept breaking

Two things, and each dragged a mechanism behind it.

1. **The keeper's payment rested on a transaction of the user's.** A paying
   answer spends the marker. Whoever can take the demand away, or bring it
   back, decides whether the keeper's payment can be in the chain.
2. **The keeper pointed at something a reorg could take away.**

With both gone the mechanisms have nothing to do.

## What must be true

1. **One note, one payment.** The keeper never makes two transactions that
   pay the same note on the chain.
2. **Nothing of the keeper's in the chain is false.** After any reorg the
   software is built for, no answer of the keeper's is in the chain without
   the payment it points at.
3. **No payment of the keeper's, and no coin it spends, rests on what
   somebody else can take away,** until that thing is buried.
4. **An honest keeper that is awake, and holds enough on the chain, is in
   time.** Enough: what it can spend covers every note that has a demand
   running on it or a payment over Lightning under way. Then its answer to
   every demand is buried before the user's take-back is valid: after a
   reorg that moved the demand down, and whatever requests came in between.
   Two limits are named below: reorgs that keep taking the keeper's payment
   or its answer out, and notes signed with a window too short.
5. **A request never takes what a demand the keeper has seen may need.**
6. **The judge is not changed.** No rule of SPEC sections 4 to 8 or 14.

## The design

`R` is `reorg_depth`: the deepest reorg the keeper's software is built to
survive. "Buried" means `R` blocks deep. It means the same everywhere
below.

"A reorg the software is built for" takes away at most `R` blocks and puts
one block more in their place, as Bitcoin takes a fork as soon as it is
longer. There may be many of them, one after another. In the new blocks a
miner puts what it likes: a demand a user had signed and kept back, a
take-back that has become valid, any transaction that was ever in a block,
or nothing. The keeper sees the chain only once a reorg is over. It looks
at every block.

### 1. The keeper pays with a transaction of its own

To pay a note on the chain, for a request or because a demand needs it, the
keeper makes a transaction that spends coins of the keeper's and nothing
else. Each note it pays has an output to its address, and the last output
is the keeper's change. One such transaction pays up to 256 notes: a
pointer names an output with one byte. Everything that is due at one look
is paid in that look, by as many transactions as it takes, and the note
whose window ends first comes first. The keeper makes no other payment of
a note, ever.

It spends no marker. So nothing a user does can make it invalid, and no
reorg the software is built for can: whenever it is not in the chain, the
software hands it to the chain again. From the moment it is sent the books
say "paying on chain", and they never go back.

A transaction counts as sent from before the keeper hands it to the chain.
Only a plain no takes that back: it never left the keeper then, nothing of
it is kept, and the note is owed as before. No word back is no such no.

### 2. The answer is another transaction, and it points only at what is buried

A demand is answered by showing a secret, or by a pointer. A pointer names
a payment that is buried: the keeper's own, or anybody's. While the
keeper's payment is not buried, the demand waits (rule K9).

A buried payment cannot be taken away by a reorg the software is built
for. So an answer that points at it is true for good, wherever and whenever
it is sent again. It needs nothing to ride on.

At each look the keeper hands over its payments first and its answers
after. One block takes them together, so what comes first matters only to a
keeper that holds too little for all of it, and where more of them hang
together than a node takes in a row.

The software no longer answers a demand with a payment inside the answer.
The judge still reads such an answer (SPEC 7.2). This keeper does not make
one.

### 3. Which coins the keeper spends

Only coins that no reorg it is built for can take away for good:

- coins that are buried, and
- coins made by a transaction of the keeper's that itself spent nothing but
  such coins: the change of a payment.

The second kind may be minutes old. If a reorg takes its payment out, the
software puts the payment back, and the change with it. Nobody else can
spend the coins it rests on, and the keeper makes one spend of each coin
and no more.

What an answer leaves the keeper is not such a coin. An answer spends a
marker, and a marker can go for good. It is spent only once it is buried.

So nothing large may go into an answer. An answer whose marker is too
small to pay its fee and leave the keeper a coin that nodes pass on needs
help from the keeper (SPEC 12.14). The keeper cuts small coins off with a
transaction of its own, one for each demand at hand that will need it, and
adds only one of those. They are held to the rule below like a payment for
a demand.

### 4. A request never takes what a demand may need

A request has no deadline. Its owner can ask again later, or demand. A
demand has one.

So the keeper starts no payment over Lightning, and pays no note on the
chain on request, unless what it could spend at that moment still covers
every note that has a payment over Lightning under way or a demand running
on it. For each such note: its amount and a fee while it is not paid on the
chain, and the help that the answer to each demand on it may need until it
is answered.

What demands need is gone through in the order in which their windows end.
A payment for a demand, or a small coin for an answer, leaves what a note may
need that is due before it and cannot be paid yet, because a payment over
Lightning for it is under way. A keeper that holds enough for all of them
makes nobody wait. This only says who waits when it does not.

Nothing is set aside and nothing is freed. What must be left is worked out
from what is under way at the moment of asking, after reading the chain.

### 5. Time

A payment over Lightning may stay locked for at most:

```
the note's window_blocks  -  3 blocks: the keeper's payment, its answer, and one to spare
                          -  blocks for a payment to be truly over after its height
                          -  3 x R
```

`R` comes off three times. Once because a reorg can put a demand below the
height at which the payment started (hole 22). Once because the keeper's
payment must be buried before its answer points at it. Once because the
answer must be buried before the take-back is valid (hole 29).

Counted out on the chain model, where one block takes what the keeper
hands over in one look. A payment
starts at height S and may stay locked L blocks. The demand sits at S - R +
1 at the lowest. The payment fails at S + L. The keeper's payment is in
block S + L + 1 and buried at S + L + 1 + R. The answer is in block S + L +
2 + R and buried at S + L + 2 + 2R. The take-back is valid in block S - R +
1 + window. So L must be less than window - 3R - 1. The rule keeps one
block more.

A keeper that hears one block late that the payment failed uses that
block (`the_count_has_one_block_to_spare`). When this was built, two more
things used it, because the chain model took a block for every
transaction: a small coin cut for an answer, and payments of the keeper's
own that a reorg took out and that had to go back first. A node takes
such a row into one block (below, "What is not known"), and since the
change in `docs/BLOCKS.md` the chain model does too.

A demand on a note with no payment under way: seen at most R blocks after
its own block, paid in the next block, answered R + 1 blocks later, buried
R after that. That is 3R + 2 blocks, and the software does not start with a
window under 3R + 4 for the notes it signs.

## What went

- Paying a note "again" after a reorg, and the list of coins each payment
  spent.
- Riding: the coins an answer may ride on, the search for one that is
  there, the dust rule for rides.
- The coin set aside behind each payment over Lightning, and its freeing.
- The rule that the keeper's own payment is pointed at before anybody
  else's. Both are pointed at when buried.
- On the chain model, the limit of SPEC 12.20 as it was. A keeper with one
  coin pays note after note from the change, without waiting for the
  change to be buried.

## What stays

- Reading the last blocks again at every block (hole 18).
- No payment over Lightning starts while a demand on the note is running
  (hole 19), and the wait is reckoned from the note's own window (hole 30).
- A coin that any transaction of the keeper's has spent is never put into
  another, and a coin is listed once (holes 24 and 33).
- A payment by somebody else to a note's address is pointed at only when
  buried. Until then the keeper pays the note itself.
- Look first, then tell the books (hole 17). A plain no from the chain
  means nothing was sent, and no word back counts as sent (holes 20 and 34).
- Everything about who may ask (rule D6) and about Lightning (rules D1 to
  D4, D10 and D11).

## What it costs

- **Time.** A forced payment is in the chain as soon as before. Its answer
  comes R + 1 blocks later. Every payment over Lightning loses R + 1 blocks
  of its longest wait, and the smallest window the software will run with
  grows by R + 1.
- **Notes that exist.** A note keeps the window it was signed with. One
  whose window is under 3R + 3 was in time before, after one reorg and a
  second, and is not now. A keeper has to settle such notes before it
  changes to this software, or before it raises `R`.
- **Fees.** Two transactions where there was one. On the demo's numbers
  that is a plain payment of 165 vbytes and an answer with a pointer of
  191, which is 356 in all, in place of one answer of 253 (SPEC section
  13). One payment can pay many notes, and its fee grows with them: 160
  sats for each note after the first and 250 for each coin after the
  first, which is the rate of a plain payment of one note. Until the
  software ran on a node it paid one fee for any number of notes (hole 39).
- **The verdict's name, and what one file shows.** A demand that forced a
  payment reads PAID EARLIER, where it read PAID. An answer that paid inside
  itself showed the payment to whoever held the answer. A pointer has to be
  followed on the chain (SPEC section 14): a checker with block headers
  only reads the honest keeper's usual answer as "needs the chain", the
  same as a pointer at nothing (SPEC 12.13).
- **Beyond R the keeper can be made false, and not only late.** A reorg
  deeper than the software is built for can take out a payment, its demand
  and the answer, and whoever holds the demand and the answer can hand
  them to the new chain without the payment. The keeper's payment goes
  back in above its answer, and the judge reads a pointer at nothing,
  signed by a keeper that paid. It stays. An answer that paid inside
  itself, or rode on the payment, could not be in a chain without it at
  any depth (`a_reorg_deeper_than_the_keeper_is_built_for_can_make_an_answer_false`).
  Which R a keeper should choose is not decided (SPEC 12.11), and choosing
  too small now costs more.
- **A miner needs fewer reorgs.** One that takes the keeper's transactions
  out of its new blocks can leave the payment out, which the old answer
  carried with it. A reader counted one reorg fewer to a default than on
  the code as it stood, at each of four windows
  (`docs/payout-review/attacks/A/out/07_reorgs_that_keep_the_payment_out.txt`).
- **A small marker costs the keeper a small coin more,** cut with those of
  other demands by one transaction, and the answer.
- **Requests can be kept waiting.** A user who has a large note paid over
  Lightning to a node of its own, and holds the payment, ties up what the
  keeper has on the chain behind that note for as long as rule D5 allows,
  and can start again when it runs out. Other users' requests to be paid on
  the chain are refused meanwhile. Their way out is to demand, which costs
  them a marker. A demand does not wait for that payment, unless its note has
  been demanded as well and is due first, and no new payment starts while a
  demand runs. The coin set aside before had the
  same price.

## Attacks

Each row is run on the chain model, in `proto/driver_tests.py`, unless it
says otherwise. "Before" is the code as it stood, which is kept in
`docs/payout-review/tree-as-reviewed.tar.gz`.

| Attack | Before | Now |
| :-- | :-- | :-- |
| A reorg takes out a demand and the keeper's payment. The user holds the demand back, tries another road, then sends the demand again (hole 20) | The note was paid again from the same coin | The payment does not rest on the demand. The keeper hands it over again. There is one payment and no other road: the books say "paying on chain" (`a_payment_that_dropped_out_is_never_called_gone`) |
| The user sends again an answer that points at a payment, and not the payment (hole 21) | The answer rode on the payment | No pointer exists until the payment is buried, and then no reorg the software is built for takes the payment out (`an_answer_points_only_at_a_payment_that_is_buried`) |
| The answer that made the coin to ride on is gone (hole 23); the ride is too small (hole 25) | Fixes to riding | No riding (`an_answer_needs_nothing_to_ride_on`) |
| A coin that a transaction of the keeper's spent is spent by another (hole 24) | The coin left the keeper's coins for good | The same (`a_coin_a_transaction_of_the_keeper_spent_is_never_spent_again`) |
| The user pays its own note's address first, has the keeper pay, and after a reorg leaves its own payment out (hole 26) | The keeper's own payment was pointed at first | Whichever is pointed at is buried (`no_pointer_at_a_payment_the_user_can_take_away`) |
| The user drains the keeper's coins with a large withdrawal on the chain, one block before payments that a reorg made late run out (hole 28) | A coin was set aside behind each payment | The withdrawal is a request: it must leave what those notes need, and what it leaves can be spent at once (`a_request_never_takes_what_a_demand_may_need`) |
| The same, with a demand on a large note in place of the request | The coins set aside were not taken | The payment for that demand waits until it leaves what notes with a payment under way need (`an_answer_on_one_note_leaves_what_payments_under_way_need`) |
| A signed request for a payment that is under way is sent a second time (hole 36) | The coin behind the first payment was freed. A default | Nothing is set aside, so nothing is freed (the same test) |
| A payment fails in the look in which a demand on its note is first read (hole 37) | The coin was freed too early. With a second reorg, a default | Both notes are paid in that look (`a_payment_that_fails_in_the_look_that_first_reads_its_demand`) |
| A second reorg takes the answer out and puts the take-back in (hole 29) | R was kept back twice | R is kept back three times (`an_answer_is_buried_before_the_take_back_is_valid`) |
| One coin listed twice (hole 33) | A coin is listed once | The same (`a_coin_is_listed_once`) |
| The node takes a transaction and its reply is lost (holes 20 and 34) | Counted as sent, case by case | One rule for every transaction (`a_transaction_handed_over_with_no_word_back_counts_as_sent`) |
| A demand with a small marker on a note that ended, then a reorg that leaves the demand out (hole 38) | The answer took a whole coin of the keeper's, and that coin was of no use for good | The answer takes a small coin cut for it (`a_small_marker_is_helped_by_a_small_coin`) |
| Payments over Lightning on six notes run out at one height, with demands a reorg put below their start | Each answer paid in a block of its own | One transaction pays all six, and one block takes the answers (`notes_due_at_one_look_are_paid_with_one_transaction`) |
| A request takes what is left while a note that is paid still waits for its answer | Not possible: the answer paid | What a note may need includes its answer until the demand is answered (`a_note_that_is_paid_still_needs_its_answer`) |
| Two demands on one note can be answered in the look in which another note's payment falls due | The payment was the answer | One block takes the payment and the answers. Where more hangs together than a node takes, the payment goes first (`at_the_limit_of_a_row_the_payment_goes_first`) |
| Demands with small markers on a note that ended, while the keeper holds just what a note with a payment under way may need | Not possible: a coin was set aside | A small coin is cut only if that leaves enough (`a_small_coin_leaves_what_payments_under_way_need`) |
| Two demands with small markers wait on one note, and a request takes all but the help for one answer | Not possible: the answer took a whole coin | The help is reckoned for every demand that waits (`a_request_leaves_help_for_every_answer_that_waits`) |
| The user spends the keeper's payment while it is unconfirmed, to stand in the way of a fee bump (hole 6) | The note's address waits one block | The same. Not run again: the payment is a plain one to the same address |
| Demands on more notes than the keeper has coins (SPEC 12.20 as it was) | A default | Paid from the change, note after note (`one_coin_pays_note_after_note`) |
| Demands on more value than the keeper holds on the chain | A default | A default. No software pays what is not there (`demands_for_more_than_the_keeper_holds_on_the_chain_cost_a_default`) |

## What it does not do

- **It does not keep the keeper's payment, or its answer, in the chain
  against a miner who keeps taking it out.** SPEC 12.11 said that the
  software survives "any number of such reorgs one after another". That
  was too much. On the code as it stood, three reorgs of three blocks, each
  one block longer and each leaving the keeper's answer out, ended in a
  default with no Lightning in play
  (`docs/payout-review/found/reorgs_that_keep_an_answer_out.py`). No
  keeper's software can stop that, and it is so now as well, for the
  payment as for the answer: each such reorg costs up to R + 1 blocks. What
  can be said is less. After any number of them no note is paid twice, no
  answer of the keeper's in the chain is false, and what is once buried
  stays. Once the keeper's payment is buried, taking the answer out does
  not take the payment out, and a watcher with the chain says so next to
  the default (`reorgs_that_keep_taking_an_answer_out_cost_a_default`).
- **It does not find money.** A keeper that owes more on the chain inside a
  window than it holds there, or can bring there, defaults. And a payment
  made on request is made: a demand that turns up after it, or that a
  reorg puts below it, finds what is left
  (`a_demand_that_turns_up_after_a_request_was_paid_finds_what_is_left`).
  On a real chain the two can be mined in one block.
- **It does not lengthen a window.** See "Notes that exist" above
  (`a_window_too_short_for_the_reorg_depth_costs_a_default`). When it
  starts, the software says which notes it still owes have a window too
  short.
- **It does not take over from the software before it.** It hands over
  again only what it sent itself. A payment that the software before made
  inside an answer, and that is not buried when a keeper changes over, is
  in nobody's care. The prototype has no keeper that stops and starts.
- It does not deal with fees that move, or with a transaction that waits
  for more than one block. If a payment
  needs a higher fee, a child that spends its change can pay it, with other
  coins of the keeper's if the change is small. Making the payment again
  with a higher fee would be a second payment of the note. Not designed
  further.
- It does not close SPEC 12.21: a payment request to the Lightning node
  whose reply is lost.

## What is not known

- Whether the code has a hole. Nobody but its author has attacked it.
- What other Lightning software does with it, or LND through other nodes.
- What the keeper's software does when the next block does not take what
  it hands over. On the chain model and on the node, the next block takes
  it. A Bitcoin Core node on regtest took three payments in a row, a small
  coin and the answer that spends it into one block, and took them back
  into one block after a reorg (`node_tests.py`, section 10). It took a
  row of 64 of the keeper's transactions that were in no block yet, each
  spending the output of the one before, and refused the next. The
  software does not count its row. Requests between
  two blocks can fill it, and a payment that a demand needs then waits a
  block (`a_row_longer_than_a_node_takes_waits_for_a_block`). A row that is
  full cannot have its fee raised by a child either.
- Whether the three blocks kept for "a payment and then its answer" are
  enough on a real chain, where a transaction waits for a block that has
  room for it at its fee. The chain model had the opposite fault when
  this was built: each transaction was a block. That is changed
  (`docs/BLOCKS.md`).
- Whether a payment over Lightning that is settled on the chain, because
  its payee went silent, can be reorged after the keeper called it failed.
  A reader argued that the margin for such a payment should include R. The
  stand-in has no such payment.

## How the design got here

**What was found first** is told above: two faults in the newest rule, and
a sentence of the spec that said too much.

**The proposal.** The agent wrote the design down on 2 December 2026 and
gave it to three fresh readers, one of each of three models, with the code
as it stood and the words "break it". The text they read is in
`docs/payout-review/tree-as-reviewed.tar.gz`. Each wrote a short version of
the proposed software and attacked that, with the project's own random
attacker among other things. Each said the same first: no way to make the
keeper pay a note twice, no payment that stays stuck, and no answer of the
keeper's left false in the chain by a reorg the software is built for.
Then each found things. The agent checked every one first, by running the
reader's own script, and then ran it against the built code.

| What they found | What was built |
| :-- | :-- |
| Six payments over Lightning ran out at one height. On the chain model a transaction is a block: six payments filled six blocks before the first answer could go out, and the last answer was late. Two answers for one note, sent before a payment that was due for another, did the same | One transaction pays every note that is due at one look. The keeper pays first and answers after, and the demand whose window ends first is answered first |
| A note that was paid no longer counted in what a request must leave, though its answer was still to come and needed a small coin. A request took what was left | What a note may need includes the help for its answer until the demand is answered |
| "A request never costs a demand its answer" said too much. A demand that is signed and in no block cannot be seen when a request comes. A reorg can put it below the payment, or both can be mined in one block | The claim speaks of a demand the keeper has seen. The limit is named, and pinned by a test |
| The proposal named reorgs that keep the answer out, and said the keeper's payment was not the miner's to keep out with it. A miner can keep the payment out as well, until it is buried. One reader's run of the project's own random attacker found such a default | The limit is named for both. The random attacker has two kinds of miner now. With one that leaves nothing of the keeper's out, no demand may end in a default. With one that leaves out what it likes, a default is the miner's doing, and nothing else may go wrong |
| The proposal said a payment is sent when it is signed, and never taken back. A payment that a node refuses outright would then be handed over for ever while its note waited | A plain no from the chain means the transaction never left the keeper. Only what was handed over without a plain no counts as sent |
| Notes signed with a window under 3R + 3 were in time before and are not now | Named as a cost, and pinned by a test |
| One user can keep other users' requests refused by holding a large payment over Lightning, again and again. The code as it stood had the same price | Named as a cost, and pinned by a test that shows the way out: a demand |
| An answer whose marker is small is two transactions, the small coin and the answer. The count for the timing rule had one. With a keeper that hears a block late that a payment failed, the block to spare is used twice | Named and pinned. The text says what uses the block to spare. Cutting the small coin when the demand is first seen was built and taken out again the same day: it needed a list of coins kept for later, for a block that a node does not charge |
| Payments made on request stand in a row, each spending the last one's change. A reorg that takes the row out leaves the keeper to put it back, a block each on the chain model. At the smallest window a note paid third in the row was answered late | Not built. Named and pinned. A node was asked: it took such a row into one block (`node_tests.py`, section 10). A smallest window of 4R + 2 would have built the chain model's block for each transaction into the software |
| The rule for what a request must leave did not hold the small coins for answers to its line. Three demands with small markers on a note that had ended took the keeper under what another note needed | A small coin is cut only if that leaves what notes with a payment under way may need |
| A reorg deeper than R can leave an answer false, where it could only make the old software late | Named as a cost, and pinned |
| A miner that leaves the payment out needs one reorg fewer than before | Named as a cost |
| A forced answer is 356 vbytes where it was 253, and a checker with block headers only can no longer read it | Named as a cost. The demo prints the size of a plain payment, so the sum is checked |
| On a node a row of the keeper's payments is one cluster, and requests can fill it | Measured on a Bitcoin Core node on regtest: 64 transactions. Named under what is not known. No remedy built |
| In the code as it stood, an answer to a small marker took a whole coin of the keeper's, and a reorg that left the demand out made that coin useless for good. The proposal's table had said "until buried" | Hole 38. An answer takes only a small coin cut off for it, as proposed |
| "Loses R more blocks" was wrong by one. "A keeper with one coin pays any number of notes" left out that a real node limits rows of unconfirmed transactions | The text is corrected |

Some things readers proposed were not built.

- A limit on what one user's payments over Lightning may tie up, or a wait
  before a payment that ran out may start again. The first needs the keeper
  to know which notes are one user's, and the second slows honest users as
  well.
- The small coin for an answer as a further output of the payment. It would
  save a transaction only where the payment and the answer belong to one
  demand.
- One transaction that answers several demands. A node passes such a
  transaction on (`node_tests.py`, section 7), and a node takes many
  answers into one block as it is.
- Telling the books of a payment only once it is signed, so that they never
  have to be told it was abandoned. The books' state "paying on chain" is
  what keeps a second demand on the same note, read in the same look, from
  being planned for payment as well (rule K9).
- Paying inside the answer for notes whose window is too short for the new
  way. That would keep everything this change takes out.
- An answer that leaves the keeper nothing when its marker covers the fee.
  It would need no small coin for a marker just over the fee. It would
  still need one for a marker under it, and that is what a marker becomes
  when fees rise after its note was signed. So the small coins would stay,
  and this would be one rule more.

One reader said of the project's random attacker that it found none of that
reader's first six findings: it moves only between the keeper's looks, and
on the chain model one look could be many blocks long. That was so. What
the attacker notices by itself when a rule is taken out is listed in
`proto/mutants.py`, and it is little.

**After the readers.** Much of what they found about time came from one
habit of the chain model: a block for every transaction. The model was
changed the same day (`docs/BLOCKS.md`): one block takes what the keeper
hands over in one look, up to the number of connected transactions a node
takes. The two limits that had been pinned are gone with it. The rule that
the demand whose window ends first comes first was taken out with them and
put back the same evening: for a keeper that holds too little for every
demand, it decides who is paid in time.

The same evening the tests ran on a node, and found hole 39. And the agent
read the code through once more before the sixth review, and found holes 40
and 41. All three come from paying many notes at once, which the readers of
the plan had asked for, and which nobody had attacked since. A fourth, hole
42, is older and on the Lightning side.

Two things were built that no reader asked for. A note that cannot be
paid now does not keep the next from being paid by the same transaction.
The agent found that while building. And the help an answer may need is
reckoned for every demand that waits on a note. The proposal said "its
answer", and the code that was built from it reckoned the help once for a
note: with two demands with small markers waiting on one note, a request
was granted that left help for one answer, and the second demand was never
answered. The agent found that on 2 December 2026, reading the sums again
after the readers had done, and ran it before it changed anything
(`a_request_leaves_help_for_every_answer_that_waits`).

**After the sixth review.** Three fresh readers attacked the code the same
evening. They found no way to a false answer and nothing in the judge, and
one way to a second payment. What it changed here:

- **A transaction counts as sent before it is sent** (hole 48). The text
  above said "no word back counts as sent", and the code kept to that for the
  reply to the hand-over. It then asked the node one question more before it
  told the books, and when that went unanswered every note in the payment was
  paid again.
- **The small coins are cut together, when the demands are read** (hole 44).
  Cutting them early had been built and taken out on the day, because it
  saved a block that a node does not charge. The readers found the reason
  for it: cut one by one, each from the change of the one before, they let
  32 answers through in a block, and one user could keep another's out.
- **One order for everything that is due** (hole 46). A payment for a demand
  had to leave what every payment under way may need. It now leaves only
  what is due before it.
- **A demand wakes its note when it is read** (hole 45), and as many blocks
  are read again as the longest window of any note (hole 50).
- **Requests are counted** (hole 49): 16 between two looks, with a transaction
  each. Paying many requests with one transaction, at the look, would cost
  less and needs no such number. It would also mean that a request is granted
  now and paid later. Not built.
- **A payment spends 1,200 coins at most** (hole 43, found by the agent).


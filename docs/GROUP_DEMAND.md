# One demand for many people

Status: **a proposal, and not a part of the protocol.** It was first written on
2 December 2026, after the owner asked whether the fees could be lower. Three
readers attacked it on paper that night and broke it (`docs/group-review/`).
This is the second form, made out of what they found. Its transactions and a
judge for them are in `proto/group_demand.py`, and their attacks are run against
those in `proto/group_tests.py`. A Bitcoin Core node on regtest takes the
transactions (`proto/node_tests.py`, section 12). No watcher, no wallet and no
keeper's software knows it. Nobody but its author has attacked the second form.

## The problem

A demand and its take-back are 353 vbytes, whatever the note is worth. Most
people who leave coins with a custodian leave little. When fees are high the
demand costs more than it is about, and the fourth kill test (`ROADMAP.md`)
says what that makes of the idea: a toy.

But a custodian that stops paying stops paying many at once. Each of them
would pay alone for the same thing: one record on the chain that says
"asked, and no answer".

## What must be true

1. **Anybody can post for the others,** as anybody can post a single demand.
   Nobody in the group has to trust the one who posts with their note or with
   the outcome. What they give is their share of the fee and of the marker.
   What can go wrong with that shows on the chain at once.
2. **The chain alone tells the keeper** which notes are demanded and until
   when. A keeper that could say "I never saw it" would be right to.
3. **There is a verdict for each note.** Silence counts for all of them. An
   answer that leaves one note out counts against the keeper for that note
   and for no other.
4. **An honest keeper can always answer in time,** whatever notes somebody
   puts next to each other, its own among them. A slow one does not make the
   others late.
5. **The marker pays what the answer costs the keeper,** however many people
   there are.
6. **The note says that it can be demanded this way.** The keeper signs the
   terms, and nobody changes them afterwards.
7. **One file shows a default** to a checker with block headers, whatever the
   keeper answered.

## The design

**The list.** It names a block, the deadline, and has an entry of 40 bytes for
every note: the secret that wakes the note, and 8 bytes that say which note it
is. The secret shows that the note is awake, and the keeper finds the note by
it. The 8 bytes are needed because all the parts a note was split into wake by
the same secret. They are the start of the address that the note's own marker
would have (SPEC 7). The user's key is in that, and whoever only paid the user's
invoice does not have it. There is one way to write a list, byte for byte: the
entries stand in ascending order, and none stands twice. At most 88 fit.

**How it gets into the chain.** Whoever posts it makes a coin first. The coin's
script is the list, and that the poster has to sign. Then the demand spends the
coin. Bitcoin lets a coin that is locked to a script's hash be spent only by
whoever shows the script. So the list is in the chain, in the witness, where a
byte costs a quarter. And which list it was is proven by the coin's address,
which the demand's id covers. Inscriptions put their content into the chain in
this way: "a two-phase commit/reveal procedure" (Ordinal Theory Handbook,
https://docs.ordinals.com/inscriptions.html , retrieved 3 December 2026).

**The marker.** Output 0 of the demand. Its script names the list by its hash.
The keeper can spend it at any time. In the blocks after the deadline anybody
can, with no signature. The deadline is a block and not a wait, so nothing
starts again and nothing wraps around.

**When it counts for a note.**

- The keeper signed the note, Bitcoin can carry it out, and it names this chain,
  as with a single demand (SPEC 8, rules 1 to 3).
- The note says that it can be demanded in a group.
- The list is the one in the script of the coin that the demand's first input
  spends, and it has the note's entry.
- The marker is the one for this keeper and this list.
- The marker holds what the note asks for a demand alone, and an eighth of that
  for every other entry, whatever that entry is.
- The first block in which anybody can take the marker comes after the demand by
  at least the note's window, and by at most twice that.

**The answer.** One transaction that spends the marker. Its second output says
for each entry what the keeper has to show: a payment, by a bit next to the
payment, or a secret that ended the note. A payment is named by its id, its block
and its place in the block. One payment for all 88 takes 57 bytes of output, which
every node passes on. If the first output is a new marker with the same script and
at least 1,000 sats, the answer is not the last one, and the entries it shows
nothing for stay open until the same deadline.

**The verdict** on a note. Follow the marker from the demand on, answer by
answer.

- An answer shows something true for the note: the keeper is cleared.
- An answer shows nothing true for it and leaves no new marker: a default.
- The marker is spent after the deadline by a transaction that shows nothing
  true for it: a default.
- A transaction that states a lock time of the deadline or more is a take-back,
  and what its outputs say is not read. The path that is open to anybody asks
  for that lock time, and the keeper's does not. A lock time is covered by a
  transaction's id, and a witness is not.

Every note that somebody publishes has its own verdict, by its own hashes.

**One file** shows a default on one note: the note, the coin with the list, the
demand, every spend of the marker, and the branches that tie them to blocks.
Where an answer points at a payment for this note, the file has the transaction
that stands at that place, whole. If it is another one, the pointer is false, and
if it is the payment, anybody can see whom it pays. (A keeper that points at a
large transaction makes the file large.) So there is no answer that needs the
chain to refute. With a single demand there is one (SPEC 12.13), and the same
seven bytes would close it there.

**What the keeper's software would do.**

- It learns every secret in a list that is for it, whether the entry fits a note
  or not. The books then refuse to make anything from a note that is over (K1).
- It treats the list as a demand on each note that counts, and one that is a few
  blocks short of counting as well, because a reorg can move it. While one is
  open, it grants no request about a note in it.
- It pays what is owed at the first look, 256 notes to a transaction, as it does
  now. When that is buried it answers for all it can show, and leaves a new
  marker for a note whose payment over Lightning is still under way.
- Notes that fall due later it pays together, when the last of them is due. They
  have one deadline. One payment for each would cost more than the marker holds.
- It gives up nothing that is paid. If a late payment is not buried when the
  deadline comes near, it points at it all the same: no other note hangs on it.

## What it costs

`python3 proto/group_demand.py` builds each of these, shows the chain model the
coin, the demand, both answers and the take-back, the last also before its time,
and prints this. In vbytes.

<!-- sizes:begin -->
| People | The coin with the list, and the demand | For each person | Fewer than alone | The keeper's answer: one payment for all, or a secret for each |
| --: | --: | --: | --: | --: |
| 1 | 165, 135 | 300 | 1.2 times | 189, or 181 |
| 2 | 165, 145 | 155 | 2.3 times | 189, or 215 |
| 5 | 165, 175 | 68 | 5.2 times | 189, or 315 |
| 10 | 165, 226 | 39 | 9.0 times | 190, or 483 |
| 25 | 165, 377 | 22 | 16.3 times | 192, or 978 |
| 50 | 165, 629 | 16 | 22.2 times | 195, or 1,803 |
| 88 | 165, 1,012 | 13 | 26.4 times | 199, or 3,057 |
<!-- sizes:end -->

With 10 people it is 39 vbytes for each, and with 50 it is 16. The floor of this
design is the 10 vbytes of an entry. The take-back is not in these numbers, as it
is in the 353: whoever takes the marker pays for that out of it.

The marker comes on top, and it is not given back. If the keeper answers, it is
the keeper's, for its trouble. If it does not, it goes to whoever takes it after
the deadline, a miner as a rule. That is what makes sure that somebody does.
Alone it is 1,500 sats in the demo, and each further person adds an eighth, which
is more than one more output in the keeper's payment costs at the prototype's
fee. With it, one person pays this when the keeper does not answer, in sats:

<!-- sats:begin -->
| Sats for a vbyte | Alone | One of 10 | One of 50 | One of 88 |
| --: | --: | --: | --: | --: |
| 1 | 353 | 358 | 230 | 216 |
| 3 | 1,059 | 436 | 262 | 243 |
| 10 | 3,530 | 710 | 373 | 337 |
| 30 | 10,590 | 1,492 | 691 | 604 |
| 100 | 35,300 | 4,229 | 1,802 | 1,540 |
<!-- sats:end -->

So at the lowest fees it saves little, and the higher they are, the more.

**Being paid costs something too.** The keeper pays a note to an address of its
own, and to move that coin takes 131 vbytes, which is ten times a person's share
of a demand for 88. A note of 1,000 sats that is paid in this way is worth
nothing at 10 sats for a vbyte. One demand for many makes the *record* cheap. It
does not make a small payout on the chain worth having.

## Attacks

What has a transaction in it is run in `proto/group_tests.py`, and so are random
groups, where the watcher, the file and what is true have to agree on every note.
Every row with a reader's letter broke the first form.

| Who | Attack | What stops it |
| :-- | :-- | :-- |
| A, B, C | A window so long that it wraps around: Bitcoin reads 16 bits of a wait. Anybody took the marker in the demand's own block, and an honest keeper was in default on every note | The deadline is a block |
| A, B, C | How many blocks pass before anybody may take the marker stood nowhere on the chain. The keeper did not recognise a demand with another number, and a poster who was its friend could choose a year | Nobody comes before anybody else, and there is one number |
| A, B, C | An answer that points at a payment for the others, or a take-back with a pointer at nothing in it. No file could show the default on the note that was left out | A bit for each entry. A take-back is known by its lock time. A pointer says where |
| A, B, C | The list written in another form, so that the keeper does not see it and a watcher does | There is one form, and a coin with any other holds no list |
| A, B | Hold a payment over Lightning for one note, so that the answer for all the others waits for it. Eight blocks without the answer were then 250 defaults | The answer comes in steps |
| B | While the answer waits, ask to be paid on the chain for a note that could have been shown, at the right moment. It then could not be shown in time: a default with two requests and nothing else | What can be shown is shown at once |
| B | Have the payment for each of 250 notes fail in a block of its own, so that the keeper pays each with a transaction of its own. It lost 104,000 sats at the fees the notes were signed for | They are paid together. **The keeper's software has to do that, and is not written** |
| A, B | Pay people who receive through the keeper, and then demand their notes with the secrets that the payments gave. Small notes are paid on the chain, and are worth little there | The entry needs the user's key |
| A | A list posted before the note is signed. Whoever holds a note knows the secret that will wake every note made from it, and 4 bytes can be hit by luck | 8 bytes, and the keeper learns every secret in a list that is for it |
| B | A cheating keeper makes a second note that fits the same entry, and shows how that one ended. With 4 bytes it took a minute | 8 bytes, and each note is judged by its own hashes |
| A, B | A note for another chain, or one that Bitcoin cannot carry out. A note that is void because the one it replaced was paid | The rules of SPEC 7 and 8 hold here as well |
| B | A deadline a year away, with one note that the keeper cannot pay today. It held that note's money back, and refused everybody's requests, for a year | At most twice the note's window |
| B | Join a group whose poster asks for nothing, with 249 notes that the keeper made up. The marker's shares for them are the keeper's | Nothing here. **Whoever joins has to pay for their own entry** |
| The agent | Split a note into 88 and demand them with the one secret that wakes them, so that the marker pays for one | An entry for each note |
| The agent | Post a marker for a list that nobody has seen, and show the list when the deadline is over | The list has to be that of the coin which the demand spent |
| The agent | Leave a new marker that nobody would take, or leave one after the deadline, to put off the verdict | Under 1,000 sats, or after the deadline, it ends the demand |
| | Fill the list with entries that open nothing, or with notes that were over long ago | The marker pays for every entry |

## What it would change

The note gets one more term: that it can be demanded in a group. So it is a new
version of the note. The watcher, the proof file and the wallet learn the new
demand. The wallet also checks that a note made from another keeps the term. The
keeper's software answers a group. The old demand stays as it is.

## What is not known

- **Fees that have risen since the notes were signed.** The marker was to pay
  for the answer at the fee of that day. It is the same with a single demand
  (SPEC 12.14). A group's answer is larger where it has a secret for each, and
  then so is what the keeper loses.
- **How many can be demanded at once.** To demand a note takes 10 vbytes and to
  pay it takes 43. The keeper's payments of one look hang together, and a node
  takes only so much that does: 2,304 notes a block. Reader B
  demanded 12,500 notes of 1,000 sats in half a block, with the first form, from a
  keeper with a window of 13 blocks. Five honest people behind them were paid too
  late to be shown. With the second form that takes a sixth of a block. A window
  of 144 blocks leaves room for some 300,000. Software that starts a row of
  payments from each of its large coins would have room for more: reader B ran
  that, and it is not built. **A keeper that allows groups should not sign short
  windows.**
- **Who posts.** A wallet could: "37 others are waiting for this keeper as
  well. Join them." Or somebody who tests keepers and publishes who pays, as
  some do for ecash mints (`PRIOR_ART.md` section 15). Refused users would hand
  them their activation secrets, which a demand makes public anyway. Whoever
  collects the shares beforehand can keep them and post nothing, or post
  something that does not count, and the marker of that is the keeper's. Paying
  when the demand is in a block turns that trust around. Whether anybody would do
  any of it is a question for `OUTREACH.md`.
- **Whether small notes should be paid on the chain at all.** See above. Rule D5
  forbids a payment over Lightning while a demand runs, because its window has
  been running. With a window of a week there is room for one.
- **The last new marker.** It holds 1,000 sats. When taking it costs more than
  that in fees, nobody does it for the money, and whoever wants the file has to
  add a coin.
- **Large answers.** An answer with one payment or two secrets passes every node.
  One with more than 83 bytes of data passes those that run Bitcoin Core 30 or
  later with its own settings: 64 of 100 that could be reached on 3 December 2026
  at 04:21 UTC, 13,828 of 21,630 (counted from the list at
  https://btcnodes.io/api/v1/snapshots/latest/ , to which bitnodes.io leads).
  Nothing was looked up about miners. A keeper that does not want to rely on that
  can answer in more and smaller steps.
- **A cheaper entry.** For a note that the keeper has seen wake, the secret need
  not be on the chain. But then a note could be demanded while it is asleep and
  woken afterwards, and reader C showed what follows. A keeper that published a
  signed list of its live notes would have said itself which are awake, and a
  person would be one bit (`PRIOR_ART.md` section 16).
- **Who did this before.** One transaction for many people who leave an Ethereum
  side chain at once, with a bit or a few bytes for each, is from 2017 and 2018 at
  the latest (`PRIOR_ART.md` section 16). Whether anybody did it for a custodian
  on Bitcoin was not looked for.

## What comes next

1. Somebody else attacks the second form. Its author has been wrong about it
   once.
2. Answers from people who run mints and wallets (`ROADMAP.md`, M3). If nobody
   would sign a note, nobody needs a cheaper demand.
3. Then the watcher and the keeper's software.

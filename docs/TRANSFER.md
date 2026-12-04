# Paying another user of the same keeper

Status: **built on the chain model on 1 December 2026**, against the
stand-in for Lightning. Before it was built, three versions of the design
were written and two were attacked on paper by fresh readers, with the
words "break it". What was built differs from the last version wherever
that attack showed it was wrong. The last section tells the story, and
`docs/transfer-review/` keeps the record. No Lightning node has run it.
Nobody but its author has attacked the code.

It changes no rule of the judge, no field of a note and nothing that goes
on the chain. It changes the keeper's books, the keeper's software and the
wallet.

It answers one undecided point, SPEC 12.12, and one hole that was closed
only in the wallet, hole 8 in `docs/THREATS.md`.

## The problem

Alice holds a note. She wants Bob, who uses the same keeper, to hold its
value. The spec named two ways, and both were shut.

**The tool for change** (SPEC 6.4). The keeper signs a new note for Bob that
wakes when Alice opens her old note's release secret. That note says: I am
void if the old note's address was paid. Anyone can pay an address. Alice
pays her own old address with a coin of her own and takes the coin back.
Bob's note is then void, and Bob was never paid (hole 8). So a wallet
refuses every note made from somebody else's note (rule U5).

**An invoice** (SPEC 6.5 and 6.7). Bob asks the keeper for a deposit note
and its invoice. Alice asks the keeper to pay that invoice from her note.
The keeper's books refused. The invoice's hash is already the `activate` of
Bob's note, and no hash is taken twice (rule K5). The spec also warns that
a keeper paying its own invoice is the classic way to owe a note it was
never paid for (section 10).

## What must be true

1. **One sum, one claim.** At no moment can both Alice and Bob make the
   keeper pay.
2. **The claim moves in one step.** Alice's claim ends and Bob's begins by
   one event. No party can cause the one without the other.
3. **Once Bob counts the money, nobody can undo his note.** Not Alice, not a
   stranger, not the keeper, and not any two of them together.
4. **A keeper that cheats Alice or Bob ends in a default,** like any other.
5. **Bitcoin as it is.** The judge reads the chain and the published notes.
6. **Every watcher reaches the same verdict.**
7. **The design rule still holds** (SPEC section 5): every way a note can
   end leaves the keeper holding something it can put on the chain by
   itself.

## The design: the keeper pays its own invoice by opening its secret

A deposit note already has what Bob needs. It names no address of anybody
else's, so nothing voids it. It wakes by one secret, which the keeper made.
The second way above is the right one. It was shut only by a rule of the
keeper's books, and that rule can be opened for this one case.

### The steps

1. Bob asks the keeper for a deposit note, as for any deposit (SPEC 6.1):
   his key, his release hash, the amount. The keeper makes a secret `k`,
   signs a note for Bob with `activate = SHA256(k)`, and gives Bob the note
   and an invoice locked to that hash. Bob's note is asleep.
2. Bob's wallet reads the invoice against his note (rule U10). He gives
   Alice the invoice and his consent: a signature by his note's key that
   lets a note of this keeper pay that invoice (rule D6).
3. Alice asks the keeper to pay that invoice from her note, as for any
   invoice (SPEC 6.5), and passes on Bob's consent. The keeper's books
   check the whole request. Then the keeper's node drops the invoice, so
   that nobody can pay it from outside. Then the books sign a pay note for
   Alice whose `payout` is the invoice's hash, and a note for her change if
   there is any (rule D10).
4. Alice checks her new notes and opens her old release secret. Her old
   note ends and her pay note wakes.
5. Alice asks the keeper to pay the invoice. The invoice is its own, so no
   money moves over Lightning. The keeper opens `k`. That is one event with
   two effects: Alice's pay note ends, because `k` is the secret behind its
   `payout`, and Bob's note wakes, because `k` is the secret behind its
   `activate` (rule K14).
6. Bob has been paid when he holds his note, the keeper's signature on it,
   and `k`. That is what a deposit over Lightning gives him today.

The keeper gives `k` to Alice, and to Bob. Alice holds it as her proof of
payment: with Bob's note, it shows that Bob's note is awake.

SPEC 6.8 says the same in the spec's own words.
`proto/driver_tests.py` runs it
(`one_user_pays_another_through_the_keepers_own_invoice`).

### What changes

**In the judge, in the note and on the chain: nothing.** Alice's pay note is
an ordinary pay note. Bob's note is an ordinary deposit note. A demand on
either is answered with the kinds of answer the judge already reads.

**In the keeper's books, rule K14.** A note may name an invoice of the
keeper's own as the invoice it is to pay, where rule K5 refuses that today,
when all of these hold:

- The invoice belongs to a deposit note of this keeper that is still
  asleep.
- The two notes are for the same amount.
- No other note names that invoice.

Such a deposit is never called collected from outside, and its invoice is
never paid over Lightning. The keeper opens the deposit's secret only while
the paying note is live: awake, not turned into new notes, with no payment
of it under way over Lightning or on the chain. The books' own check
(`Keeper.audit`) names any other way that secret came to be known.

**In the keeper's software, rules D6 and D10.** A request that names an
invoice of the keeper's own carries the consent of the note it pays for.
The books check the whole request before the keeper's node drops the
invoice, and the node drops it before the books sign. If the node has taken
a payment for it, the request is refused.

**In the wallet, rule U10 for the payee.** Whoever is to be paid reads the
invoice against the note before handing it out, and signs the consent.

### Why the things that must be true would hold

1. One sum, one claim. Bob's note is owed only once `k` is known. From
   that moment the keeper can end any demand on Alice's pay note by showing
   `k`. Before it, Bob's note is asleep. The books keep `k` shut while
   Alice's value could still leave some other way.
2. One step. One secret ends the one note and wakes the other.
3. Nothing can undo Bob's note. A deposit note ends by Bob's own release
   secret or by a payment to Bob's own address. It has no `voids`.
4. A cheating keeper. If the keeper takes Alice's old secret and then does
   nothing, Alice demands her pay note. The keeper shows `k`, which puts it
   on the chain, and then Bob's note is awake and Bob can demand it. Or it
   pays Alice on the chain. Or it defaults. If the keeper opens `k` and then
   refuses Bob, Bob demands his note like any deposit, once he holds `k`.
   If the keeper gives `k` to nobody, Bob has not been paid in his own eyes,
   Alice has nothing to show him, and the gap is the one SPEC 12.3 names.
5. and 6. The judge is not changed.
7. The design rule. Alice's pay note ends by `k`, which the keeper holds.
   Bob's note ends as every deposit note does.

## Attacks

Each row was run on the chain model unless it says otherwise. The tests are
in `proto/tests.py` (`one_user_of_a_keeper_pays_another`,
`whoever_is_to_be_paid_reads_the_invoice_first`) and in
`proto/driver_tests.py`.

| Attack | What happens |
| :-- | :-- |
| Alice pays her old address and takes the coin back (hole 8) | Bob's demand reads PAID. Bob's note names no address of Alice's. What Alice voided is her own change |
| Alice and the keeper together try to undo Bob's note after step 5 | They hold neither Bob's release secret nor a payment to Bob's address |
| The keeper takes Alice's old secret and never opens `k` | Alice demands her pay note. The keeper shows `k`, pays her, or defaults |
| A pay note for 50,000 sats names an invoice for a note of 60,000 | Refused (K14). Without that check one secret ends the one and wakes the other |
| `k` is opened while Alice's pay note is asleep, turned into new notes, being withdrawn, or being paid on the chain | Refused (K14). Without that check Alice's value could leave another way as well |
| `k` gets out some other way: a careless keeper, or a leak | The books take a secret for what it is. Their own check then names the state. The keeper's secrets come from its private key, so nobody can work them out |
| The keeper's software calls Bob's deposit collected from outside | Refused (K14) |
| Somebody outside pays the same invoice over Lightning | After step 3 the node no longer has the invoice and refuses the payment. Before it, the deposit is collected and no note can name the invoice |
| The keeper's node pays the invoice to itself over Lightning | Refused (K14), and behind that, the books refuse a payment whose secret would wake a sleeping note (K4) |
| Bob opens his own release secret before he is paid | His sleeping note has ended. The books refuse to open `k`. Alice's pay note stays hers |
| Somebody who saw Bob's invoice names it in a note of the same size and goes no further, again and again | Refused without Bob's consent (D6). Whoever Bob gave his consent to can still do it once |
| A request the books refuse | Bob's invoice stands. It is dropped only for a note that is signed (D10) |
| The keeper gives Bob a good note and an invoice with another note's hash | Bob's wallet sees it (U10). If nobody looks, Alice's value goes to a note that is not Bob's, and no default follows |
| A reorg takes out a payment of Alice's note on the chain and the demand it answered | The keeper's software pays the note again from the same coin, so the old payment cannot come back as well (hole 20) |

## What it costs

- Bob must ask the keeper for an invoice before he can be paid, and sign a
  consent. With Lightning he asks for an invoice too.
- An invoice that a payer named and then left is dead. Bob needs a new one.
- The keeper's books get one more rule to keep, and it is the kind section
  10 of the spec calls the classic way to get this wrong.

## What it does not do

- It does not pass a note from hand to hand without the keeper. Every
  payment goes through the keeper's books.
- It does not pay a user of another keeper. That is a Lightning payment.
- It does not make two notes into one (SPEC 12.5).
- It does not hide who paid whom from the keeper.
- It does not close the gap in receiving (SPEC 12.3). If neither the keeper
  nor Alice gives `k` to Bob, Bob cannot demand his note.

## What is not known

- Whether the code has a hole. Nobody but its author has attacked it.
- How a real Lightning node drops an invoice, and whether a payment can
  slip in while it does. LND's description of cancelling an invoice was
  read (`proto/lightning_sources.json`). No Lightning node has run here.
- Whether reorgs can still hurt. They are tested one case at a time, never
  at random, and never on a node.

The move itself is not ours. The reference Cashu mint settles an invoice of
its own inside its books, with the same checks (`docs/PRIOR_ART.md` section
13). Nothing here may be called new.

## How the design got here

**First version.** Two changes to the tool for change. A new note would be
void only if the paying transaction also spent a marker of the old note by
the keeper's hand. And the keeper would sign a statement, a wake receipt,
that took the void away once the note was awake.

Three fresh readers, one of each of three models, were set on it. Two
reported. The third's run broke off with an error before it handed anything
back, and it was not run again, because the design had moved on by then.
Every one of the seven findings was real:

| What they found | Under the design as built |
| :-- | :-- |
| The wake receipt was a signature off the chain. A watcher that had not seen it said VOID, one that had said DEFAULT, and it could turn up months later. Found by both | No such paper. Bob's note wakes by a secret, as every note does |
| "Only by paying the old note in full" was false. The evidence needs the keeper's signature, not the keeper's money. Found by both | Bob's note has no void |
| Which way out of the marker script was used is in the witness, and a transaction's id does not cover the witness | No rule reads it |
| A signature over part of a transaction would let somebody else add the voiding payment | No rule reads it |
| An old release secret that is not 32 bytes: Bob holds everything and can never demand | Bob needs `k` and nothing of Alice's. The books take no other length for a secret (rule K12) |
| Somebody goes first. If Bob pays Alice for the note before he holds it, Alice can keep both | Alice pays an invoice and gets `k`, as with Lightning. What Bob gives for it is outside the protocol |

**Second version.** It kept both changes and made them harder to fool: the
void was read from the wait an input states, which a transaction's id
covers, and the wake receipt became a wake secret shown in the demand. Its
author dropped it on reading the spec again, for two reasons. A demand has
room for one secret: every data output is kept to 40 bytes on purpose (SPEC
7.1). And a note that wakes by a secret the keeper made, and that nothing
voids, is a deposit note. The spec had named that way and stopped at rule
K5 (SPEC 12.12).

**Third version.** The keeper pays its own invoice, as above. Three fresh
readers were set on it, with the code beside it, and could try it out in
scripts of their own. Two replied. The third's run broke off when the
agent's usage limit for its model ran out; its scripts and outputs are
kept, and the agent ran two of them again. No reader broke the design where
the judge sits. They found these, and each was checked by the agent first:

| What they found | What was built |
| :-- | :-- |
| The keeper's software called a payout gone when the chain would not take it back, and it could come back. Then the same sum could be paid twice: through this flow, or through a plain withdrawal. This was in the code as it stood, before any of this was built | Hole 20. Rules D7, D8 and D9 |
| The same, through a coin of the keeper's that was minutes old. From the reader whose run broke off | Rule D9: the keeper pays only with coins buried deeper than the deepest reorg it is built to survive |
| The books opened the deposit's secret by the old road, "collected", without any of the new checks | K14: such a deposit is never called collected from outside, nor paid over Lightning, and the books' own check names any other way its secret came out |
| The invoice was to be dropped before the books checked the request, so a request the books refused killed somebody's invoice. Found by both | D10: the books check first |
| With the books asked first, a user with a live note of the same size could still kill somebody's invoice, again and again, for nothing. The reader whose run broke off proposed the fix | D6: naming such an invoice needs the consent of the note it pays for |
| "`k` is public" was false. Opening it puts nothing on the chain | The text now says when `k` counts for the judge, and how Bob comes by it |
| Nobody was told to read the invoice against the note: a cheating keeper could hand Bob an invoice that wakes another note | U10 for whoever is to be paid |

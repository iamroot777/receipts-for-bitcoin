# Paying another user of the same keeper: a proposal

Status: a design on paper. **Nothing here is built.** This is its third
version, written on 1 December 2026. The first was put to fresh readers the
same day, with the words "break it". The second was dropped by its own
author before anyone read it. The last section says what happened to both.
The third version has not been attacked yet.

The third version changes no rule of the judge, no field of a note and
nothing that goes on the chain. It changes the keeper's books and the
keeper's software.

It is about one undecided point, SPEC 12.12, and one hole that was closed
only in the wallet, hole 8 in `docs/THREATS.md`.

## The problem

Alice holds a note. She wants Bob, who uses the same keeper, to hold its
value. The spec names two ways, and both are shut.

**The tool for change** (SPEC 6.4). The keeper signs a new note for Bob that
wakes when Alice opens her old note's release secret. That note says: I am
void if the old note's address was paid. Anyone can pay an address. Alice
pays her own old address with a coin of her own and takes the coin back.
Bob's note is then void, and Bob was never paid (hole 8). So a wallet
refuses every note made from somebody else's note (rule U5).

**An invoice** (SPEC 6.5 and 6.7). Bob asks the keeper for a deposit note
and its invoice. Alice asks the keeper to pay that invoice from her note.
The keeper's books refuse. The invoice's hash is already the `activate` of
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

## The proposal, third version: the keeper pays its own invoice by opening its secret

A deposit note already has what Bob needs. It names no address of anybody
else's, so nothing voids it. It wakes by one secret, which the keeper made.
The second way above is the right one. It is shut only by a rule of the
keeper's books, and that rule can be opened for this one case.

### The steps

1. Bob asks the keeper for a deposit note, as for any deposit (SPEC 6.1):
   his key, his release hash, the amount. The keeper makes a secret `k`,
   signs a note for Bob with `activate = SHA256(k)`, and gives Bob the note
   and an invoice locked to that hash. Bob's note is asleep.
2. Bob gives the invoice to Alice.
3. Alice asks the keeper to pay that invoice from her note, as for any
   invoice (SPEC 6.5). The keeper signs a pay note for Alice whose `payout`
   is the invoice's hash, and a note for her change if there is any. Alice
   checks them and opens her old release secret. Her old note ends and her
   pay note wakes.
4. The keeper pays the invoice. The invoice is its own, so no money moves
   over Lightning. The keeper opens `k`. That is one event with two
   effects: Alice's pay note ends, because `k` is the secret behind its
   `payout`, and Bob's note wakes, because `k` is the secret behind its
   `activate`.
5. Bob has been paid when he holds his note, the keeper's signature on it,
   and `k`. That is what a deposit over Lightning gives him today, and his
   wallet checks it in the same way.

Alice holds `k` too. It is her proof of payment, as with any invoice.

Neither wallet needs to know that the two users share a keeper. Alice pays
an invoice. Bob is paid on an invoice.

### What changes

**In the judge, in the note and on the chain: nothing.** Alice's pay note is
an ordinary pay note. Bob's note is an ordinary deposit note.

**In the keeper's books, one rule.** A note may name an invoice of the
keeper's own as its `payout`, where rule K5 refuses that today. All of
these must hold when the note is signed, and again when the secret is
opened:

- The invoice belongs to a deposit note of this keeper that is still
  asleep and has not ended.
- The two notes are for the same amount.
- No other note names that invoice.

The keeper opens the deposit's secret only while the pay note is live: awake,
not turned into new notes, with no payment of it under way over Lightning
or on the chain. Opening the secret is the payment. Nothing else is.

**In the keeper's software, one rule.** Before the books hear of a note that
names an invoice of the keeper's own, the keeper's Lightning node is told to
drop that invoice, so that nobody can pay it from outside. If the node has
already taken a payment for it, or holds one, the request is refused.

### Why the things that must be true would hold

1. One sum, one claim. Bob's note is owed only once `k` is public. From
   that moment the keeper can end any demand on Alice's pay note by showing
   `k`. Before that moment Bob's note is asleep. The rule for the books
   keeps `k` shut while Alice's value could still be claimed some other
   way.
2. One step. One secret ends the one note and wakes the other.
3. Nothing can undo Bob's note. A deposit note ends by Bob's own release
   secret or by a payment to Bob's own address. It has no `voids`.
4. A cheating keeper. If the keeper takes Alice's old secret and then does
   nothing, Alice demands her pay note. The keeper can show `k` on the
   chain, and then Bob's note is awake and Bob can demand it. Or it pays
   Alice on the chain. Or it defaults. If the keeper opens `k` and then
   refuses Bob, Bob demands his note like any deposit.
5. and 6. The judge is not changed.
7. The design rule. Alice's pay note ends by `k`, which the keeper holds.
   Bob's note ends as every deposit note does.

## Attacks tried on paper

| Attack | What happens |
| :-- | :-- |
| Alice pays her old address and takes the coin back (hole 8) | Nothing. Bob's note names no address of Alice's |
| Alice and the keeper together try to undo Bob's note after step 4 | They hold neither Bob's release secret nor a payment to Bob's address |
| The keeper takes Alice's old secret and never opens `k` | Alice's pay note is awake. She demands it. The keeper shows `k`, pays her, or defaults |
| The keeper ends Alice's pay note with `k` and denies Bob | `k` is public. Bob's note is awake by the note the keeper signed. Bob demands it |
| A pay note for 1,000 sats names an invoice for a note of 100,000 | The books refuse: not the same amount. Without that check the keeper owes 99,000 it never held |
| `k` is opened while Alice's pay note is asleep, is being replaced, is being withdrawn, or is being paid on the chain | The books refuse: the pay note is not live. Without that check Alice's value could still leave another way, and Bob's note would be a second promise for it |
| Somebody outside pays the same invoice over Lightning | The node no longer has the invoice. If the payment came first, the pay note was never signed |
| Two pay notes name one invoice | Refused by rule K5, as today |
| The keeper's node pays the invoice to itself over Lightning | The books already refuse a payment whose secret would wake a sleeping note |
| Bob opens his own release secret before he is paid | His sleeping note has ended. The books refuse to open `k`. Alice's pay note stays hers |
| Alice demands her old note on the chain where step 3 has her open its secret | The keeper pays her on the chain. Her pay note is void and never wakes. `k` stays shut |
| A stranger who has seen Bob's invoice names it in a pay note of its own and never goes on | Bob's invoice is dead. He asks for another. Not closed: SPEC 12.16 has the same weakness for any hash |

## What it costs

- Bob must ask the keeper for an invoice before he can be paid. With
  Lightning he must do the same.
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
  nor Alice gives `k` to Bob, Bob cannot demand his note. He has then not
  been paid in his own eyes, and Alice has every reason to pass `k` on.

## What is not known

- Whether the third version has a hole. It has not been attacked.
- Whether a reorg can hurt. The books take the keeper's word that an
  on-chain payment of the pay note can no longer confirm (SPEC section 10).
  A keeper that says so wrongly and then opens `k` pays twice.
- How a real Lightning node drops an invoice, and whether a payment can
  slip in while it does. No Lightning node has run here.
- Whether anyone does this. Services that hold Lightning balances for many
  users are an obvious place to look. Not looked for. Nothing here may be
  called new.

## How the design got here

**First version.** Two changes to the tool for change. A new note would be
void only if the paying transaction also spent a marker of the old note by
the keeper's hand. And the keeper would sign a statement, a wake receipt,
that took the void away once the note was awake.

Three fresh readers, one of each of three models, were set on it. Two have
reported. What they found, each point checked against the documents by the
agent that wrote the proposal:

| What they found | Under the third version |
| :-- | :-- |
| The wake receipt was a signature off the chain. One watcher saw it and another did not, and it could turn up months later. Found by both | No such paper. Bob's note wakes by a secret, as every note does |
| The void needed the keeper's signature, not the keeper's money. Found by both | Bob's note has no void |
| Which way out of the marker script was used is in the witness, and a transaction's id does not cover the witness | No rule reads it |
| A signature over part of a transaction would let somebody else add the voiding payment | No rule reads it |
| An old release secret that is not 32 bytes: Bob holds everything and can never demand | Bob needs `k` and nothing of Alice's. The keeper's books take no other length for a secret (rule K12) |
| Somebody goes first. If Bob pays Alice for the note before he holds it, Alice can keep both | Alice pays an invoice and gets `k`, as with Lightning. What Bob gives for it is outside the protocol |
| Notes signed under the old rule for a void must keep it | The rule for a void is not changed |

**Second version.** It kept both changes and made them harder to fool: the
void was read from the wait an input states, which a transaction's id
covers, and the wake receipt became a wake secret shown in the demand. Its
author dropped it on reading the spec again, for two reasons. A demand has
room for one secret: every data output is kept to 40 bytes on purpose (SPEC
7.1). And a note that wakes by a secret the keeper made, and that nothing
voids, is a deposit note. The spec had named that way and stopped at rule
K5 (SPEC 12.12).

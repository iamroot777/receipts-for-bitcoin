# Passing a note to somebody else: a proposal

Status: a design on paper, written on 1 December 2026. **Nothing here is
built.** It is written down to be attacked first. If it survives, it changes
the note format, the judge, the keeper's books and the wallet, and that is a
new version of the protocol.

It is about one undecided point, SPEC 12.12, and one hole that was closed
only in the wallet, hole 8 in `docs/THREATS.md`.

## The problem

Alice holds a note. She wants Bob, who uses the same keeper, to hold its
value. Today the only tool is the one for change: the keeper signs a new
note that wakes when Alice opens the old note's release secret (SPEC 6.4).

That tool is not safe for Bob. The new note says: I am void if the old
note's address was paid. That line is there so one sum cannot be collected
twice. But anyone can pay an address. Alice pays her own old address with a
coin of her own and takes the coin back. Bob's note is then void, the
keeper's honest answer says so, and the judge agrees. Bob was never paid
(hole 8). The wallet's rule U5 stops this by refusing every note made from
somebody else's note. So a note cannot be passed on at all.

## What must be true

1. **One sum, one claim.** At no moment can both Alice and Bob make the
   keeper pay.
2. **Nobody goes first.** Alice gives up her claim and Bob gets his in one
   step.
3. **Only the keeper's own payment can undo Bob's note.** Not Alice, and not
   a stranger.
4. **A keeper that cheats Bob ends in a default,** like any other.
5. **Bitcoin as it is.** The judge reads the chain and what was published.
6. **The design rule still holds** (SPEC section 5): every way a note can
   end leaves the keeper holding something it can put on the chain by
   itself.

## The proposal

Two changes.

### 1. A note is void only by the keeper's own hand

Today: a new note is void if an output of at least the old amount pays the
old note's address.

Proposed: a new note is void if such an output exists **in a transaction
that also spends a marker of the old note through the keeper's branch**.

A marker of the old note is any coin locked to the old note's marker script.
Anyone can make one: that is what a demand does. Only the keeper can spend
it through the keeper's branch, because that branch needs the keeper's
signature over that very transaction. So the evidence that voids a new note
can only be made by the keeper, and only by paying the old note in full to
the old note's holder.

A note would list, for the note it replaced: its address, its amount, and
its marker script's address. A pointer already needs the chain to be
followed (SPEC 7.2). The judge would look at the transaction it points to:
does it pay the old address enough, and does one of its inputs spend the old
note's marker with the keeper's branch?

What follows for the keeper's books: a note that was turned into new notes
is paid on the chain only in answer to a demand. An ordinary payment to its
address would no longer void the new notes, so the books must refuse to make
one (a change to rule K8).

With this change alone, Alice can no longer void Bob's note. Paying her old
address herself does nothing to it.

### 2. The keeper signs that a note is awake

Change 1 leaves one way to rob Bob: Alice and the keeper together. After
the hand-over, Alice demands her dead old note. An honest keeper answers
with her release secret. A dishonest one pays her instead. That payment is
by the keeper's hand, so Bob's note is void, and the record shows a keeper
that answered every demand.

Proposed: when a note wakes, the keeper signs a short statement, "this note
is awake", over the note's hash. Call it the note's **wake receipt**. The
judge's rule: if a wake receipt is published for a note, nothing can make
that note void. The keeper then has the answers it has for a deposit: a
secret that ends the note, or a payment to it.

An honest keeper signs a wake receipt only when its books say the note is
awake. A note is awake only if the note it replaced ended by its secret
(rule K13), and such an old note is never paid again. So an honest keeper
never holds both a wake receipt and evidence of a void for the same note.
`Keeper.audit` already checks the state behind this.

### The hand-over, step by step

1. Alice asks the keeper for a new note made out to Bob's key and Bob's
   release hash. The keeper signs it. It is asleep.
2. Alice gives Bob the new note. Bob's wallet checks it.
3. Alice opens her old release secret to the keeper and to Bob. The old
   note ends. The new note wakes.
4. The keeper signs the wake receipt. Bob has been paid when he holds four
   things: the note, the keeper's signature on it, the old release secret,
   and the wake receipt.

If Alice demands her old note before step 3, the keeper pays her on the
chain, the new note never wakes, the keeper signs no wake receipt, and Bob
was never told he was paid. If the keeper stalls at step 4, Bob or Alice can
still demand the new note on the chain with the old release secret, and the
keeper has to pay it or default, unless it truly paid the old note first.

## Attacks tried on paper

| Attack | What happens |
| :-- | :-- |
| Alice pays her old address and takes the coin back | Nothing. The transaction spends no marker through the keeper's branch |
| A stranger posts a demand on Alice's old note during the hand-over | The keeper pays Alice on the chain. The new note never wakes. Bob holds no wake receipt and gave nothing |
| Alice demands the old note after the hand-over | The keeper shows her release secret. No payment, so nothing voids Bob's note |
| The keeper pays Alice's old note after the hand-over, to void Bob's | Bob publishes the wake receipt. The void does not count. The keeper pays Bob too, or defaults |
| The keeper pays the old note first, then signs a wake receipt anyway | Its own fault. Same result |
| The keeper signs the wake receipt before Alice has opened her secret | Bob does not hold the old release secret yet, so he does not treat the note as paid. He could not demand it either |
| The keeper never signs the wake receipt | Bob waits, or demands the new note on the chain |
| Bob keeps the wake receipt to himself | Only Bob can lose by that |
| The keeper makes a marker of the old note itself and spends it with a payment | That is a void by the keeper's hand, as designed. It has paid the old note in full to its holder. A wake receipt still defeats it |
| Somebody copies the keeper's signature from one answer into another transaction | A signature covers every input and output of its transaction |
| A wake receipt is passed off as a signature on a note, or the reverse | The two are signed over different words in front of the hash |
| Bob passes the note on to Carol | The same steps again, one link at a time |

## What it costs

- One more signature by the keeper for each hand-over. Nothing on the chain.
- A keeper can no longer pay a replaced note with an ordinary payment. The
  user demands it, or opens the secret and takes the new notes.
- The judge looks at one more transaction when it follows a pointer that
  claims a void.
- The wallet's rule U5 becomes: the note names exactly the note it replaces,
  and if that note was not mine, I hold a wake receipt before I count the
  money as mine.

## What it does not do

- It does not let a note pass to a user of another keeper. That is a
  Lightning payment.
- It does not make two notes into one (SPEC 12.5).
- It does not hide who paid whom from the keeper.
- A signed statement now matters to the judge. SPEC section 11 says that
  hashes and not signed messages change a note's state, because a signature
  can be made at any time and shown to some and not others. The wake
  receipt is the keeper's own signature and can only take a defence away
  from the keeper, as the note itself does. Whether that reasoning holds is
  the first thing to attack.

## What is not known

- Whether it has a hole. It was written in one sitting by the agent that
  wants it to work.
- Whether a reorg that removes the keeper's payment of an old note can leave
  a keeper holding a wake receipt and a void. Reorgs are open for the whole
  protocol (SPEC 12.11).
- Whether anyone has done this. Not looked for. Nothing here may be called
  new.

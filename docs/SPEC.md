# Receipts for Bitcoin: protocol, version 2

Status: a prototype specification. Everything here is implemented in `proto/` and
tested on a chain model and on one Bitcoin Core node on regtest. Nothing here
has run on a public Bitcoin network. The keeper's software (section 15) has
met a stand-in for Lightning and, on regtest, three LND nodes. Section 12
lists what is undecided.

The code is the reference. Where this text and `proto/receipts.py` disagree,
that is a bug in one of them: fix it and note it in `docs/LOG.md`.

## 1. The problem

Most people who hold bitcoin hold it through someone else: an exchange, a
custodial Lightning wallet, an ecash mint. Call that someone a **keeper**.

When a keeper stalls or refuses a withdrawal, the user has nothing to show.
The keeper can say the money was already paid, or that it was never deposited,
and an outsider cannot tell who is lying. Proof-of-reserves shows a keeper has
coins. Proof-of-liabilities shows its books add up. Neither shows that it pays
when asked.

This protocol gives a user two things:

1. A signed promise from the keeper for every deposit, which the user gets in
   the same step as paying.
2. A way to ask for the money on the Bitcoin chain so that the keeper has only
   three futures: show that the promise has ended (section 5), pay now, or be
   publicly in default.

It uses Bitcoin and Lightning as they are today: signatures, relative time
locks, small data outputs, and the hash lock that a Lightning payment already
has. No new opcode, no covenant, no trusted third party.

## 2. What it does not do

- It does not get the money back. A default proof is evidence. What follows
  from it (wallets warning other users, a court, an insurer) is outside the
  protocol.
- It does not stop a keeper that takes everything and disappears on one day.
  It makes a slow or selective refusal visible while there is still time for
  others to leave.
- It does not hide anything. Whoever is to judge a demand has to see the note,
  with its amount and its keys. A spend of the marker shows everybody the
  note's hash, both keys and the window.
- It does not prove the keeper is solvent.
- It does not prove that a keeper never paid. A default shows that the keeper
  was asked on the chain and showed nothing in time (section 14).

## 3. Parties and terms

| Term | Meaning |
| :-- | :-- |
| Keeper | Holds bitcoin for others. Known by one public key. |
| User | Deposits with a keeper. Uses a fresh key for every note. |
| Watcher | Anyone who reads the chain and published notes and applies section 8. Trusted by nobody. |
| Note | The keeper's signed promise to one user for one amount. |
| Demand | A transaction the user posts to ask for a note's money. |
| Marker | Output 0 of a demand: a small coin whose spending is the outcome. |
| Answer | The keeper's transaction that spends the marker. |
| Secret | 32 bytes whose SHA-256 is one of a note's hashes: what the Lightning specifications call a payment preimage. Never an invoice's `payment_secret` (BOLT 11, field `s`). |
| Evidence | What an answer shows: a secret, a payment, or a pointer to a payment. |
| Default | A valid demand whose marker the user took back after the window, or the keeper took without evidence (sections 7.3 and 8). |

## 4. The note

A note is canonical JSON: keys sorted, no spaces, exactly the fields below
(`Note.encode()`). Its hash is SHA-256 of those bytes. The keeper's signature
is ECDSA (secp256k1) over that hash, in DER, with the lower of the two values
of S that fit, and nothing after it. No other form of it counts. Bitcoin Core's
library takes no other, and OpenSSL takes both values of S: a keeper could hand
out the form that only a part of all checkers takes.

| Field | Type | Meaning |
| :-- | :-- | :-- |
| `v` | 2 | Version. |
| `chain` | string | The one chain this note is a debt on. A test note is never a debt on the real chain. |
| `keeper` | 33-byte key | Who owes. |
| `user` | 33-byte key | Who is owed. Fresh per note. |
| `amount_sats` | integer | How much. |
| `activate` | 32-byte hash | The note is **live** once the secret behind this hash has been opened (rule K13). A demand carries it. |
| `release` | 32-byte hash | The user's secret. Showing it **ends** the note. |
| `payout` | 32-byte hash or null | Payment hash of someone else's invoice. Showing its secret ends the note. |
| `voids` | list of (script, sats) | The note is **void** if an output of at least that many sats pays that script. |
| `window_blocks` | integer, 1 to 65,535 | After this many blocks the user can take the marker back. An answer has to be confirmed before that (7.4). |
| `marker_min_sats` | integer | Smallest marker the keeper must answer. |
| `nonce` | 16 bytes | Makes every note unique. |
| `parent` | 32-byte hash or null | The note this one replaced. No rule of the judge reads it. A keeper's books use it to find that note. |
| `label`, `terms` | text | For humans. |

A note is **well formed** when Bitcoin can carry it out (`receipts.note_problem`):

- `window_blocks` is 1 to 65,535. Bitcoin reads only 16 bits of a relative
  wait, and two higher bits change what the wait means (BIP68, BIP112). A
  larger number would be one wait in the note and another in the marker.
- `keeper` and `user` are real compressed public keys. Every hash is 32 bytes.
- `activate`, `release` and `payout` are three different hashes. The secret
  that wakes a note must not also end it.
- `amount_sats` is at least 1 and `marker_min_sats` at least 0. Neither is
  more than all the bitcoin there will be.
- The nonce is 16 bytes. Every entry of `voids` is a script and at least one
  sat. `chain` is not empty. `chain` and `label` are plain text, of at most 32
  and 80 characters: the 95 characters from space to `~` and no others. What a
  language calls printable changes with its version, and then one default has
  two verdicts (hole 56).

A keeper does not sign anything else, a wallet does not accept it, and a
watcher gives no verdict on it.

**A secret is exactly 32 bytes**, as a Lightning payment preimage is. A demand
and an answer can each carry 32 bytes and no other length. So something of
another length that hashes to the right value is not a secret: it wakes
nothing and ends nothing.

Derived from the note, never stored in it:

```
pay script     <note hash> OP_DROP <user> OP_CHECKSIGVERIFY
               1 OP_CHECKSEQUENCEVERIFY                                    (P2WSH)
marker script  <note hash> OP_DROP
               OP_IF  <keeper> OP_CHECKSIG
               OP_ELSE <window> OP_CHECKSEQUENCEVERIFY OP_DROP <user> OP_CHECKSIG
               OP_ENDIF                                                    (P2WSH)
```

The pay script's address is **the note's address**. It commits to the whole
note, so no two notes share one. Only the user can spend from it, and only
once the payment has one confirmation (section 11 says why). The marker
script commits to the note in the same way, so a marker belongs to exactly
one note.

### A note's life

```
            activate secret public                 a settle secret known to keeper,
 asleep  ───────────────────────────►   live   ───  or its address paid,           ───►  ended
                                                    or a `voids` output exists
```

A note has no other states and no other ways to change state. In particular
a signature on a message never changes a note's state. Section 11 says why.

## 5. The design rule

> Every way a note can end leaves the keeper holding something it can put on
> the chain by itself.

- Ended by `release`: the keeper holds the user's secret.
- Ended by `payout`: the keeper holds the preimage of the invoice's payment hash.
- Ended by payment: an output to the note's address is on the chain.
- Void: an output to the replaced note's address is on the chain.

So a keeper that stays silent had nothing to show, or did not show it in time.
A default does not say which. It records that the keeper was asked on the
chain and showed nothing, and for that nobody has to be asked (section 14).

A second rule applies to every answer:

> An answer either shows that the note has ended, or ends it by paying.

Both rules speak about the keeper. That a note has ended only when its user
was paid, or chose to release, is the other half, and it is the weaker one. A
review found its blind side: one way to end a note, `voids`, can be set off by
whoever holds the key to the address it names. Section 6.4 says what follows
from that. Section 9 has the checks that only a user's wallet can make, and
12.19 has a secret that is not a payment.

## 6. Flows

Each flow is a scene in `proto/demo.py`. "Lightning" in the prototype is an
on-chain hash-locked coin with the same shape (`htlc_script`). Like
Lightning's own scripts, it opens only to a secret of 32 bytes.

These are the flows of a custodial Lightning wallet. Paying in from the chain,
as at an exchange, is not designed (12.23), and an ecash mint has only a
sketch (`CASHU.md`).

### 6.1 Deposit (scene 1)

1. User sends the keeper a fresh key and a release hash.
2. Keeper picks a secret `k`, signs a note with `activate = SHA256(k)`, and
   sends note and signature. The note is asleep.
3. User checks the note (section 9) and pays a Lightning invoice whose payment
   hash is `activate`.
4. Keeper can only collect by revealing `k`. Collecting and waking the note
   are one event. If the keeper never collects, the payment times out and the
   user has lost nothing.

### 6.2 Withdraw over Lightning (scene 2)

1. User makes an invoice for the **full note amount** whose payment hash is the
   note's `release` hash.
2. Keeper pays it. The user's node reveals the release secret to take the
   money. The keeper now holds the secret that ends the note.

### 6.3 Withdraw on the chain (scene 3)

Keeper pays the note's address with an ordinary output, alone or batched.
Nothing else is needed. The payment is its own evidence, for as long as its
block stays in the chain.

In a batch, the output must be one of the first 256 of its transaction. A
pointer (7.2) has one byte for the output number.

### 6.4 Turn one note into new ones (scenes 7, 8, 9, 12)

Needed for partial withdrawals, change, and paying an invoice (6.5).

The new notes are made out to the user who holds the old one. Old and new
are tied together by an address only the old note's user controls, so:

> Whoever holds the key to the old note can void every note made from it,
> by paying the old address with a coin of their own and taking it back.

That is harmless when it is the same user. It is the reason a wallet refuses
a note whose `voids` names an address it does not hold the key to (rule U5).
Value passes to another user of the same keeper by another flow: the user
pays an invoice (6.8).

1. User asks for new notes that add up to no more than the old one.
2. Keeper signs them with `activate = old.release` and
   `voids = [(old note's address, old.amount)]`. They are asleep.
3. User checks them and opens the old note's release secret to the keeper.

Step 3 is a single event with two effects: the old note ends and the new ones
wake. Nobody goes first, so nobody can be left holding nothing.

If instead the user collects the **old** note on the chain, the payment to the
old note's address voids every new note.

### 6.5 Pay somebody else's invoice (scene 7)

As 6.4, where one new note carries `payout = the invoice's payment hash`. The
keeper pays the invoice and thereby learns the secret that ends that note.
If it does not pay, the user demands that note and the keeper must pay the
user on the chain instead.

### 6.6 A payment fails (scene 9)

Keeper signs a replacement for the pay note (6.4 again, with the pay note as
the old note). User opens the pay note's `release` secret. The keeper must
not sign the replacement while the payment could still succeed.

### 6.7 Receive from somebody else (scene 10)

User registers release hashes and keys in advance. For an incoming payment the
keeper signs a note as in 6.1 and gives the payer the invoice. The payer's
proof of payment is the secret that wakes the user's note. See 12.3 for the
gap in this flow.

### 6.8 Pay another user of the same keeper

Not a scene of the demo. It runs in `proto/driver_tests.py`
(`one_user_pays_another_through_the_keepers_own_invoice`), with the
transactions the demo already shows.

1. Bob asks the keeper for a deposit note and its invoice, as in 6.1. He
   reads the invoice against his note (rule U10) and gives it to Alice,
   with his consent: a signature by his note's key that lets a note of this
   keeper pay that invoice (rule D6).
2. Alice has that invoice paid from her note, as in 6.5, and passes on Bob's
   consent. The keeper's node drops the invoice, the keeper signs a pay note
   for her whose `payout` is the invoice's hash, and she opens her old
   release secret.
3. The invoice is the keeper's own. The keeper pays it by opening the secret
   it made for Bob's deposit. Nothing is sent over Lightning (rules K14 and
   D10).

That one secret ends Alice's pay note and wakes Bob's note. Bob holds a
plain deposit note. It names no address of Alice's, so nothing voids it.

For the judge nothing has happened until the secret is shown: in a demand,
in an answer, or by being passed on. Until then Alice can demand her pay
note, and the keeper's answers are that secret, a payment to Alice, or a
default. Bob has been paid when he holds his note, the keeper's signature
on it and the secret. He gets the secret from the keeper, from Alice, or
from the chain (12.3).

How this came to be, and what was tried against it, is in
`docs/TRANSFER.md`.

## 7. Demand and answer

### 7.1 The demand transaction

```
output 0   marker   value >= marker_min_sats, to P2WSH(marker script)
output 1   tag      OP_RETURN  "RCP2" || activation secret (32)
output 2+  anything (change)
```

The tag is 36 bytes of data. Which note is meant is fixed by the marker. No
data output in this protocol has a script longer than 40 bytes, on purpose:
a node can be set to refuse larger ones.

Every data output here, the tag and the evidence of 7.2 alike, is
`OP_RETURN` followed by one push written the short way: one byte that gives
the length, then the data. Bitcoin has longer ways to write the same push.
A watcher reads none of them, so a tag or an answer written any other way
shows nothing.

The activation secret goes on the chain so the keeper cannot be kept in the
dark. From the moment the demand confirms the keeper knows the note is live
and knows every secret the demand opens.

The demander must make the note and the keeper's signature available to
watchers, filed under the demand's transaction id. The keeper already has
both, and recognises the demand by its marker (`Keeper.note_for_marker`).

### 7.2 Answers

The keeper spends the marker (the first branch of the script) in a transaction
that carries one of:

| Evidence | Form | Verdict |
| :-- | :-- | :-- |
| A secret | `OP_RETURN` and one push of `"RCA2" 0x01 secret(32)`, hashing to `release` or `payout` | SETTLED |
| A payment | any output of at least `amount_sats` to the note's address, in the answer itself | PAID |
| A pointer | `OP_RETURN` and one push of `"RCA2" 0x03 txid(32) vout(1)`, naming a confirmed output of at least `amount_sats` to the note's address | PAID EARLIER |
| A pointer | the same form, naming a confirmed output that satisfies an entry of `voids` | VOID |
| Anything else | | DEFAULT (BAD ANSWER) |

A pointer names an output confirmed no later than the answer itself, and
only outputs 0 to 255. Its 32 bytes are the transaction id in the order it
is displayed. A pointer at nothing is "anything else".

### 7.3 Default

After `window_blocks` the user can spend the marker with the second branch.
That transaction is the proof that nobody answered.

The marker's script decides **who** may spend it and **when**. It does not
decide **what** an answer proves: that is read off the answering transaction
by the rules above. A keeper can therefore take a marker without evidence.
That is a valid Bitcoin transaction and a default with the keeper's own
signature on it.

Which of the two branches a spend took is read the way Bitcoin reads it: the
second branch ran if the chooser on the witness is empty, all zeros, or
"minus zero". Nodes pass on only the empty form; a block may hold the others.

### 7.4 Timing, as seen on a node

`proto/node_tests.py`, on Bitcoin Core:

- Until the window ends, the user's take-back cannot enter a mempool, so it
  cannot stand in the way of an answer.
- Once the window has ended, an answer and a take-back that are both
  unconfirmed replace each other by fee. So an answer has to be **confirmed**
  before the window ends, not merely sent.
- A keeper may answer a demand that is still unconfirmed. If it answers
  with money, the payment hangs on the user's own unconfirmed transaction:
  the user can replace the demand, and the payment goes with it. The
  keeper's software (section 15) answers only demands that are in a block,
  and pays with a transaction of its own that does not hang on the demand.
- A verdict is as final as its block. After a reorg the watcher reads the new
  chain: an answer that pointed at a payment which is gone becomes a bad
  answer, and a default whose take-back is gone can still be answered.

Not seen on a node, and argued from the second point: a keeper can put a spend
of the marker that shows nothing into mempools before the window ends, as
large and as cheap as nodes pass on. To replace it the take-back has to pay
at least that spend's whole fee, and more (Bitcoin Core 32.1,
`doc/policy/mempool-replacements.md`, rules 3 and 4, read on 3 December
2026). If the spend gets into a block it is a bad answer with the keeper's
signature. Until one of the two does, the demand reads as OVERDUE and no file
proves a default (`THREATS.md` section 3).

## 8. Watcher rules

Implemented in `receipts.check_demand`, `receipts.judge_spend` and
`watcher.Watcher`.

A transaction is a **valid demand** on a note when all of these hold:

1. The keeper's signature covers the note.
2. The note is well formed (section 4).
3. The note's `chain` is the chain being read.
4. Output 1 is a tag.
5. Output 0 pays the note's marker script, which names the note.
6. The secret in the tag hashes to `activate`.
7. Output 0 holds at least `marker_min_sats`.
8. The transaction is not a miner's coinbase. Nobody can spend a coinbase
   output for 100 blocks, so the keeper could not answer while its window ran.

Verdict on a valid demand:

| State of the marker | Verdict |
| :-- | :-- |
| Unspent, window not over | OPEN |
| Unspent, window over | OVERDUE |
| Spent by the user's branch | DEFAULT |
| Spent by the keeper's branch | by the evidence table in 7.2 |

An invalid demand has no verdict, whatever happens to its marker. A demand
for which nobody has published a note is UNKNOWN NOTE. Anybody can publish a
note next to a demand. The marker commits to one note, and that is the note
a watcher judges by.

A watcher that can see the whole chain adds one line to a default when it
applies: the note's address was already paid, so the keeper failed to
**answer**, not to pay.

## 9. Rules for a user's wallet

Implemented in `wallet.check_note`. Check before paying for a note or opening
a secret for it.

- **U1** The keeper's signature covers exactly this note, and the note is well
  formed (section 4).
- **U2** The note names my key, my release hash, and the agreed amount.
- **U3** `activate` is the hash I expect: the payment hash of the deposit I am
  about to pay, or the release hash of the note being replaced.
- **U4** `payout` is the payment hash of the invoice I asked to have paid, or
  absent. It does not repeat another hash of the note. It is not a release
  hash of my own: if it were, opening that secret later, to be paid for
  another note, would end this one unpaid. A wallet takes for its own every
  release hash it could ever have given out. They all come from its seed, so
  a wallet that is made again from the seed knows them as well (hole 54).
- **U5** `voids` lists exactly the address of the note being replaced, for its
  full amount, and I hold the key to that address. Empty for a deposit.
- **U6** The window is no longer than I am willing to wait, and not so short
  that a default would mean nothing. The marker is affordable.
- **U7** The note names the chain I am on.
- **U8** Never take a Lightning payment locked to a note's release hash for
  less than the note's full amount. Taking it opens the secret.
- **U9** Never hand out a note's address or reuse it. Whoever pays that
  address pays the keeper's debt.

- **U10** Before I pay an invoice as a deposit, or hand one out for somebody
  else to pay: it names my note, its payment hash is the note's `activate`,
  and its amount is the note's amount. An invoice that brings no such note
  buys no promise. Paying it is a gift, and the wallet says so before any
  money moves (`wallet.promise_or_gift`). An invoice handed out unread can
  be one that wakes somebody else's note (6.8). What is read is what the
  user's own node will pay: the invoice's text, as that node reads it, and
  not fields handed over beside the text. The keeper's software had that
  fault (hole 27); the prototype's wallet is given fields, so for the wallet
  this is argued, not run.

**What a seed does not bring back.** A wallet that is made again from its seed
has every key and every release secret. It does not have the notes, the
keeper's signatures, or the secret that the payment of a deposit brought. A
demand that anybody can judge takes all of them (section 8). The keeper has the
notes, and the case that matters is a keeper that says no. So a wallet has to
keep them somewhere that outlives the phone. The seed can encrypt them. Not
built.

The same loss reaches money that was already paid. A note's address is a
script that holds the note's hash (section 4), and what stands on the chain is
the hash of that script. A wallet with the key and without the note cannot work
out the address, so it cannot find a payment to it, and it cannot spend one:
the spend has to show the script (BIP 141). The note's hash is on the chain
only where a marker of the note was spent. After a plain payment it is
nowhere. So a wallet moves such a coin on as soon as its one block is over,
and keeps the note until then. The keeper still has the note and could hand it
over again. Nothing makes it. Found on 3 December 2026 by a reader of
`docs/TEN_MINUTES.md`, in the code. Not run.

U8 and U9 are behaviour, not checks. They are not implemented.
`wallet.check_note` has no default for the shortest window the wallet will
take (U6) or for the release hashes it has given out (U4). Only the wallet
knows them, and a check given nothing for them checked nothing (hole 32).

**How an invoice names its note.** Its description is the word `receipt`, a
space, and the note's hash in hex. That fits the description of a Lightning
invoice, which the payee's node signs with the rest (BOLT 11). A wallet that
knows nothing else about a keeper can see from this whether a receipt is on
offer at all.

## 10. Rules for a keeper

Implemented in `keeper.Keeper`, tested in `tests.py`, attacked at random by
`a_random_attacker_cannot_drain_the_keeper`. The attacker is every user and
every payee. It is also the keeper's own software calling the books wrongly,
wherever the books can tell from what they hold.

The chain can only punish a keeper for what it signed. These rules stop it
from signing two promises for the same money.

- **K1** Replace a note only while it is live, and by at least one new note.
- **K2** Replace a note at most once.
- **K3** New notes never add up to more than the note they replace.
- **K4** A release secret pays out once: the keeper pays the user's invoice
  with it, or it wakes new notes. Never both.
- **K5** No hash is accepted twice, in any role. And none whose secret the
  keeper already knows: a note on it would be born ended.
- **K6** Before paying any invoice, its payment hash must belong to exactly
  one live note that asked for that payment, and each request is paid once.
- **K7** Answer only a valid demand (section 8). Answer it with a secret if
  one is known, then with a pointer if a payment exists that can be pointed
  at, and only then with money. A payment can be pointed at when a pointer
  can name its output, which is one of the first 256 of its transaction,
  and when it is buried as deep as the keeper's software asks: as deep as
  the deepest reorg it is built to survive (section 15). That holds for the
  keeper's own payment as for one by somebody else, to the note's address
  or to the address of the note it replaced. A pointer at a payment that a
  reorg has taken away is a bad answer, with the keeper's signature on it.
  While the keeper's own payment is not buried, a demand waits (K9). While
  only somebody else's payment is there, and not buried, the keeper pays
  the note itself: it owes the note in its books, and the other payment was
  a gift to the note's holder. The keeper's own payments go to outputs 0 to
  255, and its books refuse to take note of one anywhere else. A keeper
  that set out to pay something that is not a demand would keep its next,
  valid demand waiting (K9).
- **K8** From the moment the keeper decides to pay a note on the chain, every
  note made from it is void, confirmed or not.
- **K9** One answer at a time per note. While a payment for a note is under
  way, a demand on it waits for the outcome: over Lightning, until the
  payment has gone through or failed, and on the chain, until the payment
  can be pointed at (K7).
- **K10** No note under `min_note`. A note below the dust limit could not be
  paid on the chain by a normal transaction.
- **K11** Sign only well-formed notes (section 4).
- **K12** A secret is exactly 32 bytes. Anything else ends nothing and wakes
  nothing, however it hashes.
- **K13** Only its activation secret wakes a note. A deposit wakes when the
  keeper collects it, which opens the secret the keeper made for it. A note
  made from another wakes when that note's release secret is opened, which in
  the same step ends the old note. Nothing else wakes a note. Two notes for
  the same money are never both awake.
- **K14** A note may name an invoice of the keeper's own as the invoice it is
  to pay, where K5 would refuse the hash: the invoice of a deposit note that
  is still asleep, for the same amount, which no other note names. Such a
  deposit is never collected from outside, and its invoice is never paid
  over Lightning. The keeper pays it by opening the deposit's secret, and
  only while the paying note is live: awake, not turned into new notes, and
  with no payment of it under way. That one step ends the paying note and
  wakes the deposit note (6.8).

The rules are enforced where the books change. The books can also be read
as they stand: `Keeper.audit` lists every way they contradict the rules, and
honest books give an empty list. The random attacker asks for it after every
step. A keeper can do the same, and stop paying the moment it reports
anything.

The books cannot see the world. They take the keeper's word that a deposit
was collected, that a payment failed, and that a payout can no longer
confirm. A keeper that says one of these wrongly pays twice, and nothing
here stops it. The keeper's software never says the third of a payout that
was sent (rule D7, section 15).

Timing, which follows from K9: `window_blocks` must exceed the longest time a
Lightning payment can stay unresolved, plus the time for the keeper's
payment on the chain to be buried and for its answer to be **confirmed**
after that (7.4). Section 15 counts it out. A keeper that lets a payment
hang past the window has to choose between a default and the risk of
paying twice.

A demand on a note the keeper is paying on the chain, or on a note made
from one it is paying, waits in the same way until that payment can be
pointed at.

A keeper must also never reveal an activation secret without booking the
deposit it stands for. Paying one's own invoice is the classic way to get
this wrong. Rule K14 is the one case where a keeper does it: the deposit is
then booked against the note that paid for it, for the same amount. Opening the secret is what makes the note owed, whether or not
the money arrived: the chain sees the secret and nothing else. A keeper
whose collecting transaction shows the secret and then loses a race with
the user's take-back owes a note it was never paid for.
`opening_a_deposits_secret_is_what_makes_the_note_owed` shows it.

## 11. Why these choices

**Hashes, never signed messages, change a note's state.** Bitcoin script
cannot check a signature on an arbitrary message, and a signature is not an
event: it can be made at any time and shown to some people and not others. A
secret is either public or it is not.

**The marker decides who and when; the watcher reads what.** Version 1 made
the script enforce on-chain payment with a signature from the user. The
keeper then depended on the user delivering that signature, and a user could
withhold it to frame the keeper. In version 2 the keeper needs nothing from
the user to answer.

**Payments go to an address derived from the note.** That makes an ordinary
on-chain payout its own permanent evidence, and it is what lets a replaced
note void its replacements.

**A payment waits one block before the user can move it.** Without the wait,
a user could spend the keeper's payment while it was still unconfirmed, into
a transaction as large and as cheap as nodes allow. The keeper could then
raise the fee on its answer only by paying more than all of that together.
On Bitcoin Core this was tried and worked (`docs/THREATS.md`, hole 6). A wait
of one block is not met by an unconfirmed coin, so the user's transaction is
refused and the keeper can raise its fee as usual.

**The demander pays.** The marker's value goes to the keeper when it answers.
A flood of demands costs the flooder.

## 12. Undecided

1. **Who bears the cost of a justified demand.** Today the user who forces a
   payment loses the marker. A note could require the answer to return it.
   Until one does, a keeper that pays only when it is demanded makes every
   withdrawal cost its user a marker (`THREATS.md` section 3).
2. **Where notes are published.** A demand could carry the note in witness
   data and make every verdict depend on the chain alone, for about 220 more
   vbytes. Or notes are published elsewhere and the demander is responsible.
3. **Receiving.** The payer learns the activation secret, not the user. If the
   payer does not pass it on and the keeper stays quiet, the user cannot
   demand. Making the invoice itself commit to the note (a description hash)
   is the likely answer and is not built. The same gap is in 6.8: the secret
   that pays Bob is the keeper's, and the keeper may tell only Alice.
4. **Small notes.** A demand and a default together are 353 vbytes
   (section 13). Below some amount that costs more than the note. One demand
   for many people is a proposal and not a part of this protocol
   (`docs/GROUP_DEMAND.md`): it would cost 39 vbytes for each of ten and 16 for
   each of fifty, and a share of the marker that is not given back. On nodes
   that pass on more than one data
   output, one transaction can answer several demands (`node_tests.py`,
   section 7).
5. **Merging notes.** A new note that replaces two old ones needs two secrets
   to wake. Not designed.
6. **Canonical encoding.** Sorted JSON is fine for a prototype and fragile
   across languages. A fixed binary form is better.
7. **Key hygiene.** One keeper key signs notes and spends markers. A real
   version should use tagged hashes or two keys. The prototype's keeper makes
   its secrets from its private key and a counter, so that every run comes
   out the same. A real keeper draws them at random. Whoever knows the secret
   that wakes a deposit can wake it unpaid.
8. **A note has no last day, so a keeper can never stop.** Somebody who was paid
   in full can demand the old note years later. While the keeper's software
   runs it shows the secret that ended the note. Once it is switched off nobody
   answers. The watcher says DEFAULT, and the proof file checks.
   `driver_tests.py` pins one. So whoever signs such notes has to
   keep the software, the key and every secret it was shown for as long as
   anybody may hold a note, and a window of a week says nothing about that. The
   likely answer is a last day in the note itself. A demand after that block
   would not count. The wallet would have the note turned into a new one well
   before (6.4), and demand it if the keeper will not. It needs nobody's trust.
   It takes something from users: whoever is away for longer than that loses the
   claim. Not designed. Nor are a change of the keeper's key and a stolen one: a
   stolen key can sign debts.
9. **Taproot.** The marker could be a taproot output with the keeper on the
   key path and the user's wait in one leaf. Smaller and less visible.
10. **Lightning without hashes.** If Lightning moves to point locks, secrets
    here become scalars. The note's three hashes change with that, and so
    does every check of a secret against them. The pay script and the marker
    script hold no hash lock.
11. **Reorgs.** Verdicts follow the best chain. A watcher needs a
    confirmation depth before calling anything final. Section 7.4 shows two
    verdicts changing under a reorg. The keeper's software is built for
    reorgs that take away at most `reorg_depth` blocks (section 15), 3 by
    default, with a new fork one block longer, as Bitcoin takes a fork as
    soon as it is longer. In the new blocks a miner puts what it likes.
    After any number of such reorgs, one after another, three things hold:
    no note is paid twice, no answer of the keeper's in the chain is false,
    and nothing the keeper has sent is lost for good. That an answer is in
    time is a smaller claim (section 15, the timing rule). Its margins cover
    a reorg that moves a demand down, and a last reorg that tries to take a
    buried answer out. They do not cover reorgs that keep taking the
    keeper's payment or its answer out before it is buried. A few such
    reorgs, one after another, end in a default, and `driver_tests.py` pins
    one. A miner who does that is censoring the answer, and one who can mine
    a fork in private until it is many blocks longer can as well keep the
    answer out of every block. A reorg deeper than `reorg_depth` can do more
    than make the keeper late. It can take out a payment, the demand and the
    answer that points at the payment, and whoever holds the demand and the
    answer can hand them to the new chain without the payment. The keeper
    hands its payment over again at once, and it lands above its answer. The
    judge then reads a pointer at nothing: a bad answer, signed by a keeper
    that paid, and it stays (7.2). `driver_tests.py` pins one. An answer that
    paid inside itself could be made late by such a reorg, and not false.
    Which depth a real keeper should choose is not decided.
12. **Paying another user of the same keeper.** Turning a note into a note for
    somebody else is unsafe for that somebody (6.4), and wallets refuse it.
    Since 1 December 2026 the other way is built, on the chain model: a user
    pays an invoice of the keeper's own (6.8), and rule K14 makes the one
    exception to rule K5 that this needs. Naming such an invoice needs its
    owner's consent (D6). Whoever holds that consent can still name the
    invoice and go no further, and the owner then asks for another. Nothing
    here passes a note from hand to hand without the keeper.
13. **A pointer that proves itself.** A keeper can answer with a pointer at
    nothing. That is a default, and showing it takes the chain: block headers
    cannot prove that a transaction does not exist (section 14). It matters
    more since the keeper's software answers every demand it has to pay with a
    pointer (section 15): one file with headers only no longer shows that such
    a keeper paid. On 3 December 2026 a reader of another proposal found a way
    to close it, with seven bytes. The pointer also names the block, and the
    place in the block. Headers can show what stands at one place of one
    block. So a false pointer is refuted by the transaction that does stand
    there, and a true one by nothing. The keeper points only at payments that
    are buried (K7), and their place does not change. It is built into that
    proposal (`docs/GROUP_DEMAND.md`), and run there on the chain model and on
    a Bitcoin Core node. It is not built here: it changes what an answer looks
    like, and with it the judge.
14. **The marker against fees.** `marker_min_sats` is fixed when the note is
    signed. When fees rise, the marker no longer pays for the answer. The
    keeper's software then helps the answer with a small coin of its own,
    cut off for it (rule D9), and does so as well for any answer that would
    leave the keeper less than 330 sats: Bitcoin Core refuses a smaller coin
    to the keeper's kind of script as dust (`node_tests.py` section 7). That
    costs the keeper, and the small coin is cut only if that leaves what
    rule D12 keeps back. Each such demand costs the keeper more than its
    marker brings, and needs coins of the keeper's at the moment it is
    answered. Whoever holds a note, also one that has ended or is paid, can
    post such demands for as long as it likes, and after a first demand so can
    anybody: its tag shows the activation secret, and the spend of its marker
    shows the marker's script. Rule D12 cannot stop a
    demand. Many of them in one block no longer keep another user's answer
    out (hole 44). The transaction that cuts their small coins is in the
    next block and holds up to 1,000 of them, and answers that spend a small
    coin from a block hang together with nothing. A keeper protects itself
    from the cost by signing no note whose smallest
    marker is under what an answer costs. The prototype's keeper signs
    them: its tests use them. An answer whose marker covers its fee could
    also leave the keeper nothing, and would then need no help. Not built.
    Not designed: who pays when fees rise.
15. **Late answers.** An answer after the window, before the user has taken
    the marker back, reads as PAID. The heights are on the chain; no rule
    here uses them.
16. **Who may ask the keeper.** The prototype's keeper acts on any request. A
    stranger who knows a note can have it turned into notes for the
    stranger's own keys. Those never wake and the note can still be demanded,
    but its owner can no longer split it or withdraw it over Lightning. A
    stranger can also ask for a note that uses a hash somebody else will
    need, and rule K5 then refuses the owner. A stranger can ask for a note
    to be withdrawn, and a demand on it then waits until that payment fails.
    Requests need the note's key behind them: the keeper's software now asks
    for that (rule D6, section 15). Still open: anyone may ask for a deposit
    note, so a stranger can still take a hash somebody else will need, and
    notes that are never paid for need to expire. Each of them leaves an
    invoice at the keeper's Lightning node as well (hole 42). LND cancels it
    when its time is up, and the software then asks about it no longer (D1),
    but the note stays in the books. So does every secret that a stranger
    shows the keeper. Neither makes other requests slower (hole 47), and both
    take memory for ever. Not designed.
17. **A payment in a miner's coinbase.** A keeper that mines can pay a note,
    or void one, with a coinbase output. It reads as PAID EARLIER at once,
    and the user cannot move the coin for 100 blocks. Not closed.
18. **The chain's name.** `chain` is a word. Every regtest, every private
    signet, and both sides of a chain split share one. The hash of the
    chain's first block would not have that fault.
19. **The amount of an invoice.** A pay note names an invoice's hash, not its
    amount. An invoice may state no amount (BOLT 11), and then nothing makes
    the payee's node refuse a payment of one sat: it refuses only less than
    the amount it expects (BOLT 4). A wallet must ask only for invoices that
    state their amount. A node on a payment's route also learns its secret,
    so a keeper could come to hold the secret of an invoice that somebody
    else paid. An honest keeper's software pays exactly the note's amount
    (rule D3, section 15). Nothing stops a dishonest one, and none of this
    has been tried on a Lightning node. BOLT 12 says the same of a bare
    preimage, and has a payer proof for it: the preimage, with fields of an
    invoice that its maker signed and a signature by the key that asked for
    it (`PRIOR_ART.md` section 17). A note for such an invoice, whose answer
    has to show that proof with the amount, is not designed.
20. **How much a keeper keeps on the chain.** A demand that has to be paid
    needs money on the chain inside its window. Every live note can be
    demanded within one window, so at worst that is all the keeper owes. The
    keeper's software spends
    coins that are buried, and the change of its own payments at once (rule
    D9). What counts is the sum, up to 1,200 coins: one payment cannot spend
    more and be passed on (rule D7, hole 43). A note that is larger than the
    1,200 largest coins together is not paid, however much lies in smaller
    ones. Rule D12
    keeps requests from taking what notes under demand, or with a payment
    over Lightning under way, may need. It cannot find money for demands on
    notes that had neither when a request was paid: `driver_tests.py` pins a
    default on a keeper that holds less on the chain than is demanded at
    once, and one on a demand that turns up after a request was paid. On a
    real chain a demand and such a payment can be mined in one block. And
    the rule has a price. A user who holds a large payment over Lightning
    ties up what the keeper has on the chain behind that note, and other
    users' requests to be paid on the chain are refused for as long. Their
    way out is to demand, which costs them a marker (12.1). A demand does
    not wait for that payment, unless the note it is for has been demanded
    as well and is due first (hole 46). How much a
    keeper holds on the chain, how fast it can bring more, and whether one
    user's payments may hold all of it, is not decided.
21. **A payment request with no word back.** The keeper's software asks its
    Lightning node to pay, and the reply is lost. It asks the node once
    whether the payment exists, and if the node knows of none, calls it
    failed (rule D4): the note is owed again. A node that acts on the request
    after that pays as well. Not closed. It might be closed by sending the
    same request again instead, if the node refuses a second payment for a
    hash it is paying or has paid. Whether LND does has not been looked up.
22. **Who pays for a payment on the chain.** When a demand forces a payment,
    the marker brings the keeper more than the payment and the answer cost,
    while fees are what they were when the note was signed (12.14). When a
    user asks to be paid on the chain, the keeper pays the fee and nothing
    pays it back. Turning a note into small ones is free, so a user can ask
    for many small payments, each with a fee that is a large part of it, or
    more than half. `driver_tests.py` pins twenty of them. No promise makes
    a keeper grant a request: it can refuse small ones, and its user can
    demand. Or it can take a fee when a note is split, or pay many requests
    with one transaction. The prototype's keeper grants 16 between two
    blocks (D7), each with a transaction of its own. Somebody who asks for
    that many every block keeps other users' requests waiting, and not their
    demands. A route over Lightning asks the same question: it may cost a
    fee, and the user who gives the invoice may be the one who takes it. The
    prototype's keeper pays for none (D3, hole 53). A user could sign that a
    part of the note may go to the route. Not decided.
23. **What the user's side needs.** A deposit is paid from a Lightning wallet
    that hands its user the preimage, and a withdrawal over Lightning goes to
    an invoice that the user's wallet makes for a hash chosen when the note
    was asked for (6.1, 6.2). Without the first the user cannot demand (7.1).
    Without the second the user can be paid on the chain only. Paying in from
    the chain is not a flow here: the demo's hash-locked coin stands in for
    Lightning (section 6). Not designed. Asked on 3 December 2026 by a reader
    of `docs/TEN_MINUTES.md`. A third reader added two things that evening. A
    demand takes a coin on the chain that the keeper does not hold, for the
    marker and the fee, and a user whose bitcoin is all with the keeper has
    none. Anybody can post the demand for the user: section 8 asks nothing of
    a demand's inputs, and the marker then goes to the keeper with its answer
    or to the user by the take-back. Argued, not run. And LND makes one
    invoice for a preimage and rejects a second (the comment above
    `AddInvoice` in `lnrpc/invoicesrpc/addinvoice.go` at v0.21.8-beta, read
    on 3 December 2026, not run). So a user whose wallet is such a node has
    one invoice for a note's release hash. Whether it can make another once
    that one has run out was not looked up. If it cannot, the user is paid on
    the chain, or has the note turned into a new one (6.4).

## 13. Numbers from the prototype

From `proto/demo_output.txt`, on the chain model. A transaction can be a
vbyte larger or smaller: signatures vary by a byte.

| Thing | Size |
| :-- | --: |
| Note | 882 bytes |
| Demand | 212 vbytes |
| Answer with a secret | 190 vbytes |
| Answer with a pointer | 191 vbytes |
| Answer with a payment | 253 vbytes |
| Plain payment of one note | 165 vbytes |
| Default (marker taken back) | 141 vbytes |
| Default proof, one file, on the model | 2,385 bytes |
| Default proof, one file, with 12 levels of Merkle branch | 3,991 bytes |

The model puts one transaction in a block, so its Merkle branches are empty.
A real block adds one hash per level of its tree, for each of the two
transactions. The last row is the same proof with 12 levels, enough for a
block of 4,096 transactions.

## 14. The default proof

`proto/proof.py`. One JSON file: the note, the keeper's signature, the demand
transaction, the transaction that spent the marker, and the Merkle branch
tying each to a block. A checker needs block headers and nothing else, except
in the first case below.

It proves: the keeper signed this promise, the promise was live, the keeper
was asked on the chain, and the marker was then spent by a transaction that
shows nothing that ends the note.

It does not prove the keeper never paid. See the last paragraph of section 8.

What the file can be trusted for. A Merkle branch ties a transaction's id to
a block. The id covers the inputs, the outputs and the wait stated on each
input. It does not cover the witness, and the witness is where a spend of
the marker says who made it. So the checker does not read the witness at
all. It decides "default or not" from the outputs: a spend that pays the
note, shows a secret or points at a true payment is never a default. It
says the keeper took the marker only when the covered fields leave no other
reading: a spend that states no wait, or that comes before the window is
over, cannot be the user's. For any other spend that shows nothing it says
that a default happened, and not whose hand took the marker.

This makes the checker stricter than the watcher in one corner. A take-back
that itself pays the note or shows its secret is a default to the watcher,
which reads the true witness in the block, and is not accepted as a proof.
Only the user can make such a take-back.

Five limits:

- **A pointer at nothing.** If the keeper answered with a pointer, a checker
  needs to look the output up. With the chain at hand it can, and calls a
  pointer at nothing a default. With headers only it cannot: the file is then
  neither a proof nor a rebuttal (12.13).
- **Whose default.** The proof is about the key in the note. A checker must
  compare that key with the keeper it has in mind.
- **Depth.** The proof is as final as the two blocks it names (7.4).
- **Bitcoin's Merkle tree.** A checker with headers only inherits a known
  weakness: a 64-byte transaction can pass for an inner node of the tree. BIP 54
  describes it and names three ways for a checker to defend itself. None is
  built here (`THREATS.md` section 4). An entry of a branch is 64 small hex
  digits and nothing else, or other sizes could do the same (hole 57).
- **Which kind of default.** That it was a default is tied down. A spend
  made after the window that states a wait and shows nothing may be the
  user's take-back or a late, empty spend by the keeper. The file cannot
  tell which, and the checker does not say.

## 15. The keeper's software

Implemented in `driver.Driver`, tested in `driver_tests.py`, attacked at
random by `a_random_attacker_cannot_beat_the_keepers_software`. It has met a
chain model and, on regtest, a Bitcoin Core node. It has met a stand-in for
Lightning (`lightning.py`), built from the Lightning specifications, and,
on regtest, three LND nodes (below).

The books (section 10) cannot see the world. The keeper's software is the
part that looks before it tells them. It also decides who may ask for what.

- **D1** A deposit's invoice states the note's amount, names the note
  (section 9), and its secret is the note's activation secret. The books
  hear that a deposit was collected only when the keeper's node says that
  invoice was paid. An invoice whose time is up, so that nobody can pay it
  any more, is asked about no longer.
- **D2** Pay only the invoice whose payment hash the books name for the note:
  its release hash for a withdrawal, its payout hash for a payment to
  somebody else. The secret of any other invoice ends nothing.
- **D3** Pay exactly the note's amount. An invoice that asks for another
  amount is refused. An invoice that states none is paid the note's amount.
  Nothing is paid on top for the route. Whoever made the invoice chooses its
  last hops, may own one that charges, and could take that fee again for
  every note (hole 53). So the software pays only over routes that cost
  nothing, which as a rule means a channel of its own. Who should pay for a
  longer route is not decided (section 12.22).
- **D4** Tell the books a payment succeeded only with its secret in hand, and
  that it failed only when the node says it is over for good, or knows of no
  such payment at all. A node gives its list a page at a time. Asked once
  for a great many from the start, LND leaves out the newest once it has
  more than that, and the payment just sent looked as if it had never been
  (hole 52). So the list is read from the place where it stood before the
  payment was sent, and to its end.
- **D5** Never start a payment that could still be open when an answer is due.
  The wait allowed is reckoned from the note's own window, which is the one
  the judge reads, and not from the keeper's setting of the day (hole 30).
  It keeps back the depth of the deepest reorg the keeper's software is
  built to survive (`reorg_depth`, 3 blocks by default) three times. Once
  because a reorg can put a demand into a block below the height at which a
  payment started, and Lightning is not reorged (hole 22). Once because the
  keeper's payment on the chain must be buried that deep before an answer
  points at it (K7). And once because the answer must be buried that deep
  before the user's take-back is valid, or a reorg can take the answer out
  and put the take-back in (hole 29). And start no payment for a note while
  a demand on it waits for its answer: that demand's window has been
  running for some time already. Only a demand a watcher would count holds
  a payment back: a transaction merely shaped like one does not.
- **D6** A request about a note carries a signature by the key the note
  names. Anyone may ask for a deposit, and anyone may show the keeper a
  secret. A request that names an invoice of the keeper's own (K14) also
  carries the consent of the note that invoice pays for, signed by that
  note's key. Without it, anybody who had seen the invoice's hash, as every
  node on a Lightning route does, could name it and go no further, and the
  invoice would be dropped (D10). A request to pay a note on the chain
  names, by their hashes, the notes made from it, which that payment voids
  (K8): a request signed before they were made does not fit after (hole
  31). The judge never sees these signatures:
  they decide what the keeper will do for whom, and change no note (section
  11).
- **D7** At every block, look for demands on the keeper's own markers and do
  what the books plan. A plan to wait is asked for again at every block. The
  last blocks are read again each time, as many as the longest window of any
  note the keeper has signed, because a reorg can put a demand, or take away
  an answer, at a height that was read before. The keeper's window of the day
  may be shorter than that of a note it still owes (hole 50).
  The keeper pays a note on the chain with a transaction that spends coins
  of the keeper's own and nothing else. Everything that is due at one look
  is paid in that look, up to 256 notes with one such transaction (K7), and
  the note whose window ends first before the others (hole 40). The fee
  grows with the notes a transaction pays and the coins it spends, at the
  rate of a plain payment of one note:
  nodes pass on no transaction whose fee is too low for its size (hole 39),
  and none that is too large. A Bitcoin Core node took a payment that spends
  some 1,460 coins and refused larger ones, and it took the largest that
  the software makes, 256 notes from 1,200 coins, some 93,000 vbytes
  (`node_tests.py`, section 13). So one payment spends at most 1,200 coins, the
  largest first, and what does not fit into it goes into the next (hole 43).
  It spends no marker, so nothing a
  user does, and no reorg the software is built for, can make it invalid:
  whenever it is not in the chain, it is handed to the chain again. The
  keeper makes no second payment of a note. A payment on request has no
  deadline, and each spends the change of the one before. A node takes 64
  such transactions that are in no block yet, and with requests alone
  filling that row a demand's payment found no place in it, block after
  block (hole 49). So only so many notes are paid on request between two
  looks, 16 with the default depth: what the deepest reorg takes out then
  goes back into one block. The answer to a demand is
  another transaction. It shows a secret, or it points at a payment that is
  buried (K7), so it is true wherever and whenever it is sent again. In
  one look the keeper hands over its payments first and its answers after.
  A block takes what is handed over between two blocks together, so what
  comes first matters only to a keeper that holds too little for all of it,
  and where more of it hangs together than a node takes (below). A coin that any
  transaction of the keeper's has spent is never put into another one, and
  a coin is listed once (holes 24 and 33). How the software came to pay
  this way, and what it did before, is in `docs/PAYOUT.md`.
- **D8** Look first, then tell the books. A request is checked in full before
  the books hear of it. Whatever fails after they were told is told to them
  as not having happened. A request or a demand that cannot be handled is
  written in the log, and the next one is handled. The work of one look
  grows with the number of demands and not with its square (hole 41), and
  the keeper's Lightning node is asked once in it, not once for every
  deposit or payment (hole 42). What one request costs does not grow with
  the notes and the secrets that strangers have left in the books (hole 47).
  It asks the Lightning node about its own payment, or about the invoices it
  names, and about no other (hole 55).
  A transaction counts as sent from before it is handed to the chain: the
  books hold where it pays each note, its coins are spent, and it is looked
  for at every block and handed over again until it is there. Only a plain
  no takes that back: the transaction has then never left the keeper, and
  nothing of it is kept. So no reply that is lost, and no next question that
  goes unanswered, can have a note paid twice (holes 20, 34 and 48).
- **D9** Spend only coins that no reorg the keeper's software is built to
  survive can take away for good. Those are coins buried at least
  `reorg_depth` blocks deep, and coins made by a transaction of the
  keeper's own that spent nothing but such coins: the change of a payment,
  which may be minutes old. If a reorg takes that payment out, the software
  puts it back, and the change with it. Nobody else can spend what it rests
  on. What an answer leaves the keeper is not such a coin until it is
  buried: an answer spends a marker, and a marker can go for good. So
  nothing large goes into an answer. One whose marker is too small to pay
  its fee and leave the keeper a coin that nodes pass on (section 12.14) is
  helped by a small coin of the keeper's, and by nothing larger (hole 38).
  If a reorg then leaves the demand out for good, the keeper has lost the use
  of that small coin and of nothing else (D7).
  The small coins that the demands at hand will need are cut off together,
  by one transaction, when the demands are read. An answer hangs on that
  transaction until it is in a block, and a node takes only 64 transactions
  that hang together and are in none. Cut one by one, each from the change
  of the one before, they let 32 such answers through in a block, and whoever
  demanded one note often enough held up everybody else's (hole 44). One
  that was cut and not used is used next time.
  "Buried" means the same in K7, D5 and D9. A reorg
  deeper than `reorg_depth` is beyond the keeper's software, and
  `driver_tests.py` shows one that ends in a default, and one that leaves
  an answer of the keeper's false (section 12.11).
- **D10** An invoice of the keeper's own that a note is to pay (K14) is
  dropped at the keeper's node before the note is signed, so that nobody
  can pay it from outside as well. First the books check the whole request,
  then the node drops the invoice, then the books sign. A request the books
  refuse costs the invoice's owner nothing. If the node has taken a payment
  for the invoice, the request is refused. With two such invoices in one
  request the node may drop the first and refuse the second: the first stays
  dropped, and its owner needs a new invoice. No money is at stake (found by
  a reader of the fifth review).
- **D11** The invoice the rules look at is the invoice the node pays. LND
  pays what an invoice's text says (router.proto, `payment_request`), and
  rules D2, D3 and D5 and the owner's signature look at its fields. So the
  keeper's own node reads the text, and pays it only if it says what the
  fields say: the payee, the payment hash, the amount to the thousandth of
  a sat (lightning.proto, `PayReq`), and the wait (hole 27).
- **D12** A request never takes what a demand the keeper has seen may need. A
  request has no deadline: its owner can ask again, or demand. A demand has
  one. So no payment over Lightning starts, and no note is paid on the
  chain on request, unless what the keeper could spend at that moment still
  covers every note that has a payment over Lightning under way or a demand
  running on it: the note's amount and the fee of its payment while it is
  not paid on the chain, and the help that the answer to each demand on it
  may need (D9) until it is answered (hole 28). A demand can wake the note it
  is about, when its tag opens the old note's secret for the first time: the
  books hear of that secret when the demand is read, so that its note counts
  from the block the demand is in (hole 45). For a request the chain is read
  again only if its newest block, by its hash, is another one than at the last
  reading: the same hash is the same chain all the way down (hole 55).

  What demands need is gone through in the order in which their windows end.
  Each takes its sats if there are enough left: a payment, a small coin for an
  answer (D9), or, for a demanded note whose payment over Lightning is still
  under way, what that note may need, which is kept for it. One that cannot
  have its sats does not keep the next from its own. A note that nobody has
  demanded has no window running. It holds no demand back, whatever payment
  for it is under way, and once that payment is over the keeper has the
  note's whole window to find the money. This rule first let every payment
  under way hold demands back. A user whose note had a long window could then
  have a demand on a note with a short one pass its whole window, on a keeper
  that held what was demanded (hole 46).

  Nothing is set aside. What must be left is worked out each
  time something asks, after reading the chain, from what is under way at
  that moment. A coin set aside behind each payment, as this rule first
  had it, was freed by a second copy of a signed request, and one look too
  early (holes 36 and 37). What the keeper could spend is reckoned less a
  fee for every coin after the first, as a payment pays it (D7).

**The timing rule, in numbers.** Rule K9 makes a demand wait while a payment
for its note is under way. Rule D5 keeps that wait inside the window:

```
longest wait of a payment  =  the note's window_blocks  -  3 blocks: the keeper's payment, its answer, and one to spare
                                                       -  blocks for a payment to be truly over after its height
                                                       -  3 x the depth of the deepest reorg to survive
```

Counted out on the chain model, where one block takes what the keeper
hands over in one look (`docs/BLOCKS.md`). A payment
starts at height S and may stay locked L blocks. A reorg can put the demand
at S - R + 1 at the lowest, so the user's take-back is valid in block S - R
+ 1 + `window_blocks`. The payment fails at S + L. The keeper hears of it
in that block, and its payment on the chain is in block S + L + 1. That is
buried at S + L + 1 + R, and the answer is in block S + L + 2 + R. It must
be buried before the take-back is valid: S + L + 2 + 2R has to be less than
S - R + 1 + `window_blocks`. So L is at most `window_blocks` - 3R - 2, and
the software keeps one block more.

A keeper that hears one block late that the payment failed uses that
block, and is in time with none to spare
(`the_count_has_one_block_to_spare`). Two other things would have used it
while the chain model took a block for every transaction: the small coin
that is cut for an answer whose marker is too small (D9), and payments of
the keeper's own that a reorg took out and that have to go back first,
which stand in a row when they were made on request, each spending the
last one's change. A Bitcoin Core node on regtest took three payments in
a row, a small coin and the answer that spends it into one block, and
took them back into one block after a reorg (`node_tests.py`, section
10). The chain model now does the same for what the keeper hands over in
one look (`payments_a_reorg_took_out_go_back_in_one_block`). It also
keeps the node's limits on what the keeper hands over: 64 transactions
that hang together and are in no block yet, with at most 101,000 vbytes
between them, and 100,000 vbytes for one. What does not fit is refused, has
never left the keeper (D8), and goes into the next block: a payment that is
due is handed over before the answers for that reason
(`at_the_limit_of_a_row_the_payment_goes_first`), and requests cannot fill
the row (`requests_do_not_take_the_row_that_a_demand_needs`). What a real
chain charges on top, a wait for a block when space is short or the fee too
low, is not modelled.

What the margins are for. They cover one reorg that moves the demand down,
and they make a last reorg harmless: an answer that is buried cannot be
taken out. They do not cover a reorg that takes the keeper's payment or
its answer out before it is buried and leaves it out of the new blocks.
Each of those costs up to R + 1 blocks, and after a payment held to its
last block there is one block to spare. A keeper that wants room for more
sets a larger margin. Against a miner who does it without end no window is
long enough (section 12.11).

A demand on a note with no payment under way has the note's whole window.
It is seen at most R blocks after its own block, paid in the next, answered
R + 1 blocks later, and that answer is buried R after that: 3R + 2 blocks.
The software does not start with a window under 3R + 4 for the notes it
signs. A note signed with a shorter one, by an earlier setting or before
`reorg_depth` was raised, keeps its window. The software pays it as fast
as it can, and `driver_tests.py` pins a default on one. When the software
starts, it says in its log which of the notes it still owes have a window
under 3R + 3.

An invoice asks for a wait at its last hop, and for 18 blocks if it says
nothing (BOLT 11, field `c`). LND always says something, and what it says is
far more (below). So a keeper whose window is not well over 18
blocks cannot pay an ordinary invoice at all. The demo's window of 6 blocks
is for the chain model. On a real route every hop adds a wait of its own.
That is not modelled. An LND node asks for 80 blocks for a payment that it
passes on, if its owner set nothing else, and lets money be locked for up to
2016 blocks when it does (`bitcoin.timelockdelta` and `max-cltv-expiry` in
LND's sample configuration at v0.21.8-beta, read on 3 December 2026, not
run). The keeper's software hands LND its longest wait as the limit for the
whole route (rule D5). So a payment through two such nodes, for an invoice
that asks for as much, needs three times the room of one to a neighbour, and
a keeper that is to pay anybody needs a window of days.

**A payee gone silent.** A payment is over at its height if the payee's node
says so. If that node is silent, the keeper's node takes the money back on
the chain, and until that confirms the payee can still take it. The second
margin above is for that. If the silence outlasts the margin, a demand made
at the worst moment runs out first, and the keeper has the choice section 10
names: a default, or the risk of paying twice. `driver_tests.py` shows both
sides of that line. A reader of the proposal in `docs/PAYOUT.md` argued
that this margin has to hold the reorg depth as well: the transaction that
takes the money back can itself be taken out by a reorg, and the payee can
then take the money after the keeper has called the payment failed and paid
on the chain. The stand-in has no payment that is settled on the chain, so
that is argued, not run.

**How it was tested.** The stand-in lets a payee do what the specifications
let it do: refuse, take the money at the last block, hold a payment and
decide later, or take a payment of any size with software of its own. A
random attacker plays every user, payee and stranger against a keeper that
is awake at every block. In half its runs the keeper looks again after every
move, and in the other half only when a block arrives. What the keeper
hands over in one look goes into one block, so the attacker moves again
after every block of the keeper's. It makes reorgs, never
deeper than `reorg_depth`, each with a new fork one block longer than what it
took away, and anybody may send again any transaction that was ever in a
block. The watcher is the judge, and what the keeper paid on the chain is
counted on the chain.

The attacker has two kinds of miner (section 12.11). The first puts into a
new fork what the blocks it replaces held, block for block. Users are still
against the keeper there: a demand that was signed and kept back goes into
the lowest new block, a user holds a transaction of its own back, and where
a user's take-back is valid the miner takes it in place of the keeper's
answer. Requests reach the keeper between a block that holds a demand and its
look at that block, and the keeper changes the window it signs its notes
with. With that miner
no demand may end in a default. In the saved run:
1,000 random attacks on the keeper's software, 5,204 demands judged, none a default.
With the first miner, every answer also has to be buried before the user's
take-back is valid, with the one block to spare that rule D5 keeps. A
default needs one reorg more, so a late answer by itself would still get a
good verdict. Left to chance the attacker did not reach that limit. One
of its moves is now the worst that is known against the clock: a demand
kept back, a payment held to its last block, and a reorg that puts the
demand below the payment's start. In the saved run
the clock was squeezed 160 times, and the tightest answer had 1 block to spare.

The second miner leaves out of a new fork whatever it likes, the keeper's
payments and answers too. It can make the keeper late, so there a demand
may end in a default. Nothing else may go wrong, and in the saved run
nothing did: no deposit had more paid out for it than it brought in, no
answer of the keeper's was false, and the books passed their own check
after every move.

The keeper in those runs holds far more on the chain than it is ever asked
for, and rule D12 decides nothing for it. In a third kind of run the keeper
holds about as much as two or three notes, some of its markers are too
small to carry an answer, and its users ask for payments all the time. The
test reckons from the chain what every note with a demand or a payment
under way may need, and no request that is granted may leave the keeper with
less. A demand has to be paid for in the first look at which the keeper holds
enough for it and for all that is due before it. One that waited while the
keeper held less than that is excused: it was short through no fault of its
own. In the saved run:
200 random attacks on a keeper that holds little, 161 requests granted, 1,444 demands judged.
A demand waited 3,261 times when the keeper held enough for it, and each time it was paid for in that look.

Every question that the software asks the chain or its Lightning node was
left without a reply in turn, alone and with all the questions after it,
while it looks at a demand, helps an answer, grants a request and starts a
payment. No note may be paid twice then, and every demand has to be answered
once the node is back
(`nothing_is_paid_twice_whichever_question_gets_no_reply`). A reader of the
sixth review brought that way of testing, and found hole 48 with it.

Which rules each attacker notices by itself, when one is
taken out, is listed in `mutants.py`, which fails if it stops noticing any
of them. The other rules only their own tests catch.

**On a Bitcoin node.** The same tests run on Bitcoin Core on regtest
(`python3 driver_tests.py --node`). The test is the only miner there. What
users and miners do goes straight into blocks, by Bitcoin's own rules. What
the keeper's software hands over goes through its node's relay rules and
waits in the node's mempool for the next block. Reorgs are made by the node
itself, which puts what they took out back into its mempool. On Bitcoin
Core 32.1 the saved run has 78 groups of tests and, with the first miner,
100 random attacks and 541 demands judged there, and none ended in a
default. The first such run found hole 39. The stand-in for Lightning is the
same one as on the chain model.

**On real Lightning nodes.** Last run on 3 December 2026, after holes 56 and
57 changed what a note's label may hold and what a proof file's branch may.
Three LND 0.21.8-beta nodes on regtest ran 12 tests
(`proto/ln_tests.py`, its output in `proto/ln_tests_output.txt`): a deposit,
a withdrawal, a stranger's invoice text under the fields a note's owner
signed, a payment held by its payee while a demand waits and then taken
or refused, a payee that never decides, one user paying another, and the
numbers below. The watcher judged every demand on Bitcoin Core. The numbers
change the timing rule. On LND an invoice whose maker states no wait asks for
80 blocks at the last hop, not BOLT 11's 18, and LND refuses to make one that
asks for a wait of 24 blocks or less. For an invoice that asked for 40 blocks,
LND locked the payment for 43. A held payment that nobody decided was given up
by the payee's node some blocks before its height, as its setting
`invoices.holdexpirydelta` says. The keeper then paid on the chain, pointed
at that payment once it was buried, and was well inside its window. So a
keeper that pays ordinary LND invoices needs a window well
over what such an invoice asks for, with its margins on top. Through other
nodes every hop adds a wait of its own. That is not tested. The keeper's
node refused the stranger's text and sent nothing (rule D11). With that
rule taken out it paid the stranger's invoice, so hole 27 was a fact about
LND, not only a reading of its API files.

Three of the tests came from the sixth review. One is a payment through a hop
that charges. Between these nodes the only such hop is the keeper's own, from
Alice to Bob, so Alice's node played the payer, with the settings the keeper's
software uses. With nothing allowed on top (rule D3) LND found no way and the
payment failed. With a fee allowed it went through and the hop got the fee
(hole 53). One is an invoice that pays by other hashes than the one it names,
which would have undone rule D2: LND refused to pay it from its text alone.
And LND's lists of payments and invoices, read two rows at a time, say what
they say in one piece (hole 52).

**What it does not cover.** Fees that move: what a transaction pays is fixed
in the code, and nothing raises it. A transaction of the keeper's that waits for
more than one block, or that a node throws out of its mempool: in the
tests the next block takes what the keeper hands over, on the chain model
and on the node. A reorg deeper than `reorg_depth`, or a fork kept private
until it is many blocks longer (section 12.11). A Bitcoin
Core node on regtest took a row of 64 of the keeper's transactions that
were in no block yet and refused the next (`node_tests.py`, section 10),
and the chain model keeps that limit. A payment that is refused for that
has never left the keeper (D8), and one that a demand needs is tried again at
the next block. Many coins: the software goes over all its coins at every
look and every request, and never brings small ones together. A keeper that
holds its money in many small coins, or has answered a great many demands,
has to do that itself. A keeper that was
switched off (12.8) or lost its records, and a keeper that changes to this
software from the one before it while payments of the old kind are not
yet buried (`docs/PAYOUT.md`). More
demanded at once than the keeper holds on the chain (section 12.20). A
payment request to the keeper's Lightning node whose reply is lost (section
12.21). Lightning payments in parts, routes through other nodes, other
Lightning software than LND, and a node that goes offline so that a payment
is settled on the chain.

A signed request (D6) carries nothing that makes it good only once. Whoever
sees one can send it again. A reader of the third review looked for what
that gains and found only that a note can be held in a payment once more,
for no longer than D5 allows. A reader of the fifth review found more: a
request to pay a note on the chain, sent again after the note had been
turned into new ones, voided them. That request now names the notes it
voids (D6). And the first form of rule D12 was undone by a request sent a
second time (hole 36). The rule now keeps nothing that a request could
free.

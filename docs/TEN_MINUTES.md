# Receipts for Bitcoin in ten minutes

For somebody who knows Bitcoin and Lightning. `docs/SPEC.md` has the whole
protocol, and `docs/THREATS.md` every attack that was tried. A number in
brackets is a section of the spec, or an item of its section 12.

**Before anything else.** This is a prototype that has run on regtest only. An
AI agent wrote it, and AI models made the reviews so far. Nobody who works on
Bitcoin for a living has looked at it. 57 holes have been found in it so far
and closed, the last two on 3 December 2026, and nobody but their author has
attacked the newest fixes. Assume there are more.

## The problem

Somebody holds your bitcoin for you: an exchange, a custodial Lightning wallet,
an ecash mint. Call that custodian a **keeper**. It will not pay you out, and
says it already did. You have nothing to show anybody else.

## The idea

The keeper signs a **note** for every deposit. A user who is refused puts a
**demand** on the chain: a small coin, the **marker**, which the keeper can
spend. The spending transaction has to show that the note has ended, or pay it.
If it shows neither, or the user takes the marker back after a wait, that is a
**default** on public record.

It uses Bitcoin and Lightning as they are today: signatures, relative time
locks, small `OP_RETURN` outputs and a Lightning payment's own hash lock. No
new opcode, covenant, bond or trusted third party. Nothing here gets the money
back, stops a keeper that takes everything in one day, or shows that a keeper
has the money.

A **secret** here is a preimage: 32 bytes whose SHA-256 is a hash in the note,
never an invoice's `payment_secret`.

## The one rule that holds it up

> Every way a note can end leaves the keeper holding something it can put on
> the chain by itself.

So a keeper that is asked on the chain and shows nothing still owes the note, or
failed to answer in time (5). A default says no more than that (14).

The user's half is weaker: that a keeper holds such a thing only when the user
was paid or chose to release. Part of it rests on checks that only the user's
wallet makes (9), and a note that pays an invoice can break it (12.19).

## The note

A note is canonical JSON (keys sorted, no spaces), with the keeper's ECDSA
signature over its SHA-256. Its main fields:

| Field | What it does |
| :-- | :-- |
| `keeper`, `user`, `amount_sats` | Who owes, who is owed, and how much. The user's key is fresh for every note |
| `activate` | Releasing its preimage makes the note **live**, and a demand has to carry it |
| `release` | The hash of a secret of the user's. Showing that secret **ends** the note |
| `payout` | The payment hash of somebody else's invoice, or nothing. Its preimage ends the note too |
| `voids` | Scripts with amounts, or nothing. An output of at least its amount to one of them ends the note as **void** |
| `window_blocks` | After this many blocks the user can take the marker back |
| `marker_min_sats` | The smallest marker the keeper must answer |

Two P2WSH witness scripts follow from a note. Each starts with the note's hash,
so it commits to that note alone.

```
pay script      <note hash> OP_DROP <user> OP_CHECKSIGVERIFY 1 OP_CHECKSEQUENCEVERIFY

marker script   <note hash> OP_DROP
                OP_IF    <keeper> OP_CHECKSIG
                OP_ELSE  <window> OP_CHECKSEQUENCEVERIFY OP_DROP <user> OP_CHECKSIG
                OP_ENDIF
```

The pay script's address is **the note's address**. Its wait of one block keeps
the user from pinning the keeper's payment.

## While nobody is refused

Over Lightning nothing goes on the chain. Only a custodial Lightning wallet's
flows are designed: paying in from the chain, as at an exchange, is not
(12.23), and an ecash mint has only a sketch (`docs/CASHU.md`).

- **Paying in.** The user pays an invoice whose payment hash is `activate`. The
  keeper can settle it only by releasing the preimage, which wakes the note.
- **Being paid over Lightning.** The user makes an invoice for the whole amount
  whose payment hash is `release`. Settling it gives the keeper the preimage
  that ends the note.
- **Being paid on the chain.** The keeper pays the note's address. The user
  moves the coin on with one more transaction.
- **A part, or somebody else's invoice.** The keeper signs new notes whose
  `activate` is the old note's `release` and whose `voids` names the old note's
  address. One secret ends the old note and wakes the new ones.

## The demand

```
output 0   the marker   at least marker_min_sats, to the marker script
output 1   a tag        OP_RETURN "RCP2" || the activation secret       36 bytes of data
output 2+  change
```

The user also has to publish the note, with its amount and keys, and the
keeper's signature. Where is not decided (12.2). The keeper spends the marker
in a transaction that shows one of these:

| The answer shows | Verdict |
| :-- | :-- |
| The preimage of `release` or `payout`, in an `OP_RETURN` output | SETTLED |
| An output of at least the amount to the note's address | PAID |
| A pointer at such an output | PAID EARLIER |
| A pointer at an output that `voids` names | VOID |
| Anything else | DEFAULT (BAD ANSWER) |

A pointer names a transaction and one of its first 256 outputs, confirmed no
later than the answer (7.2).

The script says only who may spend the marker, and when. What an answer proves
is read off its outputs, by public rules (7.3).

If the keeper does nothing, the user takes the marker back after
`window_blocks`, and in a block that is a DEFAULT as well. The keeper's branch
has no deadline: after the window both branches are open, answer and take-back
replace each other by fee, and a late answer that gets in first still counts
(7.4, 12.15).

The project's keeper software never pays inside an answer, as the demo does:
it pays with a transaction of its own and points at that once it is buried
(`docs/PAYOUT.md`).

## The proof of a default

One file: the note, the signature, the demand and the spend of the marker,
each with its Merkle branch (14). Block headers are enough to check it when the
keeper was silent or showed nothing. A keeper can point at nothing instead, and
seeing that takes the chain (12.13).

## What it costs

A demand is 212 vbytes, and taking the marker back 141. An answer is 190 vbytes
with a secret, 191 with a pointer and 253 with a payment. A payment by itself
is 165. A deposit's note is 882 bytes, kept off the chain.

A keeper also needs software that looks at every block, and bitcoin on the
chain for what is demanded within one window: at worst every note (12.20). Its
software starts no Lightning payment that could still be open when an answer is
due (rule D5), and none that costs a fee, which as a rule leaves channels of
its own (rule D3). To pay anybody, the window has to be well over a whole
route's wait: the last hop's (BOLT 11, field `c`; an LND invoice asks for 80
blocks unless its maker states a wait) and every earlier hop's. With LND's
defaults that is days.

## What has run

All of it is the author's own testing; `README.md` has the table. `sh try.sh`
runs a demo on a model of a chain: every spend goes through Bitcoin Core's
script interpreter (v26), and the model checks relative waits. The same demo
runs on a Bitcoin Core 32.1 node on regtest, and so do random attacks on the
keeper's software, with reorgs. Three LND 0.21.8-beta nodes on regtest ran 12
tests: the keeper paid only over channels of its own. Not tested there:
payments in parts (MPP), or one settled on the chain. Elsewhere a stand-in
plays Lightning.

## Where it is weak

- **Nobody has been asked whether they want it.**
- **A default is not proof that nothing was paid.** A keeper that paid and then
  lost its records, was switched off, or was censored for one window is in
  default, and a note has no last day (12.8, 12.11, 15).
- **A preimage is not a payment.** A pay note names an invoice's hash, not its
  amount. A lying keeper can pay one sat to an invoice that states none, or
  learn the preimage as a hop of somebody else's payment, and show it for the
  whole note (12.19). Not tried on a Lightning node.
- **The notes are the backup.** A wallet's seed brings back the keys, not the
  notes. Without them there is nothing to demand with, and a coin left at a
  note's address can be found and spent only if the keeper gives the note
  again, or a marker of it was spent (9).
- **The user's side.** It needs a Lightning wallet that hands over the preimage
  of what it paid and makes an invoice for a hash chosen earlier, and a coin on
  the chain that the keeper does not hold, for the marker and the fee (12.23).
  When somebody else pays in for it, that payer learns the preimage that wakes
  the note, and the user may not (12.3).
- **The race for the marker.** A keeper can leave a large, cheap spend of the
  marker in mempools before the window ends. The take-back then has to outbid
  all of it, and until one of them is in a block there is no default to prove.
  Argued, not run (`docs/THREATS.md` section 3).
- **Miners and reorgs.** A miner that keeps the keeper's transactions out can
  make an honest keeper late, and a reorg deeper than its software is built for
  can make an answer of its own false (12.11).
- **Fees and the marker.** An answered demand costs its maker the marker, also a
  justified one, so a keeper that pays only when demanded makes every
  withdrawal cost one (12.1). The marker's smallest value is fixed when the note
  is signed. When fees rise it no longer pays for the answer, and a note's holder,
  or after a first demand anybody, can post demands, also on an ended note,
  that cost the keeper more than they bring (12.14). A demand for a small
  amount costs more than it is about.
- **Bitcoin's Merkle tree.** A checker with headers only inherits the known
  weakness of 64-byte transactions (14).
- **Lightning.** A payee that goes silent, so that the payment is settled on the
  chain, can leave an honest keeper to choose between a default and the risk of
  paying twice (15). A withdrawal settled on the chain has Lightning's own race
  (`docs/THREATS.md` section 3). Point locks (PTLCs) would change a note's three
  hashes (12.10).
- **One key** signs notes and spends markers. A stolen key can sign debts, a
  change of key is not designed (12.8), and a default names a key: a checker
  has to know whose (14).
- **The keeper's software** pays fixed fees, has nothing for a restart or lost
  records, and could not run on a public network as it is (`docs/THREATS.md`
  sections 5 and 6).

## Three questions

1. Does this exist already? `docs/PRIOR_ART.md` has the nearest work known
   here: Peter Todd's fidelity-bonded ledgers, the Cashu Proof of Liabilities
   draft, and Thomas Voegtlin's public fraud proofs for just-in-time channels.
2. Where does it break? `docs/THREATS.md` section 6 says where to attack first.
3. If you run a keeper: would you sign such notes? What would stop you?

Any answer is worth an issue. "Nobody would use this" helps as much as a hole.

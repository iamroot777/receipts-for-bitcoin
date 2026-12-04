# Prior art: who is nearby, and what is left

Last checked: 3 December 2026. Section 13 was added on 1 December 2026, sections
14 to 16 on 2 December, a few lines in 10 and 16 on 3 December, and section 17
that evening.

## The short version

The pattern here is not new. Its parts have all been published:

1. A keeper signs a receipt for each operation.
2. Someone posts a challenge on a chain, the challenged party has a fixed time
   to answer, and silence counts against it.
3. A signed promise plus a dated on-chain publication makes a public fraud
   proof, with reputation as the only penalty.
4. A withdrawal request sits on the Bitcoin chain as an unspent output that
   only paying can clear, and anyone can see the ones left unpaid. That is
   from 2013 (section 2). It asked for new opcodes and a bond.

What we have not found anywhere: a way to prove on **today's** Bitcoin that a
custodian **refused to redeem**. The closest work proves that a mint's books
are honest, and its on-chain version needs a future soft fork.

A search cannot prove that nobody has done this. Treat "not found" as "not
found by four passes of a few hours each, a fifth of a few minutes, and an
hour among the Cashu developers' own papers (section 15)".

## How each source was read

- **read**: the page or file itself was read for the points stated.
- **part**: only the sections named were read.
- **seen**: a search result or summary only. Do not rely on it.

Sections 2 and 9, and the last item of section 7, come from the fourth pass.
A search agent found the items and quoted them. Each item was then opened again and the quoted passage read
in place before it went in here. For two of them (the 2013 post and the
WBTC contract) the page was fetched a second time and was the same, byte for
byte.

## 1. Cashu "Proof of Liabilities" draft, with bonded challenges (nearest)

- Where: `cashubtc/nuts`, pull request 388, by `a1denvalu3`. Files `pol.md`,
  `bonded-pol.md`, `bonded-pol-scripts.md`. Head commit `8fc2d3f`, dated
  21 July 2026. Fetch with
  `git fetch origin pull/388/head` in a clone of https://github.com/cashubtc/nuts
- Read: **part**. `pol.md`: abstract, architecture, "Signed Transactional
  Proof of Liability Receipts", the list of fraud challenges and the first
  one in full. `bonded-pol.md`: abstract, scope, covenant execution model,
  sections 8.4 to 8.6, 9, 9.1, 12, 13.2 to 13.6, 15. The 2,000-line script
  file was not read.

What it does:

- The mint keeps two append-only trees, one of everything issued and one of
  everything spent, and timestamps their roots each epoch.
- For every mint, swap and melt the mint returns a **signed receipt** per
  input and output, promising that the item will be in the tree by a stated
  epoch.
- Five **fraud challenges** with defined mint responses: a leaf is missing or
  wrong, history was rewritten, the mint signed two different manifests, the
  tree sums are inconsistent, a keyset was rotated against the rules.
- The bonded extension locks bitcoin in a covenant. Anyone can open a
  challenge **on the chain**. The mint must refute it within a response
  period or the bond is burned, with a bounded bounty to the challenger.
- Its own rationale says the delays turn refusal or silence into a condition
  the bonded mint accepted in advance. That is the same idea as our demand.

What it does not do, as far as the sections read show:

- The bonded version needs a Bitcoin that does not exist yet. Its section 2
  lists recursive covenants, output introspection, signatures on arbitrary
  messages and hash composition, and names `OP_CAT`.
- Every challenge is about the mint's **books**. None says "the mint took my
  tokens for a melt and did not pay" or "the mint will not redeem".
- A melt receipt binds the spent token and an epoch. It does not bind the
  invoice that was supposed to be paid.

So the two are complementary. Theirs: the books are honest. Ours: and the
keeper pays when asked. `docs/CASHU.md` sketches how they could meet.

Related: `cashubtc/nutshell` pull request 1046 implements the epoch trees and
wallet audit commands (**read**, summary page only). SOLVENT
(`TheWeirdDee/solvent`) is a verifier built to the draft (**seen**).

## 2. "Fidelity-bonded ledgers" and "Fidelity-bonded banks" (Peter Todd, February 2013)

- Where: bitcoin-development mailing list, 26 February 2013, read from the
  mirror at https://mirror.b10c.me/lists/bitcoindev/20130226024458.GA25903@savin/raw
  and a forum thread, https://bitcointalk.org/index.php?topic=146307.0
- Read: the list post, **read** in full. The thread, **part**: the first post.
  Retrieved 30 November 2026.

The oldest ancestor found, and the nearest to the demand itself.

What it says:

- The forum post: a bank signs a receipt for everything it does. The receipts
  "are really promises", and if the bank breaks one, "such as failing to
  redeem a valid receipt", software makes a proof and spreads it, and
  everyone stops using that bank. The bank also posts a bond that it loses.
- The list post, under "Forcing redemptions": a withdrawal request becomes "a
  special unspent txout, which can only be spent by the creation of the
  requested txout". Clients look for such outputs left unspent before they
  deposit. It ends: "Further work needs to be done here."
- A follow-up credits Gregory Maxwell with the idea of redemption opcodes
  that led to it.

What it does not do:

- It is not Bitcoin as it is. The post defines new opcodes for all of it. An
  output that can only be spent by making a named output is what is now
  called a covenant.
- It rests on a bond. Here there is none.
- It has no signed hash-locked note, no Lightning, and no way for the bank to
  answer "I already paid".

So the picture of an unpaid request sitting on the chain for all to see is 13
years old. What this repository adds is narrow: the same picture without new
opcodes, by letting the script decide only who and when and letting watchers
read what the answer shows. Credit the 2013 posts in anything that goes out.

## 3. Thomas Voegtlin, "Public Fraud Proofs for Just-in-Time Channels"

- Where: https://delvingbitcoin.org/t/proposal-public-fraud-proofs-for-just-in-time-channels/2451
  (24 April 2026), paper at https://gist.github.com/ecdsa/dfa2d76a5fe845fd283c01b5ed12d274/
- Read: **read** (both, through a summarising fetch).

A Lightning service provider signs a commitment to open a channel. If it takes
the payment and does not open the channel, the client publishes the payment
preimage on the chain in a data output. The signed commitment plus the dated
publication is a fraud proof that clients share. There is no on-chain penalty.
The paper suggests burned bitcoin as a reputation bond.

Same family as ours: signed promise, on-chain publication, public proof,
reputation. Different subject (opening a channel, not custody), and the
provider is not required to answer on the chain.

The first reply in the thread doubted the practical gain against the added
complexity, and found a way for a client to grief the provider. Expect both
objections here.

## 4. StarkEx forced operations and escape hatch

- Where: https://docs.starkware.co/starkex/README-forced-operations.html
- Read: **read** (summarising fetch).

A user posts a forced withdrawal request to a contract on Ethereum. The
operator must serve it within a grace period. If it does not, anyone can
freeze the exchange and users withdraw directly from the contract.

The same shape as a demand, where a contract holds the funds and enforces the
outcome. A plain custodian on Bitcoin has no contract holding the funds, which
is why our outcome is proof and not enforcement.

## 5. Hosted channels (bLIP-12)

- Read in an earlier session; see `docs/HISTORY.md`.

Host and client cross-sign every state of a channel that has no coins behind
it. A client can show the last signed state. There is no on-chain step, so a
host can claim a newer state exists, and refusal to pay is not provable.

## 6. Calle, "A Proof of Liabilities Scheme for Ecash Mints" (2023)

- Where: https://gist.github.com/callebtc/ed5228d1d8cbaade0104db5d1cf63939
- Read in an earlier session; **seen** again today.

The origin of the draft in section 1. It states the gap in so many words:
users cannot publicly prove that a mint refused to honour its promise,
because a Lightning payment cannot be enforced or proven in public.

## 7. Fair exchange with a chain as the judge

- FairSwap (Dziembowski, Eckey, Faust, 2018): https://eprint.iacr.org/2018/740
  **read** (abstract page). A smart contract completes an exchange of a file
  for coins when the two sides disagree. Runs on Ethereum.

The general idea that a chain can be the referee of last resort for an
off-chain exchange is at least this old.

- Bentov and Kumaresan, "How to Use Bitcoin to Design Fair Protocols" (2014):
  https://eprint.iacr.org/2014/129 **part** (abstract page only). It defines
  "claim-or-refund" on Bitcoin, built from two transactions. The marker in
  this repository is a claim-or-refund coin whose claim is not checked by the
  script. In the paper it serves money penalties between parties, not public
  evidence about a custodian.

## 8. Other ways to shrink the same risk

- **tmp.cash** (`a1denvalu3/cashu-layer3`, **read**, summarising fetch):
  ecash backed by Lightning payments the mint holds and has not yet settled.
  The mint cannot settle without a secret the payer controls. Reduces custody
  instead of proving refusal. Tokens expire in about two weeks.
- **Depots** (Delving Bitcoin, September 2026, **seen**): a proposal for
  self-custody at scale. If self-custody becomes easy enough, custodians and
  this protocol matter less.
- **Bitcredit**, **escrow-backed ecash credit**, earlier neighbours: see
  `docs/HISTORY.md`.

## 9. Things with the same shape, found in the fourth pass

None of these proves a refusal to redeem on Bitcoin. Each has one part.

- **WBTC's Factory contract on Ethereum**
  (https://raw.githubusercontent.com/WrappedBTC/bitcoin-token-smart-contracts/master/ethereum/contracts/factory/Factory.sol,
  **part**: `burn` and `confirmBurnRequest`). A redemption request is stored
  on the chain as pending. The custodian answers on the chain with a Bitcoin
  transaction id, which the contract stores and does not check. A request
  that is not answered stays pending in public. There is no time limit that
  turns silence into anything, and only listed merchants can ask. It is
  evidence only, and it needs a contract on another chain.
- **Watchtower accountability proofs** (Bitcoin Optech Newsletter 245, 5 April
  2023, https://bitcoinops.org/en/newsletters/2023/04/05/, **part**: the news
  item; the mailing-list post it reports was not read). A watchtower signs
  for the data it accepts. If it then fails to act, the user publishes data
  and signature "to prove the watchtower failed its responsibility". The same
  shape of proof, for a different service.
- **A payment preimage as a receipt.** The Lightning paper, section 7
  (https://lightning.network/lightning-network-paper.pdf, **part**), says a
  signed contract can state "that knowing R is proof of funds sent". BOLT 11
  (https://raw.githubusercontent.com/lightning/bolts/master/11-payment-encoding.md,
  **part**: fields `p` and `h`) says of the payment hash "Preimage of this
  provides proof of payment", and lets an invoice commit to a longer text by
  its hash. This is the receipt half of a note, and it is how SPEC 12.3
  would be closed.
- **GNU Taler, design document 22**
  (https://docs.taler.net/design-documents/022-wallet-auditor-reports.html,
  **part**). It wants wallets to keep proofs of an exchange's misbehaviour for
  auditors and courts, and names the case it cannot prove: an exchange that
  "has not been responding for the last 14 days".
- **An objection to expect.** "Appending Data to Blockchain is not Sufficient
  for Non-repudiation of Receipt" (2023, https://arxiv.org/abs/2308.04781,
  **part**: abstract). Posting something on a chain does not prove the other
  side read it. The answer here is that the keeper signed, in every note,
  that it answers demands posted on the chain. That is an agreement, not a
  proof of receipt, and a reviewer may not accept it.

- **Certificate Transparency** (RFC 6962, https://www.rfc-editor.org/rfc/rfc6962.txt,
  **part**: abstract; Chrome's policy,
  https://googlechrome.github.io/CertificateTransparency/ct_policy.html,
  **part**: the section on compliant certificates). Not about money. It is
  the clearest case of the same bargain: the trusted party is not stopped
  from doing wrong, but every act goes on a public record, and the record is
  the penalty. Its abstract says how it would be adopted: clients "would
  refuse to honor certificates that do not appear in a log, effectively
  forcing CAs" to log. Read by the agent in the first session on the owner's
  machine, not by the search agent.

Found and not opened, so **seen** only: "Proof of Censorship" (Financial
Cryptography 2018), Lightning-Dev threads from 2018 on proof of payment and
on watchtower receipts, and Peter Todd's later posts on single-use seals.

## 10. Signs that the problem is real

- Wallet code already defends against a mint that reports a payment as made
  when it was not, by checking the payment preimage against the invoice
  (ZeusLN pull request 5140, cashu-ts pull requests 1161 and 1208; **seen**).
- A Cashu proposal lets a mint advertise that it will always return the
  payment preimage (`cashubtc/nuts` pull request 447, **read**: the diff to
  `23.md`). It is a promise with nothing behind it.
- An index of mints says why it shows users' reviews: "There is no fraud proof,
  no escrow and no recourse. A mint operator can disappear with the balance,
  and mints have. That is exactly why reviews exist here."
  (https://cashumints.space/about, **read**, 2 December 2026).
- People test mints with real payments every day and publish who paid
  (section 15). On 3 December 2026, 02:37 UTC, the public data of one of them
  (https://cashu.info/api/v1/mints, **read**) had 63 mints that are not test
  mints. 16 of those had not answered for more than 30 days.

## 11. What would change this picture

Stop and re-plan if any of these turns up:

1. A deployed or specified way to prove a custodian's refusal to redeem on
   Bitcoin as it is. Then adopt it, credit it, and see if anything here adds
   to it.
2. A challenge of the form "melt without payment" added to the Cashu draft.
   Then this becomes a contribution to that draft, not a separate thing.
3. An argument from someone who runs a mint that no operator would sign.

## 12. Searches run on 30 November 2026

For whoever repeats this: forced withdrawal and escape hatch; Cashu proof of
liabilities and refusal to redeem; custodial Lightning on-chain challenge;
ecash mint fraud proofs; FairSwap and proof of misbehaviour; hosted channels
on-chain dispute; Cashu melt atomicity and payment-hash-locked inputs. Earlier
passes are listed in the notebook.

The fourth pass, the same day, went after what the third had not searched
well: accountable custodians and non-repudiation in academic work; proofs of
refusal or non-payment; on-chain withdrawal requests; fraud proofs in
Fedimint, Ark, Spark and statechains; signed liability receipts from
exchanges; and Ethereum designs where a forced request yields evidence only.
It ran 25 searches. The head of Cashu pull request 388 was checked again and
had not moved from `8fc2d3f`.

Still not searched well: the Lightning-Dev archive and older bitcoin-dev
archives (two hosts refused automated reading); Delving Bitcoin threads from
2023 on, which were searched by title only; the bodies of most papers, read
as abstracts; issue trackers and chat groups of the Cashu and Fedimint
projects; federated pegs and bonded redemption designs; anything not in
English.

## 13. A custodian that pays its own invoice inside its books

Looked for on 1 December 2026, for `docs/TRANSFER.md`. One place was looked
at, because it was the likeliest. Nothing else was searched.

- Where: `cashubtc/nutshell`, the reference Cashu mint. The file
  `cashu/mint/ledger.py` at commit
  `c62f24cc781a2e48d19d6c13c6b4abc14bd1828a`, dated 25 November 2026.
  https://raw.githubusercontent.com/cashubtc/nutshell/c62f24cc781a2e48d19d6c13c6b4abc14bd1828a/cashu/mint/ledger.py
- Read: **part**. One function, "melt_mint_settle_internally", lines 1333
  to 1440 of 1,961. The rest of the file was not read, and neither was the
  Cashu specification on this point.

What it does, in the function's own first line: "Settles a melt quote
internally if there is a mint quote with the same payment request." A user
asks the mint to pay an invoice. If the same mint made that invoice for
somebody's deposit, it marks both as paid in its books and sends nothing
over Lightning. Before it does, it refuses if the two amounts differ
("amounts do not match"), if the deposit's invoice was paid already ("mint
quote already paid"), or if the payment is no longer waiting to be made.

What it means here: the third version of `docs/TRANSFER.md` makes the same
move, and asks the keeper's books for the same checks. The move is not ours.

## 14. A fifth pass, a short one, when the owner asked whether anything like it exists

On 2 December 2026, ten searches: proof that a custodian refused a withdrawal;
custodial Lightning and on-chain challenges; a Cashu mint that refuses to
redeem; Delving Bitcoin on custodians held to account without a soft fork; the
mailing lists on proof of non-payment; academic work on signed receipts from
exchanges; many users in one demand; mass exits; hash-locked deposit receipts;
Fedimint, Cashu and Ark on proofs of refusal. Nothing turned up that proves, on
today's Bitcoin, that a custodian refused to redeem.

**"Bitcoin Deposits: A Layer 3 Protocol for Trustless Custody"** (Vinny Fiano,
"ynniv", Delving Bitcoin, 22 December 2025,
https://delvingbitcoin.org/t/a-proposal-for-trustless-custody/2173 , read from
the mirror
https://mirror.b10c.me/delvingbitcoin-org/2025-12-22-a-proposal-for-trustless-custody-id2173.html
on 2 December 2026). **read**: the post. Its white paper and code were not
read, so what follows is the post's account.

- The same problem, custodial Lightning and the trust it takes, on Bitcoin as
  it is. Every change to a custodian's ledger is signed and chained, so others
  can check that the ledger is well formed.
- The penalty is money. A custodian locks up twice what it owes, its reserves
  and as much again, in channels with partners. When a channel closes, the
  partners vote on whether the ledger was honest, and take the reserves if
  they find it was not. They are the judges.
- It is meant to keep the money safe, where this project only makes a refusal
  visible. It needs a web of bonded custodians that watch each other. This
  needs nobody but the keeper and the chain.
- The post shows no way for one user to prove "I asked and was not paid".
- The mirror's copy shows no reply to it. When the copy was made is not known.

**"Basic Mass Exits for Plasma MVP"** (2018): see section 16. **read**.

## 15. What the people who make Cashu have for the same problem

Read on 2 December 2026, when the agent was writing down whom to ask. Looked
at: the minutes of the developers' call of 29 October 2026 (**read**); the
minutes of the 38 calls before it, by a search for a dozen words
(https://github.com/cashubtc/dev-calls); the titles of the 58 open proposals
in `cashubtc/nuts` and of the 100 closed ones that had changed last; and the
pages named below. Their chat groups were not read.

**Auditors that pay through every mint.**

- **cashu.info**, "independent proof that Cashu mints pay"
  (https://cashu.info/methodology, **read**; code `gorrdy/cashu-auditor`,
  **part**: its README). Every mint it follows is meant to pay out once and be
  paid once a day, with 10 to 100 donated sats. Each payment is published. A
  failure is put on a mint only where the evidence points to it, and most
  failures on the way are put on nobody. A visitor can pay for one payment of
  up to 100,000 sats through all the good ones. An operator can buy alerts
  about their own mint.
- **audit.8333.space**, the first of them (calle, 31 March 2025,
  https://nostr.at/nevent1qqs0tztadx8hm2jc56y45dtsv25nfd4cxtme4estyk0kr22u4pc90vgpyfmhxue69uhkummnw3ez6an9wf5kv6t9vsh8wetvd3hhyer9wghxuet5qhnrly ,
  **read**: the post). It rests on one thought: an ecash mint cannot tell the
  auditor from a user, so "a mint can only rug everyone or no one".
- MintRadar, NutCheck and Auditorcillo do the same kind of thing
  (**part**: their READMEs). MintRadar says of its score that it "does not
  measure solvency or whether a mint can pay out".

**Signed reviews.** A user's opinion of a mint, signed with the user's Nostr
key (NIP-87, https://raw.githubusercontent.com/nostr-protocol/nips/master/87.md,
**read**), shown by indexes such as cashumints.space. That index says it never
calls a review verified, "because nobody verified it: it is signed, which is
a different and more useful claim".

**Signed answers.** `cashubtc/nuts` pull request 437, opened 6 September 2026
(**read**: the specification text, head `b4c3d33`): the mint signs every
answer it gives, errors too, together with the request it answers. Pull
request 416 (**part**: its description) makes the key for that mandatory. Both
are open. Together with pull request 447 (section 10), a mint that signs
"paid" without the payment's secret would have signed a contradiction that
anybody can check, without any chain. None of the three says anything about a
mint that gives no answer.

**A mint that goes dark.** "Non-Interactive Mint Delegation on Liveness
Failure", `cashubtc/nuts` pull request 390, a draft (**read**: the
specification text, head `e178149`, and the note it rests on, Luke Childs, 30
May 2026,
https://gist.github.com/lukechilds/302e7fa04b09d6e4568bdcd64cb43356). A mint
keeps its reserves in an output that it renews, and that other mints can take
once it has not been renewed for a week. They keep a copy of which tokens are
spent, and pay the rest. Bitcoin as it is. It says itself what it is not:
"ordered custodial failover, not trustless unilateral exit", which "improves
recovery from liveness failures, not from malicious custody". How the others
know that their copy is complete is marked as open.

**On-chain payouts.** Since 20 May 2026 a mint can pay out to an address
(NUT-30, `cashubtc/nuts` pull request 365,
https://raw.githubusercontent.com/cashubtc/nuts/main/30.md, **read**). The
wallet is told the transaction and the output.

What this means here:

- The whole was still not found. None of these gives the one person who was
  refused something to show.
- For an ecash mint, an auditor answers most of what a user wants to know. It
  costs the mint nothing and needs no new rules. The agent had not weighed
  that when it called mints the likely first users. What is left for a receipt
  there: amounts larger than a test, somebody who does not trust the auditor,
  and the one user who was refused.
- A keeper that knows its users is another matter: an exchange, or a custodial
  wallet with accounts. It can pay whoever tests it and refuse somebody else.
  INFERENCE: that is where a receipt would add most, and where keepers have
  the least reason to sign. Whether anybody tests such keepers with real
  payments was not looked for.
- So `OUTREACH.md` now asks the auditors first.

## 16. One claim on the chain for many people

Read on 2 December 2026 for the proposal in `GROUP_DEMAND.md`, before anybody
else was asked to attack it. Three pages, all about Plasma: side chains on
Ethereum whose operator may stop showing its blocks, so that everybody has to
leave at once, and leaving costs each of them a transaction.

- Joseph Poon and Vitalik Buterin, "Plasma: Scalable Autonomous Smart
  Contracts", working draft, 11 August 2017, https://plasma.io/plasma.pdf
  (**part**: the start of section 2, sections 5.3 and 5.9, and 5.7 to the end of
  its numbered steps). One person, "Pat the exit processor", collects the
  signatures of all who want to leave, puts up a large bond, and posts one
  transaction with a bit for each coin. It "consumes 1-2 bits of information
  per withdrawal in the most optimistic case", and "Pat may charge a fee". The
  paper also names balances for which even that is too much.
- Vitalik Buterin, "Optimistic cheap multi-exit for Plasma (Cash or MVP)", 1 May
  2018, with the replies
  (https://ethresear.ch/t/optimistic-cheap-multi-exit-for-plasma-cash-or-mvp/1893 ,
  **read**). The transaction has "a list of (block number, coin index) pairs",
  about five bytes each, and "many exits can be batched together into a
  transaction with one signature". Nothing is proven unless somebody
  challenges it, so "anyone can attempt to make an invalid exit". A reply of
  the next day keeps only the hash of the list, and has it shown again when it
  is needed.
- Kelvin Fichter, "Basic Mass Exits for Plasma MVP", 11 September 2018, with the
  replies (https://ethresear.ch/t/basic-mass-exits-for-plasma-mvp/3316 ,
  **read**). The bits again, with the sums and the challenges worked out. Open
  questions at its end: how users pay to join, and how the one who posts can do
  without an extremely large bond. "A wallet provider may choose to provide this
  service for 'free'".

What this means for the proposal:

- Its shape is not new: somebody posts one transaction for many, with a short
  entry for each, and the list is known by its hash. That is from 2017 and 2018
  at the latest.
- There a contract holds the money and pays it out to whoever is on the list. So
  a wrong entry can take somebody's money, and the one who posts needs a bond.
  A demand here moves no money, and its entry needs a secret. It needs no
  bond.
- Their entries are a bit, or five bytes, because the operator has published a
  hash of every coin there is. An entry is a place in a list that everybody
  has. A keeper here publishes nothing. One that published a signed list of
  its live notes could have the same.
- Not looked for: whether anybody did this for a custodian on Bitcoin.

**How the list gets into the chain.** Since 3 December 2026 the list of the
proposal stands in the script of a coin that the demand spends. Two of the
readers who attacked the first form found that way, each alone. Inscriptions use
it: "in the commit transaction, a taproot output committing to a script
containing the inscription content is created", and "the output created by the
commit transaction is spent, revealing the inscription content on-chain"
(Ordinal Theory Handbook, https://docs.ordinals.com/inscriptions.html ,
**part**: the first paragraphs, retrieved 3 December 2026). The proposal uses the
older kind of script, which the checker of this project knows.

## 17. Lightning's own proof of who paid (BOLT 12 payer proofs)

Read on 3 December 2026, after a reader of `TEN_MINUTES.md` named it. Nobody
here had looked for it before.

- BOLT 12, the parts "Payment Proofs and Payer Proofs" and "Payer Proofs"
  (https://raw.githubusercontent.com/lightning/bolts/master/12-offer-encoding.md ,
  **part**: those two, with the requirements and the rationale of the second,
  and the requirements for an invoice's amount; retrieved 3 December 2026).
  "Note that the normal lightning "proof of payment" can only demonstrate that
  an invoice was paid (by showing the preimage of the `payment_hash`), not who
  paid it. The merchant can claim an invoice was paid, and once revealed, anyone
  can claim they paid the invoice, too." A payer proof holds fields of the
  invoice that its maker's node signed, the preimage, and a signature by the
  key that asked for the invoice. Whoever reads one must reject it if the
  preimage does not hash to the invoice's payment hash, or if one of the two
  signatures does not hold. A BOLT 12 invoice always states an amount. A
  proof may leave it out.
- It came into the specification with pull request 1346 of `lightning/bolts`,
  merged on 27 July 2026. That one took over pull request 1295, of November
  2025 (**read**: what GitHub's interface gives for the two, with their titles,
  dates and descriptions. Their discussions were not read).

What it means here:

- It proves another thing. A payer proof says who paid an invoice. It says
  nothing of a custodian that will not pay out. And at a custodial wallet the
  custodian's node asks for the invoice and pays it, so the custodian can make
  the proof, and the user cannot. That is the agent's reading of the part.
- It is about a weakness that this design has. A note's `payout` names a hash
  and nothing else, so a keeper can show the preimage of an invoice that it
  paid one sat of, or that somebody else paid (SPEC 12.19). BOLT 12 says of the
  bare preimage what that section says. A note that named a BOLT 12 invoice,
  and an answer that had to show its payer proof with the amount in it, would
  tie the preimage to an amount and to a key. Not designed, and such a proof
  is larger than a preimage.
- Not looked for: who makes such proofs today, and whether anybody uses them
  against a custodian.

# Cashu: where this could meet real mints

Status: a sketch. Written from the Cashu specifications as they stood in the
`cashubtc/nuts` repository on 30 November 2026 (commit `47aa60c`) and from the
Proof of Liabilities draft in pull request 388 (commit `8fc2d3f`). Nothing
here has been tried against a mint, and nobody from Cashu has seen it.

Ecash mints are the most likely first users. They are small, they are
custodial by design, their developers already care about this exact problem,
and a draft for auditing them is open right now.

That was written on 30 November 2026. Two days later the agent read what else
the same people have (`PRIOR_ART.md` section 15), and is less sure. A mint
cannot tell its users apart, so anybody can test it with small payments. Some
people do that every day and publish who paid. A keeper with accounts cannot
be tested that way.

## 1. What a mint can and cannot be held to today

From the specifications read:

- A token is a secret plus the mint's blind signature on it. NUT-12 lets the
  holder show that the mint really signed.
- NUT-05, melting: the wallet sends tokens and a quote id, the mint pays the
  invoice and answers PAID, optionally with the payment preimage.
- NUT-14: a token can be locked to a hash, with a refund key after a
  deadline. Whoever spends it supplies the secret in the token's witness.
  NUT-07 lets anyone fetch the witness of a spent token.
- NUT-11, signature covering the whole request: it covers the inputs, the
  outputs and the quote id. It does not cover the invoice or its payment hash.
- Pull request 447: a mint may advertise that it always returns the payment
  preimage on a paid melt. Nothing enforces it.
- Pull request 388: signed receipts for every input and output, and
  challenges for dishonest books. See `docs/PRIOR_ART.md` section 1.
- Pull request 437, open since September 2026: the mint signs every answer it
  gives, errors too, together with the request it answers.
- NUT-30, since May 2026: a mint can pay out to an address, and tells the
  wallet the transaction and the output. Anybody can look whether that
  payment is there.

The gap: a melt is an exchange of token secrets for a Lightning payment. The
wallet goes first. Once the mint has seen the secrets it can mark the tokens
spent and not pay, and the user has nothing an outsider can check. The
draft's receipts do not close this, because a spent receipt names the token
and an epoch, not the payment.

## 2. Four ways to close it, smallest first

### 0. Signed answers

If pull requests 437 and 447 are merged, a mint signs "paid", and has promised
to return the payment's secret with it. "Paid" without the secret, or with a
wrong one, is then a contradiction that the mint has signed. Anybody can check
it, and no chain is needed. This needs nothing from here.

It says nothing about a mint that takes the tokens and gives no answer, or
answers "pending" for ever. C below starts there.

### A. Bind the melt receipt to the payment

Change the spent receipt for a melt so that the signed message includes the
payment hash of the invoice in the quote. Add a sixth challenge:

- **Challenge**: a spent receipt that names payment hash H.
- **Response**: the secret behind H.
- **No response**: the mint signed that it spent these tokens to pay H and
  cannot show that H was paid.

Small, and entirely inside the draft's own framework. It does not help when
the mint takes the secrets and returns no receipt at all.

### B. Let the payment's secret be the only way to spend the tokens

1. The wallet swaps its tokens for NUT-14 tokens locked to H, the payment
   hash of the invoice it wants paid, with its own refund key.
2. It asks the mint to melt them against that invoice **without** a witness.
3. The mint can only complete the spend by supplying the secret behind H,
   which it learns by paying. The witness then shows up in NUT-07.

Now "these tokens are spent" and "the invoice was paid" are the same fact. A
mint that marks them spent without the secret has published a spend with no
valid witness. That is a seventh challenge: show the witness.

This is the same move as a note with a `payout` hash in `docs/SPEC.md`. What
is missing in Cashu is step 2: today the spender, not the mint, supplies the
witness. The draft for version 3 keysets (pull request 443) even advises
wallets to swap a hash-locked token before melting it, for a different
reason.

What B leaves open: the refund. If the mint does not pay, the wallet swaps
the tokens back with its refund key. That swap is again an exchange in which
the wallet goes first: the mint can take the signed request and not return
the new signatures.

### C. The on-chain demand as the clock for any challenge

Every challenge above is "show me X". The draft's bonded version puts such
challenges on the chain and burns a bond on silence, but needs covenants.

The marker in this repository does the first half today. A marker can commit
to any challenge in place of a note. The mint answers by spending the marker
with the response in the transaction:

| Challenge | Response on the chain | Size |
| :-- | :-- | --: |
| You were paid to pay H | the secret behind H | 32 bytes |
| You marked this hash-locked token spent | the witness secret | 32 bytes |
| You took my swap and returned nothing | the blind signatures | 33 bytes each |
| A leaf is missing from your tree | an inclusion proof | about 1 kB |

The third row is the interesting one. The response **is** the thing owed, so
answering the challenge delivers it. That is the second design rule in
`docs/SPEC.md` section 5: an answer either shows that the note has ended, or
ends it by paying.

Without a bond the penalty is a public default and nothing more. With the
draft's bond, the same challenge and the same response could one day be
checked by a covenant instead of by watchers.

## 3. Costs that are specific to ecash

- **Privacy.** To prove to an outsider that the mint signed a token, the
  holder reveals what links it to its issuance. A demand gives up that
  token's privacy. That is the holder's choice, made once, in a dispute.
- **Size.** Tokens are small. A demand costs a few hundred vbytes. It only
  makes sense for a large balance, for many tokens at once (not designed), or
  for one user acting as the alarm for everyone else.
- **Accounts versus tokens.** The notes in this repository name a user key.
  Ecash tokens are bearer. A Cashu version would use the token itself as the
  promise and NUT-12 as the proof that the mint made it.

## 4. Questions for the people who wrote the draft

1. Is "melt without payment" already covered somewhere we did not read?
2. Would a mint operator accept receipts that bind the payment hash?
3. Is a melt where the mint supplies the witness acceptable, or does it break
   something in how pending melts are handled?
4. Is a public default, with no bond behind it, worth anything to a mint's
   users? To the mint?
5. What would make an honest mint refuse to sign?

## 5. What to build, if the answers are encouraging

1. A mint and wallet in regtest (Nutshell or CDK) doing a melt as in B.
2. Receipts as in A, checked by a small tool.
3. The demand in C for the first two rows of the table.
4. A draft for the Cashu specifications repository, written as an addition to
   pull request 388, not as a rival.

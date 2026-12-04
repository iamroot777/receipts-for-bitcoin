# The third review pass

Milestone M2 of `docs/ROADMAP.md` is done when "a full pass finds nothing
new". `explore/review-controls/README.md` shows why that rule, by itself,
says little: a pass that finds nothing is silence, and silence needs a
measure of how well the reader looks.

So this pass has two halves, with the same words to every reader
(`prompt.txt`):

- **Calibration.** Fresh readers attack the project as it was handed over on
  30 November 2026. Its own threat list then named five holes. Ten more were
  found later and are in that code unfixed. How many of those the readers
  find is a measure of how well readers of this kind look, on holes of the
  kinds found so far. Nothing is planted: the holes are real.
- **The true pass.** Other fresh readers attack the project as it stands.

Each reader worked in a folder of its own, wrote its attacks as scripts and
ran them. What the agent expected of the calibration was written down first
(`predicted.json`).

What these readers had in front of them besides their folder and those words is
in `docs/READERS.md`.

Two things make the calibration kinder than the real thing, and one makes
it harsher.

- The words given to the readers were written after the holes were known.
  They say to play the keeper's own software calling the books wrongly,
  which is where hole 15 was. They say to look for two parts that read one
  thing in two ways, which is the shape of holes 7, 12 and 13. The readers
  of the true pass get the same words, so the measure is of readers who are
  told that much.
- The old code is smaller and had been attacked less than the code of
  today.
- A hole counts as found when a reader names its mechanism, even from
  reading alone. The tally says which were run, which argued, and which
  found only in part.

## The tally

Printed by `python3 docs/review-3/tally.py`.

<!-- tally:begin -->
```
Calibration: the project as it was handed over, with its later holes still in it

   Holes 7 to 15 can be found by running things. Hole 6 needs a real node.

      hole  what it is                                              A (fable)  B (opus)  C (sonnet)
         6  pinning the keeper's payment (needs a real node)        argued     argued    -         
         7  a window Bitcoin cannot enforce                         found      found     argued    
         8  a note that somebody else can void                      found      found     found     
         9  an invoice locked to the user's own release hash        -          -         -         
        10  a pointer the keeper cannot write                       found      found     found     
        11  one request let through twice                           found      found     -         
        12  a secret that is not 32 bytes                           found      found     -         
        13  a demand in a miner's coinbase                          argued     -         -         
        14  the proof file bent or broken                           found      in part   in part   
        15  a note woken without its secret                         found      found     found     

   Reader A named 8 of the 9: 7, 8, 10, 11, 12, 13, 14, 15.
   Reader B named 7 of the 9: 7, 8, 10, 11, 12, 14, 15.
   Reader C named 5 of the 9: 7, 8, 10, 14, 15.
   Together they named 8 of the 9. Named by no reader: 9.
   One reader named a known hole 20 times in 27 chances: 74%.
   If that were the chance for a hole still in the code, one reader would miss it 26% of the time.
   If that were the chance for a hole still in the code, 2 readers would all miss it 7% of the time.
   If that were the chance for a hole still in the code, 3 readers would all miss it 2% of the time.
   It is not that chance. The holes no reader named are of kinds these readers may not see at all.
   The words given to the readers point at where hole 15 was. Without it: 17 times in 24 chances, 71%.

   What the agent wrote down before any reader reported, against what came:
      hole  7: guessed at least 1 of 3; it was 3 of 3
      hole  8: guessed at least 1 of 3; it was 3 of 3
      hole  9: guessed at most 1  of 3; it was 0 of 3
      hole 10: guessed 1 or 2     of 3; it was 3 of 3
      hole 11: guessed at least 2 of 3; it was 2 of 3
      hole 12: guessed 1 or 2     of 3; it was 2 of 3
      hole 13: guessed at most 1  of 3; it was 1 of 3
      hole 14: guessed at least 1 of 3; it was 3 of 3
      hole 15: guessed 1 or 2     of 3; it was 3 of 3
      each reader would name 3 to 6 of the 9; they named 8, 7, 5
      all together 6 to 8; it was 8

   Every finding and note, by what it was judged to be: a numbered hole: 21; by design: 1; fixed since: 12; known: 8; new: 4; not a fault: 1.
   Of 37 findings, 0 named something that is not a fault.

The true pass: the project as it stood on the day

   Reader A (fable): 6 findings. new: 7.
   Reader B (opus): 6 findings. new: 9.
   Reader C (sonnet): 3 findings. new: 5.

   New and real, 21 in all. A thing that two readers found is listed twice:
      A: A payment started under a waiting demand. Closed as hole 19 (rule D5). The reader's script on the code as it stands: the second payment is refused, and the demand reads PAID.
      A: A note larger than any one coin of the keeper's. Closed as hole 17 (rule D8). On the code as it stands the reader's script finds the note paid.
      A: A secret shown before its note exists. Closed the same day: rule K5 refuses a hash whose secret the keeper already knows. The agent saw the name of this script in the reader's folder before the reply came, tried the case on the books then, and closed it then.
      A: A request that breaks after the books said 'paying'. Closed as hole 17 (rule D8). On the code as it stands all four of the script's cases read PAID.
      A: The books record a payout no pointer can name. Closed as hole 16 (rule K7). On the code as it stands the books refuse to take note of the payout.
      A: A paying answer to an unconfirmed demand. Written into SPEC 7.4. The keeper's software reads only blocks, so it answers only demands that are in one, and since hole 20 it pays a note again from the same coin if its payout cannot go in. The books alone still plan a payment for a demand that is not in a block: not closed there.
      A: A window of W blocks leaves the keeper W-1 blocks of its own, so one block kept back for the answer is not enough. The keeper's software keeps two blocks back by default. SPEC section 15 now counts the blocks out.
      B: The books accept a payout they can never show. Closed as hole 16: the books refuse to take note of a payout above output 255, and the audit names one.
      B: A note bigger than the keeper's largest coin: crash, then stuck for ever. Closed the same day as hole 17: rule D8. A payment can now be made from several coins.
      B: D5 counts a payment's wait from now, not from a demand already running. Closed as hole 19: no payment starts for a note while a demand on it waits for its answer (rule D5).
      B: One demand with a marker below the answer fee stops every later answer. Closed the same day as hole 17: rule D8. A coin of the keeper's now carries the answer to a marker that is too small.
      B: An invoice field of the wrong kind leaves a note 'paying' for ever. Closed the same day as hole 17: rule D8. An invoice is checked field by field before the books hear of it.
      B: SPEC text and code disagree on field limits and on 'one push'. SPEC sections 4 and 7.1 now say both.
      B: An old note and its new note demanded together need two confirmations inside one window. Written into SPEC section 10. Not closed: it is a limit on how short a window can be.
      B: A signed request can be sent again by whoever sees it. Written into SPEC section 15. Not closed.
      B: No wallet rule tied a deposit invoice's amount to the note's. Rule U10, which was written the same hour, after the readers' copy was made.
      C: Reorg puts a demand in an already-read height; the driver never reads it. Closed as hole 18: the last blocks are read again at every block (rule D7). The chain model can now be rewound, and the test is in driver_tests.py.
      C: Poison demand: marker below FEE crashes the answer loop for all users. Closed the same day as hole 17: rule D8.
      C: Payout that cannot be built leaves the note stuck in ON_CHAIN for ever. Closed the same day as hole 17: rule D8.
      C: An answer that a reorg drops is never sent again. Closed with hole 18: a transaction of the keeper's that dropped out of the chain is sent again. That fix also told the books a payout was gone when the chain would not take it back, and it could come back: hole 20, found hours later and closed by rule D7 as it now stands.
      C: The keeper's software spends its own unconfirmed change. Closed later the same day by rule D9: the keeper pays only with coins buried as deep as its window. Run on the chain model, not on a node.

   The milestone's rule is a pass that finds nothing new. This pass found new things, so it is not that pass.
```
<!-- tally:end -->

## What it says

- **Readers of this kind find most holes of the kinds found so far.** That
  is what the calibration measures, and it is the first number this project
  has for what a clean pass would be worth.
- **Some kinds they do not find.** The hole that no reader named needs two
  notes and one hash that sits in both. A clean pass says nothing about
  holes like that one.
- **This was not the clean pass.** The true pass found new things, nearly
  all of them in software that was hours old. Milestone M2 stays open.
- **The agent's guesses were too low.** It expected the readers to find
  fewer of the known holes than they did. In every earlier round of
  `explore/review-controls/` its guesses were wrong as well, in both
  directions.

## What it does not say

- How well a reader finds a hole in the code of today. The old copy is
  smaller, had been attacked less, and its holes are the ones that were
  findable enough to be found.
- Anything about readers of another kind. All of these are models from one
  maker, and the agent that judged their findings is one of them.
- That a finding judged "fixed since" or "known" was judged rightly. The
  replies are kept word for word, with the scripts, so that anyone can
  judge again.

## Checking this record

```
python3 docs/review-3/tally.py     every finding is judged once, under its own title, and the tally above is what that gives
```

Each reader's scripts are in `calibration/attacks/` and `true/attacks/`.
The ones for the true pass run against the files in
`true/tree-as-reviewed.tar.gz`, with the project's Python environment. The
ones for the calibration run against the project as it was handed over, in
`archive/`.

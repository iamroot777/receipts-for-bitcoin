# What the readers had in front of them

Added on 3 December 2026. It corrects something that the records of the reviews
said, or let one think.

The reviews in this project are made by "fresh readers": agents that had no part
in the work, each with a folder of its own and the words in that review's
`prompt.txt`. Two records said that such a reader had seen nothing of the project
but its folder, and one that it was given its words "and nothing else". **That
was wrong.** The tool that runs such agents puts three texts into their context
before the first word of the prompt:

1. this project's `CLAUDE.md`, as the session had last read it;
2. the owner's own working rules for all his projects, about sources, checking
   and honesty. They say nothing of this project;
3. the titles of the notes that the agent keeps between sessions, a line each.

The agent that set the readers to work did not know. Reader B of the group review
said it in its report. The agent then looked into the saved transcripts of all 67
readers of 1 to 3 December 2026, and all three texts are in every one. DIRECT
EXECUTION. They are 41 reviewers of one file each (`explore/review-controls/`), 14
readers of the third to the sixth pass, six of `docs/transfer-review/`, three of
`docs/payout-review/` and three of `docs/group-review/`. What the reader of the
second pass had is not known.

**What `CLAUDE.md` told them.** Always what the project is, its rules, and that
"one claim holds the design up", with the words "spend your suspicion there"
(SPEC section 5). The part about the next session changed:

| Review | What it said that could matter |
| :-- | :-- |
| `explore/review-controls/`, the third pass, the first version of the transfer | That two passes had found holes, and to attack SPEC section 5 with THREATS section 6 |
| The third version of the transfer, the fourth and the fifth pass | That three passes had found holes, and that the keeper's software ran against a stand-in for Lightning |
| `docs/payout-review/` | That the fifth pass had found holes 27 to 35 in the keeper's software, its LND adapter and the wallet's check, and to attack the fixes for those first, "rule D12 above all" |
| The sixth pass | Where the code had changed that day, and to point readers at `proto/driver.py` from "paying on the chain" down, at the sums of rule D12, and at what the limits in SPEC 12.11 and 12.20 leave unsaid |
| `docs/group-review/` | That the sixth pass had found holes 44 to 54, none of them in the note, the judge or the proof, and that the proposal waited to be attacked on paper |

**What follows from it.**

- The findings stand. The agent ran each one before it was judged.
- The words in the prompts are not all that the readers were told. A prompt said
  that nobody had told them what earlier reviews found, beyond the threat list.
  They knew a little more than that.
- The sixth pass found eleven holes, most of them in the part of the software
  that its readers had been pointed at. Its silence about the note, the judge and
  the proof is worth less for that than the silence of the third pass and the
  fourth, whose `CLAUDE.md` pointed at the core claim.
- Two measures of how well readers look rest on such readers: the calibration in
  `docs/review-3/`, and the planted faults in `explore/review-controls/`. None of
  the three texts says anything about a planted fault or about the holes that were
  to be found. Every reader in a round had the same. Whether readers without them
  would have found more or less is not known.

**For the next review.** Whoever sets it up either finds a way to run readers
without these texts, or writes into its record what `CLAUDE.md` said that day. And
`CLAUDE.md` should not say what a reader is to find alone.

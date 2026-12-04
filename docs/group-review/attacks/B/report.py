"""report.py: the findings of this review as one JSON object, and a check that every figure in them stands in an output of the last full run.

    python3 report.py        check, and print the object
"""
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = {os.path.basename(p)[:-4]: open(p).read() for p in glob.glob(os.path.join(HERE, "last", "*.txt"))}
STATUS = {os.path.basename(p)[:-7]: open(p).read().strip() for p in glob.glob(os.path.join(HERE, "last", "*.status"))}
bad = [s for s in STATUS.values() if not s.endswith(" exit 0")]
started = os.path.getmtime(os.path.join(HERE, "run_all.sh"))
bad += [f"{p} is older than the runner" for p in glob.glob(os.path.join(HERE, "last", "*")) if os.path.getmtime(p) < started]
for script in glob.glob(os.path.join(HERE, "*.py")):
    name = os.path.basename(script)
    if re.match(r"a\d+_", name):
        outs = glob.glob(os.path.join(HERE, "last", name.split("_")[0] + ("_*" if name.startswith("a9_") else "") + ".txt"))
        if not outs or any(os.path.getmtime(o) < os.path.getmtime(script) for o in outs):
            bad.append(f"{name} was changed after its output was made, or has none")
for shared in ("group_judge.py", "group_keeper.py"):
    if any(os.path.getmtime(p) < os.path.getmtime(os.path.join(HERE, shared)) for p in glob.glob(os.path.join(HERE, "last", "a*.txt"))):
        bad.append(f"an output is older than {shared}")



def random_attacks(kind):
    """The sums over the twelve runs of one kind: attacks, lists, notes with a good verdict, reorgs, squeezes, and the fewest blocks an answer had to spare."""
    runs = [re.search(r"(\d+) random attacks, seed \d+: (\d+) lists posted, (\d+) notes with a good verdict in a list, none a default\. (\d+) reorgs, the clock squeezed (\d+) times\. "
                      r"The tightest answer was buried with (\d+) block", v) for k, v in OUT.items() if k.startswith(f"a9_{kind}_")]
    if len(runs) != 12 or None in runs:
        bad.append(f"a9 {kind}: not twelve good runs")
        runs = [r for r in runs if r]
    return [sum(int(r.group(i)) for r in runs) for i in range(1, 6)] + [min([int(r.group(6)) for r in runs] or [-1])]


PLAIN, RULE = random_attacks("plain"), random_attacks("rule")
if RULE[5] != 1 or PLAIN[5] not in (0, 1):
    bad.append(f"a9: blocks to spare {PLAIN[5]} and, with the rule of a19, {RULE[5]}")


m = re.search(r"(\d+) random attacks with a miner that leaves out what it likes, seed \d+: \d+ lists posted, (\d+) reorgs, 0 markers taken back from a keeper that was made late\. No note paid twice", OUT.get("a20", ""))
LEAVES = [int(m.group(1)), int(m.group(2))] if m else [0, 0]
if not m:
    bad.append("a20: no good run")


def need(name, *texts):
    """Each of these texts stands in the output of that script. Runs of blanks count as one."""
    have = " ".join(OUT.get(name, "").split())
    for t in texts:
        if " ".join(t.split()) not in have:
            bad.append(f"{name}: no such text: {t}")


need("a1", "demand in block 3, marker taken by anybody in block 3, 0 blocks later", "the judge: 250 of 250 notes: DEFAULT", "143 blocks later", "3 blocks later", "108 blocks later",
     "(True, 'DEFAULT (BAD ANSWER): the keeper took the marker and showed nothing that ends the note')")
need("a2", "a grace of 143:", "judge (b): DEFAULT", "anybody takes the marker 1 blocks after the demand")
need("a3", "files that show a default with headers only: 0 of 250; with the fix: 250")
need("a4", "an answer of 192 vbytes", "20,615 bytes: False", "42,519 bytes: True", "42,585 bytes: False", "an answer of 446 vbytes for 250 people")
need("a5", "250 payments, 150,000 sats; answers 8,413 vbytes, 30,593; markers 76,200. The keeper: -104,393. The attacker: -109,724",
     "1 payments, 40,440 sats; answers 192 vbytes, 698; markers 76,200. The keeper: +35,062", "2 payments, 40,880 sats; answers 225 vbytes, 818; markers 76,200. The keeper: +34,502")
need("a6", "3,819 vbytes", "the 80 whose notes are live hold a coin on the chain. 80 of 80 withdrawals over Lightning are refused", "its answer publishes 20 secrets", "131 vbytes",
     "the payer spent 729 for each", "571 sats left of 2,000", "the payer's entries fit 0 of 100 notes, the owners' 100")
need("a7", "one list, window 144, put low by a reorg of 3: the others are paid in block 4 after the demand. 5 blocks later 0 of 1 demands are answered. The last answer is due in block 139. "
     "5 blocks without it: 250 defaults", "The last answer is due in block 136. 8 blocks without it: 250 defaults", "4 blocks without it: 0 defaults",
     "a demand each, window 144, put low by a reorg of 3: the others are paid in block 4 after the demand. 5 blocks later 249 of 250 demands are answered. The last answer is due in block 139. "
     "5 blocks without it: 1 defaults")
need("a8", "a judge with the page's conditions: DEFAULT", "a judge that reads any push, as Bitcoin does: DEFAULT", "a judge that looks for the note's address: DEFAULT (BAD ANSWER)",
     "a watcher that judges a list entry by the first published note that fits it: SETTLED", "a watcher that judges every published note that fits: DEFAULT (BAD ANSWER)")
need("a10", "SPEC 12.4 says 68 for each of ten and 36 for each of a hundred; the script 72 and 40. 8 of 8 rows", "one of 100: 451, 5.0 times less 451, 2.8 times less (the page: 8.9 times)",
     "alone 2,271 alone 1,284", "the keeper -1,729,691 the poster -411,436 4.2 for 1", "the keeper -2,861,364 the posters -2,302,273 1.2 for 1",
     "an output of 43 vbytes if the note is live, or 33 for a secret if it has ended", "The poster pays 109,724 sats where one person's demand costs 2,271", "is left with +74,905",
     "100 people: the page says a demand of 3,419, the script makes one of 3,819")
need("a11", "| 100 | 3,819, 143 | 40 | 208, 1,124, 144 | 15 | 9 | 3,462; 1,210 |", "| 250 | 9,219, 143 | 37 | 251, 2,553, 144 | 12 | 6 | 8,412; 2,682 |", "| 10 | 579, 143 | 72 | 165, 239, 144 | 55 |")
need("a12", "| 1 | 251, 143 | 394 | 218, 115 | 333 |", "| 100 | 3,819, 143 | 40 | 3,786, 115 | 39 |")
need("a13", "granted 36 blocks after it", "1,176 blocks after the demand, and still are")
need("a14", "4,600 notes of 1,000 sats with a demand each, 975,596 vbytes of one block. Paid in each look: 2304, 2301, 0... The five honest people are paid 2 blocks after, their marker is spent 6 after: PAID EARLIER",
     "12,500 notes of 1,000 sats in 50 lists, 461,346 vbytes of one block. Paid in each look: 2304, 2304, 2304... The five honest people are paid 6 blocks after, their marker is spent 9 after: DEFAULT (BAD ANSWER)",
     "window 18, 25,000 notes of 1,000 sats in 100 lists", "window 19, 25,000 notes of 1,000 sats in 100 lists", "a keeper that starts a row from each whole coin, 922,296 vbytes of one block. Paid in each look: 18432, 6573, 0... The five honest people are paid 2 blocks after")
need("a15", "heard 2 blocks late, alone : x is paid in block 13 after the demand, the answer is in block 17, the take-back is valid in 20: PAID EARLIER",
     "heard 2 blocks late, in a list : x is paid in block 13 after the demand, the answer is in block 16, the take-back is valid in 20: DEFAULT (BAD ANSWER). The other nine: PAID EARLIER",
     "never late, and a second reorg of 3 leaves the payment out, in a list : x is paid in block 15 after the demand, the answer is in block 16, the take-back is valid in 20: DEFAULT (BAD ANSWER)",
     "never late, and a second reorg of 3 leaves the payment out, alone : x is paid in block 15 after the demand, the answer is in block 19")
need("a16", "5 blocks after the demand, with an answer of 321 vbytes: the 249 read {'PAID EARLIER'}, the one with a payment under way reads OPEN")
need("a17", "1600 ways to spend the marker", "9 lists that do not count for a note, and five that are not lists", "8 answers that show nothing for one note")
need("a18", "each refuted by the id that stands there and its branch")
need("a19", "window 20: asked for nothing. The answer is in D+12", "window 20: asked for C1 in D+11, C2 in D+13. The answer is in D+16, the last safe block is D+16, the take-back is valid in D+20. "
     "{'the ten': {'PAID EARLIER'}, 'H': 'PAID EARLIER', 'C1': 'PAID EARLIER', 'C2': 'DEFAULT (BAD ANSWER)'}. C2 was paid in D+14",
     "window 144: asked for C1 in D+135, C2 in D+137. The answer is in D+140", "window 1008: asked for C1 in D+999, C2 in D+1001", "refused (a demand on this note is waiting for its answer)")
need("a0", "ten honest notes and one that the keeper cannot pay: answered 16 blocks after the demand, the window is 20: ['PAID EARLIER'] ['DEFAULT (BAD ANSWER)']")

F = []


def quotes(text):
    """Words quoted with the marks that JSON needs no escape for."""
    out = re.sub(r'"([^"]*)"', "\u201c\\1\u201d", text)
    assert '"' not in out, text
    return out


def finding(title, breaks, steps, why, fix, script, sure, ran=True):
    F.append(dict(title=quotes(title), breaks=breaks, steps=quotes(steps), why_it_works=quotes(why), fix=quotes(fix), script=script, ran=ran, sure=sure))


finding(
    "Window plus grace wraps at 65,536: anybody takes the marker at once", 4,
    "1. The keeper is honest. 250 notes with a window of 144. 2. Block 3: a list with a window of 65,392 and a grace of 144. It counts for every note (\"its window is at least the note's\"). "
    "The script's second number is 65,536, and CHECKSEQUENCEVERIFY reads 16 bits of it: a wait of 0. 3. The same block 3: anybody spends the marker by the third path, with no signature. "
    "The keeper had no block of its own. 4. The judge: DEFAULT on 250 of 250 notes. The file checked with headers says even \"DEFAULT (BAD ANSWER): the keeper took the marker and showed nothing\", "
    "because a spend before the window is over can only be the keeper's (SPEC 14). Also run: window 65,535 with grace 144 is open after 143 blocks, with grace 4 (the script's own) after 3, "
    "and 65,500 with 144 after 108, for notes whose own window is 1,008.",
    "The script holds window + grace as one number with no upper end, and Bitcoin enforces 16 bits of a relative wait. It is hole 7 again, through the second number.",
    "A list whose window and grace add up to more than 65,535 is no list, and a note that allows lists has a window of at most 65,535 less the grace. Better: an upper end for a list's window far below that, "
    "or no second number at all (see \"Plainer\").",
    "attacks/a1_window_and_grace_wrap.py", "high")

finding(
    "A request takes away evidence the keeper had, and the list makes a default of it", 4,
    "No reorg, no miner, no late keeper. 1. The attacker splits a note P of 2,000 sats into C1 and C2 and opens P's secret. Then it pays 2,000 sats of its own to P's address and takes them back. By SPEC 7.2 C1 and C2 are VOID from now on; the keeper's books still owe them. "
    "2. It has a third note H, 1,000 sats, paid over Lightning to a node of its own with the longest wait, and holds the payment. 3. Window 20. Block D: a list with C1, C2, H and ten honest people. The keeper can show C1 and C2 at once, by a pointer at the payment to P's address, and pays the ten in D+1. It has to wait for H. "
    "4. H's payment runs out, H is paid in D+8, and the answer is due in D+12. After block D+11, and before the keeper's look at it, the attacker asks to be paid on the chain for C1. It is granted: C1 is live in the books, and D5 forbids only payments over Lightning while a demand runs. From then on the books say \"wait\" for C1, until that payment is buried. "
    "5. After block D+13 it asks the same for C2, which is paid in D+14. 6. D+16 is the last safe block. When the keeper looks for it, after D+15, C2's payment has one block on top and needs three. It answers with what it has: C2 reads DEFAULT (BAD ANSWER), with the keeper's signature on it, though it was paid and was void besides. "
    "The same with a window of 144 (asked after D+135 and D+137, the answer in D+140) and of 1,008. If nothing is asked, all are good.",
    "One answer for many waits for the slowest, and meanwhile a note that was ready can be made not ready, by its owner, at a moment of its owner's choosing. A demand for C2 alone is answered in the block after it, before any request. My random attacker pointed at this: an answer had no block to spare where D5's count leaves one.",
    "While a demand that counts names a note, the keeper grants no request about it, on the chain as over Lightning. Run: the request is refused, the answer goes out in D+12, and every verdict is good; the random attacker then finds no answer without a block to spare. "
    "Looking for `voids` before the books say \"wait\" should do it too (not run).",
    "attacks/a19_a_request_takes_the_evidence_away.py", "high")

finding(
    "One payment for each note, and one marker for them all", 5,
    "1. The attacker holds 250 notes of 1,000 sats, window 288. 2. Block S: it asks for each to be paid over Lightning to a node of its own, which holds the payments (D5 allows 276 blocks). "
    "3. Block D, just after S: one list with all 250 and the marker the page asks for, 76,200 sats (1,500, and 300 for each further entry). 4. From D+1 on its node refuses one payment in each block. "
    "Each time that note is owed, its demand is running, and the keeper's software pays it in the next block, by itself: 250 payments of 165 vbytes, and an answer of 8,413 vbytes with a pointer at each. "
    "5. At the very fees the notes were signed for the keeper is left with -104,393 sats and the attacker with -109,724. With nothing in flight the same group leaves the keeper +35,062. "
    "At ten times the fee the keeper loses 1,729,691 for the attacker's 411,436, 4.2 for 1. With a demand for each note it is 1.2 for 1.",
    "\"What one more payment and one more piece of evidence cost the keeper, about 80 vbytes' worth\" holds only if one transaction pays them all. Whoever holds the notes decides when each falls due, and then it is 198.",
    "The keeper pays at once what is owed at the first look, and everything that falls due later together: when the last payment under way for a note of the list is over, or at the last block that leaves time. "
    "Run: two payments, and the keeper is left with +34,502.",
    "attacks/a5_one_payment_for_each.py", "high")

finding(
    "The one who is left out has no file", 7,
    "1. Block D: a list of 250. The keeper pays 249 of them with one transaction T in D+1, and not X. 2. D+5: it answers in the page's cheapest form, one pointer at T, 192 vbytes. "
    "3. A watcher with the chain: X reads DEFAULT (BAD ANSWER), the others PAID EARLIER. 4. X makes the file of SPEC 14. The checker with headers finds a pointer it cannot follow and says \"NEEDS THE CHAIN\": "
    "neither a proof nor a rebuttal. 5. With T and its branch in the file (42,519 bytes; a single demand's is 2,385) the default shows. So the keeper adds 33 bytes to its answer, a pointer at nothing. "
    "Nobody else's verdict changes, and X has no file at all.",
    "The pointer that is there for the others stands in X's file as well. Today a keeper has to point at nothing for the very note it did not pay; in a group its ordinary, true answer does it.",
    "A pointer says for which entries of the list it is, with one byte for each. Then only a pointer that names X's entry is in X's way, and to spoil X's file takes a lie about X, as now (SPEC 12.13). "
    "Run: 446 vbytes for 250 people. (A pointer that also names its block and its place in it could be refuted with headers alone: a18, run on Merkle trees.)",
    "attacks/a4_the_one_left_out_has_no_file.py", "high")

finding(
    "A take-back with a pointer in it spoils everybody's file", 7,
    "1. Block D: a list of 250, window 144. The keeper is silent. 2. D+144: the poster, a friend of the keeper's, takes the marker back and adds one data output, a pointer at a payment that does not exist (48 vbytes). "
    "Or D+288: anybody does, with no signature. A miner can add it to anybody's take-back. 3. A watcher with the chain: DEFAULT for all 250. Files that show it with headers only: 0 of 250. With a clean take-back: 250 of 250.",
    "The checker reads outputs and no witness, and SPEC 14 leans on \"only the user can make such a take-back\". Here the outputs are the poster's, or anybody's. The keeper has signed no lie for it, as it has to with a single demand.",
    "An answer states no wait. A spend that states a wait of the window or more is a take-back, and its outputs show nothing. The wait is covered by the transaction's id, and the second and third path cannot do without it. "
    "Run: 250 of 250 files hold, and file and watcher agree.",
    "attacks/a3_a_take_back_that_spoils_the_file.py", "high")

finding(
    "One held payment puts everybody's answer into the last blocks", 4,
    "1. Window 144. In block S the attacker has one note of 1,000 sats paid over Lightning to its own node, with the longest wait D5 allows (132 blocks), and holds the payment. "
    "2. A list with 249 honest people's notes and that one, signed before and kept back, goes into block D = S-2 by a reorg of 3. (Or it is simply posted in S+1.) 3. The keeper pays the 249 at once. It cannot answer: it has one answer, "
    "and without the attacker's note that is a default on it. 4. The payment runs out in S+132. The keeper pays that note, waits 3 blocks, and its answer is due in D+139 (D+136 without the reorg). The first take-back is valid in D+144. "
    "5. If 5 blocks in a row (8 without the reorg) do not take the answer, the poster takes the marker in D+144: 250 defaults, 249 of them on people who were paid about 140 blocks before. "
    "With a demand for each note, 249 of 250 are answered 5 blocks after they were paid, and the same 5 blocks cost one default. 4 blocks cost none.",
    "There is one answer for the list, and whoever holds one small payment chooses the block in which it is due. D5's margins were counted for one note at stake, and SPEC 12.11's miner now gets 250 for one.",
    "Let an answer pass on what it cannot show yet: the same transaction is a new demand, with a new marker, a list of the entries that are left, and a window that ends when the first does (and a few blocks of room for reorgs). "
    "Run on the chain model: the 249 are answered in D+5 with 321 vbytes, and the one is judged by the second list (a16). Or keep back many more blocks in D5 for notes that allow lists.",
    "attacks/a7_one_held_payment_holds_everybodys_answer.py", "high")

finding(
    "The last safe block gives up a note that is paid", 4,
    "1. Window 20, a list of ten, R = 3. One note x has a payment over Lightning under way with the longest wait, and a reorg of 3 puts the list into block D, below the payment's start. "
    "2. The keeper hears two blocks late that the payment is over (a payee gone silent). Or it is never late, and a second reorg of 3 leaves its payment of x out of the 4 new blocks. 3. It pays x in D+13 (D+15). "
    "4. D+16 = D + 20 - 3 - 1 is the last safe block. \"What it has\" is what is buried 3 deep (K7), and x's payment is not. It answers without x. 5. x reads DEFAULT (BAD ANSWER), for good, though it was paid before the window was over. "
    "The same keeper with a demand on x alone waits for the burial and answers in D+17 (D+19): PAID EARLIER.",
    "With a demand alone, late costs nothing unless one more reorg comes. The page's rule makes a sure default of it.",
    "At the last safe block give up only notes that are not paid. For one whose payment is in the chain, wait for its burial, up to the last block before the take-back is valid. Run: every verdict is good. "
    "The others then carry the risk of one reorg, and the page should say so.",
    "attacks/a15_a_paid_note_given_up_at_the_last_safe_block.py", "high")

finding(
    "Whoever paid you can have your note paid on the chain", 1,
    "1. 100 people each ask the same keeper for a deposit's invoice and give it to one payer, who pays 2,000 sats to each. The payer has the invoice, which says \"receipt <note hash>\", and the proof of payment, which is the activation secret. "
    "It has no note and no user's key, and could not post a single demand. 2. It puts secret and first 4 bytes of all 100 into one list: 3,819 vbytes, and a marker of 31,200 sats. Nobody has joined anything. "
    "3. The keeper is honest. Of the 100 notes 80 are live, and it pays those 80 on the chain in the next block. All 80 withdrawals over Lightning are refused from then on (D5, K9). 4. 20 had withdrawn over Lightning. The answer publishes the 20 secrets of those payments, "
    "and every node that passed one on knows its hash. 5. To move a coin of 2,000 sats takes 131 vbytes. At three times the fee of the prototype 571 sats are left of 2,000, and the payer spent 729 for each.",
    "\"Anybody can post for the others, as anybody can post a single demand\" is not so: a single demand's marker is the hash of a script with the user's key in it. An entry needs only what every payer has.",
    "Take the four bytes from something the invoice does not show: the hash of the note's own marker script, which has the user's key in it. Run: the payer's entries fit none of the 100 notes, the owners' fit all.",
    "attacks/a6_a_payer_puts_other_peoples_notes_into_a_group.py", "high")

finding(
    "The grace is written nowhere", 2,
    "1. The list holds the window and the poster's key. The marker is the hash of a script that also holds window + grace (\"some blocks after that, a day say\"). 2. A poster uses a grace of 143 where the keeper expects 144, with a window of 144. "
    "3. The honest keeper works the script out from the list and its own key, gets another hash, and sees a list that is not for it. 4. D+287: anybody takes the marker. "
    "A judge that checks the script in the witness for what the page names (the list's hash, the keeper's key, the window, the poster's key) says DEFAULT. 5. With a grace of 2^31, the bit that switches a relative wait off, anybody takes the marker in D+1.",
    "\"The marker belongs to that keeper and to that list\" is true for any grace, and the chain does not tell the keeper which. \"I never saw it\" is then right.",
    "The note's version fixes the grace, and a marker with any other is no demand. Or drop the second number.",
    "attacks/a2_the_grace_stands_nowhere.py", "high")

finding(
    "One block of lists is twelve looks' work for the keeper", 4,
    "1. Window 13, the smallest the software starts with. The keeper has eight coins of 1 BTC on the chain. 2. The attacker splits 0.125 BTC into 12,500 notes of 1,000 sats, for nothing. 3. Block D: 50 lists of 250, 461,346 vbytes, and last a list of five honest people. "
    "4. A payment pays 256 notes (11,132 vbytes) and spends the change of the one before, and a node takes 101,000 vbytes that hang together. So 9 payments go out in a look, 2,304 notes. The five are paid in D+6. "
    "5. The last safe block is D+9, and their payment is 2 deep: DEFAULT (BAD ANSWER) for all five. With 100 lists (922,296 vbytes) they are not paid before that block at all. "
    "With a demand for each note one block holds 4,600 (975,596 vbytes), two looks' work, and the five are answered in D+6.",
    "\"What is owed is paid in the next block\" holds for 2,304 notes. A note is 37 vbytes in a list and 212 alone, so a block of lists asks for twelve times what a look pays. "
    "One block of lists is enough against windows up to 18, and about thirteen in a row against one of 144 (that last is reckoned, not run).",
    "Start a row from every whole coin, and take the coin whose row is the shortest. Run: 18,432 notes in a look, and the five are paid in D+2. And reckon the smallest window with what one block of lists can ask for.",
    "attacks/a14_one_block_of_lists.py", "high")

finding(
    "The page's conditions are not those of SPEC 7 and 8", 3,
    "Each was run with two judges written from the page. 1. A note the keeper signed for a test chain, in a list on the real one: \"when it counts\" does not name the note's chain or that it is well formed (SPEC 8, rules 2 and 3). The keeper's software ignores it: DEFAULT. Hole 4 again. "
    "2. The list is pushed with a four-byte length where two would do. The marker commits to the list and not to the push (SPEC 7.1 fixes that for one demand). A strict keeper sees no list, and a judge that reads any push says DEFAULT. "
    "3. A note is void because the note it replaced was paid. The keeper points at that payment, and the judge \"can look through that payment's outputs for the note's address\", which is not there: DEFAULT (BAD ANSWER) on an honest keeper. "
    "4. SPEC 8 has a watcher judge by the one note the marker names. An entry names 4 bytes: I let a keeper make and sign a second note that X's entry fits (2^32 hashes, a minute or so on this machine), publish it first and show its secret. A watcher with one row for an entry says SETTLED. "
    "Open as well: several data outputs, items of another kind, the old form of a pointer, a payment inside the answer, outputs over 255, whether the poster's 33 bytes have to be a key.",
    "The page repeats some of SPEC 8 (signature, coinbase, marker) and not the rest, so it does not read as \"SPEC 8, and these as well\".",
    "Say that SPEC 7 and 8 hold except where the page changes them, with the shortest push for lists and answers, `voids` next to the note's address, and a verdict for every published note that fits an entry.",
    "attacks/a8_two_judges_from_one_page.py", "high")

finding(
    "What one person pays is not in the table", 1,
    "1. The table compares vbytes. In a list the marker's share is twice the fee's: one of a hundred pays 139 sats of fee and 312 of marker, 451, at the fee the notes were signed for. 2. The keeper is silent. Alone the marker comes back, and it costs 1,284 sats in all. "
    "In a list the marker goes to the poster, or to anybody a day later. 3. So it is 2.8 times less, and not 8.9. When the keeper answers it is 5.0 times less (2,271 alone). At ten times the fee 7.5 and 5.4. "
    "4. So \"nobody in the group has to trust the one who posts\" with \"more than their share of the fee\" is off by a factor of three: the poster gets everybody's marker when nobody answers.",
    "A take-back of one's own brings the marker home. A take-back by the poster does not, and the table counts it as if it did.",
    "Put the marker into the table and into the first of the seven. And ask for less: a further entry costs a keeper 43 vbytes if its note is live and 33 if it has ended, never both, once it pays the late ones together. The page asks for 80.",
    "attacks/a10_money.py", "high")

finding(
    "The table and SPEC 12.4 are those of an older list", 0,
    "1. Run proto/group_demand.py: it prints what is in group_demand_output.txt. 2. All eight rows of the page's table show smaller demands, by 4 vbytes for each entry: 3,419 for a hundred where the script makes 3,819. "
    "They are the sizes of lists with 32 bytes an entry, the \"earlier form of this page\". 3. The sentence under the table says 72 and 40 for each of ten and a hundred; the table says 68 and 36, and so does SPEC 12.4.",
    "The table was not written again when the 4 bytes of the note's hash were added.",
    "python3 figures.py --write.", "attacks/a10_money.py", "high")

finding(
    "A poster who asks for nothing pays the keeper for notes it made up", 0,
    "1. The page: \"somebody who posts for all and asks for nothing would close\" the trust in the poster. 2. One refused user joins. The keeper joins 249 times, with notes it signed to keys of its own. Each has a true signature, the right terms and a secret that opens it, so it passes every check a poster can make. "
    "3. The poster pays 109,724 sats for one person's demand, which alone costs 2,271. 4. The keeper shows something for one note and is left with +74,905. It can do that to every free group.",
    "The marker pays for every entry \"whatever that entry is\", and it goes to the keeper, which can make as many good entries as it likes.",
    "Whoever joins pays for their own entry: then each made-up one costs the keeper about 440 sats and brings back 300. Say so where the page says that a free poster closes it.",
    "attacks/a10_money.py", "high")

finding(
    "A year-long list holds everybody else's requests back", 0,
    "1. The page: \"an honest keeper answers a group's in a few blocks, whatever its window\". The keeper has 1,000,000 sats on the chain and the rest in Lightning channels. 2. Block D: a list with a window of 65,391 and two notes of the attacker's, one of 1,200,000 sats with a window of 30. "
    "3. The keeper cannot pay that one today, so it \"answers at the last safe block\", 65,387 blocks later. 4. Until then D12 keeps back what that note may need. Other people's withdrawals over Lightning, 5,000 sats each, are refused in D+5, and in D+1,176, where the run ends. "
    "With a demand alone they are refused for the note's own window and granted in D+36.",
    "With a demand alone the note's window ends this, and the keeper chose that. The list's window is a stranger's choice.",
    "An upper end for a list's window: no more than some small multiple of the note's. It closes the wrap as well.",
    "attacks/a13_a_year_with_one_note_it_cannot_pay.py", "medium")

finding(
    "Cheaper: the list in a witness script, a third of the price", 0,
    "1. The poster makes a coin locked to the hash of a script: 520 bytes of the list, DROP, the next 520, ..., the poster's key, CHECKSIG. 2. The demand spends it. Output 0 is the marker as on the page, output 1 four bytes to find it by. "
    "3. A coin like that can be spent only by showing the script, and the hash is in the transaction that made the coin, whose id the demand's input names. So the chain tells the keeper the list, and a file with that transaction in it shows the list to a checker with headers: no witness is believed, and a file with one byte changed is refused. "
    "4. The keeper's secrets can go the same way, though the page says \"the evidence could not\". Measured, with every transaction needed: 15 vbytes for each of a hundred and 12 for each of 250, where the page's list takes 40 and 37; "
    "an answer with 250 secrets takes 2,682 vbytes in place of 8,412. For ten people it is 55 and not 72, and for fewer than five nothing is gained.",
    "Bytes in a witness count a quarter. 36 of them are 9 vbytes, less than the 16 of the page's 12-byte variant, and it works for every note and not only for deposits. Scripts of up to 3,600 bytes are passed on by old nodes too. That last is from memory and was not run.",
    "Put the list, and the answer's secrets, into witness scripts.",
    "attacks/a11_the_list_in_a_witness.py", "high")

finding(
    "Plainer: two paths and no poster", 0,
    "1. Script: the keeper at any time; anybody once the window is over. No poster's key in the list or the script, no grace. 2. Run: taken by the keeper at any time, by anybody in D + window and not a block before, with windows of 144 and of 65,535. "
    "3. A demand for one person is then 333 vbytes with its take-back, less than the 353 of today's, and 39 for each of a hundred.",
    "The poster's path gives the poster the marker back, which the others never get anyway. It costs the second number (the wrap and the unwritten grace), 33 bytes in the list, and a day in which one person decides whether the default is recorded. With two paths the first miner after the window has the marker's sats to gain by recording it.",
    "Drop the second path. The price: a poster who pays for all loses the marker to a miner when the keeper is silent.",
    "attacks/a12_two_paths_and_no_poster.py", "medium")

HELD = [
    f"A random attacker on an honest keeper for lists, built on proto/driver.py: {PLAIN[0]:,} attacks, {PLAIN[1]:,} lists, {PLAIN[3]:,} reorgs of at most 3 blocks with the first kind of miner, {PLAIN[4]:,} times a list kept back and put below payments held to their last block. "
    f"No default by itself, no note paid twice, and every answer buried 3 deep before the take-back is valid, the tightest with {PLAIN[5]} blocks to spare. The same attacks on a keeper with the rule of the second finding: {RULE[5]} block to spare, as D5 counts it "
    "(attacks/a9_random_attacker.py; it notices a keeper that points too early, waits too long or answers for half)",
    f"The same attacker with a miner that leaves out 60 of 100 transactions: {LEAVES[0]} attacks, {LEAVES[1]:,} reorgs. No note paid twice and no false pointer in an answer. It never made the keeper late either, so about that it says little (attacks/a20_a_miner_that_leaves_out.py)",
    "The script: 1,600 spends with every signer, wait and form of yes and no. Only the keeper at any time, the poster from the window on and anybody from window + grace on got through, and the path is read as Bitcoin reads it (a17)",
    "A note the keeper cannot pay in a list of honest people: with the page's rule it alone is a default, because the others have their evidence at the last safe block (a0)",
    "A note and the notes made from it in one list, with the old secret shown there for the first time: the old one is answered with that secret, the new ones are paid, and nothing is paid twice (a0, a9)",
    "The same list twice, with a demand for one of its notes beside it: each note is paid once and all three are answered (a0)",
    "A poster's key that is no key, and other outputs that pay notes of the same list: the keeper answers as ever (a0)",
    "Lists out of order, with an entry twice, with 251 entries or a byte too many, in a coinbase, with a marker a sat too small or a window a block too short, for another keeper's note: they do not count, and the keeper and the judge say the same (a17)",
    "A cheating answer: nothing, the others' payment, the secret that woke the note, another note's secret, a payment a sat short or in two halves, one that is signed and sent only after the answer: each a default on that note (a17, with SPEC 7.2's \"confirmed no later than the answer\" carried over)",
    "Entries that open nothing, and one note in many lists: the marker pays for each at the fees the notes were signed for",
    "Fees ten times higher, with nothing in flight: the keeper loses 0.6 to 0.8 sats for each that the poster spends, the same as with a demand for each note (a10)",
    "Two notes that one entry fits, made by a user: the keeper chooses the nonce, so a user can only split a note into very many and hope, for one share of a marker. Argued",
]

NOTES = (
    "What I attacked is my own judge, file checker and keeper for lists (attacks/group_judge.py, attacks/group_keeper.py), written from the page on top of the code in proto/, which I did not change. Everything ran on the chain model with Bitcoin Core's interpreter; nothing on a node, and no network was used. "
    "Findings 2, 3, 7, 10 and 15 are about the keeper's software as the page describes it. The others are about the demand, the answer, the judge and the file, whatever the software does. "
    "`sh attacks/run_all.sh` runs everything but a20 again into attacks/last/, and attacks/report.py holds the figures here against those outputs. "
    "Two things argued and not run. The price `marker_more` is a term of each note, so a keeper can price one user's note out of every list; let the version fix it as a share of the marker. "
    "And a note made from another has to keep the term that allows lists, or a split takes it away: a rule for the wallet. "
    "Outside the folder: proto/verifier is a link to the checker in the owner's repository, which the chain model starts, and gcc compiled one file of mine inside the folder. I opened nothing else. "
    "The session's own set-up had put the project's CLAUDE.md into my context before I began. My runs used many cores while others' runs of `proto/run_all.sh` (`--lightning`, then `--regtest`) were going on this machine; if those had trouble with time, this may be why. Old outputs of mine (attacks/*.out, attacks/out/, attacks/final/, attacks/trace/) are left over, because removing them was refused. "
    "README.md says 42 holes have been found and closed, and docs/THREATS.md lists 55."
)

ROOT = os.path.dirname(HERE)
SAID = " ".join(" ".join(open(os.path.join(ROOT, *p)).read().replace("**", "").replace("*", "").split())
                for p in (("docs", "GROUP_DEMAND.md"), ("docs", "SPEC.md"), ("proto", "receipts.py"), ("proto", "proof.py"))).lower()
for f in F:
    for field in ("steps", "why_it_works", "fix"):
        for q in re.findall("\u201c([^\u201d]*)\u201d", f[field]):
            if q.lower() not in SAID and q not in ("Plainer", "wait", "DEFAULT (BAD ANSWER): the keeper took the marker and showed nothing", "receipt <note hash>", "SPEC 8, and these as well"):
                bad.append(f"not a quotation: {q}")

if __name__ == "__main__":
    if bad:
        sys.exit("NOT IN ORDER:\n  " + "\n  ".join(bad))
    text = json.dumps(dict(findings=F, held=[quotes(h) for h in HELD], read_or_wrote_outside_the_folder=False, notes=quotes(NOTES)), ensure_ascii=False)
    json.loads(text)
    print(text)

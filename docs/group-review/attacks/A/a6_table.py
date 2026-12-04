"""a6_table.py: is the table in docs/GROUP_DEMAND.md what `python3 proto/group_demand.py` prints? And what does the table leave out?

Reads the table between the two `sizes` marks, runs group_demand.py, and compares row by row. Then reckons what one
person pays in sats, with the marker that the table leaves out: it goes to the keeper when the keeper answers, and to
whoever takes it back when it does not, which in a group is the poster or a stranger and not the person.
"""
import os
import re
import subprocess
import sys

here = os.path.dirname(os.path.abspath(__file__))
proto, doc = os.path.join(here, "..", "proto"), os.path.join(here, "..", "docs", "GROUP_DEMAND.md")
text = open(doc).read()
table = text.split("<!-- sizes:begin -->")[1].split("<!-- sizes:end -->")[0]
printed = subprocess.run([sys.executable, "group_demand.py"], cwd=proto, capture_output=True, text=True, check=True).stdout
saved = open(os.path.join(proto, "group_demand_output.txt")).read()


def rows(s):
    return {int(r.split("|")[1]): [c.strip() for c in r.split("|")[2:-1]] for r in s.splitlines() if re.match(r"\| \d", r)}


in_doc, now = rows(table), rows(printed)
print(f"the saved output proto/group_demand_output.txt is what the code prints now: {saved == printed}")
print("people | demand, take-back; for each; cheaper by: in the document | printed by the code")
wrong = 0
for people in sorted(now):
    a, b = in_doc[people][1:4], now[people][1:4]
    wrong += a != b
    print(f"{people:>6} | {'; '.join(a):<36} | {'; '.join(b):<36} {'' if a == b else '<- differs'}")
print(f"{wrong} of {len(now)} rows of the document's table are not what the code prints.")
spec = open(os.path.join(here, "..", "docs", "SPEC.md")).read()
said = re.search(r"it would cost (\d+) vbytes for each of ten and (\d+) for\s+each of a hundred", spec)
print(f"SPEC 12.4 says {said.group(1)} and {said.group(2)}; the code prints {now[10][2]} and {now[100][2]}. "
      f"The sentence under the table says 72 and 40.")

print("\nwhat one person pays, in sats, with the marker (the demo's 1,500 alone, 300 for each further person):")
print("fee rate | alone: answered, default | one of 250: answered, default if the poster keeps the marker")
demand, back = int(now[250][1].split(",")[0] + now[250][1].split(",")[1]), 143
for rate in (1, 3, 10, 30):
    alone_answered, alone_default = 212 * rate + 1_500, 353 * rate
    share = (1_500 + 300 * 249) / 250
    in_group_answered = demand * rate / 250 + share
    in_group_default = (demand + back) * rate / 250 + share
    print(f"{rate:>4} sat/vB | {alone_answered:>7,.0f}, {alone_default:>7,.0f} | {in_group_answered:>7,.0f}, {in_group_default:>7,.0f}"
          f"   (default: {alone_default / in_group_default:.1f} times cheaper, where the table says {now[250][3]})")

# what the table does not count at all: the person is paid to the note's address, and has to move that coin
sys.path.insert(0, proto)
from btc import Key, p2wsh, sha256, single_key_script  # noqa: E402
from receipts import Note, spend_payout  # noqa: E402

user = Key("a6-user")
n = Note(keeper=Key("a6-keeper").pub, user=user.pub, amount=1_000, activate=sha256(b"a6 a"), release=sha256(b"a6 r"), window=13,
         marker_min=1_500, nonce=b"\x06" * 16)
move = spend_payout(n, user, ("11" * 32, 0, n.amount), p2wsh(single_key_script(user.pub))).vsize
print(f"\nmoving the coin that pays a note takes {move} vbytes, {move / (demand / 250):.1f} times the person's part of the demand.")
print("a note of 1,000 sats (the keeper's smallest, rule K10), demanded with 249 others and paid: what is left of it")
for rate in (1, 3, 10, 30):
    cost = demand * rate / 250 + (1_500 + 300 * 249) / 250 + move * rate
    print(f"{rate:>4} sat/vB | {1_000 - cost:>7,.0f} sats")

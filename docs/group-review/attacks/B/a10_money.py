"""Who pays what. The sizes are those of proto/group_demand.py, measured here again. The fee the notes were signed for is the prototype's: 600 sats for a
plain payment of 165 vbytes. The marker is the page's: 1,500 alone, and 80 vbytes' worth, 300 sats, for each further entry.
"""
import re
from group_judge import *
from btc import Key, single_key_script
from group_demand import MOST, alone, measure
from receipts import pay_plain

ROOT = os.path.dirname(HERE)
RATE, MARKER, MORE = 600 / 165, 1_500, 300
demand_1, back_1, _pair = alone()
chain = Chain()
size = {n: measure(n, chain) for n in (1, 2, 5, 10, 25, 50, 100, MOST)}  # demand, take-back by the poster, by anybody, answer with secrets, with a pointer

print("1. The table on the page, and the numbers in SPEC 12.4, against what the script prints today")
page = open(os.path.join(ROOT, "docs", "GROUP_DEMAND.md")).read()
wrong = 0
for n, (d, back, *_r) in size.items():
    row = re.search(rf"^\| {n} \| \d+ \| ([\d,]+), (\d+) \| (\d+) \|", page, re.M)
    says = int(row.group(1).replace(",", ""))
    wrong += says != d
    print(f"   {n:3} people: the page says a demand of {says:5,}, the script makes one of {d:5,}: {d - says:5,} more, {(d - says) / n:.0f} for each entry")
spec = re.search(r"it would cost (\d+) vbytes for each of ten and (\d+) for\s+each of a hundred", open(os.path.join(ROOT, "docs", "SPEC.md")).read())
print(f"   SPEC 12.4 says {spec.group(1)} for each of ten and {spec.group(2)} for each of a hundred; the script {(size[10][0] + size[10][1]) / 10:.0f} and "
      f"{(size[100][0] + size[100][1]) / 100:.0f}. {wrong} of {len(size)} rows of the table are those of lists with 32 bytes an entry and not 36")
assert wrong == len(size)

print("\n2. What one person pays, with the marker. Alone, the marker comes back to the user if the keeper is silent. In a group it goes to the poster, or to anybody")
print("                          the keeper answers                                the keeper is silent")
for times in (1, 10):
    r = RATE * times
    one = demand_1 * r + MARKER, (demand_1 + back_1) * r
    print(f"   at {r:4.1f} sats a vbyte:  alone {one[0]:6,.0f}                                      alone {one[1]:6,.0f}")
    for n in (10, 100, 250):
        share = (size[n][0] * r + MARKER + MORE * (n - 1)) / n
        print(f"           one of {n:3}:        {share:6,.0f}, {one[0] / share:4.1f} times less                             {share:6,.0f}, {one[1] / share:4.1f} times less"
              f"   (the page: {(demand_1 + back_1) / ((size[n][0] + size[n][1]) / n):.1f} times)")

print("\n3. What an honest keeper is left with after a group of 250, and what the group cost whoever posted it. In sats")
keeper = Key("a10-keeper")
kcs, kspk = single_key_script(keeper.pub), p2wsh(single_key_script(keeper.pub))


def payment(n):
    return pay_plain([(p2wsh(single_key_script(Key(f"a10-{i}").pub)), 1_000) for i in range(n)], ("11" * 32, 0, 10 ** 9), keeper, kcs, kspk).vsize


n = MOST
d, _back, _any, secrets, pointer = size[n]
cases = [("all live, paid with one transaction, one pointer", payment(n) + pointer), ("all ended over Lightning, a secret for each", secrets),
         ("each needs a payment of its own (a5), a pointer for each", n * payment(1) + secrets)]
singles = [("the same 250 with a demand each, paid with one transaction", 250 * demand_1, 250 * MARKER, payment(n) + 250 * 191),
           ("the same 250 with a demand each, ended over Lightning", 250 * demand_1, 250 * MARKER, 250 * 190),
           ("the same 250 with a demand each, and a payment for each", 250 * demand_1, 250 * MARKER, 250 * (payment(1) + 191))]
for times in (1, 10):
    r = RATE * times
    print(f"   at {r:4.1f} sats a vbyte:")
    for what, own in cases:
        poster, left = d * r + MARKER + MORE * (n - 1), MARKER + MORE * (n - 1) - own * r
        print(f"     {what:62} the keeper {left:+12,.0f}   the poster {-poster:+12,.0f}" + (f"   {-left / poster:.1f} for 1" if left < 0 else ""))
    for what, dem, mark, own in singles:
        poster, left = dem * r + mark, mark - own * r
        print(f"     {what:62} the keeper {left:+12,.0f}   the posters {-poster:+11,.0f}" + (f"   {-left / poster:.1f} for 1" if left < 0 else ""))

print("\n4. What a further entry costs a keeper that pays all the late ones together: an output of "
      f"{(payment(101) - payment(1)) / 100:.0f} vbytes if the note is live, or {(size[100][3] - size[50][3]) / 50:.0f} for a secret if it has ended. Never both. "
      "The page asks for about 80 vbytes' worth")

print("\n5. A poster who asks for nothing (\"Somebody who posts for all and asks for nothing would close it\"), and a keeper that joins with notes it made up")


def a_note(i, whose):
    k, r = sha256(b"a10-k%d" % i), sha256(b"a10-r%d" % i)
    x = GroupNote(keeper=keeper.pub, user=Key(f"{whose}{i}").pub, amount=20_000, activate=sha256(k), release=sha256(r), window=144, marker_min=MARKER,
                  nonce=i.to_bytes(16, "big"), label="", more=MORE)
    return x, sign_note(keeper, x), k, r


chain = Chain()
purse, poster = Key("a10-purse"), Key("a10-poster")
cs, spk = single_key_script(purse.pub), p2wsh(single_key_script(purse.pub))
refused, made_up = a_note(0, "a refused user"), [a_note(i, "the keeper itself, under another key ") for i in range(1, n)]
g = Group(keeper, poster, 144, GRACE, [(k, x.hash()) for x, _s, k, _r in [refused] + made_up], MARKER + MORE * (n - 1))
demand = g.demand(chain.faucet(spk, 1_000_000), purse, cs, spk, round(d * RATE))
assert chain.submit(demand).ok
assert all(why_it_does_not_count(x, sig, demand) is None for x, sig, _k, _r in made_up), "every check the poster can make passes"
fee_pay, fee_answer = round(payment(1) * RATE), round(pointer * RATE)
pay = pay_plain([(refused[0].pay_spk(), 20_000)], chain.faucet(kspk, 1_000_000), keeper, kcs, kspk)
assert chain.submit(pay).ok
answer = g.answer(demand, evidence_one_payment(pay.txid), kspk, fee_answer)
assert chain.submit(answer).ok and GroupWatcher(chain).verdict(*refused[:2], demand)[0] == PAID_EARLIER
print(f"   one refused user, and {len(made_up)} notes the keeper signed to keys of its own. Every one passes every check a poster can make. The poster pays "
      f"{round(d * RATE) + g.marker:,} sats where one person's demand costs {demand_1 * RATE + MARKER:,.0f}. The keeper answers for one note and is left with {answer.vout[0].value - fee_pay:+,}")

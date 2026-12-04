"""a07: pay_guard (rule K6) approves payments the note never asked for.

SPEC K6: "Before paying any invoice, its payment hash must belong to exactly
one live note that asked for that payment." keeper.pay_guard checks only that
the hash is one of the note's settle hashes (release OR payout) and that the
note is PAYING. It does not check which of the two the note asked for, it
takes no amount, and it changes no state.

Case A: a pay note is PAYING for its payout (Bob's invoice). The user submits
her own invoice locked to the note's release hash. pay_guard approves it.
Both invoices settle; the keeper pays the note twice.
Case B: a withdrawal note is PAYING for its release. pay_guard has no way to
refuse an invoice for 50 times the note's amount.
Books only; the "Lightning" here is the attacker's accounting of what settles.
"""
from world import WINDOW, MARKER_MIN
from btc import Key, sha256
from keeper import Keeper, DEAD, Refused

K = Keeper(Key("a07-keeper"), WINDOW, MARKER_MIN)
u = Key("a07-user")
r_old, r_pay, p_bob = sha256(b"a07 old"), sha256(b"a07 pay release"), sha256(b"a07 bob preimage")
took_in = paid_out = 0

P, _ = K.new_deposit(u.pub, 100_000, sha256(r_old), "deposit")
K.deposit_collected(P.hash())
took_in += P.amount
[(C, _)] = K.reissue(P.hash(), [{"user": u.pub, "amount": 100_000, "release": sha256(r_pay), "payout": sha256(p_bob)}])
K.learn(r_old)

# Case A
h_bob = K.begin_payment(C.hash())           # the note asked for Bob's invoice
assert K.pay_guard(h_bob) == C.hash()
print("pay_guard(Bob's payment hash) -> approved (expected)")
try:
    owner = K.pay_guard(C.release)            # an invoice the note never asked for
    print(f"pay_guard(the note's RELEASE hash) -> approved for the same note {owner.hex()[:12]}...")
except Refused as e:
    owner = None
    print(f"pay_guard(release) refused: {e}")
# Both settle: the user's node opens r_pay, Bob's opens p_bob.
paid_out += C.amount; K.learn(r_pay)
paid_out += C.amount; K.learn(p_bob)
print(f"both payments settle: took in {took_in}, paid out {paid_out}; note is {K.recs[C.hash()].state}")
assert owner == C.hash() and paid_out == 2 * took_in

# Case B
K2 = Keeper(Key("a07-keeper-2"), WINDOW, MARKER_MIN)
N, _ = K2.new_deposit(u.pub, 100_000, sha256(b"a07 n"), "n")
K2.deposit_collected(N.hash())
h = K2.begin_withdrawal(N.hash())
import inspect
print(f"pay_guard's whole interface: pay_guard{inspect.signature(K2.pay_guard)}  (no amount)")
K2.pay_guard(h); K2.pay_guard(h)
print("pay_guard approves the same hash twice in a row; it records nothing")
print("RESULT: a keeper whose software trusts pay_guard as K6 pays one note twice (case A).")

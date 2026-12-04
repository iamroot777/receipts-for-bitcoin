"""a11: a cheating keeper can keep every default out of the default proof.

The proof checker has block headers only, so judge_spend runs with
lookup_output=None and a pointer answer reads as NEEDS THE CHAIN. The proof
checker then says "this is not a default". The pointer can name a transaction
that does not exist. A watcher with the whole chain calls it BAD ANSWER; the
2.4 kB proof that README and SPEC 14 offer cannot, and no file of that shape
can, because it would have to prove that a txid is absent from the chain.
"""
import os

from world import Wallet, deposit, post_demand, WINDOW, MARKER_MIN
from btc import Key, sha256
from chain import Chain
from keeper import Keeper
from receipts import BAD_ANSWER, answer_with_ref
from watcher import Watcher
from proof import build_default_proof, verify_default_proof

chain = Chain()
kkey = Key("a11-keeper")
K = Keeper(kkey, WINDOW, MARKER_MIN)
kw = Wallet(chain, kkey, 2)
aw = Wallet(chain, Key("a11-alice-coins"), 4)
u = Key("a11-alice/1")
n, sig, k = deposit(chain, K, kkey, kw, aw, u.pub, 100_000, sha256(b"a11 release"), "owed")
marker, d = post_demand(chain, aw, n, k)
made_up = sha256(b"no such transaction").hex()
ans = answer_with_ref(n, kkey, marker, made_up, 0, kw.spk)
print(f"keeper answers with a pointer to a txid that does not exist: {chain.submit(ans)}")
row = [x for x in Watcher(chain, {d.txid: (n, sig)}).scan() if x["demand_txid"] == d.txid][0]
print(f"watcher with the whole chain: {row['outcome']}: {row['detail']}")
ok, why = verify_default_proof(build_default_proof(chain, n, sig, d.txid), chain.merkle_root)
print(f"default proof: {ok}: {why}")
assert row["outcome"] == BAD_ANSWER and not ok
print("RESULT: the keeper paid nothing, answered nothing real, and no default proof exists.")

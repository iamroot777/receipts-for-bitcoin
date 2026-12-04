"""11_what_a_file_can_show.py: "It changes nothing in the judge, in a note, in the default proof or in the wallet."

No line of proof.py changes. What changes is what an honest keeper's answer looks like to somebody who holds block
headers and no chain (SPEC section 14). Today a demand that forced a payment is answered by a transaction that pays
the note itself: the file alone shows it is no default. Under the proposal the same demand is answered by a pointer,
and a pointer cannot be followed without the chain (SPEC 12.13): the honest answer and a pointer at nothing read
the same.

Also printed: the sizes of the transactions a forced payment takes, today and under the proposal.
"""
from payout import *
from proof import build_default_proof, verify_default_proof

for name, make in (("today's software", World), ("the proposal", World2)):
    W = make(window=20)
    n, sig, key, s, k = W.live_note()
    d = W.demand(n, sig, k)
    W.tick()
    W.blocks(5)
    a, answer = answer_of(W, d)
    file = build_default_proof(W.chain, n, sig, d.txid)
    with_headers = verify_default_proof(file, W.chain.merkle_root, keeper=W.keeper_key.pub)
    with_chain = verify_default_proof(file, W.chain.merkle_root, keeper=W.keeper_key.pub,
                                      lookup_output=Watcher(W.chain, W.bulletin).output_at)
    sizes = [answer.vsize]
    if make is World2:
        sizes = [W.D.payment[n.hash()].vsize, answer.vsize]
    print(f"{name}: the watcher says {W.verdict(d)}; transactions of the keeper's: {sizes} vbytes, {sum(sizes)} in all")
    print(f"    a checker with headers only: {with_headers[1]}")
    print(f"    a checker with the chain:    {with_chain[1]}")
    W.close()

"""The judge reads the branch by w[1] == b"" . Script (IF) treats any falsy value as the user branch.
User's take-back with witness item 0x00 or 0x80: how does the judge read it? Does the chain accept it?"""
from _common import *
R = sha256(b"R6")[:32]
for flag in (b"\x00", b"\x80", b"\x01"):
    e = Env(); user = Key("alice")
    n, sig, k = e.deposit(user, 100_000, sha256(R))
    d = e.demand(n, sig, k); e.chain.mine(WINDOW)
    take = build_default(n, user, (d.txid, 0, MARKER_MIN), p2wsh(single_key_script(user.pub)))
    take.vout.append(evidence_secret(R))   # the user's own release secret, as 'evidence'
    take.vin[0].witness = [sign_input(user, take, 0, marker_script(n), MARKER_MIN), flag, marker_script(n)]
    r = e.chain.submit(take)
    print("flag", flag.hex(), "| chain:", r, "| judge:", e.verdict(d)["outcome"] if r.ok else "-")

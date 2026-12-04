"""Unexpected arguments to the books. Each line says whether the books refused."""
from _common import *
def fresh():
    e = Env(); a = Key("alice"); RA = sha256(b"ra")[:32]
    A, s, k = e.deposit(a, 100_000, sha256(RA)); return e, a, A, RA
def tryit(name, f):
    e, a, A, RA = fresh()
    try: f(e, a, A, RA); print(f"{name:52} ACCEPTED")
    except Refused as x: print(f"{name:52} refused")
    except Exception as x: print(f"{name:52} EXC {type(x).__name__}")
u = lambda a, amt, rel, po=None: {"user": a.pub, "amount": amt, "release": rel, "payout": po}
tryit("child release == parent release", lambda e,a,A,RA: e.K.reissue(A.hash(), [u(a,50_000,A.release)]))
tryit("child payout == parent release", lambda e,a,A,RA: e.K.reissue(A.hash(), [u(a,50_000,sha256(b"x"),A.release)]))
tryit("child payout == deposit activate", lambda e,a,A,RA: e.K.reissue(A.hash(), [u(a,50_000,sha256(b"x"),A.activate)]))
tryit("negative amount + big amount (sum <= parent)", lambda e,a,A,RA: e.K.reissue(A.hash(), [u(a,-5_000_000,sha256(b"x")),u(a,5_099_000,sha256(b"y"))]))
tryit("sum 100001", lambda e,a,A,RA: e.K.reissue(A.hash(), [u(a,50_000,sha256(b"x")),u(a,50_001,sha256(b"y"))]))
tryit("reissue twice", lambda e,a,A,RA: (e.K.reissue(A.hash(), [u(a,50_000,sha256(b"x"))]), e.K.reissue(A.hash(), [u(a,50_000,sha256(b"y"))])))
tryit("reissue after learn(release)", lambda e,a,A,RA: (e.K.learn(RA), e.K.reissue(A.hash(), [u(a,50_000,sha256(b"x"))])))
tryit("withdraw after reissue", lambda e,a,A,RA: (e.K.reissue(A.hash(), [u(a,50_000,sha256(b"x"))]), e.K.begin_withdrawal(A.hash())))
tryit("deposit with a used hash (the activate of another note)", lambda e,a,A,RA: e.K.new_deposit(a.pub, 5000, A.activate))
tryit("pay_guard on a hash nobody asked for", lambda e,a,A,RA: e.K.pay_guard(sha256(b"zz")))
tryit("on-chain payout of a note whose secret is known", lambda e,a,A,RA: (e.K.learn(RA), e.K.begin_on_chain_payout(A.hash())))
tryit("float amount in a spec", lambda e,a,A,RA: e.K.reissue(A.hash(), [u(a,2000.5,sha256(b"x"))]))
e, a, A, RA = fresh()
(c, sg), = e.K.reissue(A.hash(), [u(a, 2000.5, sha256(b"x"))])
try: Note.decode(c.encode()); print("float note decodes")
except Exception as x: print("float-amount note is signed by the keeper but Note.decode refuses it:", x)

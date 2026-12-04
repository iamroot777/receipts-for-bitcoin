"""An operator raises `min_note` for the notes signed from now on. The books' audit then calls every older, smaller note a contradiction, for good."""
from common import *

W = World()
n, sig, key, s, k = W.live_note(1_000)
assert W.K.audit() == []
W.K.min_note = 5_000
print(" ", W.K.audit())
W.D.tell(s)
print("  after the note has ended:", W.K.audit())
assert W.K.audit()
W.close()

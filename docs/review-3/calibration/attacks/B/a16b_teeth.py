"""a16b: does a16's abandon move have teeth? Break on_chain_payout_abandoned and see if it notices."""
import contextlib, io, random, runpy, sys
from world import WINDOW  # noqa: F401
import keeper
from keeper import LIVE, ON_CHAIN

def broken(self, note_hash):  # forgets the note was reissued: state goes back to LIVE, not REISSUED
    rec = self.recs[note_hash]
    if rec.state == ON_CHAIN:
        rec.payout_at = None
        rec.state = LIVE
        for s in list(self.secrets.values()):
            self.learn(s)

keeper.Keeper.on_chain_payout_abandoned = broken
try:
    with contextlib.redirect_stdout(io.StringIO()):
        runpy.run_path("a16_fuzz_with_abandon.py", run_name="__main__")
    print("MISSED: the broken abandon was not noticed")
except AssertionError as e:
    print(f"caught the broken abandon: {e}")

"""watcher.py: reads the chain and says what happened to every demand.

A watcher trusts nobody's word. Its inputs are the chain and the notes that
demanders publish. Anyone can run one, and two honest watchers reading the
same chain reach the same verdicts.

It keeps no list of "good" and "bad" keepers. It reports facts per demand.
"""
from typing import Dict, List, Optional, Tuple

from btc import p2wsh
from receipts import (BAD_ANSWER, DEFAULT, INVALID, OPEN, OVERDUE, UNKNOWN, Note, check_demand, judge_spend,
                      marker_script, note_is_signed, note_problem, parse_tag)


class Watcher:
    def __init__(self, chain, bulletin: Dict[str, Tuple[Note, bytes]], chain_id: str = "regtest"):
        self.chain = chain
        # demand txid -> (note, keeper's signature), as published by the demander. Anybody can publish, so
        # an entry may also be a list of such pairs: the watcher picks the note the marker itself names.
        self.bulletin = bulletin
        self.chain_id = chain_id  # which chain this watcher is reading

    @staticmethod
    def _named_by_marker(filed, demand_tx):
        """Of the (note, signature) pairs filed under a demand, the one to judge by. None if nothing was filed.

        First choice: the note the marker commits to, with a signature that holds.
        Then: that note with any signature, then the first pair, so the verdict can say what is wrong.
        """
        pairs = filed if isinstance(filed, list) else [filed]
        named = [(n, sig) for n, sig in pairs
                 if note_problem(n) is None and p2wsh(marker_script(n)) == demand_tx.vout[0].spk]
        signed = [(n, sig) for n, sig in named if note_is_signed(n, sig)]
        return (signed or named or pairs or [None])[0]

    def output_at(self, txid: str, vout: int, max_height: int) -> Optional[Tuple[int, bytes]]:
        """(value, script) of an output confirmed no later than `max_height`, or None."""
        got = self.chain.get_tx(txid)
        if got is None:
            return None
        tx, h = got
        if h > max_height or vout >= len(tx.vout):
            return None
        return tx.vout[vout].value, tx.vout[vout].spk

    def _lookup(self, at_height: int):
        """Follow a keeper's pointer to an older output, but never to one from the future."""
        return lambda txid, vout: self.output_at(txid, vout, at_height)

    def judge(self, demand_tx, height: int) -> Optional[dict]:
        """The verdict on one transaction, or None if it is not a demand at all."""
        if len(demand_tx.vout) < 2:
            return None
        if parse_tag(demand_tx.vout[1].spk) is None:
            return None
        row = {"note": "?", "note_hash": None, "demand_txid": demand_tx.txid, "demand_height": height,
               "answer_txid": None, "answer_height": None}
        filed = self.bulletin.get(demand_tx.txid)
        pub = None if filed is None else self._named_by_marker(filed, demand_tx)
        if pub is None:
            row.update(outcome=UNKNOWN, detail="nobody published a note for this demand, so it cannot be judged")
            return row
        n, sig = pub
        if note_problem(n) is None:  # what a malformed note calls itself is not for a report anyone reads
            row["note"], row["note_hash"] = n.label, n.hash().hex()
        bad = check_demand(n, sig, demand_tx, self.chain_id)
        if bad:
            row.update(outcome=INVALID, detail=bad)
            return row
        sp = self.chain.spender(demand_tx.txid, 0)
        if sp is None:
            first_default_block = height + n.window
            left = first_default_block - (self.chain.height + 1)
            if left > 0:
                row.update(outcome=OPEN, detail=f"keeper has {left} more block(s) to answer")
            else:
                row.update(outcome=OVERDUE, detail="the window has passed with no answer; the user can take the marker back")
        else:
            stx, idx, sh = sp
            outcome, detail = judge_spend(n, stx, idx, self._lookup(sh))
            row.update(outcome=outcome, detail=detail, answer_txid=stx.txid, answer_height=sh)
        if row["outcome"] in (DEFAULT, BAD_ANSWER, OVERDUE):
            # A default means "did not answer". Say so plainly if the chain shows the money did move.
            cutoff = row["answer_height"] if row["answer_height"] is not None else self.chain.height
            paid = [p for p in self.chain.outputs_to(n.pay_spk()) if p[2] >= n.amount]
            before = [p for p in paid if p[3] <= cutoff]
            after = [p for p in paid if p[3] > cutoff]
            if before:
                row["detail"] += (f". Note: {before[0][2]} sats had already been paid to this note's address in block"
                                  f" {before[0][3]}, so the keeper failed to say so, not to pay")
            elif after:
                row["detail"] += f". The note was paid later, in block {after[0][3]}"
        return row

    def scan(self, start: int = 0) -> List[dict]:
        """Every demand in the blocks from height `start` on, judged."""
        out = []
        for h, block in self.chain.blocks_from(start):
            for tx in block:
                row = self.judge(tx, h)
                if row is not None:
                    out.append(row)
        return out

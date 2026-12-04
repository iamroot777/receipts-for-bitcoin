"""Shared by the attack scripts. Imports the project's own test world (driver_tests.World) without running its tests.

Run any script here with:  cd DIR/attacks && PYTHONDONTWRITEBYTECODE=1 python3 NAME.py
Nothing in proto/ is changed.
"""
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "proto"))
_argv, sys.argv = sys.argv, [sys.argv[0], "--attacks", "0", "0"]  # with this, importing driver_tests runs no test
import driver_tests  # noqa: E402
sys.argv = _argv

from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256, sign_input, single_key_script  # noqa: E402,F401
from driver import Coins, Driver, consent_message, invoice_details, request_message, spec_details  # noqa: E402,F401
from driver_tests import World, raises, signed  # noqa: E402,F401
from keeper import DEAD, DORMANT, LIVE, ON_CHAIN, PAYING, REISSUED, Keeper, Refused  # noqa: E402,F401
from lightning import FAILED, IN_FLIGHT, SUCCEEDED, Invoice, Lightning, LightningError  # noqa: E402,F401
from receipts import (BAD_ANSWER, DEFAULT, FEE, OPEN, OVERDUE, PAID, PAID_EARLIER, SETTLED, VOID, build_default,  # noqa: E402,F401
                      build_demand, pay_note, pay_plain, spend_payout)
from watcher import Watcher  # noqa: E402,F401


def payments_of(W, n):
    """Every transaction in the chain that spends a coin of the keeper's and pays this note's address."""
    out = []
    for txid, vout, value, height in W.chain.outputs_to(n.pay_spk()):
        tx = W.chain.get_tx(txid)[0]
        own = any((g := W.chain.get_tx(i.txid)) is not None and g[0].vout[i.vout].spk == W.D.coins.spk for i in tx.vin)
        out.append((txid[:12], vout, value, height, "by the keeper" if own else "by somebody else"))
    return out

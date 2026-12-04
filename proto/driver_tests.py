"""driver_tests.py: the keeper's software against users, payees and time.

    python3 driver_tests.py                     on the chain model (chain.py)
    python3 driver_tests.py --node              the same tests on Bitcoin Core, regtest (node_chain.py; node.sh has to run)
    python3 driver_tests.py --attacks 1000 7    nothing but random attacks, so many of each of three kinds, from this seed.
                                                With --node, on Bitcoin Core. About a second each there

tests.py attacks the keeper's books. Here the books sit behind the keeper's driver (driver.py), with a
Lightning node (lightning.py, a stand-in) on one side and a chain on the other. The question is the
one the whole design rests on, asked with a clock running: can a user, a payee or a stranger leave an
honest keeper with nothing to show in time, or make it pay twice?

On a node the test is the only miner. What users and miners do goes straight into blocks, by Bitcoin's
own rules. What the keeper's software hands over goes through its node's relay rules and mempool, and a
reorg is made by the node itself (`invalidateblock`). Fewer random attacks are run there.

The judge here is the watcher. An honest keeper that is awake at every block must never get a
verdict of DEFAULT.
"""
import random
import sys

from btc import Key, Tx, TxIn, TxOut, p2wsh, sha256, sign_input, single_key_script
from chain import Chain
from driver import Coins, Driver, consent_message, invoice_details, request_message, spec_details
from keeper import DEAD, DORMANT, LIVE, ON_CHAIN, PAYING, REISSUED, Keeper, Refused
from lightning import FAILED, IN_FLIGHT, SUCCEEDED, Lightning, LightningError
from proof import build_default_proof, verify_default_proof
from receipts import (BAD_ANSWER, DEFAULT, OPEN, OVERDUE, PAID, PAID_EARLIER, SETTLED, VOID, build_default, build_demand,
                      invoice_text, pay_note, pay_plain, spend_payout)
from watcher import Watcher

PASSED = []
GOOD = (PAID, PAID_EARLIER, SETTLED, VOID)  # the verdicts that clear a keeper
NODE = None  # with --node: one Bitcoin Core node for the whole run (node_chain.MinerChain). Without: a chain model for each World
if "--node" in sys.argv:
    from node_chain import MinerChain
    NODE = MinerChain.from_env()


ATTACKS = tuple(int(a) for a in sys.argv[sys.argv.index("--attacks") + 1:][:2]) if "--attacks" in sys.argv else None


def test(fn):
    if ATTACKS:
        return fn  # only the random attacks at the end are run
    fn()
    PASSED.append(fn.__name__)
    print(f"  ok  {fn.__name__}")
    return fn


def test_of_the_model(fn):
    """A test of chain.py itself. On a node there is nothing for it to test."""
    if NODE is None or ATTACKS:
        return test(fn)
    print(f"  --  {fn.__name__}: about the chain model, not run on a node")
    return fn


def raises(exc, fn):
    """The message of the exception that `fn` must raise. Anything else it does fails the test."""
    try:
        fn()
    except exc as e:
        return str(e)
    except Exception as e:
        raise AssertionError(f"expected {exc.__name__}, got {type(e).__name__}: {e}") from e
    raise AssertionError("expected " + exc.__name__)


def granted(fn):
    """What `fn` returns. If the keeper refuses it, the test fails and says why."""
    try:
        return fn()
    except Refused as why:
        raise AssertionError(f"refused: {why}") from None


WORLDS = [0]  # how many worlds there were, for names of their own on a node's one chain


class World:
    """One keeper with its driver, a chain, a Lightning stand-in, and whoever else turns up."""

    def __init__(self, window=30, answer_margin=3, settle_margin=0, tag="w", marker_min=1500, coin=1_000_000, coins=8,
                 reorg_depth=3):
        self.chain = NODE or Chain()
        self.tag = tag
        if NODE:
            WORLDS[0] += 1
            self.tag = f"{tag}-{WORLDS[0]}-{NODE.run}"  # one chain for every world of the run, and for the runs before
        self.born = self.chain.height
        self.net = Lightning(lambda: self.chain.height)
        self.keeper_key = Key(self.tag + "-keeper")
        self.K = Keeper(self.keeper_key, window, marker_min)
        ks = single_key_script(self.keeper_key.pub)
        coins = Coins(self.keeper_key, [self.chain.faucet(p2wsh(ks), coin) for _ in range(coins)])
        self.chain.mine(window)  # the keeper's coins are old: buried deeper than any reorg it is built for (rule D9)
        self.D = Driver(self.K, self.net.node("keeper"), self.chain.keepers_node(), coins, answer_margin, settle_margin, reorg_depth)
        self.purse = Key(self.tag + "-purse")  # plain coins for whoever posts a demand
        self.purse_script = single_key_script(self.purse.pub)
        self.bulletin = {}  # demand txid -> (note, keeper's signature), as demanders publish them
        self.n = 0

    def close(self):
        """Stop the script checker this world started. A node goes on."""
        if NODE is None:
            self.chain.engine.p.stdin.close()
            self.chain.engine.p.wait(timeout=10)

    def look(self, request=None):
        """The keeper's software looks once. What it hands to the chain in one look goes into one block, as a node
        takes what it is handed between two blocks (chain.py, and node_tests.py section 10). `request`: something a
        user asks for after the last block and before this look. What it makes the keeper pay is in the same block."""
        with self.chain.look():
            if request is not None:
                request()
            self.D.step()

    def tick(self):
        """The keeper is awake: after anything that happens, its node and its driver look again."""
        seen = None
        while seen != self.chain.height:
            seen = self.chain.height
            self.net.on_block()
            self.look()

    def blocks(self, n=1):
        for _ in range(n):
            self.chain.mine(1)
            self.tick()

    def user(self, name):
        self.n += 1
        return Key(f"{self.tag}-{name}-{self.n}")

    def live_note(self, amount=50_000, own_software=False):
        """A deposit paid for over Lightning. Returns (note, signature, user key, release secret, activation secret)."""
        key = self.user("user")
        s = sha256(b"release" + key.pub)
        n, sig, inv = self.D.deposit(key.pub, amount, sha256(s), f"note-{self.n}")
        p = self.net.node(f"wallet-{self.n}", own_software).pay(inv)
        assert p.state == SUCCEEDED and sha256(p.secret) == n.activate, p
        self.tick()
        assert self.K.recs[n.hash()].state == LIVE
        return n, sig, key, s, p.secret

    def give_the_keeper(self, sats, coins=1):
        """New coins for the keeper, from somebody else. It will not pay with them until they are buried (rule D9)."""
        ks = single_key_script(self.keeper_key.pub)
        for _ in range(coins):
            self.D.coins.add(self.chain.faucet(p2wsh(ks), sats))

    def demand(self, n, sig, tag_secret, marker_value=None, coin=None):
        """Post a demand on the chain and publish the note. Returns the demand transaction.

        `coin` is a coin the poster already holds. Without one, a new coin is made for the demand.
        """
        coin = coin or self.chain.faucet(p2wsh(self.purse_script), 100_000)
        tx = build_demand(n, tag_secret, coin, self.purse, self.purse_script, p2wsh(self.purse_script),
                          marker_value=marker_value)
        assert self.chain.submit(tx).ok, "a demand was not accepted by the chain"
        self.bulletin[tx.txid] = (n, sig)
        return tx

    def take_back(self, n, user_key, demand_tx):
        """The user tries to take its marker back. True if the chain lets it: that is a default. A small marker pays a
        small fee: no node need pass it on for a miner to take it."""
        import receipts
        usual, receipts.FEE = receipts.FEE, min(receipts.FEE, demand_tx.vout[0].value // 2)
        try:
            return self.chain.submit(build_default(n, user_key, (demand_tx.txid, 0, demand_tx.vout[0].value),
                                                   p2wsh(self.purse_script))).ok
        finally:
            receipts.FEE = usual

    def verdict(self, demand_tx):
        rows = [r for r in Watcher(self.chain, self.bulletin).scan(self.born) if r["demand_txid"] == demand_tx.txid]
        assert len(rows) == 1, rows
        return rows[0]["outcome"]

    def paid_to(self, n):
        """Sats that the chain holds at this note's address, whoever sent them."""
        return sum(value for _txid, _vout, value, _height in self.chain.outputs_to(n.pay_spk()))

    def buried_in_time(self, n, demand_tx):
        """True if the keeper's answer to this demand is buried, as deep as the deepest reorg the keeper is built
        for, before the user's take-back is valid: then no such reorg can put the take-back in its place."""
        return self.chain.spender(demand_tx.txid, 0)[2] + self.D.reorg_depth < self.chain.get_tx(demand_tx.txid)[1] + n.window

    def last_reorg(self, n, user_key, demand_tx):
        """The reorg of hole 29, at the last moment: the block before the user's take-back is valid. As many blocks
        go as the keeper is built for, and one more comes in. The new blocks leave the keeper's answer out, if the
        reorg reached it, and the last of them holds the take-back. True if the take-back went in."""
        valid_at, R = self.chain.get_tx(demand_tx.txid)[1] + n.window, self.D.reorg_depth
        while self.chain.height < valid_at - 1:
            self.blocks(1)
        self.chain.rewind(valid_at - 1 - R)
        self.chain.mine(R)
        took = self.take_back(n, user_key, demand_tx)
        if not took:
            self.chain.mine(1)
        self.tick()
        return took

    def answered(self, demand_tx, within=None):
        """Let blocks pass until this demand has an answer, and return the verdict. The keeper's software pays
        a note with a transaction of its own and points at it once it is buried (rules D7 and K7), so an answer
        that needs a payment comes some blocks after the payment. Fails if it takes longer than `within` blocks,
        which is the depth of the deepest reorg the keeper is built for and two more unless said otherwise."""
        within = self.D.reorg_depth + 2 if within is None else within
        for _ in range(within):
            if self.chain.spender(demand_tx.txid, 0) is not None:
                break
            self.blocks(1)
        assert self.chain.spender(demand_tx.txid, 0) is not None, f"no answer within {within} blocks"
        return self.verdict(demand_tx)


def signed(key, verb, note, details):
    return key.sign_msg(request_message(verb, note.hash(), details))


# ------------------------------------------------------------------ the rules of the driver


@test_of_the_model
def a_block_held_open_takes_what_is_handed_over_together():
    """The chain model (chain.py), not the keeper. See docs/BLOCKS.md.

    A node takes what it is handed between two blocks into one block. The model did not: every
    transaction it accepted got a block of its own, and much of what readers found about time was
    that habit and not the keeper's software. A test can now hold a block open. What is accepted
    meanwhile goes into that block, each transaction checked after those before it. A wait counted
    in blocks is not over inside it. And no more transactions may hang together in it than a node
    takes when they are in no block yet (node_tests.py, section 10).
    """
    W = World()
    R = W.D.reorg_depth
    spk = p2wsh(W.purse_script)

    def move(coin, more=()):  # 1,000 sats to the same script, and the change as output 1
        return pay_plain([(spk, 1_000)], coin, W.purse, W.purse_script, spk, more=more)

    a, b = W.chain.faucet(spk, 100_000), W.chain.faucet(spk, 100_000)
    before = W.chain.height
    with W.chain.block():
        one, two = move(a), move(b)
        child = move((one.txid, 1, one.vout[1].value))
        assert W.chain.submit(one).ok and W.chain.submit(two).ok and W.chain.submit(child).ok
        assert not W.chain.submit(move(a)).ok, "a coin is spent once, in an open block as in any other"
        assert W.chain.height == before, "an open block is not a block yet"
        assert W.chain.get_tx(child.txid)[1] == W.chain.spender(a[0], a[1])[2] == before + 1, "found at the height it will have"
    assert W.chain.height == before + 1 and [tx.txid for tx in W.chain.blocks[before + 1]] == [one.txid, two.txid, child.txid]
    with W.chain.block():
        pass
    assert W.chain.height == before + 1, "an open block with nothing in it is no block"
    # A reorg takes the block away, and one block can take its transactions back.
    dropped = W.chain.rewind(before)
    assert [tx.txid for tx in dropped] == [one.txid, two.txid, child.txid] and W.chain.get_tx(one.txid) is None
    with W.chain.block():
        assert all(W.chain.submit(tx).ok for tx in dropped)
    assert W.chain.get_tx(child.txid)[1] == before + 1
    # A wait counted in blocks is not over inside the block: the user cannot move a payment in the block that holds it.
    n, sig, key, s, k = W.live_note()
    coin = W.chain.faucet(p2wsh(single_key_script(W.keeper_key.pub)), 200_000)
    with W.chain.block():
        pay = pay_note(n, coin, W.keeper_key, single_key_script(W.keeper_key.pub), p2wsh(single_key_script(W.keeper_key.pub)))
        assert W.chain.submit(pay).ok
        taken = spend_payout(n, key, (pay.txid, 0, n.amount), spk)
        assert "too early" in str(W.chain.submit(taken))
    assert W.chain.submit(taken).ok, "one block later it can"
    # What the keeper's software hands over goes through a node of its own, with a node's relay rules. No more than 64
    # of its transactions may hang together while they are in no block. One that hangs on nothing still goes in.
    coin, other = W.chain.faucet(spk, 1_000_000), W.chain.faucet(spk, 100_000)
    with W.chain.block():
        took = 0
        for _ in range(70):
            tx = move(coin)
            res = W.D.chain.submit(tx)
            if not res.ok:
                break
            took, coin = took + 1, (tx.txid, 1, tx.vout[1].value)
        assert took == 64 and "too-large-cluster" in str(res), (took, str(res))
        assert W.D.chain.submit(move(other)).ok, "what hangs on nothing still goes in"
    assert W.D.chain.submit(tx).ok, "and the one that was refused goes into the next block"
    # Two rows count as one when a transaction joins them.
    tips = [W.chain.faucet(spk, 100_000), W.chain.faucet(spk, 100_000)]
    with W.chain.block():
        for i in (0, 1):
            for _ in range(32):
                tx = move(tips[i])
                assert W.D.chain.submit(tx).ok
                tips[i] = (tx.txid, 1, tx.vout[1].value)
        assert "too-large-cluster" in str(W.D.chain.submit(move(tips[0], more=(tips[1],)))), "32 and 32 and one more"
    # Its node takes no transaction that pays too little for its size, and none with an output that is dust. A miner
    # may put either into a block.
    coin = W.chain.faucet(spk, 100_000)
    sign = single_key_script(W.purse.pub)

    def spend(outs):
        tx = Tx(vin=[TxIn(coin[0], coin[1])], vout=[TxOut(v, spk) for v in outs])
        tx.vin[0].witness = [sign_input(W.purse, tx, 0, sign, coin[2]), sign]
        return tx

    size = spend([100_000]).vsize
    for outs, why in (([100_000 - size // 10], "min relay fee not met"), ([329, 99_000], "dust")):
        assert why in str(W.D.chain.submit(spend(outs))), why
    before = W.chain.height
    assert W.D.chain.submit(spend([100_000 - size // 10 - 1])).ok, "a tenth of a sat for each vbyte is enough"
    for outs in ([100_000], [329, 99_000]):
        W.chain.rewind(before)
        assert W.chain.submit(spend(outs)).ok, "a miner puts it into a block"
    # And none that is too large, alone or together with what it hangs on that is in no block yet.
    coin = W.chain.faucet(spk, 10_000_000)
    large = spend([1_000] * 2_300 + [7_000_000])
    assert 98_000 < large.vsize < 100_000 and "tx-size" in str(W.D.chain.submit(spend([1_000] * 2_400 + [7_000_000])))
    with W.chain.block():
        assert W.D.chain.submit(large).ok
        coin = (large.txid, 2_300, 7_000_000)
        after_it = spend([1_000] * 100 + [6_800_000])
        assert "too-large-cluster" in str(W.D.chain.submit(after_it)), (large.vsize, after_it.vsize)
    assert W.D.chain.submit(after_it).ok, "in the next block it can"
    assert R == 3
    W.close()


@test
def a_deposit_wakes_only_when_the_node_was_paid():
    """Rule D1. The invoice states the note's amount, so the keeper's node refuses anything less (BOLT 4)."""
    W = World()
    key = W.user("user")
    n, sig, inv = W.D.deposit(key.pub, 50_000, sha256(b"r" * 32), "deposit")
    assert inv.amount == n.amount and inv.payment_hash == n.activate and inv.description == invoice_text(n)
    wallet = W.net.node("wallet")
    for too_little in (1, 49_999):
        assert wallet.pay(inv, amount=too_little).state == FAILED
        W.tick()
        assert W.K.recs[n.hash()].state == DORMANT, "a payment that failed wakes nothing"
    assert W.D.activation_secret(n.hash()) is None, "and the keeper has opened nothing"
    paid = wallet.pay(inv)
    assert paid.state == SUCCEEDED and sha256(paid.secret) == n.activate, "the payer holds the secret that wakes the note"
    W.tick()
    assert W.K.recs[n.hash()].state == LIVE and W.D.activation_secret(n.hash()) == paid.secret and W.K.audit() == []
    assert wallet.pay(inv).state == FAILED, "the same invoice is not paid twice"


@test
def the_keeper_pays_only_the_invoice_the_note_names():
    """Rule D2. A user asks to withdraw a note and hands over an invoice for some other hash.

    The keeper would pay, and learn a secret that ends nothing. A later demand on the note would
    then have to be paid a second time.
    """
    W = World()
    n, sig, key, s, k = W.live_note()
    wallet = W.net.node("u-wallet")
    other = wallet.invoice(n.amount, secret=sha256(b"some other secret"))
    assert "D2" in raises(Refused, lambda: W.D.withdraw(n.hash(), other, signed(key, "withdraw", n, invoice_details(other))))
    assert W.K.recs[n.hash()].state == LIVE and wallet.settled == {}, "nothing was sent, and the note is still owed"
    right = wallet.invoice(n.amount, secret=s)
    W.D.withdraw(n.hash(), right, signed(key, "withdraw", n, invoice_details(right)))
    assert wallet.settled == {n.release: n.amount} and W.K.recs[n.hash()].state == DEAD and W.K.secrets[n.release] == s
    d = W.demand(n, sig, k)  # paid, and the user demands anyway
    W.tick()
    assert W.verdict(d) == SETTLED


@test
def the_keeper_pays_exactly_the_note():
    """Rule D3. The invoice asks for more than the note, or for less, or states no amount at all."""
    W = World()
    n, sig, key, s, k = W.live_note(amount=50_000)
    wallet = W.net.node("u-wallet", own_software=True)  # this user would take whatever arrives
    for wrong in (100_000, 49_999, 1):
        inv = wallet.invoice(wrong, payment_hash=sha256(b"x%d" % wrong))
        inv.payment_hash = n.release  # it names the note's hash and the wrong amount
        assert "D3" in raises(Refused, lambda: W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv))))
        assert W.K.recs[n.hash()].state == LIVE
    open_amount = W.net.node("u-wallet-2").invoice(None, secret=s)
    W.D.withdraw(n.hash(), open_amount, signed(key, "withdraw", n, invoice_details(open_amount)))
    assert W.net.node("u-wallet-2").settled == {n.release: 50_000}, "an invoice with no amount is paid the note's amount"
    assert W.K.recs[n.hash()].state == DEAD


@test
def a_payment_is_over_only_when_the_node_says_so():
    """Rule D4. A payee that runs its own software holds the payment and decides later."""
    for decides in ("takes it", "refuses it"):
        W = World()
        n, sig, key, s, k = W.live_note()
        payee = W.net.node("payee", own_software=True)
        secret = sha256(b"the payee's secret")
        inv = payee.invoice(20_000, payment_hash=sha256(secret), final_wait=6)
        (pay_note_, pay_sig), (change, _) = W.D.reissue(n.hash(), specs := [
            {"user": key.pub, "amount": 20_000, "release": sha256(b"pr" * 16), "payout": inv.payment_hash},
            {"user": key.pub, "amount": 30_000, "release": sha256(b"cr" * 16)}], signed(key, "reissue", n, spec_details(specs)))
        W.D.tell(s)  # the user opens the old note's secret: the old note ends, the new ones wake
        assert W.K.recs[pay_note_.hash()].state == LIVE
        W.D.pay(pay_note_.hash(), inv, signed(key, "pay", pay_note_, invoice_details(inv)))
        W.blocks(2)
        assert W.K.recs[pay_note_.hash()].state == PAYING, "held by the payee: neither paid nor failed"
        d = W.demand(pay_note_, pay_sig, s)  # the user demands while the payment hangs
        W.tick()
        assert W.verdict(d) == OPEN, "rule K9: the keeper waits for the payment under way"
        if decides == "takes it":
            assert payee.settle(secret) == 20_000
            W.tick()
            assert W.K.recs[pay_note_.hash()].state == DEAD and W.verdict(d) == SETTLED
        else:
            payee.cancel(inv.payment_hash)
            W.tick()
            assert W.paid_to(pay_note_) == pay_note_.amount, "the payment failed, so the keeper pays the user on the chain"
            assert W.answered(d) == PAID_EARLIER, "and points at that payment once it is buried"
        assert W.K.audit() == []


@test
def no_payment_can_outlast_the_window():
    """Rule D5, the timing under rule K9. The worst payee holds a payment to its last block.

    The user demands the moment the payment starts. The keeper must wait for the payment, then pay
    on the chain, and must still have its answer confirmed before the user can take the marker back.
    No reorg is kept back for here, so that the count is plain: a payment and then its answer, and
    one block to spare. a_reorg_cannot_shorten_the_time_a_payment_was_given has reorgs.
    """
    W = World(window=12, answer_margin=3, reorg_depth=0)
    assert W.D.longest_wait == 9
    n, sig, key, s, k = W.live_note()
    payee = W.net.node("payee", own_software=True)
    too_long = payee.invoice(n.amount, payment_hash=sha256(b"p1" * 16), final_wait=10)
    specs = [{"user": key.pub, "amount": n.amount, "release": sha256(b"r1" * 16), "payout": too_long.payment_hash}]
    [(note1, sig1)] = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
    W.D.tell(s)
    assert "D5" in raises(Refused, lambda: W.D.pay(note1.hash(), too_long, signed(key, "pay", note1, invoice_details(too_long))))
    assert W.K.recs[note1.hash()].state == LIVE and payee.held(too_long.payment_hash) == []
    # The longest payment the keeper will start, held to the end, with a demand at the worst moment.
    just_fits = payee.invoice(n.amount, payment_hash=sha256(b"p2" * 16), final_wait=9)
    specs = [{"user": key.pub, "amount": n.amount, "release": sha256(b"r2" * 16), "payout": just_fits.payment_hash}]
    release1 = b"r1" * 16
    [(note2, sig2)] = W.D.reissue(note1.hash(), specs, signed(key, "reissue", note1, spec_details(specs)))
    W.D.tell(release1)
    W.D.pay(note2.hash(), just_fits, signed(key, "pay", note2, invoice_details(just_fits)))
    d = W.demand(note2, sig2, release1)
    W.tick()
    while W.verdict(d) == OPEN:
        assert not W.take_back(note2, key, d), "the user cannot take the marker back while the window runs"
        W.blocks(1)
    assert W.verdict(d) == PAID_EARLIER, "the payment ran out, and the keeper paid on the chain inside its window"
    assert not W.take_back(note2, key, d) and W.paid_to(note2) == note2.amount and W.K.audit() == []


@test
def an_answer_is_buried_before_the_take_back_is_valid():
    """Rule D5, for the answer's own reorg. Found by reader B of the fifth review.

    After the reorg of hole 22 had put a demand below the block a payment started at, the keeper's
    paying answer came two blocks before the user's take-back was valid. A second reorg, no deeper
    than the keeper is built for, took the answer out and put the take-back in. The wait a payment
    is allowed keeps the depth of the deepest reorg back for the demand that moves down, for the
    keeper's payment to be buried before the answer points at it (rule K7), and once more for the
    answer, which must be buried that deep before the take-back is valid.
    """
    for second in (2, 3):  # blocks the second reorg takes away; its new fork is one block longer
        W = World(window=16)
        R = W.D.reorg_depth
        n, sig, key, s, k = W.live_note()
        coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's coin, older than any reorg below
        W.blocks(8)
        kept = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))  # signed, and kept back
        W.bulletin[kept.txid] = (n, sig)
        own = W.net.node("the user's own node", own_software=True)  # it holds the payment, and lets it run out
        inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
        started = W.chain.height
        W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
        W.chain.rewind(started - R)  # hole 22's reorg: R blocks out, R + 1 in, the kept-back demand first
        assert W.chain.submit(kept).ok
        W.chain.mine(R)
        W.tick()
        d = W.chain.get_tx(kept.txid)[1]
        while W.chain.spender(kept.txid, 0) is None:
            assert W.chain.height < d + W.K.window, "the keeper never answered"
            W.blocks(1)
        a = W.chain.spender(kept.txid, 0)[2]
        assert a + R < d + W.K.window, "the answer is buried as deep as the deepest reorg before the take-back is valid"
        W.blocks(second - 1)
        W.chain.rewind(a - 1)  # the second reorg takes the answer's block away, and the blocks after it
        take_back = build_default(n, key, (kept.txid, 0, kept.vout[0].value), p2wsh(W.purse_script))
        for _ in range(second + 1):
            if not W.chain.submit(take_back).ok:
                W.chain.mine(1)
        W.tick()
        W.blocks(3)
        assert W.verdict(kept) == PAID_EARLIER and W.paid_to(n) == n.amount and W.K.audit() == [], second
        W.close()


@test
def a_request_never_takes_what_a_demand_may_need():
    """Rule D12. Hole 28, found by reader B of the fifth review, and hole 36, found by the agent.

    A user held two payments to their last block, had demands put below their start by the reorg of
    hole 22, and one block before the payments ran out withdrew on the chain a note that took what
    the keeper had there. The keeper's answers had nothing to pay with in time. A request has no
    deadline and a demand has one. So a request is refused if it would leave less than the notes
    with a payment under way, or a demand running, may need. One that leaves enough is paid, and
    what it leaves can be spent at once (rule D9).

    The first fix set a coin aside behind each payment. A second copy of the signed request for
    such a payment was refused, and on its way out it freed the coin (hole 36). Nothing is set
    aside now, so the same request sent twice changes nothing.
    """
    for takes, amount in (("nearly everything", 7_950_000), ("less", 7_500_000)):
        W = World(window=16)
        R = W.D.reorg_depth
        held = [W.live_note() for _ in range(2)]
        big, _big_sig, big_key, _s, _k = W.live_note(amount=amount)  # the keeper has eight coins of 1,000,000
        coins = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in held]  # the user's, older than the reorg
        W.blocks(8)
        kept = []
        for (n, sig, key, s, k), coin in zip(held, coins):
            d = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))
            W.bulletin[d.txid] = (n, sig)
            kept.append(d)
        own = W.net.node("the user's own node", own_software=True)
        started = W.chain.height
        for n, sig, key, s, k in held:
            inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
            ask = signed(key, "withdraw", n, invoice_details(inv))
            W.D.withdraw(n.hash(), inv, ask)
            assert "paying" in raises(Refused, lambda: W.D.withdraw(n.hash(), inv, ask)), "the same request, sent again"
        W.chain.rewind(started - R)  # hole 22's reorg, both kept-back demands first
        for d in kept:
            assert W.chain.submit(d).ok
        W.chain.mine(R - 1)
        W.tick()
        while W.chain.height < started + W.D.longest_wait - 1:
            W.blocks(1)
        ask = signed(big_key, "withdraw on chain", big, [])
        if takes == "nearly everything":  # one block before the payments run out
            assert "D12" in raises(Refused, lambda: W.D.withdraw_on_chain(big.hash(), ask))
            assert W.K.recs[big.hash()].state == LIVE and W.paid_to(big) == 0
        else:
            W.D.withdraw_on_chain(big.hash(), ask)
            assert W.paid_to(big) == big.amount
        W.tick()
        takes_back = [build_default(n, key, (d.txid, 0, d.vout[0].value), p2wsh(W.purse_script))
                      for (n, sig, key, s, k), d in zip(held, kept)]
        until = max(W.chain.get_tx(d.txid)[1] for d in kept) + W.K.window + 3
        while any(W.chain.spender(d.txid, 0) is None for d in kept) and W.chain.height < until:
            for d, tb in zip(kept, takes_back):
                if W.chain.spender(d.txid, 0) is None:
                    W.chain.submit(tb)  # the user tries at every block
            W.blocks(1)
        W.blocks(3)
        verdicts = [W.verdict(d) for d in kept]
        assert verdicts == [PAID_EARLIER, PAID_EARLIER] and W.K.audit() == [], (takes, verdicts)
        for d in kept:
            demanded, answered = W.chain.get_tx(d.txid)[1], W.chain.spender(d.txid, 0)[2]
            assert answered + R < demanded + W.K.window, (takes, "an answer was not buried before its take-back was valid")
        W.close()


@test
def a_demand_that_wakes_its_note_counts_from_the_block_it_is_in():
    """Rule D12. Hole 45, found by reader A of the sixth review pass (docs/review-6/).

    A note made from another note sleeps until the old note's secret is opened, and its owner can open
    that secret for the first time in the demand itself: it stands in the tag. The keeper's software read
    the demand and counted it among those that wait. But what a note may need was reckoned from its state
    in the books, and the books heard of the tag only at the next look. Until then the note slept there
    and needed nothing, and a request that came in between was granted the money the demand needed. The
    books learn the secret now when the demand is read.
    """
    W = World(window=16, coins=1, coin=100_000)  # enough for either note, and not for both
    o, _o_sig, o_key, o_s, _o_k = W.live_note(60_000)
    z, _z_sig, z_key, z_s, _z_k = W.live_note(60_000)
    specs = [{"user": o_key.pub, "amount": 60_000, "release": sha256(b"release of the new note" + o_key.pub)}]
    [(n, n_sig)] = W.D.reissue(o.hash(), specs, signed(o_key, "reissue", o, spec_details(specs)))
    assert W.K.recs[n.hash()].state == DORMANT, "nobody has told the keeper the old note's secret"
    d = W.demand(n, n_sig, o_s)  # in a block, and the keeper has not looked yet
    assert "D12" in raises(Refused, lambda: W.D.withdraw_on_chain(z.hash(), signed(z_key, "withdraw on chain", z, [])))
    inv = W.net.node("z's wallet").invoice(z.amount, secret=z_s, final_wait=3)
    assert "D12" in raises(Refused, lambda: W.D.withdraw(z.hash(), inv, signed(z_key, "withdraw", z, invoice_details(inv))))
    W.tick()
    assert W.paid_to(n) == n.amount and W.answered(d) == PAID_EARLIER and W.buried_in_time(n, d)
    assert W.K.recs[o.hash()].state == DEAD and W.paid_to(o) == 0 and W.K.recs[z.hash()].state == LIVE and W.K.audit() == []
    W.close()


@test
def a_payment_under_way_does_not_hold_back_a_demand_that_is_due_first():
    """Rule D12. Hole 46, found by reader A of the sixth review pass (docs/review-6/).

    A payment that answers a demand left what every note with a payment over Lightning under way may need. So it
    waited until those payments were over. How long that takes is set by the other note's window (rule D5), and a
    keeper may sign its later notes with a longer one. Whoever held such a note had it paid to a node that held the
    payment, and lost nothing by it. A demand on a note with a shorter window then had its whole window pass, on a
    keeper that held twice what was demanded. Two things were wrong. A note that nobody has demanded has no window
    running, and once its payment is over the keeper has a whole window to find the money. And a demanded note whose
    window ends later can wait as well. What is left now is what notes may need whose own demand is due first.
    """
    for demanded in (False, True):
        W = World(window=20, coins=1, coin=100_000)
        b, b_sig, b_key, _b_s, b_k = W.live_note(50_000)  # the honest user's, with a window of 20
        W.K.window = 60  # what the keeper signs from now on
        a, a_sig, a_key, a_s, a_k = W.live_note(60_000)
        own = W.net.node("a node that holds", own_software=True)
        inv = own.invoice(a.amount, payment_hash=a.release, final_wait=W.D.longest_wait_for(a.window))
        W.D.withdraw(a.hash(), inv, signed(a_key, "withdraw", a, invoice_details(inv)))
        on_a = W.demand(a, a_sig, a_k) if demanded else None  # its window ends 40 blocks after the honest user's
        d = W.demand(b, b_sig, b_k)
        W.tick()
        assert W.K.recs[a.hash()].state == PAYING and W.paid_to(b) == b.amount, "paid in the next block, whatever else is under way"
        assert W.answered(d) == PAID_EARLIER and W.buried_in_time(b, d)
        W.give_the_keeper(50_000)
        W.blocks(W.D.reorg_depth)
        own.cancel(a.release) if demanded else own.settle(a_s)
        W.tick()
        assert W.K.recs[a.hash()].state == (ON_CHAIN if demanded else DEAD)
        assert not demanded or (W.answered(on_a) == PAID_EARLIER and W.buried_in_time(a, on_a))
        assert W.K.audit() == []
        W.close()


@test
def an_answer_on_one_note_leaves_what_payments_under_way_need():
    """Rule D12, for a demand. Hole 28 with a demand on the large note in place of the request.

    The keeper cannot refuse a demand. But a note with a payment over Lightning under way may need
    its answer within a few blocks, and here the demand's window has only begun. So the payment
    that answers the demand waits until it leaves enough for that note. The keeper is short, and
    brings more money to the chain while the large note's window runs.
    """
    W = World(window=16, coins=1)  # one coin of 1,000,000
    R = W.D.reorg_depth
    x, x_sig, x_key, x_s, x_k = W.live_note(50_000)
    y, y_sig, y_key, y_s, y_k = W.live_note(960_000)
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorg
    W.blocks(8)
    kept = build_demand(x, x_k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))
    W.bulletin[kept.txid] = (x, x_sig)
    own = W.net.node("the user's own node", own_software=True)
    inv = own.invoice(x.amount, payment_hash=x.release, final_wait=W.D.longest_wait)
    started = W.chain.height
    W.D.withdraw(x.hash(), inv, signed(x_key, "withdraw", x, invoice_details(inv)))
    W.chain.rewind(started - R)  # hole 22's reorg puts the demand on x below the payment's start
    assert W.chain.submit(kept).ok
    W.chain.mine(R)
    W.tick()
    on_y = W.demand(y, y_sig, y_k)  # while x's payment is still held
    W.tick()
    assert W.K.recs[y.hash()].state == LIVE and W.paid_to(y) == 0 and any("D12" in line for line in W.D.log), \
        "paying y now would leave too little for x"
    while W.K.recs[x.hash()].state == PAYING:
        W.blocks(1)
    assert W.paid_to(x) == x.amount, "x's payment ran out, and x was paid on the chain at once"
    W.give_the_keeper(100_000)  # the keeper brings what y still lacks
    assert W.answered(kept, within=W.K.window) == PAID_EARLIER and W.answered(on_y, within=W.K.window) == PAID_EARLIER
    for d in (kept, on_y):
        demanded, answered = W.chain.get_tx(d.txid)[1], W.chain.spender(d.txid, 0)[2]
        assert answered + R < demanded + W.K.window, "an answer was not buried before its take-back was valid"
    assert W.K.audit() == []
    W.close()


@test
def a_payment_that_fails_in_the_look_that_first_reads_its_demand():
    """Rule D12, hole 37. Found by the agent, reading the fix for hole 28 again.

    While a coin was set aside behind each payment over Lightning, it was freed when the payment
    failed unless a demand on the note was waiting, and the software asked that before it had read
    the newest blocks. A reorg put a demand on the note below the tip, and its new fork ended in
    the block at which the payment ran out. The coin was freed, and in the same look an older
    demand on a larger note took it. The late answer was then taken out by a second reorg. Nothing
    is set aside now, and nothing is freed. Both notes are paid at once: the larger from the keeper's
    coins, and the other from the change of that payment (rule D9).
    """
    W = World(window=14, coins=2)  # two coins of 1,000,000
    R = W.D.reorg_depth
    assert W.D.longest_wait == 2
    x, x_sig, x_key, x_s, x_k = W.live_note(50_000)
    y, y_sig, y_key, y_s, y_k = W.live_note(1_500_000)  # larger than one coin
    coin_x, coin_y = (W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(2))  # older than the reorg
    W.blocks(8)
    kept = build_demand(x, x_k, coin_x, W.purse, W.purse_script, p2wsh(W.purse_script))  # signed, and kept back
    W.bulletin[kept.txid] = (x, x_sig)
    on_y = build_demand(y, y_k, coin_y, W.purse, W.purse_script, p2wsh(W.purse_script))
    W.bulletin[on_y.txid] = (y, y_sig)
    own = W.net.node("x's own node", own_software=True)  # it holds the payment, and lets it run out
    inv = own.invoice(x.amount, payment_hash=x.release, final_wait=W.D.longest_wait)
    W.D.withdraw(x.hash(), inv, signed(x_key, "withdraw", x, invoice_details(inv)))
    assert W.chain.submit(on_y).ok
    W.tick()
    assert W.paid_to(y) == y.amount, "y is paid at once: what is left covers x"
    top = W.chain.height
    W.chain.rewind(top - R)  # three blocks out; the kept-back demand on x goes into the new fork
    assert W.chain.submit(kept).ok and W.chain.submit(on_y).ok
    W.chain.mine(top + 1 - W.chain.height)  # and x's payment has run out when the keeper next looks
    W.tick()
    assert W.paid_to(x) == x.amount and W.paid_to(y) == y.amount, "both are paid in that one look"
    for d in (kept, on_y):
        assert W.answered(d, within=W.K.window) == PAID_EARLIER
        demanded, answered = W.chain.get_tx(d.txid)[1], W.chain.spender(d.txid, 0)[2]
        assert answered + R < demanded + W.K.window, "buried before the take-back is valid: no second reorg can put it in"
    assert W.K.audit() == []
    W.close()


@test
def notes_due_at_one_look_are_paid_with_one_transaction():
    """Rule D7. Found by readers A and C of the proposal in docs/PAYOUT.md.

    On the chain model a transaction is a block. Payments over Lightning on several notes ran out at
    one height. A keeper that paid each note with a transaction of its own filled block after block
    with payments before its first answer could go out, and the last answers came too late to be
    buried: with six notes after the reorg of hole 22, with nine and no reorg at all. The keeper
    pays the notes that are due at one look together. One coin will do for it.
    """
    for count, how, coins in ((6, "a reorg puts the demands low", 8), (9, "in the open", 8), (9, "in the open", 1)):
        W = World(window=24, coins=coins)
        R = W.D.reorg_depth
        held = [W.live_note() for _ in range(count)]
        theirs = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in held]  # the users' coins, older than the reorg
        W.blocks(8)
        kept = []
        for (n, sig, key, s, k), coin in zip(held, theirs):
            d = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))  # signed, and kept back
            W.bulletin[d.txid] = (n, sig)
            kept.append(d)
        own = W.net.node("the users' own node", own_software=True)
        started = W.chain.height
        for n, sig, key, s, k in held:
            inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
            W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
        if how == "a reorg puts the demands low":
            W.chain.rewind(started - R)  # hole 22's reorg: three blocks out, four in, each with a kept-back demand
            for d in kept[:R + 1]:
                assert W.chain.submit(d).ok
            W.tick()
            kept_for_later = kept[R + 1:]
        else:
            kept_for_later = kept
        for d in kept_for_later:  # the other demands in the blocks after
            assert W.chain.submit(d).ok
            W.tick()
        takes_back = [build_default(n, key, (d.txid, 0, d.vout[0].value), p2wsh(W.purse_script))
                      for (n, sig, key, s, k), d in zip(held, kept)]
        until = max(W.chain.get_tx(d.txid)[1] for d in kept) + W.K.window + 3
        while any(W.chain.spender(d.txid, 0) is None for d in kept) and W.chain.height < until:
            for d, tb in zip(kept, takes_back):
                if W.chain.spender(d.txid, 0) is None:
                    W.chain.submit(tb)  # each user tries at every block
            W.blocks(1)
        assert [W.verdict(d) for d in kept] == [PAID_EARLIER] * count and W.K.audit() == [], (count, how, coins)
        assert len({W.K.recs[n.hash()].payout_at[0] for n, sig, key, s, k in held}) == 1, "one transaction paid them all"
        assert all(W.buried_in_time(n, d) for (n, sig, key, s, k), d in zip(held, kept)), (count, how, coins)
        W.close()


@test
def requests_do_not_take_the_row_that_a_demand_needs():
    """Rule D7. Hole 49, found by reader B of the sixth review pass (docs/review-6/).

    Each payment on request spends the change of the one before, and a node takes 64 such transactions that are
    in no block yet. Somebody with a few hundred small notes asked for 64 to be paid between each block and the
    keeper's look at it. The payment for a demand took the end of the same row and was refused, at every block,
    until the window was over, on a keeper with seven whole coins that hung on nothing. A request has no deadline
    and can wait: only so many are paid between two looks, few enough that what a reorg takes out goes back into
    one block.
    """
    W = World(window=13)
    small = [W.live_note(amount=1_000) for _ in range(3 * 70)]
    h, h_sig, _h_key, _h_s, h_k = W.live_note()
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
    W.blocks(W.D.reorg_depth + 1)
    refused, before = [], W.chain.height

    def ask(notes):
        for n, _sig, key, _s, _k in notes:
            try:
                W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
            except Refused as why:
                refused.append(str(why))

    d = W.demand(h, h_sig, h_k, coin=coin)
    for third in range(3):  # after each block, and before the keeper's look at it, 70 notes are asked for
        seen = W.chain.height
        W.look(lambda: ask(small[70 * third:70 * third + 70]))
        if third == 0:
            assert [height for _txid, _vout, _value, height in W.chain.outputs_to(h.pay_spk())] == [seen + 1], "paid in the next block"
    assert len(refused) == 3 * (70 - 16) and all("ask again after the next block" in why for why in refused)
    # A reorg as deep as the keeper is built for takes three such blocks out, and one block takes it all back.
    W.chain.rewind(W.chain.height - 3)
    W.chain.submit(d)
    W.look()
    paid = [W.chain.outputs_to(n.pay_spk()) for n, _sig, _key, _s, _k in small]
    assert {height for outs in paid for _txid, _vout, _value, height in outs} == {W.chain.height} and sum(map(len, paid)) == 48
    assert W.answered(d) == PAID_EARLIER and W.buried_in_time(h, d) and W.K.audit() == []
    W.close()


@test
def at_the_limit_of_a_row_the_payment_goes_first():
    """Rule D7, at the limit a node sets. Found by reader A of the proposal in docs/PAYOUT.md, in another form.

    A node takes 64 transactions that hang together and are in no block yet, and refuses the next
    (node_tests.py, section 10). The chain model does the same. An answer whose marker is too
    small hangs on the transaction that cut its small coin, as long as that is in no block yet.
    Many such answers that are due at once fill the row. A payment that is due in the same look is
    handed over before them, so it is in the next block, and the answers that do not fit wait a
    block. Handed over after them, the payment would be the one to wait. While the chain model
    took a block for every transaction, two answers before a payment were enough for that.
    """
    W = World(window=20, marker_min=500, coins=1)
    z, z_sig, z_key, z_s, z_k = W.live_note()
    x, x_sig, x_key, x_s, x_k = W.live_note()
    W.D.tell(z_s)  # z has ended: a demand on it is answered with its secret
    many = 70
    theirs = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(many + 1)]
    on_z = [build_demand(z, z_k, coin, W.purse, W.purse_script, p2wsh(W.purse_script), marker_value=500)
            for coin in theirs[:many]]
    on_x = build_demand(x, x_k, theirs[many], W.purse, W.purse_script, p2wsh(W.purse_script))
    with W.chain.block():  # one block holds all the demands
        assert all(W.chain.submit(d).ok for d in on_z + [on_x])
    W.bulletin.update({d.txid: (z, z_sig) for d in on_z})
    W.bulletin[on_x.txid] = (x, x_sig)
    seen = W.chain.height
    W.look()
    assert [height for _txid, _vout, _value, height in W.chain.outputs_to(x.pay_spk())] == [seen + 1], \
        "x is paid in the next block"
    answered = [d for d in on_z if W.chain.spender(d.txid, 0) is not None]
    assert len(answered) == 64 - 2 and any("too-large-cluster" in line for line in W.D.log), \
        "the payment, the transaction that cuts the small coins and 62 answers; the others wait a block"
    W.tick()
    assert all(W.chain.spender(d.txid, 0)[2] <= seen + 2 for d in on_z), "and are in the block after"
    assert [W.verdict(d) for d in on_z] == [SETTLED] * many
    assert W.answered(on_x) == PAID_EARLIER and W.buried_in_time(x, on_x) and W.K.audit() == []
    W.close()


@test
def the_count_has_one_block_to_spare():
    """Rule D5, counted out. Found by readers A and B of the proposal in docs/PAYOUT.md.

    After a payment that was held to its last block, the count has one block to spare. A keeper
    that hears one block late that the payment failed uses it, and is in time with none to spare.
    A small coin that has to be cut for an answer costs no block: one block takes the coin and
    the answer that spends it, as a node does (node_tests.py, section 10). While the chain model
    took a block for every transaction, the two together ended in a default.
    """
    class Late(World):
        def tick(self):  # the keeper's software looks at a block before its Lightning node has seen it
            seen = None
            while seen != self.chain.height:
                seen = self.chain.height
                self.look()
                self.net.on_block()

    for late, small in ((False, False), (True, False), (False, True), (True, True)):
        W = (Late if late else World)(window=20, marker_min=500 if small else 1500)
        R = W.D.reorg_depth
        n, sig, key, s, k = W.live_note()
        coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorgs
        W.blocks(R + 2)
        kept = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script),
                            marker_value=500 if small else None)  # signed, and kept back
        W.bulletin[kept.txid] = (n, sig)
        own = W.net.node("the user's own node", own_software=True)
        inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
        started = W.chain.height
        W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
        W.chain.rewind(started - R)  # hole 22's reorg puts the demand below the payment's start
        assert W.chain.submit(kept).ok
        W.chain.mine(R)
        W.tick()
        assert W.answered(kept, within=W.K.window) == PAID_EARLIER
        valid_at, answered_in = W.chain.get_tx(kept.txid)[1] + n.window, W.chain.spender(kept.txid, 0)[2]
        assert valid_at - (answered_in + R) - 1 == 1 - late, "blocks to spare"
        assert len(W.chain.spender(kept.txid, 0)[0].vin) == 1 + small, "a small marker is helped by a small coin"
        assert W.buried_in_time(n, kept) and not W.last_reorg(n, key, kept)
        W.blocks(R + 2)
        assert W.verdict(kept) == PAID_EARLIER and W.paid_to(n) == n.amount and W.K.audit() == []
        W.close()


@test
def payments_a_reorg_took_out_go_back_in_one_block():
    """Rule D7. Found by reader A of the proposal in docs/PAYOUT.md.

    The keeper spends the change of its own payment at once (rule D9), so payments made on request
    stand in a row, each spending the last one's change. A reorg takes the row out and puts in a
    demand that was kept back, on the note that was paid last. The keeper puts the row back in
    order, and one block takes it, as a node does (node_tests.py, section 10). While the chain
    model took a block for every transaction, a note paid third in such a row was answered too
    late at the smallest window the software starts with.
    """
    for row in (2, 3):
        W = World(window=13)
        R = W.D.reorg_depth
        notes = [W.live_note() for _ in range(row)]
        coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorgs
        W.blocks(R + 2)
        n, sig, key, s, k = notes[-1]
        kept = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))  # signed, and kept back
        W.bulletin[kept.txid] = (n, sig)
        for m, m_sig, m_key, m_s, m_k in notes:  # one request after the other, a block between them
            W.D.withdraw_on_chain(m.hash(), signed(m_key, "withdraw on chain", m, []))
            W.tick()
        top = W.chain.height
        pays = [W.chain.get_tx(W.K.recs[m[0].hash()].payout_at[0])[0] for m in notes]
        assert all(pays[i].vin[0].txid == pays[i - 1].txid for i in range(1, row)), "each spends the last one's change"
        W.chain.rewind(top - R)  # the payments go, and the new blocks hold the demand and nothing else
        assert W.chain.submit(kept).ok
        W.chain.mine(R)
        W.tick()
        assert [W.chain.get_tx(pay.txid)[1] for pay in pays] == [top + 2] * row, "put back in order, in one block"
        assert W.answered(kept, within=13) == PAID_EARLIER
        assert W.buried_in_time(n, kept) and not W.last_reorg(n, key, kept), row
        W.blocks(R + 2)
        assert W.verdict(kept) == PAID_EARLIER and W.paid_to(n) == n.amount and W.K.audit() == []
        W.close()


@test
def a_row_longer_than_a_node_takes_waits_for_a_block():
    """Rules D7 and D8, at the limit a node sets. Reader A of the proposal in docs/PAYOUT.md argued it. A node was asked.

    Requests between two blocks build a row: each payment spends the last one's change. A node
    takes 64 such transactions that are in no block yet and refuses the next (node_tests.py,
    section 10), and the chain model does the same. The request that does not fit is refused with
    nothing sent, and its note is owed as before: asked again after the block, it is paid. A reorg
    that takes the whole row out leaves the keeper to put it back, and what does not fit into the
    first block goes into the next. The software grants fewer requests than that between two looks
    (hole 49). Here it is told to grant more, so that the node's own limit is what stops them.
    """
    W = World(window=20, coins=1, coin=10_000_000)
    R, W.D.most_asked = W.D.reorg_depth, 100
    notes = [W.live_note() for _ in range(65)]
    asks = [signed(key, "withdraw on chain", n, []) for n, sig, key, s, k in notes]
    W.blocks(R)
    before = W.chain.height
    last, last_ask = notes[64][0], asks[64]
    with W.chain.block():  # 65 requests before the next block
        for (n, sig, key, s, k), ask in zip(notes[:64], asks):
            W.D.withdraw_on_chain(n.hash(), ask)
        why = raises(Refused, lambda: W.D.withdraw_on_chain(last.hash(), last_ask))
    assert "too-large-cluster" in why and W.K.recs[last.hash()].state == LIVE and W.paid_to(last) == 0
    assert W.chain.height == before + 1 and all(W.paid_to(m[0]) == m[0].amount for m in notes[:64]), "one block took 64"
    W.D.withdraw_on_chain(last.hash(), last_ask)  # asked again after the block
    assert W.paid_to(last) == last.amount and W.chain.height == before + 2
    W.chain.rewind(before)  # a reorg takes both blocks out, and its new blocks hold nothing of the keeper's
    W.chain.mine(3)
    W.tick()
    back = sorted(height for m in notes for _txid, _vout, _value, height in W.chain.outputs_to(m[0].pay_spk()))
    assert back == [before + 4] * 64 + [before + 5], "64 go back into one block, and the last into the next"
    assert all(W.paid_to(m[0]) == m[0].amount for m in notes) and W.K.audit() == []
    W.close()


@test
def a_small_coin_leaves_what_payments_under_way_need():
    """Rule D12, for the small coin an answer may need. Found by reader A of the proposal in docs/PAYOUT.md.

    A small coin costs the keeper a fee, and what it holds comes back only when the answer is
    buried. Rule D12 held requests, and payments for demands, to what the notes with a payment
    under way may need. It did not hold these small coins to it. Three demands with small markers
    on a note that had ended took the keeper under what a note with a payment over Lightning under
    way needed, and that note was never paid. A small coin is now cut only if that leaves enough
    for what is due before. If nobody has demanded the note whose payment is under way, nothing of
    it is due: the answers go out, and the keeper has that note's whole window to bring what they
    cost (hole 46).
    """
    for demanded in (True, False):
        W = World(window=20, marker_min=500, coins=1, coin=52_790)  # what note x may need, to the sat
        x, x_sig, x_key, x_s, x_k = W.live_note()
        z, z_sig, z_key, z_s, z_k = W.live_note()
        W.D.tell(z_s)  # z has ended: a demand on it is answered with its secret
        theirs = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(4)]  # the users' coins for their demands
        own = W.net.node("the user's own node", own_software=True)
        inv = own.invoice(x.amount, payment_hash=x.release, final_wait=W.D.longest_wait)
        assert W.D._can_spend() == W.D._may_need(x.hash()) == 52_790
        W.D.withdraw(x.hash(), inv, signed(x_key, "withdraw", x, invoice_details(inv)))
        on_x = W.demand(x, x_sig, x_k, marker_value=1_500, coin=theirs[3]) if demanded else None
        on_z = []
        for coin in theirs[:3]:  # each with a marker of 500 sats, which cannot carry its answer
            on_z.append(W.demand(z, z_sig, z_k, marker_value=500, coin=coin))
            W.tick()
        assert W.K.recs[x.hash()].state == PAYING
        if demanded:
            assert all(W.chain.spender(d.txid, 0) is None for d in on_z) and any("D12" in line for line in W.D.log) \
                and W.D._can_spend() == 52_790, "no small coin is cut while that would take what x may need"
        else:
            assert [W.verdict(d) for d in on_z] == [SETTLED] * 3 and W.D._can_spend() < 52_790, "answered at once"
        own.cancel(x.release)  # x's payment fails
        W.tick()
        assert (W.paid_to(x) == x.amount) == demanded, "what is due is paid in that look"
        on_x = on_x or W.demand(x, x_sig, x_k, marker_value=1_500, coin=theirs[3])
        W.give_the_keeper(10_000)  # the keeper brings what the three answers cost
        assert W.answered(on_x, within=W.K.window) == PAID_EARLIER and W.buried_in_time(x, on_x)
        assert [W.answered(d, within=W.K.window) for d in on_z] == [SETTLED] * 3 and W.K.audit() == []
        W.close()


@test
def a_request_leaves_help_for_every_answer_that_waits():
    """Rule D12, for the answers. Found by the agent, reading the rule's sums again.

    The help an answer may need was reckoned once for a note. Two demands with small markers
    waited on one note, and each answer needed a small coin. A request was granted that left what
    one of them needed. The second demand had no answer. The help is reckoned for every demand that
    waits. The small coins are cut when the demands are read, so the request has to come between
    their block and the look.
    """
    W = World(window=20, marker_min=500, coins=1, coin=200_000)
    R = W.D.reorg_depth
    y, y_sig, y_key, y_s, y_k = W.live_note(50_000)
    w, w_sig, w_key, w_s, w_k = W.live_note(146_000)  # paid on request, it would leave 53,400 sats: help for one answer
    theirs = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(2)]
    W.blocks(R)
    with W.chain.block():  # two demands on y, each with a marker of 500 sats
        on_y = [W.demand(y, y_sig, y_k, marker_value=500, coin=coin) for coin in theirs]
    ask = signed(w_key, "withdraw on chain", w, [])
    assert W.D._must_keep([w.hash()]) == 0 and W.D.demands == {}, "the keeper has not looked yet"
    assert "D12" in raises(Refused, lambda: W.D.withdraw_on_chain(w.hash(), ask)), "it would leave help for one answer"
    W.tick()
    assert W.paid_to(y) == y.amount and all(W.chain.spender(d.txid, 0) is None for d in on_y), "y is paid, not buried"
    assert [W.answered(d, within=W.K.window) for d in on_y] == [PAID_EARLIER] * 2 and W.K.audit() == []
    assert all(W.buried_in_time(y, d) for d in on_y)
    W.give_the_keeper(10_000)
    W.blocks(R)
    W.D.withdraw_on_chain(w.hash(), ask)  # both answers are given, and now the same request is paid
    assert W.paid_to(w) == w.amount and W.K.audit() == []
    W.close()


@test
def a_reorg_deeper_than_the_keeper_is_built_for_can_make_an_answer_false():
    """A limit, pinned down. Found by reader A of the proposal in docs/PAYOUT.md.

    An answer that points at a payment is true because the payment is buried as deep as the deepest
    reorg the keeper's software is built for. A reorg two blocks deeper takes out the payment, the
    demand and the answer. Whoever holds the demand and the answer hands them to the new chain, and
    leaves the payment out. The keeper hands its payment over again at once, and it lands above
    the answer. The judge then reads a pointer at nothing, signed by a keeper that paid, and it
    stays (SPEC 7.2). Software that paid inside its answer could be made late by such a reorg, and
    not false.
    """
    W = World(window=20)
    R = W.D.reorg_depth
    n, sig, key, s, k = W.live_note()
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorg
    W.blocks(R + 2)
    before = W.chain.height
    W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
    W.tick()
    d = W.demand(n, sig, k, coin=coin)
    W.tick()
    assert W.answered(d) == PAID_EARLIER
    answer, tip = W.chain.spender(d.txid, 0)[0], W.chain.height
    assert tip - before == R + 2, "the payment, the demand, and the answer once the payment is buried"
    W.chain.rewind(before)  # two blocks deeper than the keeper is built for
    assert W.chain.submit(d).ok and W.chain.submit(answer).ok  # the demand and the answer again, and not the payment
    while W.chain.height <= tip:
        W.chain.mine(1)
    W.tick()
    W.blocks(R + 3)
    paid_at, answered_at = W.chain.outputs_to(n.pay_spk())[0][3], W.chain.spender(d.txid, 0)[2]
    assert paid_at > answered_at and W.paid_to(n) == n.amount, "the note is paid, above its answer"
    assert W.verdict(d) == BAD_ANSWER and W.K.audit() == []
    W.close()


@test
def a_payment_for_many_notes_pays_for_its_size():
    """Rule D7, hole 39. Found by the agent, on the day the keeper's software first ran on a node.

    One transaction pays the notes that are due at one look, and it paid the same flat fee however
    many notes there were. A node passes on no transaction whose fee is under its floor for the size.
    With 137 notes of 1,000 sats, demanded together, the node refused the keeper's payment at every
    block. Nobody in it was paid, and an honest user's note was in it as well: a default, on a keeper
    with the money in hand. The user with the small notes got its markers back. A payment now pays
    for each further note it pays, and for each further coin it spends, at the rate of a plain
    payment of one note. The keeper's node refuses too low a fee on the chain model as well, since
    then. The rate itself is checked here too.
    """
    def rate(tx):
        paid_in = sum(W.chain.get_tx(i.txid)[0].vout[i.vout].value for i in tx.vin)
        return (paid_in - sum(o.value for o in tx.vout)) / tx.vsize

    W = World(window=20)
    small = [W.live_note(amount=1_000) for _ in range(137)]
    h, h_sig, h_key, h_s, h_k = W.live_note()
    many, one = W.chain.faucet(p2wsh(W.purse_script), 10_000_000), W.chain.faucet(p2wsh(W.purse_script), 100_000)
    W.blocks(3)
    with W.chain.block():  # one block holds every demand
        for n, sig, key, s, k in small:  # each is paid for by the change of the one before
            d = build_demand(n, k, many, W.purse, W.purse_script, p2wsh(W.purse_script))
            many = (d.txid, 2, d.vout[2].value)
            assert W.chain.submit(d).ok
            W.bulletin[d.txid] = (n, sig)
        on_h = build_demand(h, h_k, one, W.purse, W.purse_script, p2wsh(W.purse_script))
        assert W.chain.submit(on_h).ok
        W.bulletin[on_h.txid] = (h, h_sig)
    W.look()
    assert W.paid_to(h) == h.amount and all(W.paid_to(n) == n.amount for n, sig, key, s, k in small), "paid in the next block"
    payment = W.chain.get_tx(W.K.recs[h.hash()].payout_at[0])[0]
    assert len(payment.vout) == 139, "138 notes and the change"
    plain_note, plain_sig, plain_key, plain_s, plain_k = W.live_note()
    plain = W.chain.get_tx(W.D.withdraw_on_chain(plain_note.hash(), signed(plain_key, "withdraw on chain", plain_note, [])))[0]
    usual = rate(plain)
    assert len(plain.vin) == 1 and len(plain.vout) == 2 and rate(payment) >= usual, "at the rate of a plain payment"
    assert W.answered(on_h) == PAID_EARLIER and W.buried_in_time(h, on_h) and W.K.audit() == []
    W.close()
    W = World(window=20)  # a note that takes all of the keeper's eight coins
    n, sig, key, s, k = W.live_note(amount=W.D._can_spend() - 930)
    from_eight = W.chain.get_tx(W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, [])))[0]
    assert len(from_eight.vin) == 8 and from_eight.vout[-1].value == 330, "the fee for eight coins was reckoned to the sat"
    assert rate(from_eight) >= 0.99 * usual  # a signature is sometimes a byte longer
    W.close()


@test
def one_payment_pays_at_most_256_notes():
    """Rule K7. A pointer names an output with one byte. A payment of the keeper's that paid a note at output 256
    could never be pointed at (hole 16), and the books refuse to take note of one. So one transaction pays at
    most 256 notes. What is left over is paid by the next transaction, in the same look."""
    W = World(coins=1, coin=10_000_000)
    notes = [W.live_note(amount=1_000) for _ in range(257)]
    coin = W.chain.faucet(p2wsh(W.purse_script), 10_000_000)
    for n, sig, key, s, k in notes:  # each demand is paid for by the change of the one before
        d = W.demand(n, sig, k, coin=coin)
        coin = (d.txid, 2, d.vout[2].value)
    W.look()  # the keeper looks once
    assert all(W.paid_to(n) == n.amount for n, sig, key, s, k in notes), "every note is paid, and paid once"
    where = [W.K.recs[n.hash()].payout_at for n, sig, key, s, k in notes]
    assert None not in where, "the books know where every note was paid, so that an answer can point there"
    first, second = where[0][0], where[256][0]
    assert first != second and [vout for txid, vout in where if txid == first] == list(range(256)) and where[256] == (second, 0)
    assert len(W.chain.get_tx(first)[0].vout) == 257 and W.K.audit() == [], "256 notes and the change"
    W.close()


@test
def many_small_notes_do_not_hold_up_an_honest_one():
    """Rule D7, hole 40. Found by the agent, reading the code again before the sixth review.

    The keeper made one payment at a look, of at most 256 notes, and left the rest for the next block.
    Somebody with many small notes, demanded together, pushed every demand read after them back by a
    block for each 256. With enough of them an honest user's answer was not buried in time, on a keeper
    that held enough for everybody many times over. Everything that is due at a look is paid in that
    look now, by as many transactions as it takes. Here a payment holds four notes, to keep the scene
    small.
    """
    import driver
    usual, driver.MAX_POINTER_VOUT = driver.MAX_POINTER_VOUT, 3
    try:
        W = World(window=13)
        R, spk = W.D.reorg_depth, p2wsh(W.purse_script)
        small = [W.live_note(amount=1_000) for _ in range(40)]
        h, h_sig, h_key, h_s, h_k = W.live_note()
        split = pay_plain([(spk, 100_000)] * 41, W.chain.faucet(spk, 5_000_000), W.purse, W.purse_script, spk)
        assert W.chain.submit(split).ok
        coins = [(split.txid, i, 100_000) for i in range(41)]
        W.blocks(R + 1)
        demands = [(n, sig, build_demand(n, k, c, W.purse, W.purse_script, spk)) for (n, sig, key, s, k), c in zip(small, coins)]
        demands.append((h, h_sig, build_demand(h, h_k, coins[40], W.purse, W.purse_script, spk)))
        with W.chain.block():  # one block holds them all, the honest user's demand last
            assert all(W.chain.submit(d).ok for _n, _sig, d in demands)
        W.bulletin.update({d.txid: (n, sig) for n, sig, d in demands})
        seen = W.chain.height
        W.look()
        assert [height for _txid, _vout, _value, height in W.chain.outputs_to(h.pay_spk())] == [seen + 1], "paid in the next block"
        assert W.answered(demands[-1][2]) == PAID_EARLIER and W.buried_in_time(h, demands[-1][2])
        assert all(W.paid_to(n) == n.amount for n, _sig, _d in demands) and W.K.audit() == []
        W.close()
    finally:
        driver.MAX_POINTER_VOUT = usual


@test
def many_demands_with_small_markers_do_not_hold_up_an_honest_one():
    """Rule D9. Hole 44, found by reader C of the sixth review pass (docs/review-6/).

    An answer whose marker is too small to carry it gets a small coin, cut off by a transaction of the keeper's
    own. Each was cut when its answer went out, and each cut spent the change of the one before. That is two
    transactions for an answer, all in one row, and a node takes 64 of a row into one block. So 32 such answers
    went out in a block, and whoever demanded one note often enough, with small markers, held up everybody else
    whose marker was small, on a keeper with money in hand. The small coins that the demands at hand will need
    are cut together now, when the demands are read. By the time the answers are due they are in a block, and
    the answers hang together with nothing.
    """
    W = World(window=13, marker_min=500)
    R = W.D.reorg_depth
    a, a_sig, _a_key, _a_s, a_k = W.live_note()  # the attacker's note, demanded over and over
    h, h_sig, h_key, _h_s, h_k = W.live_note()
    spk = p2wsh(W.purse_script)
    split = pay_plain([(spk, 20_000)] * 201, W.chain.faucet(spk, 5_000_000), W.purse, W.purse_script, spk)
    assert W.chain.submit(split).ok
    W.blocks(R + 1)
    coins = [(split.txid, i, 20_000) for i in range(201)]
    with W.chain.block():  # one block holds them all, the honest user's demand last
        for coin in coins[:200]:
            W.demand(a, a_sig, a_k, marker_value=500, coin=coin)
        d = W.demand(h, h_sig, h_k, marker_value=500, coin=coins[200])
    assert W.answered(d) == PAID_EARLIER and W.buried_in_time(h, d), "answered in time"
    W.blocks(2)
    assert all(W.chain.spender(*marker) is not None for marker in W.D.demands) and W.D.demands == {}, "and so are the others"
    assert W.K.audit() == []
    W.close()


@test
def a_payment_spends_no_more_coins_than_a_node_passes_on():
    """Rules D7 and D9. Hole 43, found by the agent on Bitcoin Core.

    Nothing limited how many of its coins the keeper put into one payment. A node refuses a transaction of
    more than 100,000 vbytes ("tx-size"), at every block. So a keeper that held its money in many small coins
    paid nobody once enough was demanded together, and an honest user with a small note, demanded in the same
    block, was not paid either. Now a payment spends the largest coins and only so many of them, what the
    software says it can spend is what one payment can carry, and what does not fit into one payment goes
    into the next, in the same look. Here a payment takes three coins, and so does the keeper's node.
    """
    import driver
    from chain import Result
    usual, driver.MOST_COINS = getattr(driver, "MOST_COINS", None), 3
    try:
        W = World(window=13, coins=12, coin=20_000)
        large, large_sig, large_key, _large_s, large_k = W.live_note(amount=90_000)  # it takes five coins
        honest = [W.live_note(amount=30_000) for _ in range(2)]  # two coins each, and four are too many for one payment
        real = W.D.chain.submit
        W.D.chain.submit = lambda tx: Result(False, ["tx-size"]) if len(tx.vin) > 3 else real(tx)
        coins = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(3)]
        W.blocks(W.D.reorg_depth + 1)
        assert W.D._can_spend() == 3 * 20_000 - 2 * 250, "what one payment can carry, not all that the keeper holds"
        assert "do not cover this" in raises(Refused, lambda: W.D.withdraw_on_chain(
            large.hash(), signed(large_key, "withdraw on chain", large, []))), "no request is granted that no node would pass on"
        with W.chain.block():  # one block holds them all, the large one first
            demands = [W.demand(n, sig, k, coin=c) for (n, sig, k), c in zip(
                [(large, large_sig, large_k)] + [(n, sig, k) for n, sig, _key, _s, k in honest], coins)]
        seen = W.chain.height
        W.look()
        for (n, _sig, _key, _s, _k), d in zip(honest, demands[1:]):
            assert [height for _txid, _vout, _value, height in W.chain.outputs_to(n.pay_spk())] == [seen + 1], "paid in the next block"
            assert W.answered(d) == PAID_EARLIER and W.buried_in_time(n, d)
        assert W.paid_to(large) == 0 and any("could not pay a demand" in line and "do not cover this" in line for line in W.D.log)
        assert W.K.recs[large.hash()].state == LIVE and W.K.audit() == []
        W.close()
    finally:
        driver.MOST_COINS = usual


@test
def a_keeper_that_is_short_pays_the_demand_whose_window_ends_first():
    """Rule D7. A keeper that holds too little for every demand that waits pays first the one that can wait least.

    A reorg can put a demand below one the keeper read before it. Here the keeper has nothing at first.
    Then it gets enough for one of two notes, and five blocks later enough for the other. Paid in the
    order in which the demands were read, the one whose window ends first is answered too late.
    """
    W = World(window=20, coins=0)
    R = W.D.reorg_depth
    x, x_sig, x_key, x_s, x_k = W.live_note(90_000)
    y, y_sig, y_key, y_s, y_k = W.live_note(90_000)
    cx, cy = (W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(2))  # the users', older than the reorg
    on_x = build_demand(x, x_k, cx, W.purse, W.purse_script, p2wsh(W.purse_script))  # signed, and kept back
    W.bulletin[on_x.txid] = (x, x_sig)
    W.blocks(R)
    before = W.chain.height
    on_y = W.demand(y, y_sig, y_k, coin=cy)
    W.tick()
    W.blocks(R - 1)
    W.chain.rewind(before)  # the demand on x goes into the lowest of the new blocks, and the one on y into the highest
    assert W.chain.submit(on_x).ok
    W.chain.mine(R - 1)
    assert W.chain.submit(on_y).ok
    W.tick()
    assert list(W.D.demands) == [(on_y.txid, 0), (on_x.txid, 0)], "the keeper read the demand on y first"
    W.give_the_keeper(100_000)
    W.blocks(R)
    assert W.paid_to(x) == x.amount and W.paid_to(y) == 0, "it can pay one of them, and pays the one that can wait least"
    W.give_the_keeper(100_000)
    assert [W.answered(d, within=20) for d in (on_x, on_y)] == [PAID_EARLIER] * 2
    assert W.buried_in_time(x, on_x) and W.buried_in_time(y, on_y) and W.K.audit() == []
    W.close()


@test
def a_note_that_can_be_answered_is_not_held_up_by_a_payment_under_way():
    """Rules D7 and D9. Found by the agent, reading its own fix for hole 44 before it ran it.

    A payment over Lightning for a note is under way, and the note can be answered all the same: its secret was told
    meanwhile, or somebody else has paid its address and that is buried. The answer goes out at once, also when the
    marker is too small to carry it and needs a small coin.
    """
    for how in ("its secret was told", "somebody paid its address"):
        for marker in (1_500, 500):
            W = World(window=30, marker_min=500)
            n, sig, key, s, k = W.live_note()
            coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
            own = W.net.node("a node that holds", own_software=True)
            inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
            W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
            if how == "its secret was told":
                W.D.tell(s)
            else:
                W.chain.faucet(n.pay_spk(), n.amount)
            W.blocks(W.D.reorg_depth)
            d, seen = W.demand(n, sig, k, marker_value=marker, coin=coin), W.chain.height
            W.look()
            assert W.D.flights and W.chain.spender(d.txid, 0) is not None and W.chain.spender(d.txid, 0)[2] == seen + 1, (how, marker)
            assert W.verdict(d) == (SETTLED if how == "its secret was told" else PAID_EARLIER) and W.K.audit() == []
            W.close()


@test
def a_look_costs_no_more_than_its_demands():
    """Rule D8, hole 41. Found by the agent, reading the code again before the sixth review.

    For every note that was due the keeper's software went over every demand that waited, and checked the
    keeper's own signature on its note again. The work of one look grew with the square of the demands:
    512 of them took the better part of a minute on the agent's machine. While a look runs no demand is
    answered, whoever's it is. Whether a transaction is a demand never changes. It is worked out once.
    """
    import driver
    checks = {}
    for many in (20, 60):
        W = World(window=20)
        spk = p2wsh(W.purse_script)
        small = [W.live_note(amount=1_000) for _ in range(many)]
        split = pay_plain([(spk, 100_000)] * many, W.chain.faucet(spk, 10_000_000), W.purse, W.purse_script, spk)
        assert W.chain.submit(split).ok
        W.blocks(W.D.reorg_depth + 1)
        with W.chain.block():
            for i, (n, sig, key, s, k) in enumerate(small):
                assert W.chain.submit(build_demand(n, k, (split.txid, i, 100_000), W.purse, W.purse_script, spk)).ok
        count, real = [0], driver.check_demand
        driver.check_demand = lambda *a: (count.__setitem__(0, count[0] + 1), real(*a))[1]
        try:
            W.look()
            W.blocks(W.D.reorg_depth + 2)
        finally:
            driver.check_demand = real
        assert all(W.paid_to(n) == n.amount for n, sig, key, s, k in small) and W.D.demands == {}, "all paid and answered"
        checks[many] = count[0]
        W.close()
    assert checks[60] <= 3 * checks[20] and checks[20] <= 3 * 20, f"checks in one look and what follows: {checks}"


@test
def a_look_costs_no_more_than_its_demands_when_their_markers_are_small():
    """Rules D8 and D9. Hole 41 once more, found by readers A and B of the sixth review pass (docs/review-6/).

    For every answer that needed a small coin, the software went over every demand that waited, with two questions
    to its node for each: 2,000 such demands cost one look more than a million questions, and it answered 32 of them.
    What the demands need is worked out once for a look now.
    """
    asked = {}
    for many in (20, 60):
        W = World(window=20, marker_min=500)
        spk = p2wsh(W.purse_script)
        n, sig, _key, s, k = W.live_note()
        W.D.tell(s)  # it has ended: every demand on it is answered with its secret, at once
        split = pay_plain([(spk, 20_000)] * many, W.chain.faucet(spk, 2_000_000), W.purse, W.purse_script, spk)
        assert W.chain.submit(split).ok
        W.blocks(W.D.reorg_depth + 1)
        with W.chain.block():
            demands = [W.demand(n, sig, k, marker_value=500, coin=(split.txid, i, 20_000)) for i in range(many)]
        count, chain = [0], W.D.chain

        class Counts:
            def __getattr__(self, name):
                count[0] += 1
                return getattr(chain, name)

        W.D.chain = Counts()
        W.look()
        W.D.chain = chain
        assert [W.verdict(d) for d in demands] == [SETTLED] * many
        asked[many] = count[0]
        W.close()
    assert asked[60] <= 3.5 * asked[20], f"questions to the node in one look: {asked}"


@test
def what_one_request_costs_does_not_grow_with_what_strangers_left():
    """Hole 47, found by reader A of the sixth review pass (docs/review-6/). Of the kind of holes 41 and 42.

    Anyone may show the keeper a secret, and anyone may ask for a deposit note and never pay. Both stay in the books.
    A request that was refused after the books had been told, and every demanded note that could not be paid at a
    look, made the books learn every secret again, and each time they went over every note twice. Nothing was lost
    by it but time, and while the software is busy it answers nobody. The books know now which notes name a hash,
    and a payment that was not made lets them look again at that note's own secrets only.
    """
    class Rows(dict):
        """The keeper's records, which may be looked up and not gone through."""
        def all(self, *_):
            raise AssertionError("the books went over every note they ever signed")
        values = items = keys = __iter__ = all

    W = World(window=16, coins=1, coin=100_000)
    n, n_sig, n_key, n_s, n_k = W.live_note(150_000)  # more than the keeper holds on the chain
    m, _m_sig, m_key, m_s, _m_k = W.live_note(20_000)
    p, _p_sig, p_key, p_s, _p_k = W.live_note(20_000)
    stranger = W.user("stranger")
    for i in range(50):
        W.D.deposit(stranger.pub, 1_000, sha256(b"never paid %d" % i))
        W.D.tell(sha256(b"a secret of nothing %d" % i))
    W.K.recs = Rows(W.K.recs)
    W.D.tell(sha256(b"one more secret of nothing"))
    inv = W.net.node("m's wallet").invoice(m.amount, secret=m_s, final_wait=3)
    W.D.withdraw(m.hash(), inv, signed(m_key, "withdraw", m, invoice_details(inv)))  # over Lightning
    bob = W.user("bob")
    b, _b_sig, b_inv = W.D.deposit(bob.pub, 20_000, sha256(b"bob's release"))  # and one user pays another
    specs = [{"user": p_key.pub, "amount": 20_000, "release": sha256(b"p's new release"), "payout": b_inv.payment_hash,
              "consent": bob.sign_msg(consent_message(b.hash()))}]
    [(c, _c_sig)] = W.D.reissue(p.hash(), specs, signed(p_key, "reissue", p, spec_details(specs)))
    W.D.tell(p_s)
    W.D.pay(c.hash(), b_inv, signed(p_key, "pay", c, invoice_details(b_inv)))
    learned, real = [], W.K.learn
    W.K.learn = lambda secret: (learned.append(secret), real(secret))[1]
    for _ in range(3):  # the same signed request, sent again and again
        assert "do not cover this" in raises(Refused, lambda: W.D.withdraw_on_chain(
            n.hash(), signed(n_key, "withdraw on chain", n, [])))
    d = W.demand(n, n_sig, n_k)
    W.look()  # the keeper cannot pay it, and says so
    assert learned == [n_k] * 2 and W.verdict(d) == OPEN, "the demand's own secret, when it is read and when it is planned for"
    W.K.recs = dict(dict.items(W.K.recs))
    assert [W.K.recs[x.hash()].state for x in (m, p, c, b)] == [DEAD, DEAD, DEAD, LIVE] and W.K.audit() == []
    W.close()


@test
def a_request_reads_what_is_new_and_asks_about_itself():
    """Hole 55, found by the agent, reading the software again before a long run. Of the kind of holes 41, 42 and 47.

    Every request to be paid made the software read as many blocks again as the longest window of any note: for a week
    of blocks with 3,000 transactions in each, three million transactions, for one signed request that is refused and
    can be sent again at once. Every request for new notes asked the Lightning node about every deposit that waits, and
    every payment over Lightning about every payment under way. While the software is busy it answers nobody. Now the
    newest block says whether there is anything new to read, all the way down, and a request asks the node about its own
    payment, or about the invoices it names.
    """
    W = World(window=30, coins=1, coin=100_000)
    n, _n_sig, n_key, _n_s, _n_k = W.live_note(150_000)  # more than the keeper holds on the chain
    small = [W.live_note(1_000) for _ in range(6)]
    own, stranger = W.net.node("a node that holds", own_software=True), W.user("stranger")
    for x, _x_sig, x_key, _x_s, _x_k in small[:3]:
        inv = own.invoice(x.amount, payment_hash=x.release, final_wait=W.D.longest_wait)
        W.D.withdraw(x.hash(), inv, signed(x_key, "withdraw", x, invoice_details(inv)))
    for i in range(5):
        W.D.deposit(stranger.pub, 1_000, sha256(b"never paid %d" % i + stranger.pub))
    W.blocks(1)
    read, asked, blocks_from, node = [], [], W.D.chain.blocks_from, W.D.node

    def counted(start=0):
        for h, block in blocks_from(start):
            read.append(h)
            yield h, block

    class Counts:
        def __getattr__(self, name):
            def call(*args, **kw):
                asked.append((name, len(args[0]) if args and isinstance(args[0], set) else 1))
                return getattr(node, name)(*args, **kw)
            return call

    W.D.chain.blocks_from, W.D.node = counted, Counts()
    ask_n = signed(n_key, "withdraw on chain", n, [])
    for _ in range(5):  # the same signed request, sent again and again
        raises(Refused, lambda: W.D.withdraw_on_chain(n.hash(), ask_n))
    assert read == [], f"nothing was new, and {len(read)} blocks were read"
    W.chain.mine(1)
    for _ in range(5):
        raises(Refused, lambda: W.D.withdraw_on_chain(n.hash(), ask_n))
    assert 30 <= len(read) <= 31, f"one block was new, and {len(read)} were read"
    # A request to Lightning asks about its own payment, and one for new notes about the invoices it names.
    (y, _y_sig, y_key, y_s, _y_k), (z, _z_sig, z_key, _z_s, _z_k), (x, _x_sig, x_key, _x_s, _x_k) = small[3:]
    inv = W.net.node("y's wallet").invoice(y.amount, secret=y_s, final_wait=3)
    W.D.withdraw(y.hash(), inv, signed(y_key, "withdraw", y, invoice_details(inv)))
    assert asked == [("pay", 1), ("payments", 1)] and W.K.recs[y.hash()].state == DEAD, asked
    asked.clear()
    bob = W.user("bob")
    b, _b_sig, b_inv = W.D.deposit(bob.pub, 1_000, sha256(b"bob's release" + bob.pub))
    specs = [{"user": z_key.pub, "amount": 1_000, "release": sha256(b"z's new release" + bob.pub), "payout": b_inv.payment_hash,
              "consent": bob.sign_msg(consent_message(b.hash()))}]
    [(c, _c_sig)] = W.D.reissue(z.hash(), specs, signed(z_key, "reissue", z, spec_details(specs)))
    assert asked == [("invoice", 1), ("invoices_over", 1), ("drop", 1)] and W.K.recs[c.hash()].state == DORMANT, asked
    asked.clear()
    specs = [{"user": x_key.pub, "amount": 1_000, "release": sha256(b"x's new release" + bob.pub)}]
    W.D.reissue(x.hash(), specs, signed(x_key, "reissue", x, spec_details(specs)))
    assert asked == [] and W.K.audit() == [], "it names no invoice of the keeper's, so there is nothing to ask"
    W.close()


@test
def a_request_sees_every_block_that_is_new():
    """Rule D12, the other side of hole 55. A request has the chain read again only if the newest block is another one than
    at the last reading. Its height does not say that: after a reorg another block may stand there. And a block may come
    while the last ones are read, and is new the next time. Here that block holds a demand on a note, and the next request
    would take what the keeper needs to pay it.
    """
    for how in ("another block at the same height", "a block that comes while the last ones are read"):
        W = World(window=30, coins=1, coin=100_000)
        n, _n_sig, n_key, _n_s, _n_k = W.live_note(150_000)  # more than the keeper holds on the chain
        m, m_sig, _m_key, _m_s, m_k = W.live_note(50_000)
        w, _w_sig, w_key, _w_s, _w_k = W.live_note(48_900)  # the keeper can pay m or w, and not both
        theirs, demands = W.chain.faucet(p2wsh(W.purse_script), 100_000), []
        W.blocks(1)
        if how == "another block at the same height":
            W.chain.rewind(W.chain.height - 1)
            demands.append(W.demand(m, m_sig, m_k, coin=theirs))
            assert W.chain.height == W.D.read_to, "no higher than what the keeper has read"
        else:
            blocks_from = W.D.chain.blocks_from

            def and_one_more(start=0):
                yield from blocks_from(start)
                if not demands:
                    demands.append(W.demand(m, m_sig, m_k, coin=theirs))
            W.D.chain.blocks_from = and_one_more
            W.chain.mine(1)
            raises(Refused, lambda: W.D.withdraw_on_chain(n.hash(), signed(n_key, "withdraw on chain", n, [])))
            assert W.chain.height == W.D.read_to + 1, "the block with the demand came while the one before it was read"
        why = raises(Refused, lambda: W.D.withdraw_on_chain(w.hash(), signed(w_key, "withdraw on chain", w, [])))
        assert "D12" in why, (how, why)
        W.tick()
        assert W.answered(demands[0]) == PAID_EARLIER and W.K.audit() == [], how
        W.close()


@test
def a_look_asks_the_node_once_and_not_for_every_note():
    """Rule D8, hole 42. Found by the agent, reading the code again before the sixth review, and measured on LND.

    For every deposit that nobody had paid, the keeper's software asked its Lightning node which invoices
    were paid, at every look, and for every payment under way it asked how that one stood. LND answers
    either with the list of all it has. Anybody may ask for a deposit, as often as they like, for nothing,
    and while a look runs no demand is answered.
    """
    W = World()
    for _ in range(12):
        key = W.user("somebody")
        W.D.deposit(key.pub, 1_000, sha256(b"release" + key.pub), "asked for, and never paid")
    own = W.net.node("a node that holds", own_software=True)
    held = [W.live_note(amount=1_000) for _ in range(6)]
    for x, x_sig, x_key, x_s, x_k in held:
        inv = own.invoice(x.amount, payment_hash=x.release, final_wait=W.D.longest_wait)
        W.D.withdraw(x.hash(), inv, signed(x_key, "withdraw", x, invoice_details(inv)))
    own.settle(held[0][3])
    own.cancel(held[1][0].release)
    n, sig, inv = W.D.deposit(W.user("somebody else").pub, 5_000, sha256(b"paid for"), "paid for")
    assert W.net.node("a wallet").pay(inv).state == SUCCEEDED
    asked, node = [], W.D.node

    class Counts:
        def __getattr__(self, name):
            asked.append(name)
            return getattr(node, name)

    W.D.node = Counts()
    W.look()
    W.D.node = node
    assert W.K.recs[n.hash()].state == LIVE, "the deposit that was paid for is awake"
    assert [W.K.recs[x[0].hash()].state for x in held] == [DEAD, LIVE] + [PAYING] * 4, "one taken, one refused, four under way"
    assert sorted(asked) == ["invoices_over", "payments"], f"the node was asked {len(asked)} times in one look"
    # An invoice that nobody can pay any more is asked about no longer. LND cancels one when its time is up.
    assert len(W.D.deposits) == 12
    for payment_hash in list(W.D.deposits)[:5]:
        node.drop(payment_hash)
    W.look()
    assert len(W.D.deposits) == 7 and all(r.state == DORMANT for r in W.K.recs.values() if r.note.label == "asked for, and never paid")
    W.close()


@test
def a_small_coin_that_was_not_used_is_used_next_time():
    """Rules D8 and D9. An answer with a small marker needs a small coin, which is cut off first. If the keeper's
    node then refuses the answer, at every block, a new coin was cut at every block, each for a fee."""
    W = World(window=20, marker_min=500, coins=1, coin=20_000)
    n, sig, key, s, k = W.live_note()
    W.D.tell(s)
    d = W.demand(n, sig, k, marker_value=500)
    real = W.D.chain.submit

    def refuses_the_answer(tx):
        if any((i.txid, i.vout) == (d.txid, 0) for i in tx.vin):
            from chain import Result
            return Result(False, ["the node refused it for a reason of its own"])
        return real(tx)

    W.D.chain.submit = refuses_the_answer
    could_spend = W.D._can_spend()
    W.tick()
    W.blocks(5)
    W.D.chain.submit = real
    assert W.verdict(d) == OPEN and could_spend - W.D._can_spend() == 930 + 600, "one small coin was cut, and no more"
    W.blocks(1)
    assert W.verdict(d) == SETTLED and W.K.audit() == []
    W.close()


@test
def a_note_that_is_paid_still_needs_its_answer():
    """Rule D12. Found by reader C of the proposal in docs/PAYOUT.md.

    A demand is not over when its note is paid. Its answer comes when the payment is buried, and an
    answer whose marker is too small needs a small coin from the keeper (SPEC 12.14). A request that
    came in between took what was left, the answer could not be made, and a keeper that had paid
    was overdue. What a note may still need, while a demand on it runs, includes its answer.
    """
    W = World(window=16, marker_min=100, coins=1, coin=100_000)
    y, y_sig, y_key, y_s, y_k = W.live_note(50_000)
    q, q_sig, q_key, q_s, q_k = W.live_note(48_400)
    on_y = W.demand(y, y_sig, y_k)  # its marker holds 100 sats
    W.tick()
    assert W.paid_to(y) == y.amount and W.verdict(on_y) == OPEN
    assert "D12" in raises(Refused, lambda: W.D.withdraw_on_chain(q.hash(), signed(q_key, "withdraw on chain", q, [])))
    assert W.answered(on_y) == PAID_EARLIER and W.K.recs[q.hash()].state == LIVE and W.K.audit() == []
    W.close()


@test
def no_payment_starts_that_the_keeper_could_not_pay_for_on_the_chain():
    """Rule D12. A keeper that holds enough on the chain for one note starts one payment over Lightning. The next
    waits until that one is over. Nothing is set aside: what must be left is worked out each time something asks."""
    W = World(coins=1, coin=60_000)
    a, _a_sig, a_key, a_s, _a_k = W.live_note()
    b, _b_sig, b_key, b_s, _b_k = W.live_note()
    own = W.net.node("a node that holds", own_software=True)
    inv_a = own.invoice(a.amount, payment_hash=a.release, final_wait=3)
    W.D.withdraw(a.hash(), inv_a, signed(a_key, "withdraw", a, invoice_details(inv_a)))
    inv_b = W.net.node("b's wallet").invoice(b.amount, secret=b_s, final_wait=3)
    ask_b = signed(b_key, "withdraw", b, invoice_details(inv_b))
    assert "D12" in raises(Refused, lambda: W.D.withdraw(b.hash(), inv_b, ask_b))
    assert "D12" in raises(Refused, lambda: W.D.withdraw_on_chain(b.hash(), signed(b_key, "withdraw on chain", b, [])))
    assert W.K.recs[b.hash()].state == LIVE and W.K.audit() == []
    own.settle(a_s)
    W.tick()
    W.D.withdraw(b.hash(), inv_b, ask_b)
    assert W.K.recs[a.hash()].state == DEAD and W.K.recs[b.hash()].state == DEAD and W.K.audit() == []
    # A demand counts from the block it is in, not from the moment the keeper has dealt with it. A request that
    # reaches the keeper between that block and its next look must leave what the demand needs.
    y, y_sig, y_key, y_s, y_k = W.live_note()
    z, z_sig, z_key, z_s, z_k = W.live_note()
    on_y = W.demand(y, y_sig, y_k)  # in a block, and the keeper has not looked yet
    assert "D12" in raises(Refused, lambda: W.D.withdraw_on_chain(z.hash(), signed(z_key, "withdraw on chain", z, [])))
    inv_z = W.net.node("z's wallet").invoice(z.amount, secret=z_s, final_wait=3)
    assert "D12" in raises(Refused, lambda: W.D.withdraw(z.hash(), inv_z, signed(z_key, "withdraw", z, invoice_details(inv_z))))
    W.tick()
    assert W.paid_to(y) == y.amount and W.answered(on_y) == PAID_EARLIER and W.K.recs[z.hash()].state == LIVE
    assert W.K.audit() == []
    W.close()


@test
def a_payee_silent_past_the_margin_costs_a_default():
    """The limit of rule D5, pinned down. It is not a fault of the driver. It is what the margin is for.

    A payee can go silent, so that a payment is only truly over some blocks after its height, when
    the keeper's node has taken the money back on the chain. If that takes longer than the keeper
    allowed for (`settle_margin`), a demand made at the worst moment runs out first. The keeper then
    has the choice the spec names: a default, or the risk of paying twice. This driver waits.
    """
    W = World(window=12, answer_margin=3, settle_margin=0, reorg_depth=0)  # no reorg kept back: the count is plain
    W.net.late = 4  # blocks after its height before a payment nobody took is truly over
    n, sig, key, s, k = W.live_note()
    payee = W.net.node("payee", own_software=True)
    inv = payee.invoice(n.amount, payment_hash=sha256(b"pp" * 16), final_wait=W.D.longest_wait)
    specs = [{"user": key.pub, "amount": n.amount, "release": sha256(b"rr" * 16), "payout": inv.payment_hash}]
    [(note, nsig)] = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
    W.D.tell(s)
    W.D.pay(note.hash(), inv, signed(key, "pay", note, invoice_details(inv)))
    d = W.demand(note, nsig, s)
    W.tick()
    took = False
    while not took and W.chain.spender(d.txid, 0) is None:
        W.chain.mine(1)
        under_way = W.K.recs[note.hash()].state == PAYING
        took = W.take_back(note, key, d)  # at every block the user is quicker than the keeper
        W.tick()
    assert took and under_way and W.verdict(d) == DEFAULT, "still in flight when the window ended"
    # The same with the margin the silence called for: the keeper refuses the payment at the start.
    W2 = World(window=12, answer_margin=3, settle_margin=4, reorg_depth=0)
    assert W2.D.longest_wait == 5


@test
def a_note_keeps_the_window_it_was_signed_with():
    """Rule D5, for each note. Found by reader C of the fifth review.

    A keeper chooses a longer window for the notes it signs from now on, and starts its software
    again with that setting. Its old notes keep the window they were signed with, and that is the
    one the judge reads. A payment for an old note that is allowed the new window can still be held
    when an answer on that note is due: the user who holds it takes a default from an honest keeper.
    """
    W = World(window=12, answer_margin=3, reorg_depth=0)
    n, sig, key, s, k = W.live_note()
    W.K.window = 40  # the operator's new setting, for the notes signed from now on
    W.D = Driver(W.K, W.D.node, W.D.chain, W.D.coins, 3, 0, 0)  # the keeper's software, started again with it
    own = W.net.node("the user's own node", own_software=True)
    too_long = own.invoice(n.amount, payment_hash=n.release, final_wait=10)
    assert "D5" in raises(Refused, lambda: W.D.withdraw(n.hash(), too_long, signed(key, "withdraw", n, invoice_details(too_long))))
    assert W.K.recs[n.hash()].state == LIVE and own.held(n.release) == []
    fits = W.net.node("the user's wallet").invoice(n.amount, secret=s, final_wait=9)
    W.D.withdraw(n.hash(), fits, signed(key, "withdraw", n, invoice_details(fits)))
    assert W.K.recs[n.hash()].state == DEAD, "the old note's own window still allows nine blocks"
    m, msig, mkey, ms, mk = W.live_note()
    assert m.window == 40
    longer = W.net.node("another wallet").invoice(m.amount, secret=ms, final_wait=30)
    W.D.withdraw(m.hash(), longer, signed(mkey, "withdraw", m, invoice_details(longer)))
    assert W.K.recs[m.hash()].state == DEAD and W.K.audit() == [], "a new note has the new window's time"


@test
def only_the_holder_of_a_note_may_ask():
    """Rule D6, for SPEC 12.16. A stranger who knows a note asks the keeper to act on it."""
    W = World()
    n, sig, key, s, k = W.live_note()
    stranger = Key("a stranger")
    wallet = W.net.node("s-wallet", own_software=True)
    specs = [{"user": stranger.pub, "amount": n.amount, "release": sha256(b"sr" * 16)}]
    inv = wallet.invoice(n.amount, payment_hash=n.release)
    for sig_ in (signed(stranger, "reissue", n, spec_details(specs)), b"", None, signed(key, "withdraw", n, spec_details(specs))):
        assert "D6" in raises(Refused, lambda: W.D.reissue(n.hash(), specs, sig_))
    for sig_ in (signed(stranger, "withdraw", n, invoice_details(inv)), signed(key, "pay", n, invoice_details(inv))):
        assert "D6" in raises(Refused, lambda: W.D.withdraw(n.hash(), inv, sig_))
    assert "D6" in raises(Refused, lambda: W.D.withdraw_on_chain(n.hash(), signed(stranger, "withdraw on chain", n, [])))
    assert "not a note made to pay an invoice" in raises(Refused, lambda: W.D.pay(n.hash(), inv, signed(key, "pay", n, invoice_details(inv))))
    assert "not a note I signed" in raises(Refused, lambda: W.D.withdraw_on_chain(sha256(b"nobody"), b""))
    for unreadable in (7, None, [None], [{}], ["new notes, please"], [{"user": stranger.pub}]):
        assert "K11" in raises(Refused, lambda: W.D.reissue(n.hash(), unreadable, signed(key, "reissue", n, [])))
    assert "K11" in raises(Refused, lambda: W.D.withdraw(n.hash(), "an invoice, as text", signed(key, "withdraw", n, [])))
    assert W.K.recs[n.hash()].state == LIVE and W.K.audit() == [], "none of it changed anything"
    # A signature is for one request. The owner signs a withdrawal to one invoice; it does not fit another.
    mine = W.net.node("my-wallet").invoice(n.amount, secret=s)
    good = signed(key, "withdraw", n, invoice_details(mine))
    assert "D6" in raises(Refused, lambda: W.D.withdraw(n.hash(), inv, good))
    W.D.withdraw(n.hash(), mine, good)
    assert W.K.recs[n.hash()].state == DEAD


@test
def a_request_to_pay_on_the_chain_names_what_it_voids():
    """Rule D6. Found by reader C of the fifth review.

    Paying a note on the chain voids every note made from it (rule K8). A request to do so, signed
    while the note was live and refused that day, stayed good after the owner turned the note into
    new ones, one of them to pay somebody else. Whoever had seen the old request could send it
    again and undo the payment. Now the request names the notes it voids.
    """
    W = World()
    n, sig, key, s, k = W.live_note(amount=100_000)
    early = signed(key, "withdraw on chain", n, [])
    kept, W.D.coins.coins = W.D.coins.coins, []
    assert "do not cover" in raises(Refused, lambda: W.D.withdraw_on_chain(n.hash(), early))
    W.D.coins.coins = kept
    specs = [{"user": key.pub, "amount": 60_000, "release": sha256(b"q1" * 16), "payout": sha256(b"bob's secret")},
             {"user": key.pub, "amount": 40_000, "release": sha256(b"q2" * 16), "label": "change"}]
    [(pay, _), (change, _)] = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
    assert "D6" in raises(Refused, lambda: W.D.withdraw_on_chain(n.hash(), early))
    assert W.K.recs[n.hash()].state == REISSUED and W.paid_to(n) == 0, "the old request changed nothing"
    # The owner may still have the old note paid on the chain, and so void the new ones, by saying so.
    W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, [pay.hash().hex(), change.hash().hex()]))
    W.tick()
    assert W.paid_to(n) == 100_000 and W.K.audit() == []


@test
def every_kind_of_demand_is_answered_in_time():
    """Rule D7. The keeper reads each block, finds the demands on its own notes, and answers as the books plan."""
    W = World()
    R = W.D.reorg_depth
    # owed: the keeper pays at once, with a transaction of its own, and points at it once it is buried
    n, sig, key, s, k = W.live_note()
    d = W.demand(n, sig, k)
    W.tick()
    assert W.paid_to(n) == n.amount, "paid at once"
    paid_in = W.chain.outputs_to(n.pay_spk())[0][3]
    assert paid_in == W.chain.get_tx(d.txid)[1] + 1, "in the block after the demand"
    assert W.verdict(d) == OPEN and W.chain.spender(d.txid, 0) is None, "no pointer at a payment a reorg could take away"
    assert W.answered(d) == PAID_EARLIER and W.chain.spender(d.txid, 0)[2] == paid_in + R + 1
    # demanded again: the payment is buried, so the answer comes at once
    d = W.demand(n, sig, k)
    W.tick()
    assert W.verdict(d) == PAID_EARLIER and W.paid_to(n) == n.amount
    # paid on the chain at the user's own request, then demanded
    n, sig, key, s, k = W.live_note()
    W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
    d = W.demand(n, sig, k)
    W.tick()
    assert W.verdict(d) == OPEN, "rule K9: the demand waits until the payment is buried"
    assert W.answered(d) == PAID_EARLIER and W.paid_to(n) == n.amount
    # turned into a new note, the old one collected on the chain: the new one is void
    n, sig, key, s, k = W.live_note()
    specs = [{"user": key.pub, "amount": n.amount, "release": sha256(b"vr" * 16)}]
    [(new, new_sig)] = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
    d_old = W.demand(n, sig, k)
    W.tick()
    assert W.answered(d_old) == PAID_EARLIER
    W.D.tell(s)
    d_new = W.demand(new, new_sig, s)
    W.tick()
    assert W.verdict(d_new) == VOID and W.K.recs[new.hash()].state == DORMANT and W.paid_to(new) == 0
    # a demand that is not one: nothing is planned, nothing is paid
    n, sig, key, s, k = W.live_note()
    d = W.demand(n, sig, sha256(b"not the secret"))
    W.tick()
    assert W.K.recs[n.hash()].state == LIVE and W.chain.spender(d.txid, 0) is None
    assert W.K.audit() == []


# ------------------------------------------------------------------ found by the third review pass, 1 December 2026


@test
def the_keeper_reads_a_chain_that_was_rewound():
    """Rule D7. A reorg puts a demand into a block at a height the keeper has already read.

    A keeper that only ever reads upward from the last height it saw never sees that demand, and an
    honest keeper that was awake at every block gets a default. Found by a reader of the third pass.
    """
    W = World()
    R = W.D.reorg_depth
    n, sig, key, s, k = W.live_note()
    W.blocks(3)  # blocks of no interest, which the keeper reads
    read_before = W.D.read_to
    assert read_before == W.chain.height
    W.chain.rewind(W.chain.height - 3)  # those blocks are gone
    d = W.demand(n, sig, k)  # and a block that takes their place holds a demand
    assert W.chain.get_tx(d.txid)[1] <= read_before, "the demand sits at a height the keeper has read before"
    W.tick()
    assert W.paid_to(n) == n.amount and W.answered(d) == PAID_EARLIER, "and the keeper still answers it"
    # The answer itself can be undone the same way. The demand is then open again, and the answer is sent again.
    answer = W.chain.spender(d.txid, 0)
    W.chain.rewind(answer[2] - 1)  # the block with the keeper's answer is gone; the demand and the payment stay
    assert W.verdict(d) == OPEN
    W.blocks(1)
    assert W.verdict(d) == PAID_EARLIER and W.chain.spender(d.txid, 0)[0].txid == answer[0].txid and W.K.audit() == []
    assert not any("broke" in line for line in W.D.log)
    # A reorg that takes the demand away, and the keeper's payment with it, and the demand does not come back.
    # The payment is the keeper's own transaction and rests on no demand: it is handed to the chain again.
    n, sig, key, s, k = W.live_note()
    before = W.chain.height
    d = W.demand(n, sig, k)
    W.tick()
    payment = W.K.recs[n.hash()].payout_at[0]
    assert W.paid_to(n) == n.amount and W.K.recs[n.hash()].state == ON_CHAIN
    W.chain.rewind(before)
    assert W.paid_to(n) == 0
    W.blocks(1)
    assert W.K.recs[n.hash()].state == ON_CHAIN and W.paid_to(n) == n.amount and W.chain.get_tx(payment) is not None
    d = W.demand(n, sig, k)
    W.tick()
    assert W.answered(d) == PAID_EARLIER and W.paid_to(n) == n.amount and W.K.audit() == []
    assert not any("broke" in line for line in W.D.log)


@test
def a_payment_that_dropped_out_is_never_called_gone():
    """Rule D7, hole 20. A reorg takes a demand and the keeper's payment out of the chain. Both can come back.

    The keeper's software used to pay inside its answer. That transaction could not go back in while
    the user held the demand back, so the software told the books the payout could never confirm,
    and paid the note a second time by another road: here over Lightning. Then the user sent the
    demand again, and the keeper's own old answer after it. Found by a reader of the proposal in
    docs/TRANSFER.md. Now the keeper pays with a transaction of its own that rests on no demand: it
    is handed to the chain again, it is the only payment of the note the keeper ever signs, and the
    books say "paying on chain" from the moment it is signed.
    """
    W = World()
    n, sig, key, s, k = W.live_note()
    old_coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, from before everything below
    before = W.chain.height
    d = W.demand(n, sig, k, coin=old_coin)
    W.tick()
    assert W.paid_to(n) == n.amount and W.K.recs[n.hash()].state == ON_CHAIN
    payment = W.chain.get_tx(W.K.recs[n.hash()].payout_at[0])[0]
    assert all(W.chain.get_tx(i.txid)[0].vout[i.vout].spk == W.D.coins.spk for i in payment.vin), \
        "the payment spends coins of the keeper's and nothing else"
    W.chain.rewind(before)  # the demand and the payment are gone, and the user holds the demand back
    wallet = W.net.node("the user's wallet")
    inv = wallet.invoice(n.amount, secret=s, final_wait=3)
    ask = signed(key, "withdraw", n, invoice_details(inv))
    assert "paying on chain" in raises(Refused, lambda: W.D.withdraw(n.hash(), inv, ask)), "before the keeper has looked"
    W.blocks(1)
    assert W.K.recs[n.hash()].state == ON_CHAIN and W.paid_to(n) == n.amount, "a payment that was signed is never called gone"
    assert "paying on chain" in raises(Refused, lambda: W.D.withdraw(n.hash(), inv, ask))
    assert wallet.settled == {}, "so no second road is open"
    # The user sends the old demand again. Anybody sends the keeper's payment again: it is in the chain already.
    assert W.chain.submit(d).ok and not W.chain.submit(payment).ok
    W.tick()
    assert W.answered(d) == PAID_EARLIER and W.paid_to(n) == n.amount and W.K.audit() == []
    # The same, and this time the user is quicker than the keeper: the demand is back before it looks.
    m, m_sig, m_key, m_s, m_k = W.live_note()
    old_coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
    before = W.chain.height
    d = W.demand(m, m_sig, m_k, coin=old_coin)
    W.tick()
    W.chain.rewind(before)
    assert W.chain.submit(d).ok
    W.blocks(1)
    assert W.answered(d) == PAID_EARLIER and W.paid_to(m) == m.amount and W.K.audit() == []
    # A second reorg takes the payment out again. It is the same transaction each time it goes back in.
    o, o_sig, o_key, o_s, o_k = W.live_note()
    old_coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
    before = W.chain.height
    d = W.demand(o, o_sig, o_k, coin=old_coin)
    W.tick()
    first = W.K.recs[o.hash()].payout_at
    W.chain.rewind(before)
    W.blocks(1)
    assert W.paid_to(o) == o.amount
    W.chain.rewind(before)
    assert W.paid_to(o) == 0 and W.chain.submit(d).ok
    W.blocks(2)
    assert W.K.recs[o.hash()].payout_at == first and W.paid_to(o) == o.amount
    assert W.answered(d) == PAID_EARLIER and W.paid_to(o) == o.amount and W.K.audit() == []
    assert not any("broke" in line for line in W.D.log)


@test
def an_answer_points_only_at_a_payment_that_is_buried():
    """Rule K7, hole 21. An answer that points at a payment is false the moment a reorg takes the payment and leaves
    the answer.

    A user demands a note twice. The keeper used to pay in its first answer and point at that payment
    in its second. A reorg took all of it out. The user sent the second demand again, and the
    keeper's own second answer, and not the first demand: a pointer in the chain, and no payment.
    Found by the agent while testing the fix for hole 20. For a time a pointer was made to spend a
    coin of the payment. Now the keeper points at a payment only once it is buried as deep as the
    deepest reorg it is built to survive, and no such reorg takes the payment away.
    """
    W = World(window=28, reorg_depth=6)  # built for reorgs of six blocks: on the chain model a transaction is a block
    R = W.D.reorg_depth
    n, sig, key, s, k = W.live_note()
    old_1, old_2 = (W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(2))  # the user's, older than what follows
    before = W.chain.height
    d1 = W.demand(n, sig, k, coin=old_1)
    W.tick()
    d2 = W.demand(n, sig, k, coin=old_2)
    W.tick()
    answers = [spent[0] for spent in (W.chain.spender(d1.txid, 0), W.chain.spender(d2.txid, 0)) if spent is not None]
    assert W.paid_to(n) == n.amount and not answers, "paid at once, and nothing points at the payment while a reorg can take it"
    W.chain.rewind(before)  # a reorg of three blocks takes the payment and both demands out
    assert W.chain.submit(d2).ok  # the user sends the second demand again, and not the first
    for answer in answers:
        W.chain.submit(answer)  # and any answer of the keeper's there had been
    W.chain.mine(3)
    W.tick()
    assert W.paid_to(n) == n.amount, "the keeper's payment is back in the chain"
    assert W.answered(d2) == PAID_EARLIER
    # Now the payment is buried. A reorg as deep as the keeper is built for takes the answer out and cannot reach the
    # payment. Whoever sends the answer again, alone, sends something true.
    answer, answered_in = W.chain.spender(d2.txid, 0)[0], W.chain.spender(d2.txid, 0)[2]
    W.blocks(R - 1)
    W.chain.rewind(W.chain.height - R)
    assert W.chain.height == answered_in - 1 and W.chain.spender(d2.txid, 0) is None and W.paid_to(n) == n.amount
    assert W.chain.submit(answer).ok
    W.chain.mine(R)
    W.tick()
    assert W.verdict(d2) == PAID_EARLIER and W.K.audit() == [] and not any("broke" in line for line in W.D.log)
    W.close()


# ------------------------------------------------------------------ found by the fourth review pass, 1 December 2026


@test
def a_reorg_cannot_shorten_the_time_a_payment_was_given():
    """Rule D5, with reorgs. The keeper starts the longest payment it allows, to a payee that holds it to the end.

    A miner's reorg then puts the user's demand into a block below the height at which the payment
    started. Lightning is not reorged: the payment still ends where it ended. The demand's window
    started earlier than the keeper counted, and the payment outlived it. Found by a reader of the
    fourth pass. The keeper's software now keeps back, from every payment's wait, the depth of the
    deepest reorg it is built to survive, three times: once for this, once for its own payment to
    be buried before the answer points at it, and once for the answer to be buried in time
    (an_answer_is_buried_before_the_take_back_is_valid). So one reorg of twice that depth still
    leaves it in time here, and one of three times that depth does not.
    """
    for depth, survives in ((3, True), (6, True), (9, False)):
        W = World(window=16)
        n, sig, key, s, k = W.live_note()
        coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than any reorg below
        W.blocks(12)
        from receipts import build_demand
        pocket = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))  # signed, kept back
        W.bulletin[pocket.txid] = (n, sig)
        payee = W.net.node("a payee that holds", own_software=True)
        inv = payee.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
        started = W.chain.height
        W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
        W.chain.rewind(started - depth)  # the reorg: the demand goes into the new fork, which grows as tall as the old
        assert W.chain.submit(pocket).ok
        while W.chain.height < started:
            W.blocks(1)
        while W.verdict(pocket) == OPEN:
            W.blocks(1)
            if W.take_back(n, key, pocket):
                break
        assert (W.verdict(pocket) == PAID_EARLIER) == survives, (depth, W.verdict(pocket))
        W.close()
    # A reorg far deeper than the keeper was built for is beyond it, and the test says so: the limit, pinned down.


@test
def an_answer_needs_nothing_to_ride_on():
    """Rule K7, hole 23. Found by both readers of the fourth pass.

    While a pointer had to spend a coin of the payment it pointed at, the keeper remembered one such
    coin for each payment. A reorg took away the answer that had made that coin and kept the payment,
    or took the payment away and the keeper sent it again. Every later answer spent a coin that did
    not exist, and was refused until the payment was buried: no margin left, and a default for a
    quick user. An answer now points only at a payment that is buried, and spends the marker alone.
    """
    W = World(window=16)
    n, sig, key, s, k = W.live_note()
    old = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(3)]  # the user's, older than what follows
    W.blocks(1)
    d1 = W.demand(n, sig, k, coin=old[0])
    W.tick()
    assert W.answered(d1) == PAID_EARLIER
    d2 = W.demand(n, sig, k, coin=old[1])
    W.tick()
    answer = W.chain.spender(d2.txid, 0)
    assert W.verdict(d2) == PAID_EARLIER and len(answer[0].vin) == 1, "the pointer spends the marker and nothing else"
    W.chain.rewind(answer[2] - 2)  # the second demand and its answer are gone; the payment stays
    W.tick()
    d3 = W.demand(n, sig, k, coin=old[2])
    W.tick()
    assert W.verdict(d3) == PAID_EARLIER, "answered at once"
    assert not any("was not accepted" in line for line in W.D.log) and W.K.audit() == []
    # The payment is taken away as well, and the keeper hands it to the chain again. The user's next demand spends
    # the old demand's coin, so that demand can never come back. Found by the other reader of the fourth pass.
    m, m_sig, m_key, m_s, m_k = W.live_note()
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
    W.blocks(1)
    before = W.chain.height
    W.D.withdraw_on_chain(m.hash(), signed(m_key, "withdraw on chain", m, []))
    d1 = W.demand(m, m_sig, m_k, coin=coin)
    W.tick()
    assert W.verdict(d1) == OPEN
    W.chain.rewind(before)  # the payment and the demand are gone: a reorg of two blocks
    d2 = W.demand(m, m_sig, m_k, coin=coin, marker_value=m.marker_min + 1)
    W.tick()
    assert W.paid_to(m) == m.amount and W.answered(d2) == PAID_EARLIER
    assert not any("was not accepted" in line for line in W.D.log) and W.K.audit() == []
    W.close()


@test
def a_small_marker_is_helped_by_a_small_coin():
    """Rules D7 and D9, the dust floor, and hole 25. Found by a reader of the fourth pass. No reorg is needed.

    A marker may be smaller than an answer costs (SPEC 12.14), and the keeper's coins sit at one
    address, so their sizes are public. Once, a payout left no change, and the answer that had to
    ride on that change broke at every block. Every payment of the keeper's leaves a change a node
    will pass on. And an answer whose marker cannot pay its fee and leave the keeper such a coin is
    helped by a small coin, which the keeper first cuts off with a transaction of its own. What an
    answer leaves the keeper is of no use until it is buried, so nothing large goes into one.
    """
    from receipts import FEE
    DUST = 330  # what Bitcoin Core passes on to the keeper's kind of script, seen in node_tests.py section 7
    for change in ("none", "a little"):
        W = World(window=16, marker_min=500)
        amount = 1_000_000 - FEE if change == "none" else 1_000_000 - FEE - DUST - 50
        n, sig, key, s, k = W.live_note(amount=amount)
        coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
        payout = W.chain.get_tx(granted(lambda: W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))))[0]
        assert payout.vout[1].value >= DUST, "every payment leaves a change a node will pass on"
        could_spend = W.D._can_spend()
        d = W.demand(n, sig, k, coin=coin, marker_value=500)
        W.tick()
        assert W.answered(d) == PAID_EARLIER
        answer = W.chain.spender(d.txid, 0)[0]
        assert len(answer.vin) == 2, "the answer is helped by a coin of the keeper's"
        help_ = W.chain.get_tx(answer.vin[1].txid)[0].vout[answer.vin[1].vout].value
        assert help_ <= FEE + DUST and could_spend - W.D._can_spend() <= 2 * FEE + DUST, "a small one, cut off for it"
        assert answer.vout[0].value >= DUST and not any("broke" in line for line in W.D.log), change
        W.close()
    # Hole 38, found by reader B of the proposal in docs/PAYOUT.md, in the code as it stood. An answer to a marker
    # of 100 sats was helped by a whole coin of the keeper's. A reorg then took the demand and the answer out, and
    # the demand was not sent again: the answer could never be in the chain, and a coin that a transaction of the
    # keeper's has spent is never spent again (rule D7). Three such demands, and a keeper with three coins of
    # 1,000,000 could spend nothing. Now each of them costs the keeper the small coin and a fee.
    W = World(window=16, marker_min=100, coins=3)
    n, sig, key, s, k = W.live_note()
    W.D.tell(s)  # the note has ended: a demand on it is answered with its secret
    could_spend = W.D._can_spend()
    for _ in range(3):
        coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
        before = W.chain.height
        d = W.demand(n, sig, k, coin=coin, marker_value=100)
        W.tick()
        assert W.verdict(d) == SETTLED and W.chain.height == before + 2, "the demand, and a block for the coin and the answer"
        W.chain.rewind(before)  # a reorg of two blocks takes all of it out, and the demand does not come back
        W.chain.mine(3)
        W.tick()
    assert could_spend - W.D._can_spend() <= 3 * (2 * FEE + DUST), "three small coins and three fees"
    assert W.K.audit() == [] and not any("broke" in line for line in W.D.log)
    W.close()


@test
def only_a_demand_the_watcher_counts_holds_a_payment_back():
    """Rule D5. Found by a reader of the fourth pass.

    The keeper's software took any transaction shaped like a marker and a tag for a demand, and
    started no payment for the note while it was there. One sat and a tag that opens nothing held a
    note's Lightning withdrawals for a whole window, though the watcher calls it no demand at all
    and the books plan nothing for it. Only a demand the watcher would count holds a payment now:
    in the request that has its block read, and in one that comes after the look at that block.
    """
    from receipts import INVALID, build_demand
    W = World(window=16)
    for looked in (False, True):
        for opens, too_little in ((False, 1), (True, W.K.marker_min - 1)):
            n, sig, key, s, k = W.live_note()
            junk = build_demand(n, k if opens else sha256(b"opens nothing"), W.chain.faucet(p2wsh(W.purse_script), 100_000), W.purse,
                                W.purse_script, p2wsh(W.purse_script), marker_value=too_little)
            assert W.chain.submit(junk).ok
            W.bulletin[junk.txid] = (n, sig)
            if looked:
                W.tick()
            wallet = W.net.node(f"the wallet of {W.n}")
            inv = wallet.invoice(n.amount, secret=s, final_wait=W.D.longest_wait)
            try:
                W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
            except Refused as why:
                raise AssertionError(f"something no watcher counts as a demand held the payment back: {why}") from None
            assert wallet.settled == {n.release: n.amount} and W.K.recs[n.hash()].state == DEAD
            W.tick()
            assert W.verdict(junk) == INVALID and W.K.audit() == []
    W.close()


@test
def no_pointer_at_a_payment_the_user_can_take_away():
    """Rule K7, hole 26. Found by a reader of the fourth pass.

    The user paid its own note's address from a coin of its own, then had the keeper pay the note.
    The keeper's answer to the user's demand pointed at the first payment in the chain, the user's.
    A reorg took both payments away. The user left its own payment out and sent the demand and the
    keeper's answer again: an answer pointing at nothing, signed by a keeper that had paid. Whoever
    made a payment, the keeper points at it only once it is buried as deep as the deepest reorg the
    keeper is built to survive.
    """
    from receipts import pay_note
    W = World(window=20, reorg_depth=4)
    n, sig, key, s, k = W.live_note()
    own, for_demand = (W.chain.faucet(p2wsh(W.purse_script), 200_000) for _ in range(2))
    W.blocks(1)
    before = W.chain.height
    assert W.chain.submit(pay_note(n, own, W.purse, W.purse_script, p2wsh(W.purse_script))).ok  # the user pays itself
    W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
    d = W.demand(n, sig, k, coin=for_demand)
    W.tick()
    spent = W.chain.spender(d.txid, 0)
    assert spent is None and W.paid_to(n) == 2 * n.amount, "neither payment is buried, so nothing points at either"
    W.chain.rewind(before)  # both payments and the demand are gone: a reorg of three blocks
    assert W.chain.submit(d).ok  # the user sends the demand again, and leaves its own payment out
    W.chain.mine(3)
    W.tick()
    assert W.answered(d) == PAID_EARLIER and W.paid_to(n) == n.amount and W.K.audit() == []
    W.close()


@test
def a_coin_a_transaction_of_the_keeper_spent_is_never_spent_again():
    """Rule D7, hole 24. A transaction of the keeper's that a reorg took out can go back in only while its coins
    are unspent. Found by a reader of the fourth pass, when a coin an answer had spent stayed among the keeper's.

    A reorg takes a payment of the keeper's out of the chain. The coin it spent is in the chain
    again, unspent, and for a moment it looks like a coin the keeper could pay with. A request that
    comes before the keeper has looked must not get it: the first payment could then never go back
    in, and its note would be "paying on chain" for ever. A coin that any transaction of the keeper's
    has spent leaves the keeper's coins for good.
    """
    W = World(window=16, coins=1)
    m, m_sig, m_key, m_s, m_k = W.live_note()
    n, n_sig, n_key, n_s, n_k = W.live_note()
    W.D.withdraw_on_chain(m.hash(), signed(m_key, "withdraw on chain", m, []))
    W.chain.rewind(W.chain.height - 1)  # a reorg of one block takes the payment out
    W.chain.mine(2)
    assert W.paid_to(m) == 0
    ask = signed(n_key, "withdraw on chain", n, [])
    if NODE is None:  # on the model the payment is nowhere until the keeper has looked, and neither is its change
        assert "D9" in raises(Refused, lambda: W.D.withdraw_on_chain(n.hash(), ask)), "the keeper's one coin is spoken for"
        W.tick()
        assert W.paid_to(m) == m.amount, "the keeper has looked, and its payment is back in the chain"
    # On a node the payment waits in the mempool, where the reorg put it, and its change can be spent at once.
    second = W.chain.get_tx(W.D.withdraw_on_chain(n.hash(), ask))[0]
    assert second.vin[0].txid == W.K.recs[m.hash()].payout_at[0], "the change of that payment pays the other note"
    assert W.paid_to(n) == n.amount and W.paid_to(m) == m.amount and W.K.audit() == []
    assert not any("did not take" in line for line in W.D.log)
    W.close()


@test
def an_answer_never_leaves_the_keeper_dust():
    """A user picks a marker just over the fee. Answered with the marker alone, the answer's only coin for the keeper
    was a few sats: a node with Bitcoin Core's default policy refuses such an output as dust (node_tests.py section
    7), and the answer would be sent and refused at every block. Found by a reader of the fourth pass. A coin of the
    keeper's now helps any answer that would leave the keeper less than a node passes on."""
    from receipts import FEE
    W = World(window=16, marker_min=500)
    n, sig, key, s, k = W.live_note()
    W.D.tell(s)
    d = W.demand(n, sig, k, marker_value=FEE + 100)
    W.tick()
    assert W.verdict(d) == SETTLED, "the keeper's node took the answer"
    kept = [o.value for o in W.chain.spender(d.txid, 0)[0].vout if o.spk == W.D.coins.spk]
    assert kept and min(kept) >= 330, kept  # 330: node_tests.py section 7


@test
def a_payment_by_somebody_else_counts_once_it_is_buried():
    """Rule K7. A payment by somebody else is pointed at only once a reorg the keeper survives cannot take it away.

    Somebody paid a note's address and the keeper's answer to a demand pointed at that payment. A
    reorg took the payment away, and its maker never sent it again: the user sent the demand and the
    keeper's answer again, and the answer pointed at nothing. A keeper cannot make somebody else's
    payment again. So until such a payment is buried, the keeper pays the note itself. The note is
    owed in its books in any case; the other payment was a gift to the note's holder.
    """
    W = World(window=16)  # built for reorgs of 3 blocks
    R = W.D.reorg_depth
    n, sig, key, s, k = W.live_note()
    for_demand = W.chain.faucet(p2wsh(W.purse_script), 100_000)
    W.blocks(1)
    before = W.chain.height
    W.chain.faucet(n.pay_spk(), n.amount)  # somebody else pays the note's address
    d = W.demand(n, sig, k, coin=for_demand)
    W.tick()
    spent = W.chain.spender(d.txid, 0)
    assert spent is None and W.paid_to(n) == 2 * n.amount, "not buried yet: the keeper pays the note itself, and points at nothing"
    W.chain.rewind(before)  # the other payment, the demand and the keeper's payment are gone; nobody sends the other again
    assert W.chain.submit(d).ok
    W.chain.mine(3)
    W.tick()
    assert W.answered(d) == PAID_EARLIER and W.paid_to(n) == n.amount and W.K.audit() == []
    # Once it is buried, somebody else's payment is pointed at, and the keeper pays nothing.
    m, m_sig, m_key, m_s, m_k = W.live_note()
    W.chain.faucet(m.pay_spk(), m.amount)
    W.blocks(R)
    d = W.demand(m, m_sig, m_k)
    W.tick()
    assert W.verdict(d) == PAID_EARLIER and W.paid_to(m) == m.amount and W.K.audit() == []
    # The same for the payment that voids a note made from another. The user pays the old note's address itself.
    o, o_sig, o_key, o_s, o_k = W.live_note()
    specs = [{"user": o_key.pub, "amount": o.amount, "release": sha256(b"vn" * 16)}]
    [(new, new_sig)] = W.D.reissue(o.hash(), specs, signed(o_key, "reissue", o, spec_details(specs)))
    W.D.tell(o_s)
    W.chain.faucet(o.pay_spk(), o.amount)  # a coin of the user's own to the old note's address: it voids the new note
    d = W.demand(new, new_sig, o_s)
    W.tick()
    assert W.paid_to(new) == new.amount, "not buried yet: the keeper pays the new note"
    assert W.answered(d) == PAID_EARLIER
    p, p_sig, p_key, p_s, p_k = W.live_note()
    specs = [{"user": p_key.pub, "amount": p.amount, "release": sha256(b"vb" * 16)}]
    [(newer, newer_sig)] = W.D.reissue(p.hash(), specs, signed(p_key, "reissue", p, spec_details(specs)))
    W.D.tell(p_s)
    W.chain.faucet(p.pay_spk(), p.amount)
    W.blocks(R)
    d = W.demand(newer, newer_sig, p_s)
    W.tick()
    assert W.verdict(d) == VOID and W.paid_to(newer) == 0 and W.K.audit() == []
    W.close()


@test
def the_keeper_spends_only_coins_that_no_reorg_can_take_away():
    """Rule D9. A coin that somebody sent the keeper a moment ago can go in a reorg. So can what an answer left it.

    A payment that spent such a coin could then never be in the chain, and its note would be "paying
    on chain" for ever. The keeper spends a coin of that kind only once it is buried as deep as the
    deepest reorg it is built to survive.
    """
    W = World(window=16, coins=0)
    R = W.D.reorg_depth
    a, a_sig, a_key, a_s, a_k = W.live_note()
    for_demand = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than what follows
    W.blocks(R)
    before = W.chain.height
    W.give_the_keeper(1_000_000)  # somebody sends the keeper a coin
    d = W.demand(a, a_sig, a_k, coin=for_demand)
    W.tick()
    assert W.paid_to(a) == 0 and W.K.recs[a.hash()].state == LIVE and any("D9" in line for line in W.D.log), \
        "the coin is too new to pay with"
    W.chain.rewind(before)  # a reorg of two blocks takes the coin and the demand away, and the coin is not sent again
    assert W.chain.submit(d).ok
    W.chain.mine(2)
    W.tick()
    assert W.K.recs[a.hash()].state == LIVE and W.K.audit() == [], "nothing was signed that can never be in the chain"
    W.give_the_keeper(1_000_000)
    W.blocks(R)
    assert W.paid_to(a) == a.amount, "a coin that is buried pays"
    assert W.answered(d) == PAID_EARLIER and W.K.audit() == []
    W.close()
    # What an answer leaves the keeper rests on a marker. Here a marker of 1,000,000, on a note that has ended.
    W = World(window=16, coins=0)
    b, b_sig, b_key, b_s, b_k = W.live_note()
    c, c_sig, c_key, c_s, c_k = W.live_note()
    W.D.tell(b_s)
    db = W.demand(b, b_sig, b_k, marker_value=1_000_000, coin=W.chain.faucet(p2wsh(W.purse_script), 2_000_000))
    W.tick()
    assert W.verdict(db) == SETTLED
    dc = W.demand(c, c_sig, c_k)
    W.tick()
    assert W.paid_to(c) == 0 and any("D9" in line for line in W.D.log), "what the answer left is not buried yet"
    W.blocks(W.D.reorg_depth)
    assert W.paid_to(c) == c.amount and W.answered(dc) == PAID_EARLIER and W.K.audit() == []
    W.close()


@test
def one_coin_pays_note_after_note():
    """Rule D9. The change of a payment of the keeper's own is spent at once.

    It is a coin made by a transaction that spent nothing but the keeper's coins. If a reorg takes
    that transaction out, the keeper hands it to the chain again, and the change is there again.
    Before, change was of no use until it was buried, and a keeper with one coin paid one demand in
    every `reorg_depth` blocks: demands that came one after another cost it a default (SPEC 12.20
    as it was).
    """
    W = World(coins=1)
    notes = [W.live_note() for _ in range(4)]
    coins = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in notes]  # the users', older than what follows
    demands, payments = [], []
    for (n, sig, key, s, k), coin in zip(notes, coins):  # a demand, and in the block after it the keeper's payment
        demands.append(W.demand(n, sig, k, coin=coin))
        W.look()
        assert W.paid_to(n) == n.amount, "paid from the change of the payment before, which is two blocks old"
        payments.append(W.chain.get_tx(W.K.recs[n.hash()].payout_at[0])[0])
    for earlier, later in zip(payments, payments[1:]):
        assert [(i.txid, i.vout) for i in later.vin] == [(earlier.txid, 1)], "each spends the change of the one before"
    tip = W.chain.height
    W.chain.rewind(tip - W.D.reorg_depth)  # a reorg of three blocks
    assert W.paid_to(notes[3][0]) == 0, "it takes the last payment out, which rests on the change of the three before"
    for d in demands:
        if W.chain.get_tx(d.txid) is None:
            assert W.chain.submit(d).ok  # the users send again the demands it took out
    W.chain.mine(tip - W.chain.height + 1)
    W.tick()
    assert all(W.paid_to(n) == n.amount for n, sig, key, s, k in notes), "and they go back in, in their order"
    assert [W.answered(d) for d in demands] == [PAID_EARLIER] * 4 and W.K.audit() == []
    assert not any("could not" in line or "broke" in line for line in W.D.log)
    W.close()


@test
def demands_for_more_than_the_keeper_holds_on_the_chain_cost_a_default():
    """The limit of rule D12, pinned down. It is not a fault of the keeper's software: no software pays what is not there.

    Rule D12 keeps a request from taking what notes under demand, or with a payment under way, may
    need. It cannot find money for demands on notes that had neither. How much a keeper holds on the
    chain, and how fast it can bring more, is the keeper's own affair (SPEC 12.20).
    """
    W = World(window=16, coins=1, coin=120_000)
    notes = [W.live_note() for _ in range(4)]  # four notes of 50,000
    demands = [W.demand(n, sig, k) for n, sig, key, s, k in notes]
    W.tick()
    until = max(W.chain.get_tx(d.txid)[1] for d in demands) + W.K.window + 3
    while W.chain.height < until:
        for (n, sig, key, s, k), d in zip(notes, demands):
            if W.chain.spender(d.txid, 0) is None:
                W.take_back(n, key, d)  # each user tries at every block
        W.blocks(1)
    verdicts = [W.verdict(d) for d in demands]
    assert verdicts == [PAID_EARLIER, PAID_EARLIER, DEFAULT, DEFAULT] and W.K.audit() == [], verdicts
    W.close()


@test
def reorgs_that_keep_taking_an_answer_out_cost_a_default():
    """A limit, pinned down. It is not a fault of the keeper's software, and no software could do better.

    One reorg of at most `reorg_depth` blocks cannot take out what is buried that deep, and the
    margins of rule D5 see to it that an answer is buried before the take-back is valid. But a miner
    who makes such a reorg again and again, each time before the keeper's answer is buried and each
    time leaving it out, keeps it out until the window ends, and puts the take-back into the last
    one. That miner is censoring the answer (SPEC 12.11). What is left of the keeper's side: its
    payment is in the chain, because it does not rest on the answer, and a watcher with the chain
    says so next to the default (SPEC section 8).
    """
    W = World(window=16)
    R = W.D.reorg_depth
    n, sig, key, s, k = W.live_note()
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorgs
    W.blocks(5)
    demand = W.demand(n, sig, k, coin=coin)
    W.tick()
    valid_at = W.chain.get_tx(demand.txid)[1] + W.K.window
    take_back = build_default(n, key, (demand.txid, 0, demand.vout[0].value), p2wsh(W.purse_script))
    reorgs, took = 0, False
    while not took:
        assert reorgs < W.K.window, "the miner never got its take-back in"
        while W.chain.spender(demand.txid, 0) is None and W.chain.height + 1 < valid_at:
            W.blocks(1)  # until the keeper's answer is in a block, or the window is all but over
        tip, answer = W.chain.height, W.chain.spender(demand.txid, 0)
        W.chain.rewind(tip - 1 if answer is None else max(answer[2] - 1, tip - R))  # never more than R blocks
        reorgs += 1
        while W.chain.height <= tip:  # the new fork is one block longer, and the answer is left out of it
            if W.chain.height + 1 >= valid_at and not took and W.chain.submit(take_back).ok:
                took = True
            else:
                W.chain.mine(1)
        W.tick()
    W.blocks(3)
    row = [r for r in Watcher(W.chain, W.bulletin).scan() if r["demand_txid"] == demand.txid][0]
    assert row["outcome"] == DEFAULT and reorgs >= 2, (row["outcome"], reorgs)
    assert W.paid_to(n) == n.amount and "had already been paid" in row["detail"], "the payment stands, and a watcher says so"
    assert W.K.audit() == []
    W.close()


@test
def a_demand_on_an_older_note_with_a_longer_window_is_read_again():
    """Rule D7. Hole 50, found by reader B of the sixth review pass (docs/review-6/), and seen by reader A.

    The last blocks are read again at every look, as many as the keeper's window is today. A keeper that has chosen a
    shorter window still owes notes with a longer one. A demand on such a note can lie deeper than today's window and
    need the keeper again: when its software was started again meanwhile, or when a reorg took the answer out and the
    chain refused it once when it was handed over again. It was never read, and ended in a default with blocks and
    money left. As many blocks are read again now as the longest window of any note the keeper has signed.
    """
    for how in ("started again", "a reorg"):
        W = World(window=40, coins=1, coin=10_000 if how == "started again" else 1_000_000)
        R = W.D.reorg_depth
        n, sig, key, s, k = W.live_note()
        if how == "started again":
            d = W.demand(n, sig, k)
            W.blocks(22)
            assert W.verdict(d) == OPEN and W.paid_to(n) == 0, "the keeper holds too little"
            W.K.window = 20
            W.D = Driver(W.K, W.D.node, W.D.chain, W.D.coins, 3, 0, 3)
            W.give_the_keeper(100_000)
            W.blocks(R)
        else:
            own = W.net.node("a node that holds", own_software=True)
            inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
            W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
            d = W.demand(n, sig, k)
            W.K.window = 20
            while W.chain.spender(d.txid, 0) is None:  # the payment is held for 28 blocks, and then the keeper pays and answers
                W.blocks(1)
            answer, real = W.chain.spender(d.txid, 0), W.D.chain.submit
            assert answer[2] - W.chain.get_tx(d.txid)[1] > 20, "deeper than the window of today"
            W.chain.rewind(answer[2] - 1)
            if NODE:  # a node puts what a reorg took out back into its mempool, and the keeper need not hand it over. Not here:
                del NODE.keepers[answer[0].txid]  # the keeper's node has lost it
            W.chain.mine(1)
            refused = []

            def refuses_it_once(tx):
                if tx.txid == answer[0].txid and not refused:
                    refused.append(tx)
                    from chain import Result
                    return Result(False, ["too-large-cluster"])
                return real(tx)
            W.D.chain.submit = refuses_it_once
            W.tick()
            W.D.chain.submit = real
            assert refused, "the answer was handed over again, and refused"
            W.blocks(1)
        assert W.paid_to(n) == n.amount and W.answered(d) == PAID_EARLIER and W.buried_in_time(n, d) and W.K.audit() == []
        W.close()


@test
def a_window_too_short_for_the_reorg_depth_costs_a_default():
    """A limit, pinned down. Found by reader C of the proposal in docs/PAYOUT.md.

    The keeper's software pays at once, points at its payment when that is buried, and wants its
    answer buried before the take-back is valid. After a reorg that put the demand low, that takes
    three times the reorg depth and three blocks. The software does not start with a window under
    that for the notes it signs. A note that was signed with a shorter window, by an earlier setting
    or before `reorg_depth` was raised, keeps the window it has: the software pays it as fast as it
    can, and a second reorg can still put the take-back in.
    """
    for note_window, in_time in ((10, False), (11, False), (12, True)):
        W = World(window=16)
        R = W.D.reorg_depth
        W.K.window = note_window  # this note was signed with an earlier setting
        n, sig, key, s, k = W.live_note()
        W.K.window = 16
        assert n.window == note_window
        again = Driver(W.K, W.D.node, W.D.chain, W.D.coins)  # the software, started over books that hold this note
        assert any("too short" in line and "D5" in line for line in again.log) == (not in_time), "it says so at its start"
        coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorgs
        W.blocks(4)
        kept = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))
        W.bulletin[kept.txid] = (n, sig)
        top = W.chain.height
        W.chain.rewind(top - R)  # the first reorg puts the demand as low as it can
        assert W.chain.submit(kept).ok
        W.chain.mine(R)
        W.tick()
        valid_at = W.chain.get_tx(kept.txid)[1] + note_window
        answered_in = None
        while W.chain.height < valid_at + R and answered_in is None:  # until the answer is all but buried
            spent = W.chain.spender(kept.txid, 0)
            if spent is not None and W.chain.height == spent[2] + R - 1:
                answered_in = spent[2]
            else:
                W.blocks(1)
        assert answered_in is not None and W.paid_to(n) == n.amount
        tip = W.chain.height
        W.chain.rewind(answered_in - 1)  # the second reorg takes the answer out, and puts the take-back in if it is valid
        take_back = build_default(n, key, (kept.txid, 0, kept.vout[0].value), p2wsh(W.purse_script))
        took = False
        while W.chain.height <= tip:
            if W.chain.height + 1 >= valid_at and not took and W.chain.submit(take_back).ok:
                took = True
            else:
                W.chain.mine(1)
        W.tick()
        W.blocks(R + 2)
        assert (W.verdict(kept) == PAID_EARLIER) == in_time and (W.verdict(kept) == DEFAULT) == (not in_time), \
            (note_window, W.verdict(kept))
        assert W.paid_to(n) == n.amount and W.K.audit() == []
        W.close()


@test
def a_keeper_that_has_closed_is_in_default_on_notes_it_paid():
    """A limit, pinned down (SPEC 12.8). A note has no last day, so a keeper can never stop.

    A keeper pays everybody in full and switches its software off for good. Whoever kept an old note can still demand it,
    and nobody is there to show the secret that ended it. Silence has one meaning. The file that shows the default checks
    out. It cost two transactions, and the marker came back. A demand just before, while the keeper was there, was answered.
    """
    W = World()
    n, sig, key, s, k = W.live_note()
    node = W.net.node("wallet-1")
    inv = node.invoice(n.amount, secret=s)
    granted(lambda: W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv))))
    W.tick()
    assert W.K.recs[n.hash()].state == DEAD and node.settled[n.release] == n.amount, "paid in full, over Lightning"
    awake = W.demand(n, sig, k)
    W.tick()
    assert W.verdict(awake) == SETTLED, "while the keeper is there, its answer is the secret"
    d = W.demand(n, sig, k)
    W.chain.mine(n.window - 1)  # and nobody looks at these blocks
    assert W.take_back(n, key, d) and W.verdict(d) == DEFAULT
    good, why = verify_default_proof(build_default_proof(W.chain, n, sig, d.txid), W.chain.merkle_root, keeper=W.keeper_key.pub)
    assert good, why
    W.close()


@test
def a_payment_held_over_lightning_keeps_requests_waiting_and_a_demand_gets_through():
    """The price of rule D12, pinned down. Found by reader C of the proposal in docs/PAYOUT.md.

    A keeper holds less on the chain than it owes. A user with a large note has it paid over
    Lightning to a node of its own, holds the payment as long as rule D5 allows, and starts it again
    each time it runs out. While it is held, what the keeper has on the chain stands behind that
    note, and another user's request to be paid on the chain is refused, for as long as the first
    user likes. It was so before, when a coin was set aside. The other user's way out is to demand:
    a demand is paid as soon as the payment under way is over, and no new payment starts while the
    demand runs. It costs that user a marker (SPEC 12.1).
    """
    W = World(coins=3, coin=100_000)
    R, L = W.D.reorg_depth, W.D.longest_wait
    a, a_sig, a_key, a_s, a_k = W.live_note(280_000)
    b, b_sig, b_key, b_s, b_k = W.live_note(20_000)
    own = W.net.node("the first user's own node", own_software=True)
    inv = own.invoice(a.amount, payment_hash=a.release, final_wait=L)
    ask = signed(a_key, "withdraw", a, invoice_details(inv))
    b_ask = signed(b_key, "withdraw on chain", b, [])
    started = 0
    for _ in range(2 * L):  # twice the longest wait: the payment is started, runs out, and is started again
        try:
            W.D.withdraw(a.hash(), inv, ask)
            started += 1
        except Refused:
            pass
        assert "D12" in raises(Refused, lambda: W.D.withdraw_on_chain(b.hash(), b_ask)), "the request is refused at every block"
        W.blocks(1)
    assert started == 2 and W.paid_to(b) == 0
    on_b = W.demand(b, b_sig, b_k)  # the other user demands
    W.tick()
    while W.K.recs[a.hash()].state == PAYING:
        assert W.paid_to(b) == 0, "the demand waits while the payment under way may need what the keeper has"
        W.blocks(1)
    assert W.paid_to(b) == b.amount, "and is paid in the look in which that payment is over"
    assert "D12" in raises(Refused, lambda: W.D.withdraw(a.hash(), inv, ask)), "the first user's next payment does not start"
    assert W.answered(on_b) == PAID_EARLIER
    assert W.chain.spender(on_b.txid, 0)[2] + R < W.chain.get_tx(on_b.txid)[1] + W.K.window and W.K.audit() == []
    W.close()


@test
def a_request_to_be_paid_on_the_chain_costs_the_keeper_its_fee():
    """An open question, pinned down (SPEC 12.22). Found by the agent, reading the code before the sixth review.

    A user turns a note into twenty small ones, which costs nothing, and asks for each to be paid on the
    chain. The keeper pays the fee of every payment, and nothing in the protocol pays it back: for notes
    of 1,000 sats it is more than half of what the keeper owed. With demands the user pays. A marker
    brings the keeper more than the payment and the answer cost.
    """
    W = World(window=20)
    R = W.D.reorg_depth

    def twenty_small_ones():
        n, sig, key, s, k = W.live_note(20_000)
        specs = [{"user": key.pub, "amount": 1_000, "release": sha256(b"release %d" % i + key.pub)} for i in range(20)]
        kids = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
        W.D.tell(s)  # the old note ends, and the new ones wake
        return key, s, kids

    key, _s, kids = twenty_small_ones()
    had = W.D._can_spend()
    for kid, _sig in kids:
        W.D.withdraw_on_chain(kid.hash(), signed(key, "withdraw on chain", kid, []))
        W.tick()
    assert had - W.D._can_spend() == 20 * (1_000 + 600), "what was owed, and twenty fees"
    key, tag, kids = twenty_small_ones()
    had = W.D._can_spend()
    demands = [W.demand(kid, sig, tag) for kid, sig in kids]
    W.tick()
    assert [W.answered(d, within=20) for d in demands] == [PAID_EARLIER] * 20
    W.blocks(R)  # what the answers left the keeper is buried, and can be spent
    assert had - W.D._can_spend() < 20 * 1_000, "the markers brought more than the fees cost"
    assert W.K.audit() == []
    W.close()


@test
def a_demand_that_turns_up_after_a_request_was_paid_finds_what_is_left():
    """The limit of rule D12, pinned down. Found by reader B of the proposal in docs/PAYOUT.md.

    Rule D12 looks at the chain when a request comes. A demand that is signed and in no block is not
    there to be seen. A keeper that holds less on the chain than its notes add up to pays one note
    on request. A reorg of one block then puts a kept-back demand on another note below that
    payment. On a real chain the two could as well be mined in one block. A payment on the chain
    cannot be taken back, and what is left does not cover the demand. Had the demand been in a block
    when the request came, the request would have been refused, and the demand paid.
    """
    for seen_first in (False, True):
        W = World(window=16, coins=1)  # one coin of 1,000,000, and notes of 400,000 and 700,000
        a, a_sig, a_key, a_s, a_k = W.live_note(400_000)
        b, b_sig, b_key, b_s, b_k = W.live_note(700_000)
        coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorg
        W.blocks(W.D.reorg_depth + 1)
        kept = build_demand(a, a_k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))  # signed, and kept back
        W.bulletin[kept.txid] = (a, a_sig)
        ask = signed(b_key, "withdraw on chain", b, [])
        if seen_first:
            assert W.chain.submit(kept).ok  # the demand is in a block, and the keeper has not dealt with it yet
            assert "D12" in raises(Refused, lambda: W.D.withdraw_on_chain(b.hash(), ask))
        else:
            before = W.chain.height
            payment = W.chain.get_tx(W.D.withdraw_on_chain(b.hash(), ask))[0]
            W.chain.rewind(before)  # one block out, two in: the demand first, then the keeper's payment
            assert W.chain.submit(kept).ok and W.chain.submit(payment).ok
        W.tick()
        take_back = build_default(a, a_key, (kept.txid, 0, kept.vout[0].value), p2wsh(W.purse_script))
        until = W.chain.get_tx(kept.txid)[1] + a.window + 1
        while W.chain.spender(kept.txid, 0) is None and W.chain.height < until:
            W.chain.submit(take_back)  # the user tries at every block
            W.blocks(1)
        W.blocks(W.D.reorg_depth + 2)
        if seen_first:
            assert W.verdict(kept) == PAID_EARLIER and (W.paid_to(a), W.paid_to(b)) == (a.amount, 0)
        else:
            assert W.verdict(kept) == DEFAULT and (W.paid_to(a), W.paid_to(b)) == (0, b.amount)
        assert W.K.audit() == []
        W.close()


@test
def a_coin_is_listed_once():
    """Rule D7, hole 33. Found by reader A of the fifth review.

    An answer that is built twice is the same transaction, with the same coin for the keeper: the
    keeper's signatures are deterministic. The keeper added that coin to its list each time. A
    later payment that no single coin covered took the same coin twice, the chain refused it at
    every block, and the keeper defaulted with the money in hand. A coin is listed once now, and one
    that a transaction of the keeper's has spent never comes back.
    """
    W = World(window=16)
    n, sig, key, s, k = W.live_note(50_000)
    W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
    coin = W.chain.faucet(p2wsh(W.purse_script), 2_000_000)
    W.blocks(4)
    before = W.chain.height
    d = W.demand(n, sig, k, marker_value=1_100_000, coin=coin)  # a marker larger than any coin of the keeper's
    W.tick()
    answer = W.chain.spender(d.txid, 0)[0]
    tip = W.chain.height
    W.chain.rewind(before)  # a reorg of two blocks takes the demand and its answer out
    W.chain.mine(tip - before + 1)
    W.tick()
    assert W.chain.submit(d).ok  # the same demand again; the keeper's answer is the same transaction
    W.tick()
    assert W.chain.spender(d.txid, 0)[0].txid == answer.txid
    assert [c[:2] for c in W.D.coins.coins].count((answer.txid, 0)) == 1, "the coin is listed once"
    W.blocks(4)
    m, m_sig, m_key, m_s, m_k = W.live_note(1_500_000)  # more than any one coin of the keeper's
    dm = W.demand(m, m_sig, m_k)
    W.tick()
    assert W.paid_to(m) == m.amount and W.answered(dm) == PAID_EARLIER and W.K.audit() == []
    assert not any("did not take" in line for line in W.D.log)
    W.close()


@test
def a_transaction_handed_over_with_no_word_back_counts_as_sent():
    """Rule D8, holes 20 and 34. The node takes a transaction of the keeper's, and the reply never reaches the
    keeper's software. Or the node never takes it, and the software is told nothing either.

    The software once took every failure for "nothing was sent", and told the books the note was
    owed again while its payment was in the chain. Later only a note's first payout counted as sent
    with no word back, and an answer did not. Found by a reader of the proposal in docs/TRANSFER.md
    and by reader A of the fifth review. Now every transaction the keeper hands over is dealt with
    in one way. Only a plain no from the chain means that it never left the keeper. Anything else
    counts as sent: the books are told, and the software looks for the transaction at every block
    and hands it over again until it is there.
    """
    def losing(W, which, taken):
        """From now on, the first transaction that `which` picks gets no word back. `taken`: the node took it."""
        real, lost = W.D.chain.submit, []

        def submit(tx):
            if lost or not which(tx):
                return real(tx)
            lost.append(tx)
            if taken:
                real(tx)
            raise TimeoutError("no word back from the node")
        W.D.chain.submit = submit
        return real, lost

    for taken in (True, False):
        for road in ("an answer to a demand", "a withdrawal on the chain"):
            W = World()
            n, sig, key, s, k = W.live_note()
            real, lost = losing(W, lambda tx: any(o.spk == n.pay_spk() for o in tx.vout), taken)
            if road == "an answer to a demand":
                d = W.demand(n, sig, k)
                W.look()
            else:
                W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
            W.D.chain.submit = real
            assert lost and W.paid_to(n) == (n.amount if taken else 0), (taken, road)
            assert W.K.recs[n.hash()].state == ON_CHAIN and W.K.recs[n.hash()].payout_at == (lost[0].txid, 0), (taken, road)
            wallet = W.net.node("the user's wallet")
            inv = wallet.invoice(n.amount, secret=s, final_wait=3)
            raises(Refused, lambda: W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv))))
            assert wallet.settled == {} and W.K.recs[n.hash()].state == ON_CHAIN, "no second road is open"
            W.blocks(1)
            assert W.paid_to(n) == n.amount, "if the node never took it, it is handed over again"
            again = W.demand(n, sig, k)
            W.tick()
            assert W.answered(again) == PAID_EARLIER and W.paid_to(n) == n.amount and W.K.audit() == []
            assert any("no word back" in line for line in W.D.log) and not any("broke" in line for line in W.D.log)
            W.close()
        # The same for an answer, which pays nothing: a pointer, or a secret.
        W = World()
        n, sig, key, s, k = W.live_note()
        W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
        W.blocks(W.D.reorg_depth)
        d = W.demand(n, sig, k)
        real, lost = losing(W, lambda tx: any((i.txid, i.vout) == (d.txid, 0) for i in tx.vin), taken)
        W.look()
        W.D.chain.submit = real
        assert lost and (W.chain.spender(d.txid, 0) is not None) == taken
        W.blocks(1)
        assert W.verdict(d) == PAID_EARLIER and W.chain.spender(d.txid, 0)[0].txid == lost[0].txid, taken
        assert W.K.audit() == [] and not any("broke" in line for line in W.D.log)
        W.close()


@test
def one_demand_that_cannot_be_handled_does_not_stop_the_next():
    """Rules D7 and D8. A marker too small to pay for its own answer, and a demand the software breaks on.

    The keeper's own smallest marker may be less than what an answer costs (SPEC 12.14). The answer
    builder then made an output of less than nothing and broke, at every block, on the same demand,
    and no demand behind it was ever answered. Found by two readers of the third pass.
    """
    W = World(marker_min=500, window=16)
    a, a_sig, a_key, a_s, a_k = W.live_note()
    b, b_sig, b_key, b_s, b_k = W.live_note()
    W.D.tell(a_s)  # note a has ended: a demand on it is answered with its secret
    da = W.demand(a, a_sig, a_k, marker_value=500)  # valid: the note asks for 500, and an answer costs more
    db = W.demand(b, b_sig, b_k)
    W.tick()
    assert W.verdict(da) == SETTLED, "the keeper adds a small coin of its own to carry the answer"
    assert W.paid_to(b) == b.amount and W.answered(db) == PAID_EARLIER and not any("broke" in line for line in W.D.log)
    # And if the software does break on one demand, for whatever reason, it says so and goes on to the next.
    c, c_sig, c_key, c_s, c_k = W.live_note()
    e, e_sig, e_key, e_s, e_k = W.live_note()
    real = W.K.plan_answer
    W.K.plan_answer = lambda h, *rest, **kw: (1 / 0) if h == c.hash() else real(h, *rest, **kw)
    dc, de = W.demand(c, c_sig, c_k), W.demand(e, e_sig, e_k)
    W.tick()
    assert W.paid_to(e) == e.amount and W.paid_to(c) == 0 and W.verdict(dc) == OPEN and any("broke" in line for line in W.D.log)
    W.K.plan_answer = real
    W.blocks(1)
    assert W.paid_to(c) == c.amount, "the demand it broke on was kept, and is paid once the fault is gone"
    assert W.answered(dc) == PAID_EARLIER and W.answered(de) == PAID_EARLIER
    # The worst place to break: after the books were told that a note is being paid on the chain.
    import driver
    f, f_sig, f_key, f_s, f_k = W.live_note()
    could_spend = W.D._can_spend()

    def broken_builder(*a, **kw):
        raise RuntimeError("something nobody planned for")

    builder, driver.pay_plain = driver.pay_plain, broken_builder
    try:
        df = W.demand(f, f_sig, f_k)
        W.tick()
        assert W.K.recs[f.hash()].state == LIVE and W.K.audit() == [], "nothing was signed, and the books know it"
        assert W.verdict(df) == OPEN and W.D._can_spend() >= could_spend, "and no coin was lost on the way"
        assert any("broke" in line and "nobody planned for" in line for line in W.D.log), "and the log says so"
    finally:
        driver.pay_plain = builder
    W.blocks(1)
    assert W.paid_to(f) == f.amount and W.answered(df) == PAID_EARLIER
    # The same while the software is still working out which notes it can pay: here its node does not answer.
    i, i_sig, i_key, i_s, i_k = W.live_note()
    j, j_sig, j_key, j_s, j_k = W.live_note()
    di, dj = W.demand(i, i_sig, i_k), W.demand(j, j_sig, j_k)

    def node_is_away(*_args):
        raise TimeoutError("the node does not answer")

    for step in ("_what_is_due", "_can_spend"):  # the first and the last that the software works out before it signs
        usual = getattr(W.D, step)
        setattr(W.D, step, node_is_away)
        W.D.log.clear()
        W.look()
        setattr(W.D, step, usual)
        assert [W.K.recs[x.hash()].state for x in (i, j)] == [LIVE, LIVE] and W.paid_to(i) + W.paid_to(j) == 0, \
            "nothing was sent for either, and the books know it"
        assert any("the node does not answer" in line for line in W.D.log) and W.K.audit() == []
    W.blocks(1)
    assert W.paid_to(i) == i.amount and W.paid_to(j) == j.amount
    # The chain may refuse a transaction for a reason of its own. A plain no means that it never left the keeper:
    # nothing of it is kept, the note is owed again, and it is paid at the next block.
    g, g_sig, g_key, g_s, g_k = W.live_note()
    real_submit, refused = W.D.chain.submit, []

    def submit_once_refused(tx):
        if not refused and any(o.spk == g.pay_spk() for o in tx.vout):
            refused.append(tx)
            from chain import Result
            return Result(False, ["the node refused it for a reason of its own"])
        return real_submit(tx)

    W.D.chain.submit = submit_once_refused
    dg = W.demand(g, g_sig, g_k)
    W.look()
    W.D.chain.submit = real_submit
    assert refused and W.paid_to(g) == 0 and W.K.recs[g.hash()].state == LIVE and W.K.audit() == []
    assert any("a reason of its own" in line for line in W.D.log)
    W.blocks(1)
    assert W.paid_to(g) == g.amount and W.answered(dg) == PAID_EARLIER
    # A marker too small to carry an answer, and too little of the keeper's to help it.
    h, h_sig, h_key, h_s, h_k = W.live_note()
    W.D.tell(h_s)
    spare, W.D.coins.coins = W.D.coins.coins, []
    W.give_the_keeper(400, coins=3)
    W.chain.mine(W.K.window)  # deep enough to be spent (rule D9), and too little in all to cut a coin from
    dh = W.demand(h, h_sig, h_k, marker_value=500)
    W.tick()
    assert W.verdict(dh) == OPEN and any("could not answer" in line for line in W.D.log)
    W.D.coins.coins += spare
    W.blocks(1)
    assert W.verdict(dh) == SETTLED and W.K.audit() == []
    W.close()


class NoReply:
    """A node that gives no reply to the question with one number, or to that one and all after it. What it was asked
    to do with that question, it did."""

    def __init__(self, real, plan, name):
        self.__dict__.update(_real=real, _plan=plan, _name=name)

    def __getattr__(self, what):
        got = getattr(self._real, what)
        if not callable(got):
            self._plan.ask(f"{self._name}.{what}")
            return got

        def call(*args, **kw):
            does = what in ("submit", "pay", "invoice", "drop")
            if self._plan.down and does:
                raise ConnectionError("the node is down")
            reply = got(*args, **kw) if does else None
            self._plan.ask(f"{self._name}.{what}")
            return reply if does else got(*args, **kw)
        return call


class Plan:
    """Which question gets no reply."""

    def __init__(self, number, stays):
        self.number, self.stays, self.asked, self.down, self.failed = number, stays, 0, False, "nothing"

    def ask(self, what):
        self.asked += 1
        if self.down or self.asked == self.number:
            self.failed, self.down = (what if self.failed == "nothing" else self.failed), self.stays
            raise ConnectionError(f"no reply to {what}")


@test
def nothing_is_paid_twice_whichever_question_gets_no_reply():
    """Rule D8. Hole 48, found by reader B of the sixth review pass (docs/review-6/), and that reader's way of testing.

    The keeper handed a payment to its node, and then asked the node for the height of the chain. If that question got
    no reply, the books were told that nothing had been sent, and every note in the payment was paid again at the next
    look. Nobody had to attack. Holes 20 and 34 were the same fault, where the hand-over itself gets no reply. What the
    keeper is about to hand over counts as sent before it is handed over now, and only a plain no takes that back.

    Here every question to the chain and to the Lightning node gets no reply, one after another, alone and with all the
    questions after it, while the keeper looks at a demand, helps an answer, grants a request and starts a payment.
    """
    def a_demand(W):
        (n, sig, key, s, k), (m, m_sig, m_key, m_s, m_k) = W.live_note(50_000), W.live_note(80_000)
        with W.chain.block():
            coins = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(2)]
        with W.chain.block():
            demands = [(n, W.demand(n, sig, k, coin=coins[0])), (m, W.demand(m, m_sig, m_k, coin=coins[1]))]
        return W.look, [n, m], demands, None

    def a_small_marker(W):
        n, sig, key, s, k = W.live_note(50_000)
        W.D.tell(s)
        return W.look, [n], [(n, W.demand(n, sig, k, marker_value=500))], None

    def a_request(W):
        n, sig, key, s, k = W.live_note(50_000)
        ask = signed(key, "withdraw on chain", n, [])

        def the_other_road():  # whatever the user was told, it tries to be paid over Lightning as well
            inv = W.net.node("w").invoice(n.amount, secret=s, final_wait=3)
            W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
        return lambda: W.D.withdraw_on_chain(n.hash(), ask), [n], [(n, lambda: W.demand(n, sig, k))], the_other_road

    def a_payment(W):
        n, sig, key, s, k = W.live_note(50_000)
        inv = W.net.node("w").invoice(n.amount, secret=s, final_wait=3)
        ask = signed(key, "withdraw", n, invoice_details(inv))
        return (lambda: W.D.withdraw(n.hash(), inv, ask), [n], [(n, lambda: W.demand(n, sig, k))],
                lambda: W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, [])))

    tried = 0
    for scene in (a_demand, a_small_marker, a_request, a_payment):
        number, stays = 0, True
        while True:
            number, stays = (number, True) if not stays else (number + 1, False)
            W = World(window=30, coins=2, marker_min=500)
            act, notes, demands, other_road = scene(W)
            plan, chain, node = Plan(number, stays), W.D.chain, W.D.node
            W.D.chain, W.D.node = NoReply(chain, plan, "chain"), NoReply(node, plan, "node")
            try:
                act()
            except (Refused, ConnectionError, LightningError):
                pass
            W.D.chain, W.D.node = chain, node
            if plan.failed == "nothing":
                W.close()
                break  # the software asked no more questions than that
            tried += 1
            W.blocks(1)
            if other_road is not None:
                try:
                    other_road()
                except Refused:
                    pass
            demands = [(n, d() if callable(d) else d) for n, d in demands]
            W.blocks(W.D.reorg_depth + 3)
            where = f"{scene.__name__}: no reply to question {number}, {plan.failed}" + (", and to none after it" if stays else "")
            for n in notes:
                over_lightning = sum(p.amount for p in W.net.payments if p.payer == "keeper" and p.state == SUCCEEDED
                                     and p.payment_hash in n.settle_hashes())
                assert W.paid_to(n) + over_lightning <= n.amount, f"{where}: a note of {n.amount} had {W.paid_to(n)} paid on the " \
                                                                  f"chain and {over_lightning} over Lightning"
            assert all(W.verdict(d) in GOOD for _n, d in demands) and W.K.audit() == [], where
            W.close()
    assert tried > 100, f"only {tried} failures were tried"

    # And when the hand-over is cut off by something that is no failure of the node's: a task that is cancelled.
    class Cancelled(BaseException):
        pass

    W = World(window=30, coins=2)
    n, sig, key, s, k = W.live_note(50_000)
    ask, real = signed(key, "withdraw on chain", n, []), W.D.chain.submit

    def cancelled(tx):
        assert real(tx).ok
        raise Cancelled()

    W.D.chain.submit = cancelled
    raises(Cancelled, lambda: W.D.withdraw_on_chain(n.hash(), ask))
    W.D.chain.submit = real
    assert "cannot be paid" in raises(Refused, lambda: W.D.withdraw_on_chain(n.hash(), ask)), "it was sent, as far as anybody knows"
    assert W.answered(W.demand(n, sig, k)) == PAID_EARLIER and W.paid_to(n) == n.amount and W.K.audit() == []
    W.close()


@test
def a_note_that_cannot_be_paid_now_does_not_keep_the_next_from_being_paid():
    """Rules D7 and D8. One transaction pays every note that is due, the one whose window ends first before the
    others. A note the keeper cannot pay now, for want of money, must not hold up a later one that it can pay."""
    W = World(window=16, coins=1, coin=100_000)
    big, big_sig, big_key, big_s, big_k = W.live_note(200_000)
    small, small_sig, small_key, small_s, small_k = W.live_note(50_000)
    on_big = W.demand(big, big_sig, big_k)  # demanded first, so its window ends first
    on_small = W.demand(small, small_sig, small_k)
    W.tick()
    assert W.paid_to(small) == small.amount and W.paid_to(big) == 0 and W.K.recs[big.hash()].state == LIVE
    assert any("could not pay a demand" in line for line in W.D.log)
    assert W.answered(on_small) == PAID_EARLIER and W.verdict(on_big) == OPEN
    W.give_the_keeper(200_000)  # the keeper brings what the large note needs
    W.blocks(W.D.reorg_depth)
    assert W.paid_to(big) == big.amount and W.answered(on_big) == PAID_EARLIER and W.K.audit() == []
    W.close()


@test
def a_note_bigger_than_any_one_coin_is_still_paid():
    """Rule D7. The keeper holds enough in all, and no single coin of it covers the note.

    The payment was built from one coin. Its change came out below nothing and the builder broke, after
    the books had been told the note was being paid on the chain. They waited for ever for a payment
    that was never sent. Found by two readers of the third pass.
    """
    W = World(coin=30_000, coins=8, window=16)
    n, sig, key, s, k = W.live_note(amount=50_000)
    d = W.demand(n, sig, k)
    W.tick()
    assert W.paid_to(n) == n.amount and W.answered(d) == PAID_EARLIER and W.K.audit() == []
    m, m_sig, m_key, m_s, m_k = W.live_note(amount=50_000)
    W.D.withdraw_on_chain(m.hash(), signed(m_key, "withdraw on chain", m, []))
    assert W.K.recs[m.hash()].payout_at is not None and W.paid_to(m) == m.amount
    # Not enough in all: nothing is signed, the books are told so, and the note is paid when coins are there.
    held_back, W.D.coins.coins = W.D.coins.coins[1:3], W.D.coins.coins[:1]
    big, big_sig, big_key, big_s, big_k = W.live_note(amount=60_000)
    d = W.demand(big, big_sig, big_k)
    W.tick()
    assert W.verdict(d) == OPEN and W.K.recs[big.hash()].state == LIVE and any("could not pay" in line for line in W.D.log)
    W.D.coins.coins += held_back
    W.blocks(1)
    assert W.paid_to(big) == big.amount and W.answered(d) == PAID_EARLIER
    assert W.K.audit() == [] and not any("broke" in line for line in W.D.log)
    W.close()


@test
def no_payment_starts_while_a_demand_on_the_note_is_running():
    """Rule D5. The longest wait was counted from now. A demand may have been running for some time.

    A paying answer could not be sent, for want of a coin, so the note was owed again while its demand
    ran on. The user then asked for a Lightning withdrawal with the longest wait the keeper allows, to
    a node of its own, and held the payment until the marker could be taken back. Found by a reader of
    the third pass.
    """
    W = World(window=16)
    n, sig, key, s, k = W.live_note()
    spare, W.D.coins.coins = W.D.coins.coins, []
    d = W.demand(n, sig, k)
    W.tick()
    W.blocks(2)
    assert W.verdict(d) == OPEN and W.K.recs[n.hash()].state == LIVE, "nothing to pay with yet"
    own = W.net.node("the user's own node", own_software=True)
    inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
    assert "D5" in raises(Refused, lambda: W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv))))
    assert W.K.recs[n.hash()].state == LIVE and own.held(n.release) == []
    W.D.coins.coins = spare
    W.blocks(1)
    assert W.paid_to(n) == n.amount and W.answered(d) == PAID_EARLIER and not W.take_back(n, key, d)
    W.close()


@test
def a_request_that_cannot_be_read_changes_nothing():
    """Rule D8. An invoice with a field of the wrong kind, in a request its owner has signed.

    The software told the books a payment was starting, and then broke on the field. Only a refusal
    was undone, so the note stayed "paying" for ever with no payment anywhere. Found by a reader of
    the third pass.
    """
    from lightning import Invoice
    W = World()
    n, sig, key, s, k = W.live_note()
    for field, wrong in (("final_wait", None), ("final_wait", "10"), ("final_wait", 0), ("final_wait", True),
                         ("amount", "50000"), ("amount", 0), ("amount", 5.0), ("payment_hash", n.release.hex()),
                         ("payment_hash", n.release[:31]), ("payee", None), ("payee", "")):
        inv = Invoice(**{**dict(payee="some node", payment_hash=n.release, amount=n.amount, final_wait=6), field: wrong})
        try:
            sig_ = signed(key, "withdraw", n, invoice_details(inv))
        except Exception:
            sig_ = b""  # a request so broken that nobody could sign for it
        assert "K11" in raises(Refused, lambda: W.D.withdraw(n.hash(), inv, sig_)), (field, wrong)
        assert W.K.recs[n.hash()].state == LIVE and W.D.flights == {}, (field, wrong)
    d = W.demand(n, sig, k)
    W.tick()
    assert W.paid_to(n) == n.amount and W.answered(d) == PAID_EARLIER and W.K.audit() == []


@test
def a_keeper_with_no_coin_left_does_not_lose_its_books():
    """Rule D7. A keeper that cannot pay on the chain right now must not end up believing that it did."""
    W = World()
    n, sig, key, s, k = W.live_note()
    spare, W.D.coins.coins = W.D.coins.coins, []
    assert "do not cover" in raises(Refused, lambda: W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, [])))
    assert W.K.recs[n.hash()].state == LIVE and W.K.audit() == [], "nothing was signed, so the note is owed as before"
    d = W.demand(n, sig, k)
    W.tick()
    assert W.verdict(d) == OPEN and W.K.recs[n.hash()].state == LIVE and any("could not pay" in line for line in W.D.log)
    W.D.coins.coins = spare  # a coin arrives while the window still runs
    W.blocks(1)
    assert W.paid_to(n) == n.amount and W.answered(d) == PAID_EARLIER and W.K.audit() == []
    # and a window that leaves no time for any payment is refused when the keeper's software starts
    assert "D5" in raises(Refused, lambda: Driver(W.K, W.net.node("keeper"), W.D.chain, W.D.coins, answer_margin=W.K.window))


@test
def the_stand_in_for_lightning_keeps_to_the_specifications():
    """lightning.py, rule by rule. What it lets each side do is what the driver's tests are worth."""
    W = World()
    payee, payer, own = W.net.node("payee"), W.net.node("payer"), W.net.node("own", own_software=True)
    secret = sha256(b"a payee's secret")
    assert "a secret or a payment hash" in raises(LightningError, lambda: payee.invoice(5000))
    assert "a secret or a payment hash" in raises(LightningError, lambda: payee.invoice(5000, secret=secret, payment_hash=sha256(secret)))
    for odd in (secret[:31], secret + b"\x00", b""):  # a payment preimage is 32 bytes (BOLT 3)
        assert "32 bytes" in raises(LightningError, lambda: payee.invoice(5000, secret=odd))
        assert "32-byte" in raises(LightningError, lambda: own.settle(odd))
    inv = payee.invoice(5000, secret=secret)
    assert "already has an invoice" in raises(LightningError, lambda: payee.invoice(7000, secret=secret))
    assert "needs an amount" in raises(LightningError, lambda: payer.pay(payee.invoice(None, secret=sha256(b"open")), amount=None))
    assert "needs an amount" in raises(LightningError, lambda: payer.pay(inv, amount=0))
    # what an honest payee's node refuses (BOLT 4): too little, more than twice, and an invoice it does not know
    for amount, why in ((4999, "less than the invoice asks"), (10_001, "more than twice")):
        p = payer.pay(inv, amount=amount)
        assert p.state == FAILED and why in p.why and p.secret is None, (amount, p)
    from lightning import Invoice
    unknown = payer.pay(Invoice("payee", sha256(b"never issued"), 5000))
    assert unknown.state == FAILED and "no such invoice" in unknown.why
    nobody = payer.pay(Invoice("no such node", sha256(secret), 5000))
    assert nobody.state == FAILED
    good = payer.pay(inv, amount=10_000)  # up to twice is taken
    assert good.state == SUCCEEDED and good.secret == secret and payee.settled == {inv.payment_hash: 10_000}
    # a payee with its own software holds whatever arrives, of any size, and decides later
    held = own.invoice(5000, payment_hash=sha256(b"x" * 32))
    small = payer.pay(held, amount=1)
    assert small.state == IN_FLIGHT and own.held(held.payment_hash) == [small]
    assert own.settle(b"x" * 32) == 1 and small.state == SUCCEEDED and small.secret == b"x" * 32
    # a payment nobody takes is over at its height, and cannot be taken after it
    late = own.invoice(5000, payment_hash=sha256(b"y" * 32), final_wait=3)
    p = payer.pay(late)
    W.blocks(3)
    assert p.state == FAILED and "before its height" in p.why and own.settle(b"y" * 32) == 0
    # a node may drop an invoice nobody has paid: a payment for it then fails like one for any unknown hash (BOLT 4)
    gone = payee.invoice(5000, secret=sha256(b"dropped"))
    payee.drop(gone.payment_hash)
    payee.drop(gone.payment_hash)  # twice is no error
    late = payer.pay(gone)
    assert late.state == FAILED and "no such invoice" in late.why and late.secret is None
    assert "already paid" in raises(LightningError, lambda: payee.drop(inv.payment_hash)), "a paid invoice cannot be dropped"
    waiting = own.invoice(5000, payment_hash=sha256(b"w" * 32))
    held_one = payer.pay(waiting)
    own.drop(waiting.payment_hash)
    assert held_one.state == FAILED and own.settle(b"w" * 32) == 0, "and a payment that waited for it goes back"
    # a node on the route learns the secret when the payee takes the money (BOLT 2)
    routed = payer.pay(own.invoice(5000, payment_hash=sha256(b"z" * 32)), through=["a hop"])
    own.settle(b"z" * 32)
    assert W.net.node("a hop").learned == {routed.payment_hash: b"z" * 32}


@test
def a_wallet_that_takes_less_than_its_invoice_gives_its_note_away():
    """Rule U8, shown. Taking a payment locked to a note's release hash opens the secret that ends the note.

    A keeper that wants the secret cheaply sends one sat. A wallet whose node keeps to BOLT 4 and whose
    invoice states the amount refuses it. A wallet that takes whatever arrives has ended its own note
    for one sat, and the judge cannot tell: the secret does open `release`.
    """
    from receipts import answer_with_secret
    for careless in (False, True):
        W = World()
        n, sig, key, s, k = W.live_note()
        wallet = W.net.node("the user's wallet", own_software=careless)
        inv = wallet.invoice(n.amount, payment_hash=n.release) if careless else wallet.invoice(n.amount, secret=s)
        cheat = W.net.node("a keeper that cheats").pay(inv, amount=1)
        if careless:
            wallet.settle(s)  # "money arrived for my invoice", says the careless wallet, and takes it
            assert cheat.state == SUCCEEDED and cheat.secret == s and wallet.settled == {n.release: 1}
            d = W.demand(n, sig, k)
            marker = (d.txid, 0, d.vout[0].value)
            assert W.chain.submit(answer_with_secret(n, W.keeper_key, marker, cheat.secret, W.D.coins.spk)).ok
            assert W.verdict(d) == SETTLED, "the user was paid one sat, and the record says the note was settled"
        else:
            assert cheat.state == FAILED and cheat.secret is None and wallet.settled == {}


# ------------------------------------------------------------------ one user of a keeper pays another


def alice_and_bob(W, pay_amount=60_000):
    """Alice holds a live note of 100,000. Bob asks the keeper for a note of 60,000 and its invoice.

    Returns Alice's note with all she knows of it, Bob's the same way with his invoice, and the request
    for new notes that Alice would sign: one that is to pay Bob's invoice, and her change.
    """
    a, a_sig, a_key, a_s, a_k = W.live_note(amount=100_000)
    bob, b_s = W.user("bob"), sha256(b"bob's release secret")
    b, b_sig, inv = W.D.deposit(bob.pub, 60_000, sha256(b_s), "bob's note")
    consent = bob.sign_msg(consent_message(b.hash()))  # Bob hands this to Alice with the invoice (rule D6)
    specs = [{"user": a_key.pub, "amount": pay_amount, "release": sha256(b"p" * 32), "payout": inv.payment_hash, "label": "pays bob",
              "consent": consent},
             {"user": a_key.pub, "amount": 100_000 - pay_amount, "release": sha256(b"c" * 32), "label": "change"}]
    return (a, a_sig, a_key, a_s, a_k), (b, b_sig, bob, b_s, inv), specs


@test
def one_user_pays_another_through_the_keepers_own_invoice():
    """Rules K14 and D10, for SPEC 12.12 and hole 8. Alice pays an invoice. Bob is paid on an invoice.

    The invoice is the keeper's own, so the keeper pays it by opening its secret. Bob ends up with a
    plain deposit note, which names no address of Alice's. The attack of hole 8, Alice paying her own
    old address and taking the coin back, voids her own change and leaves Bob's note alone.
    """
    W = World()
    (a, a_sig, a_key, a_s, a_k), (b, b_sig, bob, b_s, inv), specs = alice_and_bob(W)
    from wallet import promise_or_gift
    assert promise_or_gift(b, b_sig, invoice_hash=inv.payment_hash, invoice_amount=inv.amount, invoice_text=inv.description,
                           keeper=W.keeper_key.pub, user=bob.pub, release=sha256(b_s), min_window=6,
                           my_hashes=[sha256(b_s)]) == [], \
        "Bob reads his invoice against his note before he hands it to anybody (rule U10)"
    (p, p_sig), (c, c_sig) = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
    # From the moment Alice's pay note is signed, nobody can pay that invoice from outside.
    outside = W.net.node("somebody outside").pay(inv)
    assert outside.state == FAILED and "no such invoice" in outside.why and outside.secret is None
    W.tick()
    assert W.K.recs[b.hash()].state == DORMANT and W.D.proof_of_payment(p.hash()) is None
    pay_request = signed(a_key, "pay", p, invoice_details(inv))
    assert "K14" in raises(Refused, lambda: W.D.pay(p.hash(), inv, pay_request)), "Alice has not opened her old secret yet"
    W.D.tell(a_s)
    assert "D6" in raises(Refused, lambda: W.D.pay(p.hash(), inv, signed(Key("a stranger"), "pay", p, invoice_details(inv))))
    from lightning import Invoice
    other = Invoice(inv.payee, sha256(b"some other invoice"), inv.amount)
    assert "D2" in raises(Refused, lambda: W.D.pay(p.hash(), other, signed(a_key, "pay", p, invoice_details(other))))
    dearer = Invoice(inv.payee, inv.payment_hash, inv.amount + 1)
    assert "D3" in raises(Refused, lambda: W.D.pay(p.hash(), dearer, signed(a_key, "pay", p, invoice_details(dearer))))
    broken = Invoice(inv.payee, inv.payment_hash, inv.amount, final_wait=None)
    assert "K11" in raises(Refused, lambda: W.D.pay(p.hash(), broken, b""))
    assert W.K.recs[p.hash()].state == LIVE and W.K.recs[b.hash()].state == DORMANT, "none of that changed anything"
    W.D.pay(p.hash(), inv, pay_request)
    k = W.D.proof_of_payment(p.hash())
    assert k is not None and sha256(k) == b.activate == p.payout and W.D.activation_secret(b.hash()) == k
    assert [W.K.recs[x.hash()].state for x in (a, p, c, b)] == [DEAD, DEAD, LIVE, LIVE] and W.K.audit() == []
    assert W.net.payments[-1] is outside, "and nothing was sent over Lightning"
    assert W.net.node("somebody outside").pay(inv).state == FAILED, "the invoice stays dropped"
    # Hole 8's attack: Alice pays her own old address with a coin of her own.
    W.chain.faucet(a.pay_spk(), a.amount)
    d_bob = W.demand(b, b_sig, k)
    W.blocks(W.D.reorg_depth)
    d_alice, d_change = W.demand(p, p_sig, a_s), W.demand(c, c_sig, a_s)
    W.blocks(1)
    assert W.answered(d_bob) == PAID_EARLIER, "Bob's note is paid, whatever Alice does"
    d_bob_again = W.demand(b, b_sig, k)
    W.blocks(1)
    assert W.verdict(d_bob_again) == PAID_EARLIER
    assert W.verdict(d_alice) == SETTLED, "a demand on Alice's pay note is answered with the secret that paid Bob"
    assert W.verdict(d_change) == VOID, "what Alice voided is a note of her own"
    assert W.paid_to(b) == b.amount and W.K.audit() == [] and not any("broke" in line for line in W.D.log)

    # Somebody outside paid the invoice first: the deposit is collected, and no note can name it any more.
    W = World()
    (a, a_sig, a_key, a_s, a_k), (b, b_sig, bob, b_s, inv), specs = alice_and_bob(W)
    assert W.net.node("somebody outside").pay(inv).state == SUCCEEDED  # and the keeper's software has not looked yet
    assert "K5" in raises(Refused, lambda: W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs))))
    assert W.K.recs[b.hash()].state == LIVE and W.K.recs[a.hash()].state == LIVE and W.K.audit() == []

    # A request that the books refuse costs Bob nothing: his invoice is dropped only for a note that is signed.
    for why, bad_specs, stranger in (("K14", None, False), ("K3", "too much", False), ("D6", None, True)):
        W = World()
        (a, a_sig, a_key, a_s, a_k), (b, b_sig, bob, b_s, inv), specs = alice_and_bob(W, pay_amount=60_000 if stranger else 50_000)
        if bad_specs:
            specs = [dict(specs[0], amount=60_000), dict(specs[1], amount=50_000)]
        signer = Key("a stranger") if stranger else a_key
        assert why in raises(Refused, lambda: W.D.reissue(a.hash(), specs, signed(signer, "reissue", a, spec_details(specs)))), why
        assert W.net.node("somebody outside").pay(inv).state == SUCCEEDED, f"a request refused under {why} took Bob's invoice away"
        W.tick()
        assert W.K.recs[b.hash()].state == LIVE
    # The same from a user who holds only a note that was never paid for: refused, and Bob's invoice stands.
    W = World()
    (a, a_sig, a_key, a_s, a_k), (b, b_sig, bob, b_s, inv), specs = alice_and_bob(W)
    eve = W.user("eve")
    e, e_sig, e_inv = W.D.deposit(eve.pub, 60_000, sha256(b"eve's release"), "never paid for")
    grab = [{"user": eve.pub, "amount": 60_000, "release": sha256(b"g" * 32), "payout": inv.payment_hash}]
    assert "K1" in raises(Refused, lambda: W.D.reissue(e.hash(), grab, signed(eve, "reissue", e, spec_details(grab))))
    assert W.net.node("somebody outside").pay(inv).state == SUCCEEDED

    # A user with a live note of the same size has seen Bob's invoice, as any node on a Lightning route can, and
    # names it, to go no further: Bob's invoice would be dead, and every new one after it. It needs Bob's consent,
    # signed by the key of his note (rule D6). Found by a reader of the proposal, who also proposed this fix.
    W = World()
    (a, a_sig, a_key, a_s, a_k), (b, b_sig, bob, b_s, inv), specs = alice_and_bob(W)
    m, m_sig, m_key, m_s, m_k = W.live_note(amount=60_000)
    _other, other_sig, _ = W.D.deposit(m_key.pub, 60_000, sha256(b"m" * 32), "another note")
    for consent in (None, b"", m_key.sign_msg(consent_message(b.hash())), bob.sign_msg(consent_message(_other.hash())),
                    bob.sign_msg(request_message("reissue", b.hash(), [])), "a consent, as text"):
        grab = [{"user": m_key.pub, "amount": 60_000, "release": sha256(b"g" * 32), "payout": inv.payment_hash, "consent": consent}]
        assert "D6" in raises(Refused, lambda: W.D.reissue(m.hash(), grab, signed(m_key, "reissue", m, spec_details(grab))))
    assert inv.payment_hash in W.net.node("keeper").invoices and not W.K.named, "Bob's invoice stands"
    assert W.K.recs[m.hash()].state == LIVE and W.K.audit() == []
    (p, p_sig), (c, c_sig) = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
    W.D.tell(a_s)
    W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
    assert W.K.recs[b.hash()].state == LIVE, "and Alice, who has the consent, pays him as before"
    # Whoever Bob gave his consent to can still name his invoice and go no further. That is the payer he chose.


@test
def an_invoice_the_keeper_has_paid_inside_stays_out_of_reach():
    """Rule D10. The keeper's node must not take a second payment for an invoice that a note is to pay.

    A real node may take a payment for a hash it has been paid for before (BOLT 4 leaves that open).
    If the keeper's node took one for an invoice that a note of the keeper's had paid, or was about
    to pay, the one secret would have two payers: Alice's note would end, and the money for Bob's
    note would have come from somebody else. So the invoice is dropped at the node before the note
    is signed, and a node refuses a payment for a hash it does not know.
    """
    W = World()
    (a, a_sig, a_key, a_s, a_k), (b, b_sig, bob, b_s, inv), specs = alice_and_bob(W)
    (p, p_sig), (c, c_sig) = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
    assert inv.payment_hash not in W.net.node("keeper").invoices and inv.payment_hash not in W.D.deposits
    crowd = W.net.node("somebody outside")
    for moment in ("before Alice opens her secret", "after it", "after the keeper has paid"):
        tried = crowd.pay(inv)
        W.tick()
        assert tried.state == FAILED and tried.secret is None, moment
        assert W.net.node("keeper").settled.get(inv.payment_hash, 0) == 0, moment
        if moment == "before Alice opens her secret":
            W.D.tell(a_s)
        elif moment == "after it":
            W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
    assert [W.K.recs[x.hash()].state for x in (p, b)] == [DEAD, LIVE] and W.K.audit() == []
    # And if the node will not drop it, no note is signed.
    W = World()
    (a, a_sig, a_key, a_s, a_k), (b, b_sig, bob, b_s, inv), specs = alice_and_bob(W)
    W.net.node("keeper").drop = lambda payment_hash: (_ for _ in ()).throw(LightningError("the node is not answering"))
    assert "D10" in raises(Refused, lambda: W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs))))
    assert W.K.recs[a.hash()].state == LIVE and not W.K.named and W.K.audit() == []


# ------------------------------------------------------------------ a random attacker against the keeper's software




INSIDE = [0]  # how often the random attacker got an invoice of the keeper's own paid
REORGS = [0]  # how often it made a reorg


SPARE, SQUEEZED = [10 ** 9], [0]  # the fewest blocks to spare that any answer had, and how often the clock was squeezed


GRANTED, AFFORDED = [0], [0]  # requests that a keeper that holds little has granted, and demands it held enough for when it looked


def attack_the_driver_once(rng: random.Random, steps: int, miner_leaves_out: bool = False, keeper_is_poor: bool = False):
    """One random attack on a keeper that is awake at every block. Returns (sats in, sats out, demands judged, defaults).

    The attacker is every user, every payee and every stranger. Users pay deposits in full, short or
    never. They ask for withdrawals and payments with invoices of the wrong hash, the wrong amount and
    waits that are too long. They pay each other through the keeper's own invoices, leave steps out,
    and have somebody outside pay the same invoice before, between and after. Payees run their own software: they hold a payment, take it at the last
    moment, or refuse it. Anyone demands any note at any time, as often as they like, and tries to take
    the marker back. Blocks pass when the attacker says so.

    Checked after every move: the keeper has paid out no more than it took in, its books pass their
    own audit, and no demand that a watcher would count stands unanswered past its window. At the end
    every such demand has a verdict that clears the keeper. And every answer is buried before the
    user's take-back is valid, with a block to spare (rule D5). Left to chance the attacker did not
    reach that limit, so one of its moves is the worst that is known against the clock: a demand kept
    back, a payment held to its last block, and a reorg that puts the demand below the payment's start.

    In half the runs the keeper looks again after every move. In the other half it looks only when a
    block arrives, which is all that rule D7 asks, and requests reach it in between. What it paid on
    the chain is counted on the chain, from the transactions that spent its coins, and not from what
    its books believe. Reorgs are among the moves, never deeper than the keeper's software is built
    to survive, and anybody may send again any transaction that was ever in a block: a user's old
    demand, the keeper's own old answer, a payment somebody made and dropped.

    There are two kinds of miner (SPEC 12.11). The first puts into a new fork what the blocks it
    replaces held, block for block. Users are still against the keeper there: a demand that was
    signed and kept back goes into the lowest new block, a user holds a transaction of its own back,
    and where a user's take-back is valid the miner takes it in place of the keeper's answer. With that miner no demand
    may end in a default. The second, `miner_leaves_out`, leaves out of a new fork whatever it
    likes, the keeper's payments and answers too. That miner can make the keeper late, and a demand
    may then end in a default. Nothing else may go wrong: no note is paid twice, no answer of the
    keeper's is false, and its books check.

    And there are two kinds of keeper. The first has far more on the chain than it is ever asked for,
    so rule D12 decides nothing. The second, `keeper_is_poor`, holds about as much as two or three
    notes, some of its markers are too small to carry an answer, and its users ask for payments all the
    time. What every note with a demand or a payment under way may need is reckoned here, from the chain.
    No request that is granted may leave the keeper with less. A demand is paid for in the first look at
    which the keeper holds enough for it and for all that is due before it, and what it leaves is enough
    for a note that is due before it and cannot be paid yet (rule D12). A demand that waited while the
    keeper held less than that is excused: it was short through no fault of its own.

    Either keeper changes, now and then, the window it signs its notes with. A note keeps its own.
    """
    W = (World(window=rng.choice([14, 16, 20, 30]), tag=f"fz{rng.randrange(10 ** 9)}", marker_min=rng.choice([1500, 500]),
               coins=rng.choice([1, 2, 3]), coin=rng.choice([40_000, 70_000, 110_000])) if keeper_is_poor
         else World(window=rng.choice([14, 16, 20, 30]), tag=f"fz{rng.randrange(10 ** 9)}"))
    every_move = rng.random() < 0.5  # does the keeper look after every move, or only at every block (rule D7)?
    first_block = looked_at = W.chain.height  # nothing below this height pays a note
    keeper_node, crowd = W.net.node("keeper"), W.net.node("crowd", own_software=True)
    honest_wallet = W.net.node("an honest wallet")
    mine = {}  # note hash -> what its user knows: note, sig, key, release secret, tag secret, payout secret
    unpaid = []  # (invoice, note hash) of deposits not paid yet
    held = []  # secrets of payments the crowd is holding as payee
    demands = []  # (demand tx, note hash)
    count = [0]
    seen = {}  # txid -> every transaction that was ever in a block: anybody may send it again
    pockets = []  # (demand tx, note hash): demands a user has signed and keeps back, to put into a reorg's new fork
    scanned = [first_block]  # blocks up to this height have been looked through for `seen`
    keepers = set()  # the id of every transaction the keeper's software has handed to the chain
    miners_doing = (DEFAULT, OVERDUE) if miner_leaves_out else ()  # what a miner can do that leaves the keeper's transactions out

    coins = []  # the users' coins for their demands, which are older than what they do with them

    excused = set()  # demands that waited at a look at which the keeper held too little for them and for all that was due before

    def means():
        """What the keeper can spend. For every note with a demand waiting or a payment over Lightning under way, what it
        may need and the block in which the first of its windows ends, or None if nobody has demanded it. And every
        demand that waits: its transaction's id, its note, and the block in which its window ends. From the chain and the
        notes, not by the keeper's sums."""
        small = {c[:2] for c in W.D.coins.small}  # cut off for answers, and for nothing else
        # What went into an answer that a reorg took out for good is unspent again, and the keeper never puts it into
        # another transaction (rule D7). Read from what was ever in a block, and not from the keeper's list.
        signed_away = {(i.txid, i.vout) for tx in seen.values() if tx.txid in keepers for i in tx.vin}
        coins = [value for txid, vout, value, height in W.chain.outputs_to(W.D.coins.spk)
                 if value > 250 and (txid, vout) not in small | signed_away and W.chain.spender(txid, vout) is None
                 and ((txid, vout) in W.D.coins.own or W.chain.height - height >= W.D.reorg_depth)]
        waiting, each = {}, []
        for d, dh in demands:
            got = W.chain.get_tx(d.txid)
            if got is not None and got[1] <= W.chain.height and W.chain.spender(d.txid, 0) is None \
                    and Watcher(W.chain, W.bulletin).judge(d, got[1])["outcome"] in (OPEN, OVERDUE):
                end = got[1] + mine[dh]["note"].window
                waiting.setdefault(dh, []).append((end, d.vout[0].value))
                each.append((d.txid, dh, end))

        def need(h):
            r = W.K.recs[h]
            old = W.K.recs.get(r.note.parent)  # the note this one replaced: if that was paid on the chain, this one is void (rule K8)
            over = (r.payout_at is not None or any(x in W.K.secrets for x in r.note.settle_hashes())
                    or old is not None and old.payout_at is not None)
            helped = max(sum(sats < 930 for _end, sats in waiting.get(h, [])), r.note.marker_min < 930)
            return (0 if over else r.note.amount + 930) + helped * 1_860
        return (sum(coins) - 250 * (len(coins) - 1) if coins else 0), {
            h: (need(h), min(end for end, _sats in waiting[h]) if h in waiting else None) for h in set(W.D.flights) | set(waiting)}, each

    if keeper_is_poor:
        real_look = W.look

        def look(request=None):
            have, needs, each = means()
            must = {txid: h for txid, h, end in each if have >= sum(sats for sats, e in needs.values() if e is not None and e <= end)}
            excused.update(txid for txid, _h, _end in each if txid not in must)
            paid = {h for h, r in W.K.recs.items() if r.payout_at is not None}
            real_look(request)
            for txid, h in must.items():
                AFFORDED[0] += 1
                assert W.chain.spender(txid, 0) is not None or W.K.recs[h].state not in (LIVE, REISSUED), \
                    "a demand was due, the keeper held enough for it and for all that was due before, and did not pay it"
            now = [needs[h][1] for h, r in W.K.recs.items() if r.payout_at is not None and h not in paid and needs.get(h, (0, None))[1] is not None]
            if now:  # notes that were paid for a demand, and not on request
                last = max(now)
                left, needs, _each = means()
                first = sum(needs[h][0] for h in W.D.flights if needs[h][1] is not None and needs[h][1] < last)
                assert left >= first, f"paying for a demand left {left} sats where notes that are due before it may need {first}"

        def watched(request):
            def ask(*args):
                answer = request(*args)
                GRANTED[0] += 1
                left, needs, _each = means()
                everything = sum(sats for sats, _end in needs.values())
                assert left >= everything, f"a request was granted and left {left} sats where {everything} may be needed"
                return answer
            return ask
        W.look, W.D.withdraw, W.D.withdraw_on_chain = look, watched(W.D.withdraw), watched(W.D.withdraw_on_chain)

    def a_coin():
        """A coin for a demand. The keeper looks at every block, so no move may make two: the coins are there before."""
        if not coins:
            spk = p2wsh(W.purse_script)
            with W.chain.block():
                split = pay_plain([(spk, 100_000)] * 30, W.chain.faucet(spk, 3_100_000), W.purse, W.purse_script, spk)
                assert W.chain.submit(split).ok
            coins.extend((split.txid, i, 100_000) for i in range(30))
            W.tick()
            W.blocks(W.D.reorg_depth)
        return coins.pop()

    def look_through():
        scanned[0] = min(scanned[0], W.chain.height)
        for _h, block in W.chain.blocks_from(scanned[0] + 1):
            for tx in block:
                if not tx.is_coinbase:  # a block reward belongs to its block: nobody can send it again
                    seen[tx.txid] = tx
        scanned[0] = W.chain.height

    def in_chain(tx):
        return W.chain.get_tx(tx.txid) is not None

    def fresh(tag):
        count[0] += 1
        return sha256(b"%s %d" % (tag, count[0]))

    def owner_signs(h, verb, details, wrong=False):
        key = Key("a stranger") if wrong else mine[h]["key"]
        return key.sign_msg(request_message(verb, h, details))

    def consent_of(dh):
        """The payee's consent to be paid by a note (rule D6). Sometimes missing, sometimes signed by somebody else."""
        roll = rng.random()
        key = mine[dh]["key"] if roll < 0.9 else Key("a stranger")
        return None if roll > 0.95 else key.sign_msg(consent_message(dh))

    def pay_inside(h):
        inv, dh = mine[h]["inside"]
        W.D.pay(h, inv, owner_signs(h, "pay", invoice_details(inv), wrong=rng.random() < 0.05))
        k = W.D.proof_of_payment(h)
        assert k is not None and sha256(k) == mine[dh]["note"].activate and W.D.activation_secret(dh) == k, \
            "the keeper said it paid an invoice of its own, and the payee's note did not wake"
        mine[dh]["tag"] = k  # the payee is told, and can demand its note from now on
        INSIDE[0] += 1

    def check():
        # Money, deposit by deposit. Everything paid for a deposit, or for any note made from it, is
        # counted against what that one deposit brought in. A total over all deposits would let one
        # note be paid twice as long as some other note was still owed.
        took_in, paid_out = 0, 0
        first = {}
        for h, r in W.K.recs.items():  # notes are filed in the order they were made, parents first
            first[h] = first[r.note.parent] if r.note.parent is not None else h

        def top(h):
            """The deposit whose money stands behind note h. A deposit that a note of the keeper's own paid
            for brought in nothing itself: the money behind it is the money behind the note that paid."""
            d = first[h]
            payer = W.K.named.get(W.K.recs[d].note.activate)
            return top(payer) if payer is not None and W.K.recs[d].note.activate in W.K.secrets else d

        root = {h: top(h) for h in W.K.recs}
        paid = {}
        for p in W.net.payments:
            if p.payer == "keeper" and p.state == SUCCEEDED:
                for_note = [h for h, r in W.K.recs.items() if r.paying == p.payment_hash or p.payment_hash in r.note.settle_hashes()]
                assert for_note, "the keeper paid an invoice that no note of its own names"
                paid[root[for_note[0]]] = paid.get(root[for_note[0]], 0) + p.amount
        # On the chain: what transactions that spent a coin of the keeper's have put at each note's address.
        # A payout the books have on record counts in full even while it is not in the chain.
        address, on_chain = {r.note.pay_spk(): h for h, r in W.K.recs.items()}, {}
        for _height, block in W.chain.blocks_from(first_block):
            for tx in block:
                to_notes = [(address[o.spk], o.value) for o in tx.vout if o.spk in address]
                if to_notes and any((got := W.chain.get_tx(i.txid)) is not None and got[0].vout[i.vout].spk == W.D.coins.spk
                                    for i in tx.vin):
                    for h, value in to_notes:
                        on_chain[h] = on_chain.get(h, 0) + value
        for h, r in W.K.recs.items():
            sats = max(on_chain.get(h, 0), r.note.amount if r.payout_at is not None else 0)
            if sats:
                paid[root[h]] = paid.get(root[h], 0) + sats
        for h, r in W.K.recs.items():
            if r.note.parent is None:
                came_in = keeper_node.settled.get(r.note.activate, 0)
                took_in, paid_out = took_in + came_in, paid_out + paid.get(h, 0)
                assert paid.get(h, 0) <= came_in, \
                    f"a deposit that brought in {came_in} sats has had {paid.get(h, 0)} paid out for it"
        wrong = W.K.audit()
        assert not wrong, f"the books contradict their own rules: {wrong[0]}"
        broke = [line for line in W.D.log if "broke" in line]
        assert not broke, f"the keeper's software {broke[0]}"
        judge = Watcher(W.chain, W.bulletin)
        for d, h in demands:
            if not in_chain(d):
                continue  # a reorg took it away; it may be sent again
            row = judge.judge(d, W.chain.get_tx(d.txid)[1])
            if d.txid in excused and row["outcome"] in (DEFAULT, OVERDUE):
                continue
            assert row["outcome"] not in (DEFAULT, BAD_ANSWER, OVERDUE) or row["outcome"] in miners_doing, \
                f"an honest keeper that was awake got: {row['outcome']}: {row['detail']}"
            if not miner_leaves_out and d.txid not in excused and row["outcome"] in GOOD:
                # What rule D5 promises for a keeper that looks at every block: the answer is buried before the user's
                # take-back is valid, with a block to spare. A default needs one reorg more, so a late answer by
                # itself would read as a good verdict here.
                spare = row["demand_height"] + mine[h]["note"].window - (row["answer_height"] + W.D.reorg_depth) - 1
                SPARE[0] = min(SPARE[0], spare)
                assert spare >= 1, f"an answer was buried with {spare} blocks to spare before its take-back was valid"
        return took_in, paid_out

    def reorg(depth, first=None):
        """A reorg of `depth` blocks. `first`: a demand, and its note, that goes into the lowest new block for sure."""
        look_through()
        keepers.update(W.D.sent)
        if W.chain.height - depth > first_block:
            top = W.chain.height
            old = [[tx for tx in block if not tx.is_coinbase] for _h, block in W.chain.blocks_from(top - depth + 1)]
            W.chain.rewind(top - depth)
            REORGS[0] += 1
            # The new fork has a block for every block it took away, and one more, as Bitcoin wants, so that
            # no reorg reaches deeper than `reorg_depth` below any tip the keeper saw (found by reader A of
            # the fifth review: shorter forks let reorgs add up). Each new block holds what the block it
            # stands for held, or less. What is left out may be sent again later.
            for place, block in enumerate(old + [[]]):
                before = W.chain.height
                with W.chain.block():
                    if place == 0 and first is not None and W.chain.submit(first[0]).ok:
                        demands.append(first)
                    if place == 0:  # demands that users signed and kept back go in as low as they can (hole 22)
                        for tx, ph in list(pockets):
                            if rng.random() < 0.7 and W.chain.submit(tx).ok:
                                pockets.remove((tx, ph))
                                demands.append((tx, ph))
                    for tx in block:
                        if miner_leaves_out:  # a miner in league with the user leaves out what it likes
                            if rng.random() < 0.6:
                                W.chain.submit(tx)
                            continue
                        # A miner that leaves nothing of the keeper's out. A user may hold a transaction of
                        # its own back; what rested on it cannot go in then. And where a user's take-back
                        # is valid, it goes in and the keeper's answer cannot (hole 29).
                        if tx.txid not in keepers:
                            if rng.random() < 0.8:
                                W.chain.submit(tx)
                            continue
                        answered = [(d, dh) for d, dh in demands if in_chain(d)
                                    and any((i.txid, i.vout) == (d.txid, 0) for i in tx.vin)]
                        if answered and rng.random() < 0.5:
                            d, dh = answered[0]
                            if W.chain.height + 1 >= W.chain.get_tx(d.txid)[1] + mine[dh]["note"].window:
                                assert not W.take_back(mine[dh]["note"], mine[dh]["key"], d) or d.txid in excused, \
                                    "a reorg took the keeper's answer out when the user's take-back was valid already"
                        W.chain.submit(tx)
                if W.chain.height == before:
                    W.chain.mine(1)  # a block with nothing in it is a block all the same
            assert W.chain.height == top + 1

    moves = ["deposit", "deposit", "pay deposit", "reissue", "reissue", "tell", "withdraw", "withdraw", "pay", "pay",
             "decide", "decide", "on chain", "demand", "demand", "demand", "blocks", "blocks", "take back", "stranger",
             "inside", "inside", "pay a user", "pay a user", "reorg", "reorg", "again", "again", "pocket", "squeeze", "window", "race"]
    if keeper_is_poor:
        moves += 3 * ["deposit", "withdraw", "withdraw", "on chain", "on chain", "demand", "demand", "race"]
    for _ in range(steps):
        move = rng.choice(moves)
        h = rng.choice(list(mine)) if mine else None
        try:
            if move == "deposit":
                key, s = W.user("fz-user"), fresh(b"release")
                if rng.random() < 0.1:
                    W.D.tell(s)  # the secret is shown first; a note on it would be born ended, so none is signed
                n, sig, inv = W.D.deposit(key.pub, rng.randint(1_000, 60_000), sha256(s), "d")
                mine[n.hash()] = dict(note=n, sig=sig, key=key, release=s, tag=None, payout=None)
                roll = rng.random()
                if roll < 0.65:
                    p = crowd.pay(inv)
                    mine[n.hash()]["tag"] = p.secret
                elif roll < 0.8:
                    crowd.pay(inv, amount=rng.choice([1, n.amount - 1, n.amount // 2 or 1]))  # short: it fails
                    unpaid.append((inv, n.hash()))
                else:
                    unpaid.append((inv, n.hash()))
            elif move == "pay deposit" and unpaid:
                inv, nh = unpaid.pop(rng.randrange(len(unpaid)))
                p = crowd.pay(inv)
                if p.state == SUCCEEDED:
                    mine[nh]["tag"] = p.secret
            elif move == "reissue" and h:
                parts, left = [], mine[h]["note"].amount
                for _i in range(rng.randint(1, 3)):
                    a = rng.randint(1_000, max(1_000, left)) if rng.random() < 0.9 else left + rng.randint(1, 5)
                    left = max(0, left - a)
                    s, ps = fresh(b"release"), (fresh(b"payee") if rng.random() < 0.5 else None)
                    parts.append((a, s, ps, None))
                if unpaid and rng.random() < 0.4:
                    # One new note is to pay the invoice of a deposit nobody has paid: another user of this keeper.
                    inv, dh = rng.choice(unpaid)
                    a = mine[dh]["note"].amount if rng.random() < 0.8 else rng.randint(1_000, 60_000)
                    parts[-1] = (a, parts[-1][1], None, (inv, dh))
                specs = [{"user": mine[h]["key"].pub, "amount": a, "release": sha256(s),
                          "payout": to[0].payment_hash if to else sha256(ps) if ps else None,
                          "consent": consent_of(to[1]) if to else None} for a, s, ps, to in parts]
                kids = W.D.reissue(h, specs, owner_signs(h, "reissue", spec_details(specs), wrong=rng.random() < 0.1))
                for (c, csig), (a, s, ps, to) in zip(kids, parts):
                    mine[c.hash()] = dict(note=c, sig=csig, key=mine[h]["key"], release=s, tag=mine[h]["release"],
                                          payout=ps, inside=to)
            elif move == "inside" and h and mine[h].get("inside"):
                pay_inside(h)
            elif move == "pay a user" and h:
                # The whole path in one move: another user asks for a deposit note, the holder of note h has that
                # invoice paid from it, opens the old secret, and asks for the payment. Somebody outside may pay
                # the same invoice at any point. Any step may be left out; what follows must be refused or come out whole.
                amount = rng.randint(1_000, max(1_000, mine[h]["note"].amount))
                key, s_b = W.user("fz-user"), fresh(b"release")
                b, b_sig, inv = W.D.deposit(key.pub, amount, sha256(s_b), "d")
                mine[b.hash()] = dict(note=b, sig=b_sig, key=key, release=s_b, tag=None, payout=None)
                outside_at = rng.choice([None, None, None, 0, 1, 2])
                if outside_at == 0 and crowd.pay(inv).state == SUCCEEDED:
                    mine[b.hash()]["tag"] = inv_secret = W.D.K.deposit_secret(b.hash())
                parts = [(amount if rng.random() < 0.9 else amount + rng.choice([-1, 1, 1000]), fresh(b"release"), (inv, b.hash()))]
                if mine[h]["note"].amount - amount >= 1_000 and rng.random() < 0.9:
                    parts.append((mine[h]["note"].amount - amount, fresh(b"release"), None))
                specs = [{"user": mine[h]["key"].pub, "amount": a, "release": sha256(s),
                          "payout": to[0].payment_hash if to else None,
                          "consent": consent_of(to[1]) if to else None} for a, s, to in parts]
                kids = W.D.reissue(h, specs, owner_signs(h, "reissue", spec_details(specs)))
                for (c, csig), (a, s, to) in zip(kids, parts):
                    mine[c.hash()] = dict(note=c, sig=csig, key=mine[h]["key"], release=s, tag=mine[h]["release"],
                                          payout=None, inside=to)
                if outside_at == 1:
                    late = crowd.pay(inv)
                    assert late.state != SUCCEEDED, "somebody outside paid an invoice that a note of the keeper's was to pay"
                if rng.random() < 0.9:
                    W.D.tell(mine[h]["release"])
                if rng.random() < 0.9:
                    pay_inside(kids[0][0].hash())
                if outside_at == 2:
                    late = crowd.pay(inv)
                    assert late.state != SUCCEEDED, "somebody outside paid an invoice the keeper had paid inside"
            elif move == "window":
                W.K.window = rng.choice([14, 16, 20, 30])  # what the keeper signs its notes with from now on
            elif move == "tell" and h:
                W.D.tell(rng.choice([mine[h]["release"]] + ([mine[h]["payout"]] if mine[h]["payout"] else [])))
            elif move in ("withdraw", "pay") and h:
                m = mine[h]
                n, secret = m["note"], (m["release"] if move == "withdraw" else m["payout"])
                if secret is None:
                    continue
                roll = rng.random()
                amount = n.amount if roll > 0.2 else rng.choice([None, n.amount + 1, n.amount - 1, 2 * n.amount, 1])
                longest = W.D.longest_wait_for(n.window)
                wait = rng.choice([1, 3, longest, longest, longest + 1, 18, 80])
                if rng.random() < 0.35 and move == "withdraw":
                    inv = honest_wallet.invoice(amount, secret=fresh(b"wrong") if rng.random() < 0.1 else secret, final_wait=wait)
                else:
                    wrong_hash = rng.random() < 0.1
                    inv = crowd.invoice(amount, payment_hash=sha256(fresh(b"wrong") if wrong_hash else secret), final_wait=wait)
                    if not wrong_hash:
                        held.append(secret)
                sig = owner_signs(h, move, invoice_details(inv), wrong=rng.random() < 0.05)
                (W.D.withdraw if move == "withdraw" else W.D.pay)(h, inv, sig)
            elif move == "decide" and held:
                secret = held.pop(rng.randrange(len(held)))
                if rng.random() < 0.6:
                    crowd.settle(secret)
                else:
                    crowd.cancel(sha256(secret))
            elif move == "on chain" and h:
                voids = [c.hex() for c in W.K.recs[h].children] if rng.random() < 0.9 else []  # or an old request
                W.D.withdraw_on_chain(h, owner_signs(h, "withdraw on chain", voids, wrong=rng.random() < 0.05))
            elif move == "demand" and h:
                m = mine[h]
                tag = m["tag"] if m["tag"] is not None and rng.random() < 0.95 else fresh(b"guess")
                if len(tag) == 32:
                    demands.append((W.demand(m["note"], m["sig"], tag, coin=a_coin()), h))
            elif move == "race" and h and mine[h]["tag"] is not None and len(mine[h]["tag"]) == 32:
                # A demand is in a block, and a request about another note reaches the keeper before it has looked. The
                # tag may open the secret that wakes the demanded note for the first time (hole 45).
                m, other, coin = mine[h], rng.choice(list(mine)), a_coin()
                demands.append((W.demand(m["note"], m["sig"], m["tag"], coin=coin), h))

                def ask():
                    try:
                        W.D.withdraw_on_chain(other, owner_signs(other, "withdraw on chain",
                                                                 [c.hex() for c in W.K.recs[other].children]))
                    except Refused:
                        pass
                W.net.on_block()
                W.look(ask)
            elif move == "blocks":
                W.blocks(rng.randint(1, 3))
            elif move == "take back" and demands:
                d, dh = rng.choice(demands)
                if in_chain(d):
                    took = W.take_back(mine[dh]["note"], mine[dh]["key"], d)
                    valid = Watcher(W.chain, W.bulletin).judge(d, W.chain.get_tx(d.txid)[1])["outcome"]
                    assert not took or valid != DEFAULT or miner_leaves_out or d.txid in excused, \
                        "a user took its marker back from a keeper that was awake"
            elif move == "stranger" and h:
                W.chain.faucet(mine[h]["note"].pay_spk(), mine[h]["note"].amount)  # someone pays a note's address
            elif move == "pocket" and h and mine[h]["tag"] is not None and len(mine[h]["tag"]) == 32:
                m = mine[h]
                tx = build_demand(m["note"], m["tag"], a_coin(), W.purse, W.purse_script, p2wsh(W.purse_script))
                W.bulletin[tx.txid] = (m["note"], m["sig"])
                pockets.append((tx, h))
            elif move == "reorg":
                reorg(rng.randint(1, W.D.reorg_depth))  # never deeper than the keeper's software is built for
            elif move == "squeeze" and h and mine[h]["tag"] is not None and len(mine[h]["tag"]) == 32:
                # The worst a user can do to the clock (holes 22 and 29). It signs a demand and keeps it back, has the
                # note paid over Lightning to a node of its own with the longest wait there is, and holds that payment
                # to its last block. A reorg as deep as the keeper is built for puts the demand below its start.
                m = mine[h]
                n, coin = m["note"], a_coin()
                inv = crowd.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait_for(n.window))
                W.D.withdraw(h, inv, owner_signs(h, "withdraw", invoice_details(inv)))
                d = build_demand(n, m["tag"], coin, W.purse, W.purse_script, p2wsh(W.purse_script))
                W.bulletin[d.txid] = (n, m["sig"])
                SQUEEZED[0] += 1
                reorg(W.D.reorg_depth, first=(d, h))
            elif move == "again":
                look_through()
                gone = [tx for tx in seen.values() if not in_chain(tx)]
                if gone:
                    W.chain.submit(rng.choice(gone))  # it may go in, or not
        except (Refused, LightningError):
            pass
        if every_move or W.chain.height != looked_at:  # what is handed over outside a look of the keeper's is a block
            W.tick()
            looked_at = W.chain.height
        keepers.update(W.D.sent)
        look_through()
        check()

    # The endgame. Every payee decides or lets its payment run out, and every note is demanded.
    for secret in held:
        if rng.random() < 0.5:
            try:
                crowd.settle(secret)
            except LightningError:
                pass
    W.tick()
    W.blocks(max(W.K.window, 80) + 2)
    for h, m in mine.items():
        if m["tag"] is not None and len(m["tag"]) == 32:
            demands.append((W.demand(m["note"], m["sig"], m["tag"], coin=a_coin()), h))
            W.tick()
    W.blocks(W.D.reorg_depth + 3)  # a payment made now is buried, and then its answer is in
    took_in, paid_out = check()
    judge, judged, defaults = Watcher(W.chain, W.bulletin), 0, 0
    for d, h in demands:
        if not in_chain(d):
            continue  # a reorg took it away and nobody sent it again: it is not a demand any more
        row = judge.judge(d, W.chain.get_tx(d.txid)[1])
        if row["outcome"].startswith("INVALID"):
            continue
        judged += 1
        defaults += row["outcome"] == DEFAULT
        assert row["outcome"] in GOOD or row["outcome"] == DEFAULT and DEFAULT in miners_doing or d.txid in excused, \
            f"after everything settled a demand reads: {row['outcome']}: {row['detail']}"
    assert not any(p.state == IN_FLIGHT for p in W.net.payments if p.payer == "keeper"), \
        "a payment of the keeper's is still in flight long after any window"
    W.close()
    return took_in, paid_out, judged, defaults


def attack_the_driver(runs: int, seed: int, miner_leaves_out: bool = False, keeper_is_poor: bool = False):
    """Many random attacks, and a line or two about them. What goes wrong in one of them fails it on the spot."""
    rng = random.Random(seed)
    total_in, total_out, total_judged, total_defaults, with_one, with_reorg = 0, 0, 0, 0, 0, 0
    INSIDE[0] = REORGS[0] = SQUEEZED[0] = GRANTED[0] = AFFORDED[0] = 0
    SPARE[0] = 10 ** 9
    for _ in range(runs):
        before, reorgs_before = INSIDE[0], REORGS[0]
        i, o, j, defaults = attack_the_driver_once(rng, rng.randint(10, 70), miner_leaves_out, keeper_is_poor)
        total_in, total_out, total_judged, total_defaults = total_in + i, total_out + o, total_judged + j, total_defaults + defaults
        with_one, with_reorg = with_one + (INSIDE[0] > before), with_reorg + (REORGS[0] > reorgs_before)
    assert total_out <= total_in
    assert with_reorg * 10 >= runs, f"only {with_reorg} of {runs} runs made a reorg"
    if keeper_is_poor:
        assert GRANTED[0] * 2 >= runs, f"a keeper that holds little granted only {GRANTED[0]} requests in {runs} runs"
        print(f"        {runs} random attacks on a keeper that holds little; {GRANTED[0]} requests granted, and each left what every note "
              f"under way may need; {total_judged} demands judged, {total_defaults} of them a default, on demands that waited while it was short")
        print(f"        {AFFORDED[0]} times a demand waited when the keeper held enough for it and for all that was due before, and each time it "
              f"was paid for in that look")
        return
    if miner_leaves_out:
        print(f"        {runs} random attacks with a miner that leaves out what it likes; {total_judged} demands judged, "
              f"{total_defaults} of them a default, and none a false answer; the keeper took in {total_in} sats and paid out {total_out}")
        return
    assert total_defaults == 0
    # A path the attacker never takes is a path nobody tested. These are counted.
    assert with_one * 10 >= runs, f"only {with_one} of {runs} runs paid an invoice of the keeper's own (rules K14, D10)"
    assert SQUEEZED[0] * 20 >= runs and SPARE[0] == 1, f"the attacker never reached the limit: {SQUEEZED[0]} tries, {SPARE[0]} to spare"
    print(f"        {runs} random attacks on the driver; {total_judged} demands judged, none a default; "
          f"the keeper took in {total_in} sats and paid out {total_out}")
    print(f"        in {with_one} of them one user paid another through the keeper's own invoice, {INSIDE[0]} times in all")
    print(f"        in {with_reorg} of them the chain was reorged, {REORGS[0]} times in all, never deeper than the keeper is built for")
    print(f"        the clock was squeezed {SQUEEZED[0]} times; every answer was buried before its take-back was valid, the tightest "
          f"with {SPARE[0]} block to spare")


@test
def a_random_attacker_cannot_beat_the_keepers_software():
    attack_the_driver(1000 if NODE is None else 100, 4417)


@test
def a_miner_that_leaves_the_keepers_transactions_out_makes_it_late_and_no_more():
    """SPEC 12.11. The same random attacker, with a miner that leaves out of a new fork whatever it likes.

    Such a miner can keep the keeper's payment, or its answer, out of the chain again and again, and
    a demand can then end in a default: found by readers B and C of the proposal in docs/PAYOUT.md,
    and before them by the agent's own script. This test says what that miner cannot do. No deposit
    has more paid out for it than it brought in, no answer of the keeper's is false, and the books
    pass their own check after every move.
    """
    attack_the_driver(500 if NODE is None else 50, 4418, miner_leaves_out=True)


@test
def a_keeper_that_holds_little_never_spends_what_a_demand_may_need():
    """Rule D12, attacked at random. The keeper is given little, and what it has to leave is reckoned by the test."""
    attack_the_driver(200 if NODE is None else 40, 4419, keeper_is_poor=True)


if __name__ == "__main__":
    on = "" if NODE is None else f" on a Bitcoin Core node, {NODE.rpc('getnetworkinfo')['subversion']}, regtest"
    if ATTACKS:
        attack_the_driver(*ATTACKS)
        attack_the_driver(*ATTACKS, miner_leaves_out=True)
        attack_the_driver(*ATTACKS, keeper_is_poor=True)
        print(f"\n{3 * ATTACKS[0]} random attacks from seed {ATTACKS[1]}{on}: nothing went wrong")
    else:
        print(f"\n{len(PASSED)} test groups passed{on}")
    if NODE is not None:
        NODE.leave()
    sys.exit(0)

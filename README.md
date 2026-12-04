# Receipts for Bitcoin

**You cannot pay a keeper without getting its signed promise. If it then
refuses you, you can ask on the chain, where it shows proof, pays, or is in
default for anybody to check.**

A keeper is anyone who holds bitcoin for someone else: an exchange, a
custodial Lightning wallet, an ecash mint. Today, when a keeper refuses a
withdrawal, the user has nothing that would show it to anyone else. This is a
small protocol that changes that, using Bitcoin exactly as it is.

It is a prototype, and has run on test chains only. An AI agent wrote the code
and these documents in a few days, and nobody who works on Bitcoin for a living
has looked at it yet ("Who made this" says more). Read "What has been tested"
before believing anything else here.

## Start here

- **Ten minutes.** [`docs/TEN_MINUTES.md`](docs/TEN_MINUTES.md) has the note,
  its two scripts, the demand, the answers and the weak points on one page.
- **See it run.** `sh try.sh` runs the demo and says whether it came out as the
  saved run did. "Run it" below says what that needs, and has a way with Docker.
- **Break it.** [`docs/SPEC.md` section 5](docs/SPEC.md) is the one claim that
  holds the design up, and [`docs/THREATS.md` section 6](docs/THREATS.md) says
  where to attack first.
- **Say so.** Open an issue. That this exists already, or that nobody would sign
  such a note, is as welcome as a hole.

## How it works, in five sentences

1. For every deposit the keeper signs a **note**: an amount and a few hashes.
2. The deposit is locked to one of those hashes, so the keeper cannot take
   the money without waking the note.
3. The note can end only by a secret, the user's own or that of an invoice the
   user asked to have paid, or by a payment to an address only the user
   controls. Either way the keeper is left holding proof.
4. If the keeper stalls, the user posts a **demand** on the chain: a small
   marker coin. The keeper can spend it, and that transaction has to show the
   proof or make the payment.
5. If it shows neither, or if the marker is still there after the agreed number
   of blocks and the user takes it back, that is a **default** anyone can check.

No new opcode, no covenant, no bond, no trusted third party. The penalty is a
public record.

[`proto/demo_output.txt`](proto/demo_output.txt) is the quickest way to see it
at work: every path and every attack, told step by step as the demo ran it.
Nothing has to be installed to read it.

## What it does not do

- It does not get the money back.
- It does not stop a keeper that takes everything and disappears in one day. It
  makes a slow or a selective refusal visible while others can still leave.
- It does not show that a keeper has the money.
- It does not show that a keeper never paid. A default shows that it was asked
  on the chain and showed nothing in time.
- It hides nothing. Whoever is to judge a demand has to see the note, with its
  amount and its keys.

## What it costs

| Who | What |
| :-- | :-- |
| Everybody, while nobody is refused | Over Lightning, nothing on the chain. Each deposit has a note of 882 bytes. Paying in and being paid are Lightning payments as they are today, to hashes that the note names. For that the user's wallet has to hand over the preimage of what it paid, and make an invoice for a hash chosen earlier (`docs/SPEC.md` 12.23). A withdrawal on the chain goes to the note's address, and moving that coin on takes the user one more transaction |
| A user who demands | 353 vbytes for the demand and for taking the marker back: 353 sats when a vbyte costs one sat, and 3,530 when it costs ten. And the marker, which goes to the keeper if it answers. The note says how small it may be. All of that comes from a coin on the chain that the keeper does not hold (`docs/SPEC.md` 12.23). A keeper can make taking the marker back cost more: it can leave a large, cheap spend of the marker waiting in mempools, and the take-back then has to pay more than that spend's whole fee. Argued, not run (`docs/THREATS.md` section 3) |
| A keeper that is asked | One transaction of 190 vbytes if it has paid and can show it. The payment as well if it has not. The marker is there to cover that, and does not when fees have risen since the note was signed |
| A keeper, always | Software that looks at every block, for as long as anybody may hold a note. A note has no last day: somebody who was paid can demand it again after the keeper has closed, and then nobody is there to show the payment (`docs/SPEC.md` 12.8). Books in which nothing is paid twice. Bitcoin on the chain to pay what is demanded within one window, which is the time it has for an answer: at worst every note (`docs/SPEC.md` 12.20). The window is in the note. To pay anybody over Lightning it has to be well over the wait of a whole route: what the invoice asks for at its last hop, on LND 80 blocks unless its maker states a wait, and what every hop before it adds. Think of a week |
| A user, always | A copy of every note somewhere else than on the phone. A wallet's seed does not bring them back, and without its note a payment to a note's address can be found and spent only if the keeper hands the note over again, or a marker of that note was spent (`docs/SPEC.md` section 9) |

For a small amount a demand costs more than it is about. One demand for fifty
people would cost each of them 16 vbytes and a share of the marker. That is a
proposal, and no keeper's software answers it (`docs/GROUP_DEMAND.md`).

## What has been tested, and what has not

| Claim | So far |
| :-- | :-- |
| The scripts are valid under Bitcoin Core's own interpreter (v26) | yes, 101 inputs. Whether a relative wait has passed is not for the interpreter: the chain model checks that itself, and on regtest the node does |
| Attacks on the chain are rejected, or judged right | yes, 28 demands, 7 rejected transactions |
| The keeper's books cannot be made to pay twice | 4,000 random attacks. The attacker is every user and payee, and a careless keeper where the books can tell. **no** where they cannot: the books take the keeper's word that a deposit was collected or a payment failed |
| A missing check would be noticed | In a list written by hand, a rule is broken on purpose in 128 ways, each held against every test or attacker that has to notice it: 156 of 156 are caught. And of 219 places where the code refuses, a test needs 219. Both take one away at a time |
| A default fits in a file that block headers are enough to check | yes when the keeper is silent or shows nothing: 2,385 bytes on the model, and 3,991 with Merkle branches for a block of 4,096 transactions. **no** when the keeper points at a payment that is not there: that needs the chain |
| The keeper's software holds against its users, their payees and reorgs | yes, for reorgs as deep as it is built for, whose new blocks hold what the old ones held: 1,000 random attacks on the keeper's software, 5,204 demands judged, none a default. **no** against a miner that keeps leaving its transactions out, which can make it late, or after a deeper reorg, which can leave an answer of its own false (`docs/SPEC.md` 12.11). Not written: what the software does when fees move, when a transaction waits for more than a block, after a restart, or with lost records (`docs/THREATS.md` section 6) |
| It runs on a real Bitcoin node | yes on one Bitcoin Core 32.1 node on regtest, and so do the tests of the keeper's software: 78 groups of tests and 100 random attacks on it, with the node's own relay rules and reorgs. **no** public network yet |
| It works over Lightning | yes on three LND 0.21.8-beta nodes on regtest: 12 tests (`proto/ln_tests.py`). **no** payment by the keeper through other nodes, in parts or settled on the chain, and no public network. In all other tests something stands in for Lightning: hash-locked coins in the demo, and a model made from its specifications in the attacks on the keeper's software |
| One user of a keeper can pay another | yes, on the chain model and on the three LND nodes. The payee holds a plain deposit note, which nothing can void |
| It is new | **not claimed**, see [`docs/PRIOR_ART.md`](docs/PRIOR_ART.md) |
| Anyone who runs a keeper wants it | **unknown**. Nobody has been asked |

57 holes have been found and closed so far, 52 of them since this version was
first written (`docs/THREATS.md`). Six reviews found some each. The last four
found theirs on the keeper's side, in the wallet and in the code that reads a
node, and none in the note, in what counts as a default, or in the file that
shows one. On 3 December 2026 the agent that wrote it read those once more and
found two there, in code that all four had been given: one file that was a
default on one version of Python and could not be read on another, and a check
of such files that was too loose. Assume there are more.

## Run it

```
sh try.sh
```

That runs the demo: every path and every attack on a chain model, with each
spend checked by Bitcoin Core's own script interpreter. At the end it says
whether the run came out byte for byte as `proto/demo_output.txt`.

It needs Python 3.9 or later with its `venv` module, `cargo` (Rust) and a C++
compiler, because the checker wraps Bitcoin Core's own script code. On Debian 13
and Ubuntu 24.04 that is `sudo apt install python3-venv cargo g++`. The first
run makes `.venv/` in this folder, gets the `coincurve` package from PyPI and
the checker's crates from crates.io, and builds the checker. That takes about a
minute. After it, nothing here uses the network.

It has been tried on machines that start with nothing, made by Docker: Debian
13 and Ubuntu 24.04 with their own Python and Rust, and Python 3.9 with cargo
from rustup. Not on macOS or Windows, and on no processor but x86-64. If it
stops on yours, that is worth an issue.

With Docker, and nothing else installed:

```
docker build -t receipts-demo .
docker run --rm --network none receipts-demo
```

Every check that needs no node takes about a quarter of an hour:

```
sh try.sh --all
```

On a real node (regtest only; the demo's keys are public), in the environment
that `try.sh` made:

```
. .venv/bin/activate
sh proto/node.sh get          # downloads Bitcoin Core, checks its checksum and release signatures
sh proto/run_all.sh --regtest
```

`node.sh get` is not needed if `bitcoind` and `bitcoin-cli` are already on
your PATH. The node keeps its data in `.node/`, not in `~/.bitcoin`. To drive
it by hand:

```
sh proto/node.sh start && eval "$(sh proto/node.sh env)"
python3 proto/demo.py --regtest
python3 proto/node_tests.py
python3 proto/driver_tests.py --node
```

## Where things are

| Path | What |
| :-- | :-- |
| [`docs/TEN_MINUTES.md`](docs/TEN_MINUTES.md) | The protocol and its weak points on one page |
| [`docs/SPEC.md`](docs/SPEC.md) | The protocol |
| [`docs/THREATS.md`](docs/THREATS.md) | Every attack tried, what stops it, how sure |
| [`docs/PRIOR_ART.md`](docs/PRIOR_ART.md) | Who is nearby |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | What is next, what would kill it, who decides |
| [`docs/CASHU.md`](docs/CASHU.md) | How it could fit ecash mints |
| [`docs/TRANSFER.md`](docs/TRANSFER.md) | How one user of a keeper pays another: the design, and what was tried against it |
| [`docs/PAYOUT.md`](docs/PAYOUT.md) | How the keeper's software pays on the chain and answers a demand: what broke, the plainer way, and what was tried against it |
| [`docs/BLOCKS.md`](docs/BLOCKS.md) | The chain under the tests: blocks that hold more than one transaction, a node's relay rules, the same tests on Bitcoin Core, and what each of these showed |
| [`docs/GROUP_DEMAND.md`](docs/GROUP_DEMAND.md) | A proposal, and not a part of the protocol: one demand for many people, at about a twentieth of the cost for each of fifty |
| [`docs/review-3/`](docs/review-3/), [`docs/review-4/`](docs/review-4/), [`docs/review-5/`](docs/review-5/), [`docs/review-6/`](docs/review-6/), [`docs/transfer-review/`](docs/transfer-review/), [`docs/payout-review/`](docs/payout-review/), [`docs/group-review/`](docs/group-review/) | The records of the reviews by fresh readers: their words, their scripts, and how each finding was judged |
| [`docs/READERS.md`](docs/READERS.md) | What those readers had in front of them besides, which the records did not say at first |
| [`docs/hole-56/`](docs/hole-56/) | One proof file that two versions of Python judged differently, and the script that shows it |
| [`proto/receipts.py`](proto/receipts.py) | Notes, scripts, transactions, the judge |
| [`proto/keeper.py`](proto/keeper.py) | The keeper's bookkeeping rules |
| [`proto/driver.py`](proto/driver.py) | The keeper's software: it stands between the books, a Lightning node and the chain |
| [`proto/lightning.py`](proto/lightning.py) | A stand-in for Lightning, built from its specifications |
| [`proto/wallet.py`](proto/wallet.py) | The user's checks |
| [`proto/watcher.py`](proto/watcher.py) | Reads verdicts off the chain |
| [`proto/proof.py`](proto/proof.py) | The default proof |
| [`proto/demo.py`](proto/demo.py) | Every path and attack, narrated |
| [`proto/tests.py`](proto/tests.py), [`proto/driver_tests.py`](proto/driver_tests.py) | Rule tests, and a random attacker against the books and against the keeper's software |
| [`proto/mutants.py`](proto/mutants.py), [`proto/guards.py`](proto/guards.py) | Two checks that those tests have teeth |
| [`proto/node_tests.py`](proto/node_tests.py) | What only a real node can show: fees, pinning, races, reorgs |
| [`proto/group_demand.py`](proto/group_demand.py), [`proto/group_tests.py`](proto/group_tests.py) | The transactions and the judge of that proposal, what they cost, and the attacks on them. Nothing else uses them |
| [`proto/chain.py`](proto/chain.py) | A chain model that uses Bitcoin Core's script interpreter |
| [`proto/node_chain.py`](proto/node_chain.py), [`proto/mock_rpc.py`](proto/mock_rpc.py) | The same interface for a real node, and a stand-in to test it |
| [`proto/node.sh`](proto/node.sh) | Gets, starts and stops a private regtest node |
| [`proto/ln.sh`](proto/ln.sh), [`proto/lnd_node.py`](proto/lnd_node.py), [`proto/ln_tests.py`](proto/ln_tests.py) | Three LND nodes on a regtest chain of their own, the keeper's software in front of a real one, and the tests of it |
| [`try.sh`](try.sh), [`Dockerfile`](Dockerfile) | The demo with one command, on this machine or in a container |
| [`proto/run_all.sh`](proto/run_all.sh), [`proto/figures.py`](proto/figures.py) | Runs every check; holds the numbers in these documents to the outputs |
| [`proto/verifier/`](proto/verifier/) | A few lines of Rust around Bitcoin Core's interpreter |

## Who made this

Gary Gullo, a software developer, set the problem and the method, and decides
what happens with it. An AI agent (Claude, by Anthropic) wrote the code and
these documents, in a few days. The reviews so far were made by AI models that
had no part in writing it (`docs/READERS.md` has what they knew of it). Nobody
who works on Bitcoin for a living has looked at it yet, and nobody who runs a
keeper has been asked whether they would sign such a note. That is what it
lacks most.

## Not in this copy

This is a copy of a working folder. Some documents speak of files that were
left out:

- `docs/LOG.md`: the running log of the work
- `docs/HISTORY.md`: how the owner came to it
- `docs/OUTREACH.md`: drafts of messages
- `explore/`: other work, and a study of how well reviews find planted faults
- `archive/`: the first version, with its holes
- `CLAUDE.md`: instructions for the AI agent that works here
- `public_copy.py`: the script that made this copy

In the records of the reviews, the paths of the machine they ran on were
replaced, and the archives no longer say who owned the files. Nothing else
was changed.

## Licence

MIT, see [`LICENSE`](LICENSE).

## Credit where it is due

The nearest work is the Cashu Proof of Liabilities draft by `a1denvalu3`,
building on Calle's 2023 scheme, and Thomas Voegtlin's public fraud proofs
for just-in-time channels. The idea of a withdrawal request that sits on the
chain as an unspent output until it is paid is Peter Todd's, from 2013. This
repository adds one narrow thing to that conversation and may turn out to be
a footnote to it.

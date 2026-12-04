#!/bin/sh
# Build the script checker if needed, then run every check and save the outputs.
#
#   sh run_all.sh             everything that needs no node
#   sh run_all.sh --regtest   the same, then the demo, node_tests.py and the tests of the keeper's software on a real
#                             Bitcoin Core (regtest, see node.sh). It starts from a fresh regtest chain each time.
#                             The LND nodes of ln.sh have a chain of their own, which it does not touch.
#   sh run_all.sh --lightning the same as with no word, then ln_tests.py against the LND nodes of ln.sh, which must
#                             be running already (sh ln.sh start). Their chain is not wiped.
#
# It stops at the first check that fails and says which. Set PYTHON to use another interpreter.
set -e
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
unset RECEIPTS_NODE_DATA  # node.sh's own chain here, never the one ln.sh keeps for its LND nodes

run() {  # run OUTPUT COMMAND...   keep the whole output in OUTPUT; if the command fails, show it and stop
    out="$1"
    shift
    if "$@" > "$out" 2>&1; then
        return 0
    fi
    cat "$out"
    echo
    echo "FAILED: $*   (full output in proto/$out)"
    exit 1
}

if [ ! -x verifier/target/release/verifier ]; then
    echo "Building the script checker (Bitcoin Core's interpreter, through Rust)..."
    (cd verifier && cargo build --release)
fi
echo "== tests.py";   run tests_output.txt "$PY" tests.py;     cat tests_output.txt
echo "== driver_tests.py (the keeper's software against users, payees and time)"
run driver_tests_output.txt "$PY" driver_tests.py;             cat driver_tests_output.txt
echo "== mutants.py"; run mutants_output.txt "$PY" mutants.py; cat mutants_output.txt
echo "== guards.py (each guard taken out in turn: does a test need it? about three minutes)"
run guards_output.txt "$PY" guards.py;                         tail -n 1 guards_output.txt
echo "== demo.py";    run demo_output.txt "$PY" demo.py;       tail -n 6 demo_output.txt
echo "== demo.py --mock-rpc (the node adapter against a stand-in for bitcoind)"
run demo_mock_rpc_output.txt "$PY" demo.py --mock-rpc;         tail -n 3 demo_mock_rpc_output.txt
echo "== group_demand.py (a proposal, docs/GROUP_DEMAND.md: its transactions on the chain model, and what they cost)"
run group_demand_output.txt "$PY" group_demand.py;             tail -n 1 group_demand_output.txt
echo "== group_tests.py (the attacks on that proposal)"
run group_tests_output.txt "$PY" group_tests.py;               tail -n 1 group_tests_output.txt
echo "== ln_tests.py --plumbing (the LND adapter against replies shaped as LND's API files describe them; no node)"
run ln_plumbing_output.txt "$PY" ln_tests.py --plumbing;       cat ln_plumbing_output.txt

if [ "${1:-}" = "--lightning" ]; then
    if ! sh ln.sh status > /dev/null 2>&1; then
        echo "FAILED: the LND nodes are not running. Start them first:  sh proto/ln.sh start"
        exit 1
    fi
    eval "$(sh ln.sh env)"
    export BITCOIN_RPC_URL BITCOIN_RPC_COOKIE
    echo "== ln_tests.py (the keeper's software against three LND nodes on regtest)"
    run ln_tests_output.txt "$PY" ln_tests.py;                 tail -n 10 ln_tests_output.txt
fi

if [ "${1:-}" = "--regtest" ]; then
    was_running=no
    if sh node.sh status > /dev/null 2>&1; then was_running=yes; fi
    sh node.sh wipe    # a fresh chain: regtest halves its block reward every 150 blocks, and one test needs a reward
    sh node.sh start   # with the node's own relay rules, whatever it was started with before
    eval "$(sh node.sh env)"
    export BITCOIN_RPC_URL BITCOIN_RPC_COOKIE
    echo "== demo.py --regtest (the same demo on Bitcoin Core)"
    run demo_regtest_output.txt "$PY" demo.py --regtest;       tail -n 3 demo_regtest_output.txt
    echo "== node_tests.py (what only a real node can show)"
    run node_tests_output.txt "$PY" node_tests.py;             tail -n 5 node_tests_output.txt
    echo "== driver_tests.py --node (the keeper's software again, on Bitcoin Core; a few minutes)"
    run driver_tests_node_output.txt "$PY" driver_tests.py --node; grep -v '^  ok' driver_tests_node_output.txt

    echo "== the demo on a node that passes on at most 40 bytes of data script, then at most 39"
    sh node.sh wipe    # the tests make blocks faster than time passes, and a node does not start again on a chain two hours ahead of the clock
    sh node.sh start -datacarriersize=40
    run data_limit_40.tmp "$PY" demo.py --regtest
    sh node.sh stop
    sh node.sh start -datacarriersize=39
    if "$PY" demo.py --regtest > data_limit_39.tmp 2>&1; then
        echo "FAILED: a limit of 39 bytes should have stopped the demo: its largest data output is 40 bytes"
        exit 1
    fi
    {
        echo "limit 40 bytes: the demo passes: $(grep 'demands judged' data_limit_40.tmp | sed 's/^ *//')"
        echo "limit 39 bytes: the demo stops: $(tail -n 1 data_limit_39.tmp)"
    } > data_limit_output.txt
    cat data_limit_output.txt
    if ! grep -q '^limit 39 bytes: .*REJECTED: node: datacarrier' data_limit_output.txt; then
        echo "FAILED: with a 39-byte limit the demo stopped for some other reason"
        exit 1
    fi
    rm -f data_limit_40.tmp data_limit_39.tmp
    sh node.sh stop
    if [ "$was_running" = yes ]; then sh node.sh start; fi
fi

echo "== figures.py (the numbers in the documents against the outputs above)"
"$PY" figures.py
echo
echo "All checks passed. Full outputs are in proto/*_output.txt"

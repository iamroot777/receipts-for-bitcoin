#!/bin/sh
# node.sh: a private Bitcoin Core node on regtest, for demo.py --regtest and node_tests.py.
#
#   sh node.sh get      download Bitcoin Core, check its checksum and its release signatures, keep bitcoind
#   sh node.sh start    start bitcoind on regtest (extra words go to bitcoind, for example -datacarriersize=40)
#   sh node.sh stop
#   sh node.sh status   say whether it is running (exit code 0 if it is)
#   sh node.sh wipe     stop, and throw the regtest chain away
#   sh node.sh env      print the two settings demo.py and node_tests.py need:   eval "$(sh node.sh env)"
#
# Everything lives in ../.node/, not in your ~/.bitcoin. Regtest only: there is no switch for any other network.
# To use your own bitcoind, put it on PATH, or set BITCOIND and BITCOIN_CLI. Then "get" is not needed.
# ln.sh runs a second node with this file, for its LND nodes, with a chain of its own in ../.node/ln-data/ and
# a port of its own (RECEIPTS_NODE_DATA, RECEIPTS_RPC_PORT): wiping the chain here does not take theirs away.
set -e
cd "$(dirname "$0")/.."
NODE="$(pwd)/.node"
DATA="${RECEIPTS_NODE_DATA:-$NODE/data}"
VERSION="${BITCOIN_CORE_VERSION:-32.1}"   # the version docs/LOG.md reports on
PORT="${RECEIPTS_RPC_PORT:-18443}"
MIN_GOOD_SIGNATURES=3

find_bin() {  # find_bin NAME ENVVALUE
    if [ -n "$2" ]; then echo "$2"
    elif [ -x "$NODE/bin/$1" ]; then echo "$NODE/bin/$1"
    elif command -v "$1" >/dev/null 2>&1; then command -v "$1"
    else echo "No $1 found. Run:  sh proto/node.sh get   (or put your own on PATH)" >&2; exit 1
    fi
}
cli() { "$(find_bin bitcoin-cli "$BITCOIN_CLI")" -regtest -datadir="$DATA" -rpcport="$PORT" "$@"; }
running() { [ -f "$DATA/regtest/bitcoind.pid" ] && kill -0 "$(cat "$DATA/regtest/bitcoind.pid")" 2>/dev/null; }

stop() {
    if running; then
        pid="$(cat "$DATA/regtest/bitcoind.pid")"
        cli stop >/dev/null
        n=0
        while kill -0 "$pid" 2>/dev/null; do
            n=$((n + 1)); [ "$n" -gt 120 ] && { echo "bitcoind (pid $pid) did not stop" >&2; exit 1; }
            sleep 0.5
        done
        echo "bitcoind stopped"
    fi
}

case "${1:-}" in
get)
    case "$(uname -s)-$(uname -m)" in
        Linux-x86_64) PLATFORM=x86_64-linux-gnu ;;
        Linux-aarch64) PLATFORM=aarch64-linux-gnu ;;
        *) echo "No download set up for $(uname -s) $(uname -m). Install Bitcoin Core yourself and put bitcoind on PATH." >&2; exit 1 ;;
    esac
    for tool in curl gpg sha256sum tar python3; do
        command -v "$tool" >/dev/null 2>&1 || { echo "This needs $tool. Nothing was downloaded." >&2; exit 1; }
    done
    TARBALL="bitcoin-$VERSION-$PLATFORM.tar.gz"
    BASE="https://bitcoincore.org/bin/bitcoin-core-$VERSION"
    TMP="$(mktemp -d)"
    trap 'rm -rf "$TMP"' EXIT
    mkdir "$TMP/dl" "$TMP/keys" "$TMP/gnupg" "$TMP/out"
    chmod 700 "$TMP/gnupg"
    echo "Downloading $TARBALL and its checksums from bitcoincore.org ..."
    for f in SHA256SUMS SHA256SUMS.asc "$TARBALL"; do curl -fsSL -o "$TMP/dl/$f" "$BASE/$f"; done
    # 1. the file is the one the checksum list names
    (cd "$TMP/dl" && grep " $TARBALL\$" SHA256SUMS | sha256sum --check --status -) \
        || { echo "CHECKSUM MISMATCH for $TARBALL. Nothing was installed." >&2; exit 1; }
    # 2. the checksum list is signed by the people who build Bitcoin Core's releases.
    #    Their keys come from a second place, the bitcoin-core/guix.sigs repository.
    echo "Fetching the release builders' keys from github.com/bitcoin-core/guix.sigs ..."
    curl -fsSL -H 'User-Agent: curl' -o "$TMP/keys.json" https://api.github.com/repos/bitcoin-core/guix.sigs/contents/builder-keys
    python3 -c 'import json,sys
for e in json.load(open(sys.argv[1])):
    if e["name"].endswith(".gpg"): print(e["download_url"])' "$TMP/keys.json" > "$TMP/keys.urls"
    n=0
    while read -r url; do n=$((n + 1)); curl -fsSL -o "$TMP/keys/$n.gpg" "$url"; done < "$TMP/keys.urls"
    GNUPGHOME="$TMP/gnupg" gpg --batch --quiet --import "$TMP"/keys/*.gpg 2>/dev/null
    GNUPGHOME="$TMP/gnupg" gpg --batch --status-fd 1 --verify "$TMP/dl/SHA256SUMS.asc" "$TMP/dl/SHA256SUMS" \
        > "$TMP/status" 2>/dev/null || true
    good="$(grep -c '^\[GNUPG:\] GOODSIG ' "$TMP/status" || true)"
    bad="$(grep -c '^\[GNUPG:\] BADSIG ' "$TMP/status" || true)"
    if [ "$bad" -ne 0 ] || [ "$good" -lt "$MIN_GOOD_SIGNATURES" ]; then
        echo "SIGNATURE CHECK FAILED: $good good, $bad bad (need $MIN_GOOD_SIGNATURES good, none bad). Nothing was installed." >&2
        exit 1
    fi
    tar -xzf "$TMP/dl/$TARBALL" -C "$TMP/out" "bitcoin-$VERSION/bin/bitcoind" "bitcoin-$VERSION/bin/bitcoin-cli"
    mkdir -p "$NODE/bin"
    for b in bitcoind bitcoin-cli; do  # copy, then rename: a running bitcoind cannot be written over
        cp "$TMP/out/bitcoin-$VERSION/bin/$b" "$NODE/bin/$b.new" && mv -f "$NODE/bin/$b.new" "$NODE/bin/$b"
    done
    {
        echo "Bitcoin Core $VERSION ($PLATFORM), installed by proto/node.sh on $(date -u +%Y-%m-%d)"
        echo "tarball sha256: $(sha256sum "$TMP/dl/$TARBALL" | cut -d' ' -f1)  (as listed in SHA256SUMS)"
        echo "good signatures on SHA256SUMS: $good, bad: $bad"
        grep '^\[GNUPG:\] GOODSIG ' "$TMP/status" | cut -d' ' -f3- | sed 's/^/  signed by: /'
    } > "$NODE/VERIFIED.txt"
    cat "$NODE/VERIFIED.txt"
    "$NODE/bin/bitcoind" --version | head -n 1
    ;;
start)
    shift
    if running; then echo "bitcoind is already running (regtest, port $PORT)"; exit 0; fi
    mkdir -p "$DATA"
    # -checkblockindex=0: on regtest alone bitcoind checks its whole block tree at every block, and some tests make tens of thousands
    "$(find_bin bitcoind "$BITCOIND")" -regtest -datadir="$DATA" -daemon -fallbackfee=0.0002 -listen=0 -checkblockindex=0 \
        -rpcbind=127.0.0.1 -rpcallowip=127.0.0.1 -rpcport="$PORT" "$@" >/dev/null
    if ! info="$(cli -rpcwait -rpcwaittimeout=60 getblockchaininfo 2>&1)"; then
        echo "bitcoind did not start. The last it said of itself ($DATA/regtest/debug.log):" >&2
        grep -v 'thread exit\|Shutdown' "$DATA/regtest/debug.log" | tail -n 3 | cut -c1-400 >&2
        echo "A regtest chain that many tests ran on can be hours ahead of the clock, and bitcoind then refuses it. Throw it away:  sh proto/node.sh wipe" >&2
        exit 1
    fi
    chain="$(echo "$info" | python3 -c 'import json,sys; print(json.load(sys.stdin)["chain"])')"
    [ "$chain" = "regtest" ] || { echo "the node says it is on '$chain', not regtest; stopping it" >&2; stop; exit 1; }
    echo "bitcoind is running: $(cli getnetworkinfo | python3 -c 'import json,sys; print(json.load(sys.stdin)["subversion"])') regtest, port $PORT $*"
    ;;
stop)
    stop
    ;;
status)
    if running; then echo "bitcoind is running (regtest, port $PORT)"; else echo "bitcoind is not running"; exit 1; fi
    ;;
wipe)
    stop
    case "$DATA" in */.node/data|*/.node/ln-data) rm -rf "$DATA/regtest"; echo "regtest chain wiped" ;; *) echo "refusing to wipe '$DATA'" >&2; exit 1 ;; esac
    ;;
env)
    echo "export BITCOIN_RPC_URL=http://127.0.0.1:$PORT"
    echo "export BITCOIN_RPC_COOKIE=$DATA/regtest/.cookie"
    ;;
*)
    sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac

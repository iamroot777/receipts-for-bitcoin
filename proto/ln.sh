#!/bin/sh
# ln.sh: three Lightning nodes (LND) on a private regtest chain of their own, for ln_tests.py.
#
#   sh ln.sh get      download LND, check its checksum and its release signatures, keep the tarball
#   sh ln.sh config   write each node's settings file, and start nothing (to read them first)
#   sh ln.sh start    start the nodes' own bitcoind if it is not running, then three LND nodes: keeper, alice and bob
#   sh ln.sh stop     stop the three nodes, then their bitcoind
#   sh ln.sh status   say what is running (exit code 0 if the three nodes and their bitcoind are)
#   sh ln.sh wipe     stop, and throw the nodes' wallets, channels and chain away
#   sh ln.sh env      print the two settings ln_tests.py needs to reach the nodes' chain:   eval "$(sh ln.sh env)"
#
# Everything lives in ../.node/lnd/ and ../.node/ln-data/, not in your ~/.lnd. The nodes' chain is not the
# one node.sh keeps in ../.node/data/, which run_all.sh --regtest wipes on every run: LND nodes whose chain
# was wiped under them could not sync again (docs/LOG.md, 2 December 2026). Regtest only: every settings
# file names regtest, and there is no switch for any other network. The nodes' wallets are made without a
# seed (noseedbackup), which LND's own sample settings say is for testing only. The coins are regtest coins
# and worth nothing.
set -e
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
LN="$ROOT/.node/lnd"
LN_DATA="$ROOT/.node/ln-data"   # the nodes' own chain
VERSION="${LND_VERSION:-v0.21.8-beta}"   # the release whose checksum and signatures docs/LOG.md reports on
NODES="keeper alice bob"
BITCOIN_RPC_PORT="${RECEIPTS_LN_RPC_PORT:-18453}"   # the port of the nodes' own bitcoind; node.sh's own is 18443
MIN_GOOD_SIGNATURES=3

platform() {
    case "$(uname -s)-$(uname -m)" in
        Linux-x86_64) echo linux-amd64 ;;
        Linux-aarch64) echo linux-arm64 ;;
        *) echo "No download set up for $(uname -s) $(uname -m)." >&2; exit 1 ;;
    esac
}

index() {  # index NAME: 0, 1 or 2
    case "$1" in keeper) echo 0 ;; alice) echo 1 ;; bob) echo 2 ;; *) echo "no node called $1" >&2; exit 1 ;; esac
}
p2p_port() { echo $((19735 + $(index "$1"))); }
rpc_port() { echo $((10031 + $(index "$1"))); }
rest_port() { echo $((18091 + $(index "$1"))); }

chain() {  # chain WORD...: node.sh, for the nodes' own bitcoind and chain
    RECEIPTS_NODE_DATA="$LN_DATA" RECEIPTS_RPC_PORT="$BITCOIN_RPC_PORT" sh "$ROOT/proto/node.sh" "$@"
}

running() {  # running NAME
    [ -f "$LN/$1/lnd.pid" ] && kill -0 "$(cat "$LN/$1/lnd.pid")" 2>/dev/null
}

write_config() {  # write_config NAME
    dir="$LN/$1"
    mkdir -p "$dir"
    cat > "$dir/lnd.conf" <<EOF
; Written by proto/ln.sh. Regtest only.
[Application Options]
alias=receipts-$1
listen=127.0.0.1:$(p2p_port "$1")
rpclisten=127.0.0.1:$(rpc_port "$1")
restlisten=127.0.0.1:$(rest_port "$1")
tlsextraip=127.0.0.1
noseedbackup=true
nobootstrap=true
debuglevel=info

[Bitcoin]
bitcoin.regtest=true
bitcoin.node=bitcoind

[Bitcoind]
bitcoind.rpchost=127.0.0.1:$BITCOIN_RPC_PORT
bitcoind.rpccookie=$LN_DATA/regtest/.cookie
bitcoind.rpcpolling=true
bitcoind.blockpollinginterval=1s
bitcoind.txpollinginterval=1s
EOF
}

write_nodes_json() {
    {
        echo "{"
        sep=""
        for name in $NODES; do
            printf '%s "%s": {"dir": "%s", "rest": %s, "p2p": %s}' "$sep" "$name" "$LN/$name" "$(rest_port "$name")" "$(p2p_port "$name")"
            sep=",
"
        done
        echo
        echo "}"
    } > "$LN/nodes.json"
}

answers() {  # answers NAME: true once the node's REST interface answers with its identity
    dir="$LN/$1"
    [ -f "$dir/tls.cert" ] && [ -f "$dir/data/chain/bitcoin/regtest/admin.macaroon" ] || return 1
    mac="$(python3 -c 'import sys; print(open(sys.argv[1], "rb").read().hex())' "$dir/data/chain/bitcoin/regtest/admin.macaroon")"
    curl -fsS --max-time 5 --cacert "$dir/tls.cert" -H "Grpc-Metadata-macaroon: $mac" \
        "https://127.0.0.1:$(rest_port "$1")/v1/getinfo" 2>/dev/null | grep -q identity_pubkey
}

stop() {
    for name in $NODES; do
        if running "$name"; then
            pid="$(cat "$LN/$name/lnd.pid")"
            kill -TERM "$pid"
            n=0
            while kill -0 "$pid" 2>/dev/null; do
                n=$((n + 1)); [ "$n" -gt 120 ] && { echo "lnd $name (pid $pid) did not stop" >&2; exit 1; }
                sleep 0.5
            done
            echo "lnd $name stopped"
        fi
    done
    chain stop
}

case "${1:-}" in
get)
    PLATFORM="$(platform)"
    for tool in curl gpg sha256sum python3; do
        command -v "$tool" >/dev/null 2>&1 || { echo "This needs $tool. Nothing was downloaded." >&2; exit 1; }
    done
    TARBALL="lnd-$PLATFORM-$VERSION.tar.gz"
    BASE="https://github.com/lightningnetwork/lnd/releases/download/$VERSION"
    TMP="$(mktemp -d)"
    trap 'rm -rf "$TMP"' EXIT
    mkdir "$TMP/dl" "$TMP/keys" "$TMP/gnupg"
    chmod 700 "$TMP/gnupg"
    # The release's own list of files names every signature on its manifest.
    curl -fsSL -H 'User-Agent: curl' -o "$TMP/release.json" "https://api.github.com/repos/lightningnetwork/lnd/releases/tags/$VERSION"
    python3 -c 'import json,sys
for a in json.load(open(sys.argv[1]))["assets"]:
    if a["name"].startswith("manifest-") and a["name"].endswith("-" + sys.argv[2] + ".sig"): print(a["name"])' \
        "$TMP/release.json" "$VERSION" > "$TMP/sigs"
    echo "Downloading $TARBALL, its manifest and $(wc -l < "$TMP/sigs") signatures from the release page ..."
    for f in "manifest-$VERSION.txt" $(cat "$TMP/sigs") "$TARBALL"; do curl -fsSL -o "$TMP/dl/$f" "$BASE/$f"; done
    # 1. the file is the one the manifest names
    (cd "$TMP/dl" && grep " $TARBALL\$" "manifest-$VERSION.txt" | sha256sum --check --status -) \
        || { echo "CHECKSUM MISMATCH for $TARBALL. Nothing was kept." >&2; exit 1; }
    # 2. the manifest is signed by people whose keys are in LND's own repository, at the same tag
    echo "Fetching the release signers' keys from github.com/lightningnetwork/lnd, scripts/keys at $VERSION ..."
    curl -fsSL -H 'User-Agent: curl' -o "$TMP/keys.json" "https://api.github.com/repos/lightningnetwork/lnd/contents/scripts/keys?ref=$VERSION"
    python3 -c 'import json,sys
for e in json.load(open(sys.argv[1])):
    if e["name"].endswith(".asc"): print(e["download_url"])' "$TMP/keys.json" > "$TMP/keys.urls"
    n=0
    while read -r url; do n=$((n + 1)); curl -fsSL -o "$TMP/keys/$n.asc" "$url"; done < "$TMP/keys.urls"
    GNUPGHOME="$TMP/gnupg" gpg --batch --quiet --import "$TMP"/keys/*.asc 2>/dev/null || true
    good=0; bad=0; signers=""
    for sig in $(cat "$TMP/sigs"); do
        GNUPGHOME="$TMP/gnupg" gpg --batch --status-fd 1 --verify "$TMP/dl/$sig" "$TMP/dl/manifest-$VERSION.txt" \
            > "$TMP/status" 2>/dev/null || true
        if grep -q '^\[GNUPG:\] BADSIG ' "$TMP/status"; then bad=$((bad + 1)); fi
        if grep -q '^\[GNUPG:\] GOODSIG ' "$TMP/status"; then
            good=$((good + 1))
            signers="$signers  signed by: $(grep '^\[GNUPG:\] GOODSIG ' "$TMP/status" | cut -d' ' -f3- | head -n 1)
"
        fi
    done
    if [ "$bad" -ne 0 ] || [ "$good" -lt "$MIN_GOOD_SIGNATURES" ]; then
        echo "SIGNATURE CHECK FAILED: $good good, $bad bad (need $MIN_GOOD_SIGNATURES good, none bad). Nothing was kept." >&2
        exit 1
    fi
    mkdir -p "$LN/dist"
    cp "$TMP/dl/$TARBALL" "$LN/dist/$TARBALL.new" && mv -f "$LN/dist/$TARBALL.new" "$LN/dist/$TARBALL"
    {
        echo "LND $VERSION ($PLATFORM), downloaded and checked by proto/ln.sh on $(date -u +%Y-%m-%d). Not unpacked here."
        echo "tarball: $TARBALL"
        echo "tarball sha256: $(sha256sum "$LN/dist/$TARBALL" | cut -d' ' -f1)  (as listed in manifest-$VERSION.txt)"
        echo "good signatures on the manifest: $good, bad: $bad"
        printf '%s' "$signers"
    } > "$LN/VERIFIED.txt"
    cat "$LN/VERIFIED.txt"
    ;;
config)
    for name in $NODES; do write_config "$name"; done
    write_nodes_json
    echo "settings written for: $NODES (in $LN/NAME/lnd.conf), and $LN/nodes.json"
    ;;
start)
    [ -f "$LN/VERIFIED.txt" ] || { echo "LND has not been downloaded and checked. Run first:  sh proto/ln.sh get" >&2; exit 1; }
    PLATFORM="$(platform)"
    TARBALL="$(sed -n 's/^tarball: //p' "$LN/VERIFIED.txt")"
    want="$(sed -n 's/^tarball sha256: \([0-9a-f]*\) .*/\1/p' "$LN/VERIFIED.txt")"
    have="$(sha256sum "$LN/dist/$TARBALL" | cut -d' ' -f1)"
    [ -n "$want" ] && [ "$have" = "$want" ] || { echo "The kept tarball is not the one that was checked. Run:  sh proto/ln.sh get" >&2; exit 1; }
    if [ ! -f "$LN/chain.txt" ]; then  # nodes made before their chain was their own were made on node.sh's
        for name in $NODES; do
            if [ -d "$LN/$name/data" ]; then
                echo "lnd $name was made on node.sh's chain, which run_all.sh --regtest wipes, and cannot follow its own." >&2
                echo "Throw the nodes away and start again:  sh proto/ln.sh wipe && sh proto/ln.sh start" >&2
                exit 1
            fi
        done
        mkdir -p "$LN"
        echo "The LND nodes in this folder are made on the chain in $LN_DATA." > "$LN/chain.txt"
    fi
    chain start
    if [ ! -x "$LN/bin/lnd" ]; then
        TMP="$(mktemp -d)"
        trap 'rm -rf "$TMP"' EXIT
        tar -xzf "$LN/dist/$TARBALL" -C "$TMP" "lnd-$PLATFORM-$VERSION/lnd" "lnd-$PLATFORM-$VERSION/lncli"
        mkdir -p "$LN/bin"
        for b in lnd lncli; do cp "$TMP/lnd-$PLATFORM-$VERSION/$b" "$LN/bin/$b.new" && mv -f "$LN/bin/$b.new" "$LN/bin/$b"; done
    fi
    for name in $NODES; do write_config "$name"; done
    write_nodes_json
    for name in $NODES; do
        if running "$name"; then continue; fi
        dir="$LN/$name"
        nohup "$LN/bin/lnd" --lnddir="$dir" --configfile="$dir/lnd.conf" > "$dir/lnd.out" 2>&1 &
        echo $! > "$dir/lnd.pid"
    done
    for name in $NODES; do
        n=0
        until answers "$name"; do
            if ! running "$name"; then
                echo "lnd $name stopped while starting. The end of its output, $LN/$name/lnd.out:" >&2
                tail -n 25 "$LN/$name/lnd.out" >&2
                exit 1
            fi
            n=$((n + 1)); [ "$n" -gt 180 ] && { echo "lnd $name did not answer within 90 seconds; see $LN/$name/lnd.out" >&2; exit 1; }
            sleep 0.5
        done
        echo "lnd $name is running: regtest, REST on 127.0.0.1:$(rest_port "$name")"
    done
    "$LN/bin/lnd" --version | head -n 1
    ;;
stop)
    stop
    ;;
status)
    all=0
    if chain status > /dev/null 2>&1; then echo "the nodes' bitcoind is running (regtest, port $BITCOIN_RPC_PORT)"
    else echo "the nodes' bitcoind is not running"; all=1; fi
    for name in $NODES; do
        if running "$name"; then echo "lnd $name is running (REST on 127.0.0.1:$(rest_port "$name"))"
        else echo "lnd $name is not running"; all=1; fi
    done
    exit "$all"
    ;;
wipe)
    stop
    for name in $NODES; do
        case "$LN/$name" in */.node/lnd/keeper|*/.node/lnd/alice|*/.node/lnd/bob) rm -rf "$LN/$name" ;; *) echo "refusing to wipe '$LN/$name'" >&2; exit 1 ;; esac
    done
    rm -f "$LN/nodes.json" "$LN/chain.txt"
    chain wipe
    echo "the nodes' wallets, channels and chain are wiped; the checked tarball is kept"
    ;;
env)
    chain env
    ;;
*)
    sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac

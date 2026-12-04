#!/bin/sh
# try.sh: see the prototype run, from a fresh copy, with one command.
#
#   sh try.sh           the demo: every path and every attack, on a chain model. Each spend goes through Bitcoin
#                       Core's own script interpreter. At the end it says whether the run came out as the saved one.
#   sh try.sh --all     every check that needs no node (sh proto/run_all.sh). About a quarter of an hour.
#   sh try.sh --build   get ready, and run nothing
#
# It needs Python 3.9 or later with its venv module, cargo (Rust) and a C++ compiler.
#   Debian 13 and Ubuntu 24.04:  sudo apt install python3-venv cargo g++
#   elsewhere:                   your system's Python, https://rustup.rs for cargo, and g++ or clang
# With Docker it needs none of them: see the Dockerfile.
#
# What it does: it makes .venv/ in this folder and puts the coincurve package from PyPI into it. It builds the
# checker in proto/verifier/, for which cargo fetches the crates that proto/verifier/Cargo.lock names from
# crates.io. pip and cargo keep caches of their own in your home folder. After that it uses no network.
#
# It ends with 0 when the demo ran and came out byte for byte as proto/demo_output.txt. It ends with 3 when the demo
# ran and every verdict was as expected, but the output is not the saved one. It ends with 1 when anything failed.
set -u
cd "$(dirname "$0")" || exit 1
HERE="$(pwd)"
VENV_PY="$HERE/.venv/bin/python"
CHECKER="proto/verifier/target/release/verifier"
SAVED="proto/demo_output.txt"
MINE="proto/demo_try.tmp"
SAID="proto/demo_try_said.tmp"  # what the demo wrote beside its output: nothing, if all is well

stop() {  # stop WHAT HOW...   say what is wrong and what to do about it, and end with 1
    echo
    echo "try.sh stopped: $1"
    shift
    for line in "$@"; do
        echo "    $line"
    done
    exit 1
}

mode="${1:-}"
case "$mode" in
    "" | --all | --build) ;;
    *) echo "usage: sh try.sh [--all | --build]"; exit 1 ;;
esac

# ---------------------------------------------------------------- Python, and an environment of this folder's own
command -v python3 > /dev/null 2>&1 || stop "there is no python3 here." \
    "Debian and Ubuntu:  sudo apt install python3 python3-venv"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' || stop \
    "this needs Python 3.9 or later, and python3 here is $(python3 -V 2>&1)."

if ! "$VENV_PY" -c 'import pip' > /dev/null 2>&1; then
    echo "== Making .venv/, a Python environment of this folder's own"
    if ! said="$(python3 -m venv .venv 2>&1)"; then
        echo "$said"
        stop "python3 could not make a virtual environment." \
            "Debian and Ubuntu keep that in a package of its own:  sudo apt install python3-venv" \
            "Then run this again."
    fi
fi

if ! "$VENV_PY" -c 'import coincurve' > /dev/null 2>&1; then
    echo "== Getting the coincurve package from PyPI (libsecp256k1, for keys and signatures)"
    "$VENV_PY" -m pip install --quiet --disable-pip-version-check coincurve || stop \
        "pip could not install coincurve." \
        "It needs the network, and a ready-made build of coincurve for this machine and this Python." \
        "The lines above say which of the two was missing."
fi

# ---------------------------------------------------------------- the checker
if [ ! -x "$CHECKER" ]; then
    command -v cargo > /dev/null 2>&1 || stop "there is no cargo here, and the checker is built with it." \
        "Debian and Ubuntu:  sudo apt install cargo g++" \
        "elsewhere:          https://rustup.rs" \
        "Or use Docker and install nothing: the Dockerfile says how."
    if [ -z "${CXX:-}" ] && ! command -v c++ > /dev/null 2>&1; then
        if command -v g++ > /dev/null 2>&1; then
            export CXX=g++
        elif command -v clang++ > /dev/null 2>&1; then
            export CXX=clang++
        else
            stop "there is no C++ compiler here. The checker is Bitcoin Core's own script code, which is C++." \
                "Debian and Ubuntu:  sudo apt install g++"
        fi
    fi
    echo "== Building the checker: Bitcoin Core's script interpreter, through Rust. Under a minute, once."
    (cd proto/verifier && cargo build --release) || stop "the checker did not build with $(cargo --version 2>&1)." \
        "The lines above say why. It has built with cargo 1.75 and with later ones." \
        "https://rustup.rs has a current one. Or use Docker: the Dockerfile says how."
fi

if [ "$mode" = "--build" ]; then
    echo "Ready. Now:  sh try.sh"
    exit 0
fi
if [ "$mode" = "--all" ]; then
    PYTHON="$VENV_PY" exec sh proto/run_all.sh
fi

# ---------------------------------------------------------------- the demo
echo "== The demo: python3 proto/demo.py"
"$VENV_PY" proto/demo.py > "$MINE" 2> "$SAID"
ran=$?
cat "$MINE" "$SAID"
rm -f "$SAID"
with="$("$VENV_PY" -c 'import platform, coincurve; print("Python", platform.python_version() + ", coincurve", coincurve.__version__ + ",", platform.system(), platform.machine())')"
echo
echo "----------------------------------------------------------------------------------------------"
if [ "$ran" -ne 0 ]; then
    rm -f "$MINE"
    stop "the demo did not run to its end on this machine ($with)." \
        "That is a finding. Please open an issue with the lines above."
fi
echo "That was the demo, on this machine: $with."
if cmp -s "$MINE" "$SAVED"; then
    rm -f "$MINE"
    echo "It came out byte for byte as the saved run in $SAVED, which the documents quote."
    echo
    echo "  docs/TEN_MINUTES.md   what you just saw on one page: the note, the scripts, the weak points"
    echo "  sh try.sh --all       every check that needs no node, about a quarter of an hour"
    echo "  README.md             what has been tested, and what has not"
    exit 0
fi
echo "Every verdict was as expected. But the output is NOT the saved run in $SAVED."
echo "Your run is kept in $MINE. Where the two part:"
echo
diff "$SAVED" "$MINE" | head -n 12
echo
echo "The same notes and signatures should come out on every machine. That they did not here is a finding."
echo "Please open an issue with the lines from the dashes down."
exit 3

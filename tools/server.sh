#!/bin/bash
# Run and check the server on the laptop.
#
#   tools/server.sh start [--host H] [--port P]   run it in the background (127.0.0.1:8642)
#   tools/server.sh stop                          stop it
#   tools/server.sh status                        running or not, and where
#   tools/server.sh log                           follow its log
#   tools/server.sh fg [--host H] [--port P]      run it in the foreground
#   tools/server.sh publish FILE.json [--only ID] offer a signed release to the Kindles, as
#                                                 tools/release.sh made it, or only to the
#                                                 one with this id, such as d-3f9c2a7b1e4d
#   tools/server.sh check                         all tests, linters and type checks
#   tools/server.sh kindle [--battery] [--lang en] [--out DIR]
#                                                 one poll by a pretend Kindle, which the first one
#                                                 registers; DIR gets its pages
#
# Settings such as JANA_CONTACT and JANA_GIVER can stand in local/server.env, one NAME=value per
# line (server/README.md names them all).
#
# Data, log and process id are in JANA_VAR (default local/prototype/server-var/), so several
# servers can run side by side with a folder and a port each. For a phone or a Kindle in the same
# Wi-Fi: JANA_PUBLIC_URL=http://<LAN address>:8642 tools/server.sh start --host 0.0.0.0
set -euo pipefail

TOOLS="$(dirname "$(realpath "$0")")"
SERVER="$(realpath "$TOOLS/../server")"
if [ -f "$TOOLS/../local/server.env" ]; then
    set -a
    # shellcheck source=/dev/null
    source "$TOOLS/../local/server.env"
    set +a
fi
own_keys="${JANA_KEYS:-}"
JANA_VAR="$(realpath -m "${JANA_VAR:-$TOOLS/../local/prototype/server-var}")"
JANA_KEYS="$(realpath -m "${JANA_KEYS:-$TOOLS/../local/prototype-keys}")"
export JANA_VAR JANA_KEYS
PID="$JANA_VAR/server.pid"
LOG="$JANA_VAR/server.log"

# The number may belong to another program after a reboot, so look at what it runs.
running() { [ -f "$PID" ] && grep -qs "jana" "/proc/$(cat "$PID")/cmdline"; }

# Make the keys and the Python environment once.
prepare() {
    if [ -z "$own_keys" ]; then
        "$TOOLS/keys.sh" "$JANA_KEYS" >/dev/null
    fi
    mkdir -p "$JANA_VAR"
    cd "$SERVER"
    uv sync --quiet
}

start() {
    if running; then
        echo "already running, process $(cat "$PID")"
        return
    fi
    prepare
    : >"$LOG"
    setsid "$SERVER/.venv/bin/python" -m jana serve "$@" >>"$LOG" 2>&1 </dev/null &
    echo $! >"$PID"
    for _ in $(seq 40); do
        if grep "serving on" "$LOG"; then
            return
        fi
        running || break
        sleep 0.25
    done
    echo "it did not start:" >&2
    tail -n 20 "$LOG" >&2
    rm -f "$PID"
    return 1
}

stop() {
    if running; then
        kill "$(cat "$PID")"
        echo "stopped"
    else
        echo "not running"
    fi
    rm -f "$PID"
}

check() {
    cd "$SERVER"
    uv sync --quiet
    uv run ruff check .
    uv run ruff format --check .
    uv run mypy
    uv run shellcheck "$TOOLS/server.sh" "$TOOLS/build.sh" "$TOOLS/keys.sh"
    uv run pytest --quiet
}

command="${1:-}"
[ $# -gt 0 ] && shift
case "$command" in
start) start "$@" ;;
stop) stop ;;
status)
    running || { echo "not running"; exit 1; }
    grep "serving on" "$LOG"
    ;;
log) tail -n 50 -f "$LOG" ;;
fg)
    prepare
    exec .venv/bin/python -m jana serve "$@"
    ;;
publish)
    release="$(realpath "${1:?which JSON file?}")"
    shift
    prepare
    .venv/bin/python -m jana publish "$release" "$@"
    ;;
check) check ;;
kindle)
    # Run where the caller stands, so that a relative DIR means what it says.
    (prepare)
    PYTHONPATH="$SERVER" exec "$SERVER/.venv/bin/python" -P -m tests.kindle \
        --state "$JANA_VAR/kindle.json" "$@"
    ;;
*)
    sed -n '2,/^set /s/^# \{0,1\}//p' "$0"
    exit 2
    ;;
esac

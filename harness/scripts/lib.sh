#!/usr/bin/env bash
# Shared functions for qa_harness scripts
# Source this file: source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARNESS_ROOT="$(dirname "$_LIB_DIR")"

UDIFF_BASE_URL="${UDIFF_BASE_URL:-http://localhost:8080}"
UDIFF_SESSION_FILE="$HOME/.udiff-session"
UDIFF_VERBOSE="${UDIFF_VERBOSE:-0}"

# Log a message to stderr (only when verbose mode is on)
log_debug() {
    [[ "$UDIFF_VERBOSE" == "1" ]] && echo "[DEBUG] $*" >&2 || true
}

# Log an info message to stderr
log_info() {
    echo "$*" >&2
}

# Log a warning to stderr
log_warn() {
    echo "WARNING: $*" >&2
}

# Get udiff session: env var first, then saved file
get_udiff_session() {
    if [[ -n "${UDIFF_SESSION:-}" ]]; then
        echo "$UDIFF_SESSION"
        return
    fi
    if [[ -f "$UDIFF_SESSION_FILE" ]]; then
        local cookie
        cookie=$(cat "$UDIFF_SESSION_FILE" 2>/dev/null) || {
            echo "Warning: failed to read $UDIFF_SESSION_FILE" >&2
            return 1
        }
        if [[ -n "$cookie" ]]; then
            echo "$cookie"
            return 0
        else
            echo "Warning: $UDIFF_SESSION_FILE is empty" >&2
            return 1
        fi
    fi
    return 1
}

# Save udiff session to file for persistence across shell invocations
save_udiff_session() {
    local cookie="$1"
    (umask 077 && echo "$cookie" > "$UDIFF_SESSION_FILE")
}

# Common curl for udiff API
# Usage: udiff_curl <session> [curl args...]
udiff_curl() {
    local session="$1"; shift
    curl -s --fail-with-body \
        -H "Cookie: udiff_session=${session}" \
        -H "Content-Type: application/json" \
        "$@"
}

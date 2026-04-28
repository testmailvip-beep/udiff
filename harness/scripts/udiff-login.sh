#!/usr/bin/env bash
set -euo pipefail

# Login to udiff via Feishu OAuth and output the session cookie.
# Tries Playwright-based automated login first, falls back to manual flow.

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# Check if session is actually logged in (not just HTTP 200, but logged_in: true in body)
check_session_valid() {
    local s="$1"
    local body
    body=$(curl -s -H "Cookie: udiff_session=${s}" "${UDIFF_BASE_URL}/api/auth/status" 2>/dev/null) || return 1
    echo "$body" | python3 -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get('logged_in') else 1)" 2>/dev/null
}

# Check if already logged in
session="$(get_udiff_session 2>/dev/null)" || session=""
if [[ -n "$session" ]]; then
    if check_session_valid "$session"; then
        echo "$session"
        exit 0
    fi
    echo "Existing session expired, re-authenticating..." >&2
fi

LOGIN_URL="${UDIFF_BASE_URL}/api/auth/feishu/login"

# Try 1: Playwright-based automated login
if command -v python3 &>/dev/null; then
    if python3 -c "import playwright" 2>/dev/null; then
        echo "Launching browser for Feishu OAuth login..." >&2
        cookie=$(python3 "$HARNESS_ROOT/scripts/udiff-login.py") || true
        if [[ -z "$cookie" ]]; then
            echo "Playwright login returned empty cookie, falling back to manual flow..." >&2
        else
            if check_session_valid "$cookie"; then
                save_udiff_session "$cookie"
                echo "Session saved to $UDIFF_SESSION_FILE" >&2
                echo "$cookie"
                exit 0
            else
                echo "Playwright cookie verification failed, falling back to manual flow..." >&2
            fi
        fi
    fi
fi

# Try 2: Open browser + manual cookie copy
echo "" >&2
echo "=== Manual Login ===" >&2
echo "1. Opening login page in your browser..." >&2

# Open in default browser (macOS / Linux)
if command -v open &>/dev/null; then
    open "$LOGIN_URL"
elif command -v xdg-open &>/dev/null; then
    xdg-open "$LOGIN_URL"
else
    echo "   Please open this URL manually: $LOGIN_URL" >&2
fi

echo "2. Complete the Feishu login" >&2
echo "3. After login, open DevTools (F12) → Application → Cookies" >&2
echo "4. Copy the value of 'udiff_session'" >&2
echo "" >&2
read -rp "Paste the udiff_session cookie value here: " cookie </dev/tty

if [[ -z "$cookie" ]]; then
    echo "ERROR: No cookie provided" >&2
    exit 1
fi

# Verify the cookie works
if ! check_session_valid "$cookie"; then
    echo "WARNING: Cookie verification failed. It may still work." >&2
fi

echo "" >&2
save_udiff_session "$cookie"
echo "Session saved to $UDIFF_SESSION_FILE" >&2
echo "$cookie"

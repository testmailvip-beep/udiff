#!/usr/bin/env bash
set -euo pipefail

# Fetch HTML content of a target URL for analysis
# Usage: fetch-page.sh <url> [cookie-header]

if [[ $# -lt 1 ]]; then
    echo "Usage: $(basename "$0") <url> [cookie-header]"
    echo "  url            Target page URL"
    echo "  cookie-header  Optional cookie string (e.g. 'session=abc123')"
    exit 1
fi

url="$1"
cookie="${2:-}"

args=(
    -sL
    --max-time 30
    -H "User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    -H "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
    -H "Accept-Language: zh-CN,zh;q=0.9,en;q=0.8"
)

if [[ -n "$cookie" ]]; then
    args+=(-H "Cookie: ${cookie}")
fi

tmpfile=$(mktemp)
trap 'rm -f "$tmpfile"' EXIT

http_code=$(curl "${args[@]}" --connect-timeout 10 --max-time 30 -o "$tmpfile" -w "%{http_code}" "$url" 2>/dev/null) || {
    echo "Error: failed to fetch $url (network error)" >&2
    exit 1
}

if [[ "$http_code" -ge 400 ]]; then
    echo "Error: HTTP $http_code fetching $url" >&2
    exit 1
fi

cat "$tmpfile"

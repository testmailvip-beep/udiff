#!/usr/bin/env bash
# Intentionally omit -e so checks continue after individual failures
set -uo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

echo "qa_harness — Health Check"
echo "━━━━━━━━━━━━━━━━━━━━━━━━"

pass=0; warn=0; fail=0

check() {
    local label="$1" result="$2"
    if [[ "$result" == "ok" ]]; then
        echo "  [PASS] $label"; pass=$((pass + 1))
    elif [[ "$result" == "warn" ]]; then
        echo "  [WARN] $label"; warn=$((warn + 1))
    else
        echo "  [FAIL] $label"; fail=$((fail + 1))
    fi
}

# 1. Required tools
echo ""
echo "Tools"
command -v curl &>/dev/null && check "curl $(curl --version | head -1 | awk '{print $2}')" "ok" || check "curl not installed" "fail"
command -v jq &>/dev/null && check "jq $(jq --version 2>&1)" "ok" || check "jq not installed (brew install jq)" "fail"
command -v python3 &>/dev/null && check "python3 $(python3 --version 2>&1 | awk '{print $2}')" "ok" || check "python3 not installed" "fail"

# 2. Harness structure
echo ""
echo "Structure"
for f in CLAUDE.md knowledge/udiff-api.md knowledge/selector-rules.md knowledge/action-patterns.md knowledge/page-analysis.md .claude/skills/inspect/SKILL.md .claude/skills/compare/SKILL.md .claude/skills/schedule/SKILL.md; do
    if [[ -f "$HARNESS_ROOT/$f" ]]; then
        check "$f" "ok"
    else
        check "$f (missing)" "warn"
    fi
done

# 3. udiff connectivity
echo ""
echo "Connectivity"
session="$(get_udiff_session 2>/dev/null)" || session=""
if [[ -z "$session" ]]; then
    check "No session found (run: bash scripts/udiff-login.sh)" "warn"
else
    auth_body=$(bash "$HARNESS_ROOT/scripts/udiff-api.sh" auth status "$session" 2>/dev/null) || auth_body=""
    if [[ -z "$auth_body" ]]; then
        check "udiff API unreachable (network error) — check ${UDIFF_BASE_URL}" "fail"
    elif echo "$auth_body" | python3 -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get('logged_in') else 1)" 2>/dev/null; then
        check "udiff API reachable, session valid" "ok"
    else
        check "udiff API session expired — run: bash scripts/udiff-login.sh" "fail"
    fi

    # OSS connectivity check
    oss_body=$(bash "$HARNESS_ROOT/scripts/udiff-api.sh" diag oss "$session" 2>/dev/null) || oss_body=""
    if [[ -z "$oss_body" ]]; then
        check "OSS connectivity (skipped — API unreachable)" "warn"
    elif echo "$oss_body" | python3 -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get('status')=='ok' or d.get('configured') else 1)" 2>/dev/null; then
        check "OSS connectivity OK" "ok"
    else
        check "OSS not configured or unreachable — check /api/oss-debug" "warn"
    fi
fi

# Summary
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━"
echo "Total: PASS=$pass  WARN=$warn  FAIL=$fail"
if [[ $fail -eq 0 ]]; then
    echo "Workspace ready!"
else
    echo "$fail item(s) need attention"
fi

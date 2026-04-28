#!/usr/bin/env bash
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
    cat <<EOF
Usage: $(basename "$0") <resource> <command> <session> [args]

Resources & Commands:
  inspection create  <session> <json>      Create inspection
  inspection list    <session> [page_size] [page] [keyword]  List inspections
  inspection get     <session> <id>        Get inspection by ID
  inspection update  <session> <id> <json> Update inspection
  inspection delete  <session> <id>        Delete inspection (soft)
  inspection restore <session> <id>        Restore deleted inspection
  inspection deleted <session>             List deleted inspections
  inspection toggle  <session> <id>        Toggle enable/disable
  inspection run     <session> <id>        Run now
  inspection runs    <session> <id>        Get run history (up to 20)
  inspection reset-baseline <session> <id> Reset baseline screenshot

  scheduled  create  <session> <json>      Create scheduled task
  scheduled  list    <session> [page_size] [page] [keyword]  List scheduled tasks
  scheduled  get     <session> <id>        Get scheduled task
  scheduled  update  <session> <id> <json> Update scheduled task
  scheduled  delete  <session> <id>        Delete (soft)
  scheduled  restore <session> <id>        Restore deleted task
  scheduled  deleted <session>             List deleted tasks
  scheduled  toggle  <session> <id>        Toggle enable/disable
  scheduled  run     <session> <id>        Run now
  scheduled  runs    <session> <id>        Get run history (up to 20)

  compare    run     <session> <json>      One-shot compare two pages
  compare    quick   <session> <json>      Quick compare two pages

  token      create  <session> <json>      Create token profile
  token      list    <session>             List token profiles
  token      get     <session> <id>        Get token profile
  token      update  <session> <id> <json> Update token profile
  token      delete  <session> <id>        Delete (soft)
  token      restore <session> <id>        Restore deleted profile
  token      deleted <session>             List deleted profiles

  autologin  run     <session> <json>      Auto-login and create token profile

  history    list    <session> [page_size] [page] [keyword] [similarity_max]  List comparison history
  history    get     <session> <id>        Get history detail
  history    delete  <session> <id>        Delete history record
  history    clear   <session>             Clear all history
  history    deleted <session>             List deleted history
  history    restore <session> <id>        Restore deleted history

  shots      get     <session> <table> <run_id>  Get action step screenshots
  shots      image   <session> <table> <run_id> <field>  Get run screenshot image

  settings   admins-get  <session>             Get admin list
  settings   admins-set  <session> <json>      Save admin list
  settings   feishu-get  <session>             Get Feishu config
  settings   feishu-set  <session> <json>      Save Feishu config

  auth       status   <session>                Check auth status
  auth       logout   <session>                Logout

  diag       health                            Health check (no auth)
  diag       oss      <session>                OSS connectivity diagnostics

Arguments:
  session   udiff_session cookie value
  json      JSON string for request body
  page_size Max results per page (default: 20)
  page      Page number (default: 1)
  keyword   Filter by name (substring match, optional)
  id        Resource ID
  table     Run table: inspection_runs or scheduled_runs
  field     Screenshot field: screenshot_current, screenshot_previous, diff_image, etc.
EOF
    exit 1
}

# diag health needs no session, all others need at least 3 args
if [[ $# -lt 3 ]]; then
    if [[ $# -eq 2 && "$1" == "diag" && "$2" == "health" ]]; then
        resource="diag"; cmd="health"; session=""
        shift 2
    else
        usage
    fi
else
    resource="$1"; cmd="$2"; session="$3"
    shift 3
fi

api_call() {
    local method="$1"; shift
    local url="$1"; shift
    local args=()
    [[ "$method" != "GET" ]] && args+=(-X "$method")
    if [[ $# -gt 0 && -n "$1" ]]; then
        args+=(-d "$1")
    fi
    local response attempt max_retries=2
    for attempt in $(seq 0 $max_retries); do
        response=$(udiff_curl "$session" ${args[@]+"${args[@]}"} "${UDIFF_BASE_URL}${url}" 2>/dev/null) && {
            echo "$response"
            return 0
        }
        if [[ $attempt -lt $max_retries ]]; then
            sleep $((attempt + 1))
        fi
    done
    echo "Error: API call failed after $((max_retries + 1)) attempts — $method $url"
    echo "$response"
    exit 1
}

# Map resource to API path prefix
case "$resource" in
    inspection) prefix="/api/inspections" ;;
    scheduled)  prefix="/api/scheduled-tasks" ;;
    token)      prefix="/api/tokens" ;;
    history)    prefix="/api/history" ;;
    compare|autologin|shots|settings|auth|diag) prefix="" ;;
    *) echo "Error: unknown resource '$resource'"; usage ;;
esac

# Generic CRUD commands shared by inspection, scheduled, token
case "$resource" in
    inspection|scheduled|token)
        case "$cmd" in
            create)
                [[ $# -lt 1 ]] && { echo "Error: missing json body"; exit 1; }
                api_call POST "$prefix" "$1" ;;
            list)
                page_size="${1:-20}"
                page="${2:-1}"
                keyword="${3:-}"
                query="$prefix?page_size=${page_size}&page=${page}"
                [[ -n "$keyword" ]] && query="${query}&keyword=${keyword}"
                api_call GET "$query" ;;
            get)
                [[ $# -lt 1 ]] && { echo "Error: missing id"; exit 1; }
                api_call GET "$prefix/$1" ;;
            update)
                [[ $# -lt 2 ]] && { echo "Error: missing id or json body"; exit 1; }
                api_call PUT "$prefix/$1" "$2" ;;
            delete)
                [[ $# -lt 1 ]] && { echo "Error: missing id"; exit 1; }
                api_call DELETE "$prefix/$1" ;;
            restore)
                [[ $# -lt 1 ]] && { echo "Error: missing id"; exit 1; }
                api_call POST "$prefix/$1/restore" ;;
            deleted)
                api_call GET "$prefix/deleted" ;;
            toggle)
                [[ "$resource" == "token" ]] && { echo "Error: token does not support toggle"; exit 1; }
                [[ $# -lt 1 ]] && { echo "Error: missing id"; exit 1; }
                api_call PATCH "$prefix/$1/toggle" ;;
            run)
                [[ "$resource" == "token" ]] && { echo "Error: token does not support run"; exit 1; }
                [[ $# -lt 1 ]] && { echo "Error: missing id"; exit 1; }
                api_call POST "$prefix/$1/run" ;;
            runs)
                [[ "$resource" == "token" ]] && { echo "Error: token does not support runs"; exit 1; }
                [[ $# -lt 1 ]] && { echo "Error: missing id"; exit 1; }
                api_call GET "$prefix/$1/runs" ;;
            reset-baseline)
                [[ "$resource" != "inspection" ]] && { echo "Error: only inspection supports reset-baseline"; exit 1; }
                [[ $# -lt 1 ]] && { echo "Error: missing id"; exit 1; }
                api_call POST "$prefix/$1/reset-baseline" ;;
            *) echo "Error: unknown command '$cmd' for $resource"; usage ;;
        esac
        ;;
    history)
        case "$cmd" in
            list)
                page_size="${1:-20}"
                page="${2:-1}"
                keyword="${3:-}"
                similarity_max="${4:-}"
                query="$prefix?page_size=${page_size}&page=${page}"
                [[ -n "$keyword" ]] && query="${query}&keyword=${keyword}"
                [[ -n "$similarity_max" ]] && query="${query}&similarity_max=${similarity_max}"
                api_call GET "$query" ;;
            get)
                [[ $# -lt 1 ]] && { echo "Error: missing id"; exit 1; }
                api_call GET "$prefix/$1" ;;
            delete)
                [[ $# -lt 1 ]] && { echo "Error: missing id"; exit 1; }
                api_call DELETE "$prefix/$1" ;;
            clear)
                api_call DELETE "$prefix" ;;
            deleted)
                api_call GET "$prefix/deleted" ;;
            restore)
                [[ $# -lt 1 ]] && { echo "Error: missing id"; exit 1; }
                api_call POST "$prefix/$1/restore" ;;
            *) echo "Error: unknown command '$cmd' for history"; usage ;;
        esac
        ;;
    compare)
        case "$cmd" in
            run)
                [[ $# -lt 1 ]] && { echo "Error: missing json body"; exit 1; }
                api_call POST "/api/compare" "$1" ;;
            quick)
                [[ $# -lt 1 ]] && { echo "Error: missing json body"; exit 1; }
                api_call POST "/api/quick-compare" "$1" ;;
            *) echo "Error: unknown command '$cmd' for compare"; usage ;;
        esac
        ;;
    autologin)
        case "$cmd" in
            run)
                [[ $# -lt 1 ]] && { echo "Error: missing json body"; exit 1; }
                api_call POST "/api/auto-login" "$1" ;;
            *) echo "Error: unknown command '$cmd' for autologin"; usage ;;
        esac
        ;;
    shots)
        case "$cmd" in
            get)
                [[ $# -lt 2 ]] && { echo "Error: missing table or run_id"; exit 1; }
                api_call GET "/api/run-action-shots/$1/$2" ;;
            image)
                [[ $# -lt 3 ]] && { echo "Error: missing table, run_id, or field"; exit 1; }
                api_call GET "/api/run-image/$1/$2/$3" ;;
            *) echo "Error: unknown command '$cmd' for shots"; usage ;;
        esac
        ;;
    settings)
        case "$cmd" in
            admins-get)
                api_call GET "/api/settings/admins" ;;
            admins-set)
                [[ $# -lt 1 ]] && { echo "Error: missing json body"; exit 1; }
                api_call POST "/api/settings/admins" "$1" ;;
            feishu-get)
                api_call GET "/api/settings/feishu" ;;
            feishu-set)
                [[ $# -lt 1 ]] && { echo "Error: missing json body"; exit 1; }
                api_call POST "/api/settings/feishu" "$1" ;;
            *) echo "Error: unknown command '$cmd' for settings"; usage ;;
        esac
        ;;
    auth)
        case "$cmd" in
            status)
                api_call GET "/api/auth/status" ;;
            logout)
                api_call POST "/api/auth/logout" ;;
            *) echo "Error: unknown command '$cmd' for auth"; usage ;;
        esac
        ;;
    diag)
        case "$cmd" in
            health)
                # No auth needed for health check
                curl -s --fail-with-body "${UDIFF_BASE_URL}/api/health" || {
                    echo "Error: health check failed — ${UDIFF_BASE_URL} unreachable"
                    exit 1
                } ;;
            oss)
                api_call GET "/api/oss-debug" ;;
            *) echo "Error: unknown command '$cmd' for diag"; usage ;;
        esac
        ;;
esac

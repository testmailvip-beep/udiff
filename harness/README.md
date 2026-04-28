# qa_harness

A Claude Code harness for configuring UI visual regression tasks on [udiff](http://localhost:8080) using natural language.

## What It Does

Provide a URL and describe what you want to inspect. The harness analyzes the page, discovers interactive elements (buttons, carousels, nav links, forms), and auto-generates the correct udiff configuration with proper selectors and navigation handling.

Supports the full udiff feature set:
- **Inspections** — recurring single-page visual monitoring
- **Scheduled Tasks** — recurring two-page comparison (e.g. staging vs production)
- **Compare** — one-shot two-page comparison
- **Token Profiles** — saved authentication (cookies, headers, localStorage) for testing logged-in pages
- **Auto Login** — automated credential capture via Playwright
- **History** — view comparison results and action step screenshots

## Prerequisites

- [Claude Code](https://docs.anthropic.com/en/docs/claude-code) installed
- `curl` and `jq` available
- Optional: Playwright for automated Feishu OAuth login

## Quick Start

```bash
git clone https://github.com/testmailvip-beep/udiff.git
cd qa_harness
# Optional: install Playwright for automated login
pip3 install playwright && python3 -m playwright install chromium
claude
```

If no saved session exists, the `/inspect` skill will automatically trigger Feishu OAuth login:
- With Playwright: opens a browser window, extracts cookie after login, saves to `~/.udiff-session`
- Without Playwright: opens login URL in your browser, prompts you to paste the cookie, saves it

The session is persisted automatically — no need to manually export environment variables.

## Usage

### Basic inspection (auto-discovery)

```
/inspect https://www.example.com
```

Analyzes the page, shows discovered buttons/links/carousels/forms, and asks which to cover.

### Smart inspection (with actions)

```
/inspect https://www.example.com "Click through all carousel slides and capture each"
/inspect https://www.example.com "Hover over each nav menu item to reveal dropdowns"
/inspect https://www.example.com/products "Click the API Documentation button"
```

### Configurable options (parsed from description)

```
/inspect https://m.example.com "mobile viewport, check homepage"
/inspect https://www.example.com "threshold 0.05, every 30 minutes"
/inspect https://www.example.com "retina, scroll first, wait for .hero-section"
/inspect https://dashboard.example.com "use token my-login-profile"
```

### One-shot page comparison

```
/compare https://staging.example.com https://www.example.com
/compare https://staging.example.com https://www.example.com "mobile viewport, strict threshold"
/compare https://staging.example.com https://www.example.com "click the login button on both pages"
```

### Recurring page comparison

```
/schedule https://staging.example.com https://www.example.com
/schedule https://staging.example.com https://www.example.com "every 30 minutes, threshold 0.05"
/schedule https://www.example.com https://www.example.org "daily, compare CN vs global site"
```

### Direct API operations

For tasks beyond the three skills, talk to Claude naturally:

```
"Create a token profile with these cookies: ..."
"Auto-login to https://dashboard.example.com with user@example.com"
"Show me the last 5 inspection runs for task abc123"
"List all my scheduled comparison tasks"
"Restore the inspection I just deleted"
```

### Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `UDIFF_SESSION` | No | Override saved session cookie (default: reads from `~/.udiff-session`) |
| `UDIFF_BASE_URL` | No | Override udiff API URL (default: `http://localhost:8080`) |

## File Structure

```
qa_harness/
├── CLAUDE.md                          # Harness behavior protocol
├── .claude/
│   ├── settings.json                  # Permission allowlist
│   └── skills/
│       ├── inspect/SKILL.md           # /inspect — single-page recurring monitoring
│       ├── compare/SKILL.md           # /compare — one-shot two-page comparison
│       └── schedule/SKILL.md          # /schedule — recurring two-page comparison
├── knowledge/
│   ├── udiff-api.md                   # Full API reference (from OpenAPI spec)
│   ├── selector-rules.md             # 8 selector and navigation rules
│   ├── action-patterns.md            # Action generation patterns
│   └── page-analysis.md              # Page analysis methodology
└── scripts/
    ├── lib.sh                         # Shared functions
    ├── health-check.sh                # Environment health check
    ├── udiff-api.sh                   # Full API wrapper (all resources)
    ├── udiff-login.sh                 # Feishu OAuth login
    ├── udiff-login.py                 # Playwright-based automated login
    └── fetch-page.sh                  # Page HTML fetcher
```

## How It Works

1. Fetches the target page HTML and analyzes its structure
2. Detects the frontend framework (Next.js, React, Vue) to determine routing behavior
3. Discovers interactive elements: carousels, navigation, buttons, forms
4. Generates CSS selectors with learned rules:
   - Carousel buttons prefixed with `.swiper-slide-active`
   - Pagination dots clicked before slide interaction (stops autoplay)
   - `target="_blank"` links: `wait_for_navigation: true` (engine auto-removes attribute)
   - SPA internal links: `wait_for_navigation: false`, increased delay
5. Presents the proposed configuration for review (all fields visible and overridable)
6. Submits to the udiff API and verifies creation

## API Coverage

The harness wraps the full udiff API via `scripts/udiff-api.sh`:

```
bash scripts/udiff-api.sh <resource> <command> <session> [args]
```

| Resource | Commands |
|----------|----------|
| `inspection` | create, list, get, update, delete, restore, deleted, toggle, run, runs |
| `scheduled` | create, list, get, update, delete, restore, deleted, toggle, run, runs |
| `compare` | run, quick |
| `token` | create, list, get, update, delete, restore, deleted |
| `autologin` | run |
| `history` | list, get, delete, clear, deleted, restore |
| `shots` | get |
| `settings` | admins-get, admins-set, feishu-get, feishu-set |
| `auth` | status, logout |
| `diag` | health, oss |

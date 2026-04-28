# udiff

Visual regression testing tool with AI-powered configuration. Catch UI changes before your users do.

udiff takes screenshots of web pages, compares them pixel-by-pixel, and alerts you when something changes. The included Claude Code harness lets you configure everything with natural language.

## Architecture

```
udiff/
├── server/     # FastAPI backend — screenshot capture, image diff, task scheduling
└── harness/    # Claude Code harness — configure tasks via natural language
```

- **server**: Playwright-based screenshot engine with SSIM + pixel-level comparison, recurring inspections, scheduled comparisons, Feishu OAuth login, and notification support
- **harness**: A Claude Code project that understands udiff's API and generates correct task configurations from plain language descriptions like "monitor the homepage carousel every hour"

## Quick Start

### 1. Clone

```bash
git clone https://github.com/testmailvip-beep/udiff.git
cd udiff
```

### 2. Configure

```bash
cp .env.example .env
# Edit .env — at minimum set MYSQL_PASSWORD and SESSION_SECRET
```

### 3. Run with Docker Compose

```bash
docker compose up -d
```

This starts MySQL and the udiff server. The UI is available at `http://localhost:8080`.

### 4. (Optional) Use the Claude Code Harness

```bash
cd harness
claude
```

Then describe what you want:

```
/inspect https://www.example.com "monitor the hero carousel, mobile viewport"
```

## Configuration

All configuration is via environment variables (or `.env` file). See [`.env.example`](.env.example) for the full list.

### Required

| Variable | Description |
|----------|-------------|
| `MYSQL_PASSWORD` | MySQL root password |
| `SESSION_SECRET` | Session encryption key (generate with `python3 -c "import uuid; print(uuid.uuid4().hex)"`) |

### Authentication (Optional)

udiff uses [Feishu / Lark](https://open.feishu.cn) OAuth for user login. Without it, the service runs in single-user mode.

| Variable | Description |
|----------|-------------|
| `FEISHU_APP_ID` | Feishu app ID |
| `FEISHU_APP_SECRET` | Feishu app secret |
| `FEISHU_ALLOWED_TENANT_KEY` | Restrict login to a specific tenant |

To set up Feishu auth:
1. Create an app at [Feishu Open Platform](https://open.feishu.cn)
2. Add redirect URL: `http://your-domain:8080/api/auth/callback`
3. Enable the `authen` scope (and `im:message:send_as_bot` for notifications)
4. Copy App ID and App Secret to `.env`

### Storage

Screenshots are stored **locally** by default (in `./server/screenshots/`). For production, configure Aliyun OSS:

| Variable | Description |
|----------|-------------|
| `OSS_ENDPOINT` | OSS endpoint (e.g., `oss-cn-shanghai.aliyuncs.com`) |
| `OSS_BUCKET` | OSS bucket name |
| `OSS_ACCESS_KEY_ID` | Access key |
| `OSS_ACCESS_KEY_SECRET` | Access secret |

### Admin

| Variable | Description |
|----------|-------------|
| `UDIFF_ADMINS` | Comma-separated list of admin usernames or emails |

## Features

### Visual Regression Testing
- **Inspections**: Recurring single-page monitoring with configurable thresholds
- **Scheduled Comparisons**: Two-page comparison (e.g., staging vs production)
- **One-shot Compare**: Immediate side-by-side comparison

### Smart Screenshot Engine
- Playwright-based with Chromium
- Handles SPA frameworks (Next.js, React, Vue)
- Carousel/Swiper detection with 12 built-in selector rules
- Lazy-load warmup for full-page screenshots
- Cookie consent auto-dismiss
- Configurable viewport, retina, and scroll capture

### Task Management
- Soft delete with restore
- Task sharing between users
- Named groups for organization
- Batch operations (delete, move, re-configure)
- Token profiles for authenticated page testing

### Notifications
- Feishu webhook alerts on diff detection
- Configurable thresholds and recipients
- Per-task notification settings

### Claude Code Harness
- `/inspect` — Create inspection tasks from natural language
- `/compare` — One-shot page comparison
- `/schedule` — Recurring comparison tasks
- Domain-specific learning — the harness remembers site quirks
- Self-learning sync — auto-detects API changes

## API

The server exposes a RESTful API. Key resources:

| Resource | Endpoints |
|----------|-----------|
| Inspections | CRUD + run, toggle, reset-baseline, runs |
| Scheduled Tasks | CRUD + run, toggle, runs |
| Compare | run, quick |
| Tokens | CRUD (authentication profiles) |
| Auto Login | Playwright-based credential capture |
| History | List, get, delete, restore |
| Groups | CRUD + batch operations |

Full API reference: [`harness/knowledge/udiff-api.md`](harness/knowledge/udiff-api.md)

## Development

### Manual Setup (without Docker)

```bash
# Server
cd server
pip install -r requirements.txt
playwright install chromium
python main.py

# Harness
cd harness
claude
```

### Requirements

- Python 3.9+
- MySQL 8.0+
- Chromium (installed via Playwright)

## License

[Apache License 2.0](LICENSE)

---
name: inspect
description: "Create a udiff UI inspection task from a URL and optional natural language description. Asks about token, notification, scroll, and full-page options before creating. With description: analyzes page HTML and auto-generates actions with correct selectors."
argument-hint: "<url> [natural language description of what to inspect]"
---

# /inspect Skill

You are creating a udiff UI inspection task. Follow this workflow precisely.

## Input Parsing

From `$ARGUMENTS`, extract:
- **URL**: first token (must start with `http://` or `https://`). If no valid URL is found, report: "Please provide a URL starting with http:// or https://" and stop.
- **Description**: everything after the URL (may be empty)

From the description, also detect **explicit** configuration overrides. Look for keywords like:
- **Viewport**: "mobile" → 375x812, "tablet" → 768x1024, "1080p" → 1920x1080 (default), or explicit "WxH"
- **Threshold**: "threshold 0.05", "strict" → 0.01, "loose" → 0.3
- **Interval**: "every 30 minutes", "hourly" (default), "every 2 hours"
- **Retina**: "retina" or "2x" → device_scale_factor: 2.0
- **Scroll capture**: "scroll first", "lazy loading" → scroll_before_capture: true
- **Wait for element**: "wait for .content" → wait_for: ".content"
- **Token**: "use token <name/id>" → look up token_id
- **Notification**: "通知我", "notify me" → enable; "不要通知", "no notification" → disable
- **Full page**: "full page" → full_page: true; "viewport only" → full_page: false
- **Ignore images**: "ignore images", "忽略图片" → ignore_images: true
- **Ignore regions**: "ignore region 100,200,300,400" → parse as ignore_regions
- **Webhook**: "webhook https://..." → set per-task feishu_webhook

Any option **not** mentioned in the description is **unresolved** and must be asked in the Configuration Questionnaire (Step 3).

## Step 1: Get Authentication

Get a valid session by running the login script. It reads any saved session from `~/.udiff-session`, validates it against the API, and re-authenticates via Feishu OAuth if expired:
```bash
bash scripts/udiff-login.sh
```

Store the returned cookie value as `UDIFF_SESSION` for all subsequent API calls.

**If the script fails or returns no cookie**, report the authentication error to the user and stop — do not proceed with an empty or invalid session.

## Step 2: Validate Connectivity

```bash
bash scripts/udiff-api.sh inspection list "$UDIFF_SESSION" 1
```

If this fails, report the error and stop.

## Step 3: Configuration Questionnaire

For any option **not already resolved** from the user's description, ask the user. Present all unresolved questions together in one prompt. Only ask about options that weren't explicitly mentioned.

Questions to ask (skip any already answered by the description):

1. **Token (认证)**: "目标页面是否需要登录态？是否使用已保存的 Token Profile？"
   - If yes → ask for token name/ID, set `token_id`
   - If no → `token_id: null`

2. **Notification (通知)**: "对比失败或相似度低于阈值时，是否需要飞书通知？"
   - If yes → `notify_on_failure: true`, `notify_on_threshold: true`
   - If no → `notify_on_failure: false`, `notify_on_threshold: false`

3. **Threshold (阈值)**: only ask if notification is enabled: "相似度低于多少触发通知？(默认 0.1，即 90% 相似度以下通知)"
   - User provides value → set `threshold`
   - User accepts default or notification is disabled → `threshold: 0.1`

4. **Scroll (下拉)**: "是否需要先下拉页面加载懒加载内容再截图？"
   - If yes → `scroll_before_capture: true`
   - If no → `scroll_before_capture: false`

5. **Full page (全页面)**: "是否截取完整页面？选否则只截取当前视口区域。"
   - If yes → `full_page: true`
   - If no → `full_page: false`

6. **Wait after load (加载等待)**: "页面加载后等待多久再截图？(默认 5000ms，SPA/JS 重的页面建议更长)"
   - User provides value → set `wait_after_load`
   - User accepts default → `wait_after_load: 5000`

7. **Ignore images (忽略图片)**: "页面是否有动态图片(广告、头像、轮播图)需要在对比时忽略？"
   - If yes, ask: "忽略所有图片/视频/canvas，还是指定特定元素的 CSS 选择器？"
     - All → `ignore_images: true`
     - Specific → `ignore_image_selectors: [".ad-banner", ".avatar"]`
   - If no → `ignore_images: false`

8. **Ignore regions (忽略区域)**: "是否有特定的页面区域(如时间戳、随机广告位)需要忽略？"
   - If yes → ask for coordinates (x, y, width, height) and optional label for each region
   - If no → `ignore_regions: []`

9. **Feishu webhook (飞书通知地址)**: only ask if notification is enabled: "是否使用自定义飞书 Webhook 地址？(留空使用系统默认)"
   - If provided → set `feishu_webhook`
   - If empty → `feishu_webhook: null` (use system default)

**When the user declines all**: use conservative defaults — no notification, no scroll, viewport-only capture.

## Step 4: Determine Mode

### Basic Mode (no description)

Generate a task name from the URL path, e.g. `example.com - homepage`.

Continue to Step 5 to fetch and analyze the page. In Step 7, use **Discovery Mode** to present the discovered elements and ask the user which ones to cover.

### Smart Mode (description provided)

Continue to Step 5.

## Step 5: Fetch Page HTML

```bash
bash scripts/fetch-page.sh "<target URL>"
```

Read the returned HTML content.

## Step 5.5: Load Domain Knowledge

Extract the domain from the target URL (e.g., `dashboard.example.com` from `https://dashboard.example.com/pricing`).

Check if domain-specific lessons exist:
```bash
ls knowledge/domains/{domain}/lessons.md 2>/dev/null
```

If the file exists, read it. Apply all **active** lessons as additional constraints during action generation (Step 7). Domain lessons override generic rules when they conflict.

Also check for relevant validated tmp lessons:
```bash
ls knowledge/tmp/*.md 2>/dev/null
```

Read any with status `validated` — treat them as draft rules to consider.

## Step 6: Analyze Page

Read `knowledge/page-analysis.md` and apply the analysis methodology:

1. **Detect framework**: Look for Next.js (`__NEXT_DATA__`, `/_next/`), React, Vue markers
2. **Map navigation**: Find all `<nav>` links, classify internal vs external, check `target="_blank"`
3. **Discover interactive elements**: buttons, links, forms, carousels
4. **Detect dynamic components**: Swiper instances, tabs, accordions, modals
5. **Count carousel slides**: Count `.swiper-slide` elements, note pagination

Build a structural map of the page.

**SPA guardrail**: If the page is a SPA and the fetched HTML body is nearly empty (e.g., only `<div id="root"></div>`), warn the user that static HTML analysis is unreliable — selectors based on the static HTML may not exist at runtime. Suggest using a longer `wait_after_load` and verifying selectors manually in a browser.

**Important**: If a cookie consent banner is detected, record it — it must be dismissed as the **first action** in every task. See `knowledge/action-patterns.md` Cookie Consent section.

**Important**: If nav items have hidden dropdown submenus (visible only on hover), record which links require hover-then-click. See `knowledge/action-patterns.md` Nav Dropdown section.

## Step 7: Generate Actions

Read `knowledge/selector-rules.md` — apply ALL rules.
If domain lessons were loaded in Step 5.5, apply domain-specific overrides on top.
Read `knowledge/action-patterns.md` — use as a lookup for action configs.

### Smart Mode (description provided)

Match the user's description against discovered elements:
- Identify which elements the user wants to interact with
- Determine the correct action type for each
- Generate the proper CSS selector
- Apply navigation rules based on framework and link type

If the description asks for full coverage (e.g., "覆盖所有按钮", "cover all links", "所有可以跳转的", "click all buttons and links"), → skip the category selection and go directly to **Full Coverage Mode** below.

### Discovery Mode (no description provided)

When no description was given, present the discovered elements from Step 6 to the user:

```
Page analysis for <url>:

  Navigation (<count> links):
    - <text> (<href>) — <internal SPA / external / target="_blank">
    ...

  Buttons/CTAs (<count>):
    - "<text>" — <link target or action>
    ...

  Carousel (<count> instances, <slides> slides, nav: <dots/arrows/none>):
    - Slide 1: <CTA or content summary>
    - Slide 2: ...
    ...

  Cards (<count>):
    - <label> (<href>)
    ...

  Forms (<count>):
    - <form description>: <field1>, <field2>, ..., submit

Which elements do you want to cover?
  1. All navigation links — click each and capture
  2. All buttons/CTAs — click each and capture
  3. Carousel walkthrough — click through all slides
  4. Card links — click each card
  5. All of the above (full coverage)
  6. None — screenshot only, no actions
```

Only show categories that actually exist on the page. The user can select multiple categories.

- If the user selects individual categories (1-4): generate actions for a **single task** (max 10 actions). If more than 10, split into multiple tasks.
- If the user selects "All of the above" or "full coverage" → proceed to **Full Coverage Mode**.
- If the user selects "None" → create the task with an empty actions array.

### Full Coverage Mode

When the user asks for full coverage, follow `knowledge/page-analysis.md` Step 7 (Full Element Enumeration) to discover and enumerate **every individual clickable element** on the page.

**Core principle**: each element that causes page navigation needs its **own** inspection task, because clicking navigates away from the original page.

#### 7a. Enumerate all navigating elements

Extract every `<a href>` and clickable `<button>` on the page. For each, record:
- text, href, target attribute
- section: nav / hero-carousel / body / card-carousel / footer
- For carousel elements: which slide (index), carousel navigation method (dots/arrows/none)

Deduplicate by `(href, text[:30])` — desktop/mobile nav duplicates collapse to one. Filter out static resources, anchors, logo links.

#### 7b. Classify navigation type

Apply `selector-rules.md` Rule 5 decision tree:
- Same origin + SPA → `wait_for_navigation: false`, `delay: 3000`
- Cross-origin or `target="_blank"` → `wait_for_navigation: true`, `delay: 500`

#### 7c. Map carousel slides

For each Swiper on the page:
1. Detect navigation: `.swiper-pagination-bullet` (dots) vs arrow buttons vs none
2. If arrows: identify the next button selector, distinguish from other carousels by size class
3. List each slide's clickable elements with their hrefs

#### 7d. Generate task list

One task per navigating element:

| Element type | Actions | Structure |
|---|---|---|
| Nav link | 1 | `click a[href="..."]` |
| Carousel CTA on slide 1 | 1 | `click .swiper-slide-active a[href*="..."]` |
| Carousel CTA on slide N | N | (N-1) × next button click + 1 CTA click on `.swiper-slide-active` |
| Body button / card | 1 | `click a[aria-label="..."]` or `click a[href="..."]` |

Plus one **homepage baseline task** with no actions (screenshot only).

#### 7e. Present summary and confirm

```
Full coverage for <url>:
  Nav links: <N> tasks
  Hero carousel: <N> tasks (<slides> slides × <CTAs/slide>)
  Cards: <N> tasks
  Other buttons: <N> tasks
  Homepage baseline: 1 task (screenshot only)
  ─────────────────────
  Total: <N> inspection tasks

  Common settings:
    full_page=<bool>, threshold=<val>
    notify=<yes/no>, wait_after_load=5000
    interval=<minutes>min, viewport=1920x1080

Create all <N> tasks? (y/n)
```

Wait for user confirmation before proceeding.

#### 7f. Batch create via Python

**Critical**: Do NOT use bash heredoc or string interpolation for JSON with CSS selectors. The quotes in selectors (e.g., `a[href="..."]`) will break the JSON.

Write a Python script inline that:
1. Defines all tasks as a Python list of dicts
2. For each task, writes JSON to a temp file via `json.dump()`
3. Calls `curl -d @tmpfile` to create the inspection
4. Reports progress: `[1/N] task_name... OK (id=X)`

```python
import json, subprocess, tempfile, os, sys

UDIFF_BASE_URL = os.environ.get("UDIFF_BASE_URL", "http://localhost:8080")
UDIFF_SESSION = "<session>"

def create_task(task_data):
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(task_data, f)
        tmpfile = f.name
    result = subprocess.run([
        "curl", "-s", "--fail-with-body",
        "-H", f"Cookie: udiff_session={UDIFF_SESSION}",
        "-H", "Content-Type: application/json",
        "-d", f"@{tmpfile}", f"{UDIFF_BASE_URL}/api/inspections"
    ], capture_output=True, text=True)
    os.unlink(tmpfile)
    if result.returncode != 0:
        raise RuntimeError(f"curl failed (exit {result.returncode}): {result.stderr}")
    resp = json.loads(result.stdout)
    if "error" in resp:
        raise RuntimeError(f"API error: {resp['error']}")
    return resp

tasks = [ ... ]  # all task dicts
succeeded, failed = [], []

for i, task in enumerate(tasks, 1):
    try:
        resp = create_task(task)
        succeeded.append(resp["id"])
        print(f"[{i}/{len(tasks)}] {task['name']}... OK (id={resp['id']})")
    except Exception as e:
        failed.append((task["name"], str(e)))
        print(f"[{i}/{len(tasks)}] {task['name']}... FAILED: {e}")

print(f"\nDone: {len(succeeded)} succeeded, {len(failed)} failed")
if failed:
    print("Failed tasks:")
    for name, err in failed:
        print(f"  - {name}: {err}")
    sys.exit(1)
```

After creation, verify a sample (first + last) with `inspection get`.

**Partial failure handling**: If some tasks fail during batch creation, continue creating the remaining tasks. At the end, report: how many succeeded, how many failed, and the error details for each failure. Do not abort the entire batch on a single failure.

### Action Rules (all modes)

**Critical checks for EVERY action**:
1. Is the element inside a Swiper slide? → Prefix with `.swiper-slide-active` (Rule 1)
2. Does interacting with a specific slide require carousel stabilization? → Add pagination dot click first (Rule 2), or use arrow navigation (Rule 8)
3. Does the link have `target="_blank"`? → `wait_for_navigation: true` (Rule 3, engine auto-removes target="_blank")
4. Is this a same-origin link in a SPA? → `wait_for_navigation: false`, `delay: 3000` (Rule 4)
5. Is this a cross-origin link without `target="_blank"`? → `wait_for_navigation: true` (Rule 5)
6. Is the text selector ambiguous (desktop + mobile)? → Use CSS selector instead (Rule 6)
7. Is the element JS-generated? → Ensure `wait_after_load: 5000` (Rule 7)
8. Is the carousel missing pagination dots? → Use arrow button navigation (Rule 8)
9. Will `ignore_images` or `ignore_image_selectors` conflict with action targets? → Review interaction (Rule 9)

**Smart defaults based on page analysis** (only apply if the user has NOT already answered the corresponding question in the questionnaire — questionnaire answers always take precedence):
- If page has lazy-loading or infinite scroll and user did not answer the scroll question → suggest `scroll_before_capture: true`
- If page has heavy JS/SPA → use `wait_after_load: 5000` or higher
- If a specific element must load before capture → set `wait_for` to that selector
- If user mentioned a saved token profile → set `token_id`

**Limit**: Maximum 10 actions per inspection task. If more are needed, create multiple tasks.

## Step 8: Present and Confirm

### Single task (Smart Mode / Discovery Mode with individual categories)

Show the user the proposed configuration:

```
Inspection task:
  Name: <name>
  URL: <url>
  Viewport: <width>x<height> (scale: <device_scale_factor>)
  Actions: <count>
    1. <description> — selector: <selector>
    2. <description> — selector: <selector>
    ...
  Settings:
    full_page=<bool>, scroll_before_capture=<bool>
    wait_after_load=<ms>, threshold=<value>, interval=<minutes>min
    wait_for=<selector or "none">
    token_id=<id or "none">
    ignore_images=<bool>, ignore_image_selectors=<list or "none">
    ignore_regions=<list or "none">
  Notification: failure=yes, threshold=yes, webhook=<url or "system default">

Create this inspection? (y/n)
```

### Multiple tasks (Full Coverage Mode)

The confirmation is done in Step 7e (full coverage summary). After the user confirms, proceed directly to Step 9.

If the user opted out of notification, show `Notification: disabled` instead.

Wait for user confirmation.

**If the user declines** (answers "no"): ask what they'd like to change. Do not silently abandon the task.

**If zero interactive elements were found** in Step 6: inform the user that the page has no discoverable interactive elements. Offer to create a screenshot-only task (no actions) instead.

## Step 9: Submit

**Before submitting**, re-validate the session is still valid (the user may have spent significant time in the questionnaire/confirmation):
```bash
bash scripts/udiff-api.sh auth status "$UDIFF_SESSION"
```
If the session has expired, re-run `bash scripts/udiff-login.sh` to get a fresh session before proceeding.

### Single task

Construct the full JSON body and create the inspection:

```json
{
  "name": "<name>",
  "page": {
    "url": "<url>",
    "actions": [
      {
        "type": "click",
        "selector": "<css selector>",
        "delay": 500,
        "wait_for_navigation": false,
        "description": "<step description>"
      }
    ],
    "token_id": null,
    "wait_for": null,
    "wait_timeout": 10000
  },
  "viewport": {
    "width": 1920,
    "height": 1080,
    "device_scale_factor": 1.0
  },
  "full_page": true,
  "scroll_before_capture": false,
  "threshold": 0.1,
  "wait_after_load": 5000,
  "interval_minutes": 60,
  "enabled": true,
  "notify_on_failure": true,
  "notify_on_threshold": true,
  "feishu_webhook": null,
  "ignore_regions": [],
  "ignore_images": false,
  "ignore_image_selectors": []
}
```

```bash
bash scripts/udiff-api.sh inspection create "$UDIFF_SESSION" '<json body>'
```

### Multiple tasks (Full Coverage Mode)

Use a Python script for batch creation as described in Step 7f. Write all task definitions in Python, use `json.dump()` + temp file + `curl -d @file` for each task. Report progress inline.

## Step 10: Verify

### Single task

Parse the response to get the inspection ID, then verify:

```bash
bash scripts/udiff-api.sh inspection get "$UDIFF_SESSION" "<id>"
```

### Multiple tasks (Full Coverage Mode)

Verify a sample — the first and last created tasks:

```bash
bash scripts/udiff-api.sh inspection get "$UDIFF_SESSION" "<first_id>"
bash scripts/udiff-api.sh inspection get "$UDIFF_SESSION" "<last_id>"
```

Report success:
```
Full coverage complete!
  Total tasks: <N>
  IDs: <first_id> - <last_id>
  Status: all enabled
  Threshold: <value>
  Notification: <enabled/disabled>
```

## Error Handling

- If page fetch fails: report error, suggest checking the URL
- If selector generation is uncertain: document assumptions, flag to user
- If API call fails: show the error response, suggest checking the session cookie
- If description doesn't match any discovered elements: report what was found and ask user to clarify
- If user accidentally deletes a task: use `bash scripts/udiff-api.sh inspection restore "$UDIFF_SESSION" "<id>"` to recover it. Use `bash scripts/udiff-api.sh inspection deleted "$UDIFF_SESSION"` to list recoverable tasks

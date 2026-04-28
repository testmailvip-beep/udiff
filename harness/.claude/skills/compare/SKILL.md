---
name: compare
description: "One-shot visual comparison of two pages. Immediately compares page A vs page B and shows the diff result."
argument-hint: "<url_a> <url_b> [description: viewport, threshold, actions, auth, etc.]"
---

# /compare Skill

You are running a one-shot visual comparison between two pages. Follow this workflow precisely.

## Input Parsing

From `$ARGUMENTS`, extract:
- **URL A**: first token starting with `http://` or `https://`
- **URL B**: second token starting with `http://` or `https://`
- **Description**: everything after the two URLs (may be empty)

If only one URL is provided, ask the user for the second URL. If no valid URL is found, report: "Please provide URLs starting with http:// or https://" and stop.

From the description, detect **explicit** configuration overrides:
- **Viewport**: "mobile" → 375x812, "tablet" → 768x1024, "1080p" → 1920x1080 (default), or explicit "WxH"
- **Threshold**: "threshold 0.05", "strict" → 0.01, "loose" → 0.3
- **Retina**: "retina" or "2x" → device_scale_factor: 2.0
- **Scroll capture**: "scroll first", "lazy loading" → scroll_before_capture: true
- **Wait for element**: "wait for .content" → set wait_for on both pages
- **Token**: "use token <name/id>" → look up token_id, apply to both pages (or per-page: "page A use token X, page B use token Y")
- **Full page**: "full page" → full_page: true; "viewport only" → full_page: false
- **Actions**: if description mentions interactive steps (click, hover, etc.), generate actions using selector-rules.md and action-patterns.md
- **Task name**: "name: xxx" → set task_name
- **Ignore images**: "ignore images", "忽略图片" → ignore_images: true
- **Ignore regions**: "ignore region 100,200,300,400" → parse as ignore_regions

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
bash scripts/udiff-api.sh history list "$UDIFF_SESSION" 1
```

If this fails, report the error and stop.

## Step 3: Configuration Questionnaire

For any option **not already resolved** from the user's description, ask the user. Present all unresolved questions together in one prompt.

Questions to ask (skip any already answered by the description):

1. **Token (认证)**: "目标页面是否需要登录态？是否使用已保存的 Token Profile？"
   - If yes → ask for token name/ID, set `token_id` (can be different per page)
   - If no → `token_id: null`

2. **Scroll (下拉)**: "是否需要先下拉页面加载懒加载内容再截图？"
   - If yes → `scroll_before_capture: true`
   - If no → `scroll_before_capture: false`

3. **Full page (全页面)**: "是否截取完整页面？选否则只截取当前视口区域。"
   - If yes → `full_page: true`
   - If no → `full_page: false`

4. **Wait after load (加载等待)**: "页面加载后等待多久再截图？(默认 3000ms，SPA/JS 重的页面建议 5000+)"
   - User provides value → set `wait_after_load`
   - User accepts default → `wait_after_load: 3000`

5. **Ignore images (忽略图片)**: "页面是否有动态图片(广告、头像、轮播图)需要在对比时忽略？"
   - If yes, ask: "忽略所有图片/视频/canvas，还是指定特定元素的 CSS 选择器？"
     - All → `ignore_images: true`
     - Specific → `ignore_image_selectors: [".ad-banner", ".avatar"]`
   - If no → `ignore_images: false`

6. **Ignore regions (忽略区域)**: "是否有特定的页面区域(如时间戳、随机广告位)需要忽略？"
   - If yes → ask for coordinates (x, y, width, height) and optional label for each region
   - If no → `ignore_regions: []`

7. **Feishu webhook (飞书通知地址)**: "是否使用自定义飞书 Webhook 地址接收对比结果通知？(留空使用系统默认)"
   - If provided → set `feishu_webhook`
   - If empty → `feishu_webhook: null` (use system default)

**When the user declines all**: use conservative defaults — no token, no scroll, viewport-only capture.

## Step 4: Analyze Pages

### Step 4a: Load Domain Knowledge

For each URL (url_a, url_b), extract the domain. Check if domain-specific lessons exist:
```bash
ls knowledge/domains/{domain}/lessons.md 2>/dev/null
```

If found, read all **active** lessons. Apply them as additional constraints during action generation. Domain lessons override generic rules when they conflict. Also check `knowledge/tmp/*.md` for any `validated` lessons.

### Step 4b: Fetch and Analyze

Fetch and analyze both pages:

```bash
bash scripts/fetch-page.sh "<url_a>"
bash scripts/fetch-page.sh "<url_b>"
```

Apply `knowledge/page-analysis.md` methodology to discover interactive elements on each page.

**Important**: If a cookie consent banner is detected on either page, record it — it must be dismissed as the **first action** in each page's action array. If nav items have hidden dropdown submenus, record which links require hover-then-click.

- **If description mentions interactions**: generate actions using `knowledge/selector-rules.md` and `knowledge/action-patterns.md`, matching the description to discovered elements.
- **If no description provided**: use **Discovery Mode** (below) to present discovered elements and ask the user which to cover.

### Discovery Mode (no description provided)

Present discovered elements for each page:

```
Page A (<url_a>) analysis:
  Navigation: <count> links
  Buttons/CTAs: <count>
  Carousel: <count> instances, <slides> slides, nav: <dots/arrows/none>
  Cards: <count>
  Forms: <count>

Page B (<url_b>) analysis:
  Navigation: <count> links
  Buttons/CTAs: <count>
  Carousel: <count> instances
  Cards: <count>
  Forms: <count>

Which elements do you want to cover? (applies to both pages)
  1. All navigation links — click each and capture
  2. All buttons/CTAs — click each and capture
  3. Carousel walkthrough — click through all slides
  4. Card links — click each card
  5. All of the above (full coverage)
  6. None — screenshot only, no actions
```

Only show categories that actually exist on the pages. The user can select multiple categories. Generate matching actions for each page independently (selectors may differ between pages). Apply ALL 9 selector rules.

### Full Coverage Mode

When the user selects "All of the above" or explicitly asks for full coverage, follow the same methodology as inspect/SKILL.md Full Coverage Mode — enumerate every clickable element on both pages, apply `knowledge/page-analysis.md` Step 7 (Full Element Enumeration).

For compare tasks, each page has its own action array. The 10-action limit applies per page. Since compare is one-shot (not recurring), group related actions into fewer tasks where possible. Actions that don't navigate away (hover, scroll) can be combined in the same page's action array.

## Step 5: Build Request

Build the `CompareRequest` JSON body using answers from the questionnaire:

```json
{
  "page_a": {
    "url": "<url_a>",
    "actions": [],
    "token_id": "<from questionnaire or null>",
    "wait_for": null,
    "wait_timeout": 10000
  },
  "page_b": {
    "url": "<url_b>",
    "actions": [],
    "token_id": "<from questionnaire or null>",
    "wait_for": null,
    "wait_timeout": 10000
  },
  "viewport": {
    "width": 1920,
    "height": 1080,
    "device_scale_factor": 1.0
  },
  "full_page": "<from questionnaire>",
  "scroll_before_capture": "<from questionnaire>",
  "threshold": 0.1,
  "wait_after_load": 3000,
  "task_name": "<generated or user-provided name>",
  "ignore_regions": [],
  "ignore_images": false,
  "ignore_image_selectors": [],
  "feishu_webhook": null
}
```

**Important**: Compare default `wait_after_load` is **3000ms** (not 5000 like inspections). Increase to 5000+ for SPA/JS-heavy pages.

Apply any overrides from user input.

## Step 6: Present and Confirm

```
Page comparison:
  Name: <task_name>
  Page A: <url_a>
  Page B: <url_b>
  Viewport: <width>x<height> (scale: <device_scale_factor>)
  Page A actions: <count>
  Page B actions: <count>
  Settings:
    full_page=<bool>, scroll_before_capture=<bool>
    wait_after_load=<ms>, threshold=<value>
    token_id: A=<id or none>, B=<id or none>
    ignore_images=<bool>, ignore_image_selectors=<list or "none">
    ignore_regions=<list or "none">
  Webhook: <url or "system default">

Run comparison? (y/n)
```

Wait for user confirmation.

## Step 7: Submit

**Before submitting**, re-validate the session:
```bash
bash scripts/udiff-api.sh auth status "$UDIFF_SESSION"
```
If expired, re-run `bash scripts/udiff-login.sh`.

```bash
bash scripts/udiff-api.sh compare run "$UDIFF_SESSION" '<json body>'
```

## Step 8: Report Results

Parse the `CompareResult` response and report:

```
Comparison complete!
  Similarity: <similarity>%
  Diff pixels: <diff_pixel_count> / <total_pixel_count>
  Threshold: <threshold> → <PASS or FAIL>

  Screenshot A: <screenshot_a_url>
  Screenshot B: <screenshot_b_url>
  Diff image:   <diff_image_url>

  Task ID: <task_id> (saved to history)
```

If similarity < threshold, highlight the result as a failure.

If the response includes `segments`, also report per-segment results.

## Error Handling

- If page fetch fails: report error, suggest checking the URL
- If API call fails: show the error response, suggest checking the session cookie
- If one URL is unreachable: report which page failed
- If comparison times out: suggest increasing `wait_after_load` or using `wait_for`
- If user accidentally deletes a history record: use `bash scripts/udiff-api.sh history restore "$UDIFF_SESSION" "<id>"` to recover it. Use `bash scripts/udiff-api.sh history deleted "$UDIFF_SESSION"` to list recoverable records

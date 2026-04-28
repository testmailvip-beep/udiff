# udiff API Reference

> Source of truth: `http://localhost:8080/openapi.json` (v1.2.4)

## Base URL

```
http://localhost:8080
```

## Authentication

All API calls (except initial setup) require a `udiff_session` cookie obtained from Feishu OAuth login.

```
Cookie: udiff_session=eyJ1aWQiOiIxIn0.xxxxx
```

---

## Common Schemas

### ViewportConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `width` | int | 1920 | Viewport width |
| `height` | int | 1080 | Viewport height |
| `device_scale_factor` | float | 1.0 | Device pixel ratio (2.0 for Retina) |

### PageConfig

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `url` | string | Yes | Page URL |
| `headers` | HeaderItem[] | No | Custom HTTP headers sent to the target page |
| `cookies` | CookieItem[] | No | Cookies injected into the browser for the target page |
| `token_id` | string | No | Reference a saved Token Profile by ID (replaces manual headers/cookies) |
| `actions` | ActionStep[] | No | Ordered list of page interactions before screenshot |
| `wait_for` | string | No | CSS selector — wait for this element to appear before proceeding |
| `wait_timeout` | int | 10000 | Timeout (ms) for `wait_for` |

### HeaderItem

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `key` | string | Yes | Header name, e.g. `Authorization` |
| `value` | string | Yes | Header value |

### CookieItem

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `name` | string | Yes | — | Cookie name |
| `value` | string | Yes | — | Cookie value |
| `domain` | string | No | — | Cookie domain |
| `path` | string | No | `/` | Cookie path |
| `httpOnly` | bool | No | false | HttpOnly flag |
| `secure` | bool | No | false | Secure flag |
| `sameSite` | string | No | `Lax` | SameSite policy (`Strict`, `Lax`, `None`) |
| `expires` | number | No | — | Expiry timestamp (Unix seconds) |

### ActionStep

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `type` | ActionType | Yes | — | Action type |
| `selector` | string | No | — | Element selector |
| `selector_type` | SelectorType | No | `css` | Selector type |
| `value` | string | No | — | Input value or key name |
| `delay` | int | No | 500 | Wait after action (ms) |
| `x` | int | No | — | X coordinate (scroll) |
| `y` | int | No | — | Y coordinate (scroll) |
| `wait_for_navigation` | bool | No | false | Wait for page navigation to complete |
| `description` | string | No | — | Step description |

### ActionType (enum)

`click` | `input` | `hover` | `scroll` | `wait` | `select` | `press_key` | `screenshot`

### SelectorType (enum)

`css` | `xpath` | `text` | `id` | `test_id`

### IgnoreRegion

Rectangular regions to exclude from visual comparison (e.g., dynamic ads, timestamps, user avatars).

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `x` | int | Yes | Left edge (px from left) |
| `y` | int | Yes | Top edge (px from top) |
| `width` | int | Yes | Region width (px) |
| `height` | int | Yes | Region height (px) |
| `label` | string | No | Human-readable label for the region |

---

## Execution Behavior

- Maximum **10 actions** per task
- Each action gets a pre/post screenshot
- `_scroll_until_visible()` auto-scrolls to find elements not in viewport
- `wait_for_navigation` uses Playwright's `page.expect_navigation()` with 15s timeout
- For SPA routing, navigation detection falls back to URL change monitoring
- Actions execute sequentially with configurable delay between each

---

## 1. Inspections (巡检)

Single-page recurring visual monitoring. Takes periodic screenshots and compares against the previous run.

### Create Inspection

```
POST /api/inspections
```

**Body** (`InspectionTaskCreate`):

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `name` | string | Yes | — | Task name |
| `page` | PageConfig | Yes | — | Page configuration |
| `viewport` | ViewportConfig | No | 1920x1080 | Viewport settings |
| `full_page` | bool | No | true | Capture full page or viewport only |
| `scroll_before_capture` | bool | No | false | Scroll to bottom before capture (for lazy-loading) |
| `threshold` | float | No | 0.1 | Similarity threshold (0~1), below triggers notification |
| `wait_after_load` | int | No | 5000 | Wait after page load (ms) |
| `interval_minutes` | int | No | 60 | Check interval (min 1) |
| `enabled` | bool | No | true | Whether task is active |
| `notify_on_failure` | bool | No | false | Notify on execution failure |
| `notify_on_threshold` | bool | No | false | Notify when similarity < threshold |
| `feishu_webhook` | string | No | — | Feishu bot webhook URL |
| `notify_user_open_ids` | string[] | No | [] | Feishu user open_ids to notify |
| `notify_chat_ids` | string[] | No | [] | Feishu group chat_ids to notify |
| `shared_user_ids` | string[] | No | [] | User IDs granted full access (view/edit/delete/run) |
| `group_id` | string | No | — | Group ID for organizing tasks |
| `ignore_regions` | IgnoreRegion[] | No | null | Regions to exclude from visual comparison |
| `ignore_images` | bool | No | false | Ignore all `<img>`/`<video>`/`<canvas>` elements during comparison |
| `ignore_image_selectors` | string[] | No | [] | CSS selectors for specific image elements to ignore |

### List Inspections

```
GET /api/inspections?page_size=20&page=1&keyword=xxx&similarity_min=80&similarity_max=95&enabled=true&group_id=xxx
```

| Param | Type | Default | Description |
|-------|------|---------|-------------|
| `page_size` | int | 10 | Results per page (1-100) |
| `page` | int | 1 | Page number |
| `keyword` | string | — | Filter by task name (substring match) |
| `similarity_min` | float | — | Filter tasks with last_similarity ≥ this value |
| `similarity_max` | float | — | Filter tasks with last_similarity ≤ this value |
| `enabled` | bool | — | Filter by enabled/disabled status |
| `group_id` | string | — | Filter by group |

### Get Inspection

```
GET /api/inspections/{id}
```

### Update Inspection

```
PUT /api/inspections/{id}
```

Body: same as create.

### Delete Inspection (soft delete)

```
DELETE /api/inspections/{id}
```

### List Deleted Inspections

```
GET /api/inspections/deleted
```

### Restore Deleted Inspection

```
POST /api/inspections/{id}/restore
```

### Toggle Inspection (enable/disable)

```
PATCH /api/inspections/{id}/toggle?enabled=true
```

Query param `enabled` (bool) — explicitly set enabled state. If omitted, toggles current state.

### Run Inspection Now

```
POST /api/inspections/{id}/run
```

### Reset Baseline

```
POST /api/inspections/{id}/reset-baseline
```

Clears the stored baseline screenshot so the next run becomes the new baseline (no diff on first run after reset).

### Get Inspection Run History

```
GET /api/inspections/{id}/runs
```

Returns up to 20 most recent runs (auto-cleaned, no pagination parameter).

### Get Run Action Screenshots

```
GET /api/run-action-shots/inspection_runs/{run_id}
```

Returns screenshots for each action step in the run.

### Get Run Screenshot Image

```
GET /api/run-image/inspection_runs/{run_id}/{field}
```

Returns binary image data. `field` is the screenshot field name: `screenshot_current`, `screenshot_previous`, or `diff_image`.

---

## 2. Scheduled Tasks (定时对比)

Two-page recurring comparison. Compares page_a against page_b on a schedule.

### Create Scheduled Task

```
POST /api/scheduled-tasks
```

**Body** (`ScheduledTaskCreate`):

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `name` | string | Yes | — | Task name |
| `page_a` | PageConfig | Yes | — | Page A configuration |
| `page_b` | PageConfig | Yes | — | Page B configuration |
| `viewport` | ViewportConfig | No | 1920x1080 | Viewport settings |
| `full_page` | bool | No | true | Capture full page |
| `scroll_before_capture` | bool | No | false | Scroll to bottom before capture |
| `threshold` | float | No | 0.1 | Similarity threshold (0~1) |
| `interval_minutes` | int | No | 60 | Check interval (min 1) |
| `enabled` | bool | No | true | Whether task is active |
| `notify_on_failure` | bool | No | false | Notify on failure |
| `notify_on_threshold` | bool | No | false | Notify when similarity < threshold |
| `feishu_webhook` | string | No | — | Feishu bot webhook URL |
| `notify_user_open_ids` | string[] | No | [] | Feishu user open_ids to notify |
| `notify_chat_ids` | string[] | No | [] | Feishu group chat_ids to notify |
| `shared_user_ids` | string[] | No | [] | User IDs granted full access (view/edit/delete/run) |
| `group_id` | string | No | — | Group ID for organizing tasks |
| `ignore_regions` | IgnoreRegion[] | No | null | Regions to exclude from visual comparison |
| `ignore_images` | bool | No | false | Ignore all `<img>`/`<video>`/`<canvas>` elements during comparison |
| `ignore_image_selectors` | string[] | No | [] | CSS selectors for specific image elements to ignore |

### Other Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/scheduled-tasks?page_size=20&page=1&keyword=xxx&similarity_min=80&similarity_max=95&enabled=true&group_id=xxx` | List tasks (all filters) |
| GET | `/api/scheduled-tasks/{id}` | Get task |
| PUT | `/api/scheduled-tasks/{id}` | Update task |
| DELETE | `/api/scheduled-tasks/{id}` | Delete task (soft) |
| GET | `/api/scheduled-tasks/deleted` | List deleted tasks |
| POST | `/api/scheduled-tasks/{id}/restore` | Restore deleted task |
| PATCH | `/api/scheduled-tasks/{id}/toggle?enabled=true` | Toggle enable/disable (optional `enabled` param) |
| POST | `/api/scheduled-tasks/{id}/run` | Run now |
| GET | `/api/scheduled-tasks/{id}/runs` | Run history (up to 20, auto-cleaned) |

---

## 3. Compare (即时对比)

One-shot comparison between two pages. No scheduling.

### Compare

```
POST /api/compare
```

**Body** (`CompareRequest`):

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `page_a` | PageConfig | Yes | — | Page A |
| `page_b` | PageConfig | Yes | — | Page B |
| `viewport` | ViewportConfig | No | 1920x1080 | Viewport |
| `full_page` | bool | No | true | Full page capture |
| `scroll_before_capture` | bool | No | false | Scroll first |
| `threshold` | float | No | 0.1 | Similarity threshold |
| `wait_after_load` | int | No | 3000 | Wait after load (ms) — **note: default 3000, not 5000** |
| `task_name` | string | No | — | Optional name for history |
| `ignore_regions` | IgnoreRegion[] | No | [] | Regions to exclude from visual comparison |
| `ignore_images` | bool | No | false | Ignore all `<img>`/`<video>`/`<canvas>` elements during comparison |
| `ignore_image_selectors` | string[] | No | [] | CSS selectors for specific image elements to ignore |

**Response** (`CompareResult`):

| Field | Type | Description |
|-------|------|-------------|
| `task_id` | string | Comparison ID |
| `similarity` | number | Similarity percentage |
| `diff_pixel_count` | int | Number of different pixels |
| `total_pixel_count` | int | Total pixels |
| `screenshot_a_url` | string | Page A screenshot (OSS URL) |
| `screenshot_b_url` | string | Page B screenshot (OSS URL) |
| `diff_image_url` | string | Diff visualization (OSS URL) |
| `segments` | SegmentCompare[] | Per-viewport-segment results |
| `logs` | string[] | Execution logs |

### Quick Compare

```
POST /api/quick-compare
```

Same as compare but with simplified processing.

---

## 4. Token Profiles (认证配置)

Saved authentication profiles containing cookies, headers, and localStorage. Referenced by `token_id` in PageConfig.

### Create Token Profile

```
POST /api/tokens
```

**Body** (`TokenProfileCreate`):

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `name` | string | Yes | Profile name |
| `description` | string | No | Description |
| `headers` | HeaderItem[] | No | Custom headers (e.g. Authorization) |
| `cookies` | CookieItem[] | No | Cookies to inject |
| `local_storage` | object | No | LocalStorage key-value pairs |
| `domain` | string | No | Applicable domain |

### Other Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/tokens?page_size=20&page=1&keyword=xxx&group_id=xxx` | List all token profiles |
| GET | `/api/tokens/{id}` | Get token profile |
| PUT | `/api/tokens/{id}` | Update token profile |
| DELETE | `/api/tokens/{id}` | Delete (soft) |
| GET | `/api/tokens/deleted` | List deleted profiles |
| POST | `/api/tokens/{id}/restore` | Restore deleted profile |

---

## 5. Auto Login (自动登录)

Use Playwright to automate login and capture cookies/headers/localStorage into a Token Profile.

### Auto Login

```
POST /api/auto-login
```

**Body** (`AutoLoginRequest`):

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `name` | string | Yes | — | Token profile name to create |
| `login_url` | string | Yes | — | Login page URL |
| `username` | string | Yes | — | Username/email |
| `password` | string | Yes | — | Password |
| `username_selector` | string | No | auto-detect | Username input selector |
| `username_selector_type` | SelectorType | No | css | Selector type |
| `password_selector` | string | No | auto-detect | Password input selector |
| `password_selector_type` | SelectorType | No | css | Selector type |
| `submit_selector` | string | No | auto-detect | Submit button selector |
| `submit_selector_type` | SelectorType | No | css | Selector type |
| `pre_login_actions` | PreLoginAction[] | No | — | Actions before login (e.g. check "agree" box) |
| `wait_after_login` | int | No | 5000 | Wait after login (ms) |
| `success_indicator` | string | No | — | URL substring or selector indicating success |
| `domain` | string | No | — | Domain for the token profile |
| `description` | string | No | — | Description |
| `viewport_width` | int | No | 1920 | Viewport width |
| `viewport_height` | int | No | 1080 | Viewport height |

**PreLoginAction**:

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `type` | string | No | `click` | `click` / `check` / `input` |
| `selector` | string | Yes | — | Element selector |
| `selector_type` | SelectorType | No | css | Selector type |
| `value` | string | No | — | Input value (for type=input) |
| `description` | string | No | — | e.g. "Check agree to terms" |

**Response** (`AutoLoginResult`):

| Field | Type | Description |
|-------|------|-------------|
| `success` | bool | Whether login succeeded |
| `message` | string | Status message |
| `token_id` | string | Created token profile ID |
| `screenshot` | string | Post-login screenshot (base64) |
| `cookies_count` | int | Number of captured cookies |
| `local_storage_count` | int | Number of captured localStorage items |
| `headers_count` | int | Number of captured headers |
| `logs` | string[] | Execution logs |

---

## 6. History (对比历史)

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/history?page_size=20&page=1&keyword=xxx&similarity_min=80&similarity_max=95&group_id=xxx` | List comparison history (all filters) |
| GET | `/api/history/{id}` | Get history detail (full params + results) |
| DELETE | `/api/history/{id}` | Delete single record |
| DELETE | `/api/history` | Clear all history |
| GET | `/api/history/deleted` | List deleted history |
| POST | `/api/history/{id}/restore` | Restore deleted history |

---

## 7. Settings (管理配置)

### Admins

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/settings/admins` | Get admin list (admin only) |
| POST | `/api/settings/admins` | Save admin list (admin only) |

### Feishu Config

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/settings/feishu` | Get Feishu config (masked, admin only after setup) |
| POST | `/api/settings/feishu` | Save Feishu config (admin only after setup) |

---

## 8. Auth

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/auth/status` | Check auth status and current user |
| GET | `/api/auth/feishu/login` | Redirect to Feishu OAuth |
| GET | `/api/auth/feishu/callback` | OAuth callback (internal) |
| POST | `/api/auth/logout` | Logout |

**WARNING — `/api/auth/status` always returns HTTP 200**, even when the session is expired or invalid. You **must** check the `logged_in` field in the response body:

```json
// Valid session:
{"logged_in": true, "user": {"id": "1", "name": "..."}}

// Invalid/expired session:
{"logged_in": false}
```

Never rely on HTTP status code alone to determine auth state. Always parse the JSON body and check `d.get('logged_in') == True`.

---

## 9. Users & Chats (用户与群聊)

Supporting endpoints for notification recipient pickers and task sharing.

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/users` | List registered users (max 500). Returns: open_id, name, avatar_url |
| GET | `/api/feishu/chats` | List Feishu chats the bot has joined. Returns: chat_id, name, avatar |

---

## 10. Group Management (分组管理)

Organize tasks, tokens, and history into named groups.

### GroupCreate

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `name` | string | Yes | Group name (1-255 chars) |
| `type` | string | Yes | One of: `scheduled`, `inspection`, `token`, `history` |

### GroupUpdate

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `name` | string | Yes | New group name |

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/groups?type=inspection` | List groups by type |
| POST | `/api/groups` | Create a group |
| PUT | `/api/groups/{group_id}` | Rename a group |
| DELETE | `/api/groups/{group_id}` | Delete a group |

---

## 11. Batch Operations (批量操作)

All batch endpoints accept `ids: string[]` (1-500 items).

### Batch Delete

| Method | Path | Body |
|--------|------|------|
| POST | `/api/scheduled-tasks/batch-delete` | `{ ids }` |
| POST | `/api/inspections/batch-delete` | `{ ids }` |
| POST | `/api/tokens/batch-delete` | `{ ids }` |
| POST | `/api/history/batch-delete` | `{ ids }` |

### Batch Move (to group)

| Method | Path | Body |
|--------|------|------|
| POST | `/api/scheduled-tasks/batch-move` | `{ ids, group_id }` |
| POST | `/api/inspections/batch-move` | `{ ids, group_id }` |
| POST | `/api/tokens/batch-move` | `{ ids, group_id }` |
| POST | `/api/history/batch-move` | `{ ids, group_id }` |

### Batch Token (change token_id)

| Method | Path | Body |
|--------|------|------|
| POST | `/api/scheduled-tasks/batch-token` | `{ ids, token_id, target }` — target: `a`/`b`/`both` |
| POST | `/api/inspections/batch-token` | `{ ids, token_id }` — target ignored |

### Batch Notify (change notification settings)

| Method | Path | Body |
|--------|------|------|
| POST | `/api/scheduled-tasks/batch-notify` | `{ ids, notify_on_failure, notify_on_threshold, notify_user_open_ids, notify_chat_ids, feishu_webhook }` |
| POST | `/api/inspections/batch-notify` | same |

### Batch Share (change shared_user_ids)

Owner-only: only the task creator can modify sharing. Shared users have full access (view/edit/delete/run) but cannot re-share.

| Method | Path | Body |
|--------|------|------|
| POST | `/api/scheduled-tasks/batch-share` | `{ ids, shared_user_ids }` |
| POST | `/api/inspections/batch-share` | `{ ids, shared_user_ids }` |

---

## 12. Task Sharing (任务授权)

Tasks support sharing via the `shared_user_ids` field. Key behaviors:

- **Shared users** see the task in their list and can view, edit, delete, and run it
- **Owner-only operations**: only the task creator (`user_id`) can modify `shared_user_ids`
- **Execution context**: when a shared user runs a task, the system uses the **owner's** `user_id` for token lookup, ensuring auth profiles work correctly
- **Listing**: shared tasks appear alongside owned tasks in list/get/runs queries
- **Visual indicator**: shared tasks display a "共享" badge and show the creator's name

---

## 13. Diagnostics

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/health` | Health check |
| GET | `/api/oss-debug` | OSS connectivity diagnostics |
| GET | `/api/oss-proxy?url=https://...` | Proxy OSS images (avoids CORS). Required param: `url` |

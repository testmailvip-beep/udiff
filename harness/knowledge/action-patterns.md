# Action Patterns

Lookup table mapping element types to correct action configurations. Use this when generating actions from natural language descriptions.

---

## Cookie Consent / Overlay Dismissal

Many sites show a cookie consent banner or overlay on first visit. This banner **blocks clicks on page elements** because it sits on top of the page content. Always dismiss it as the **first action** before any other interaction.

### Detect cookie consent banners

Look for these patterns in the page HTML:
```
.cookie-consent, .cookie-banner, .cookie-notice
.consent-banner, .consent-modal, .consent-overlay
#cookie-consent, #cookie-banner, #gdpr-consent
[class*="cookie"], [class*="consent"], [class*="gdpr"]
[id*="cookie"], [id*="consent"]
div[role="dialog"] containing "cookie" or "consent" text
```

Also check for text content: "Accept", "Reject All", "Decline", "Accept All Cookies", "拒绝", "全部接受".

### Dismiss patterns

**Text button (most common)**:
```json
{
  "type": "click",
  "selector": "Reject All",
  "selector_type": "text",
  "delay": 500,
  "wait_for_navigation": false,
  "description": "Dismiss cookie consent banner"
}
```

**CSS selector button**:
```json
{
  "type": "click",
  "selector": ".cookie-consent button.reject",
  "selector_type": "css",
  "delay": 500,
  "wait_for_navigation": false,
  "description": "Dismiss cookie consent banner"
}
```

### Rules

1. **Always first**: Cookie consent dismiss MUST be the first action in any task, before any other clicks or interactions
2. **Prefer "Reject All"**: Minimizes tracking cookies; if no reject, use "Accept" or "Close"
3. **JS-rendered**: These banners are typically JS-rendered, so `wait_after_load: 5000` is critical — the banner may not exist in static HTML
4. **One per task**: Only dismiss once per task (subsequent actions on the same page won't see it again)
5. **Not needed for all sites**: Only add this action if the page analysis detects a cookie consent banner

---

## Navigation Links

### Internal SPA link (same-origin, Next.js/React/Vue)
```json
{
  "type": "click",
  "selector": "nav a[href=\"/products\"]",
  "selector_type": "css",
  "delay": 3000,
  "wait_for_navigation": false,
  "description": "Navigate to Products page (SPA route)"
}
```

### External link (cross-origin, no target="_blank")
```json
{
  "type": "click",
  "selector": "a[href=\"https://www.example.org/\"]",
  "selector_type": "css",
  "delay": 500,
  "wait_for_navigation": true,
  "description": "Navigate to external site (full navigation)"
}
```

### Link with target="_blank"
```json
{
  "type": "click",
  "selector": "a[href=\"https://dashboard.example.com\"][target=\"_blank\"]",
  "selector_type": "css",
  "delay": 500,
  "wait_for_navigation": true,
  "description": "Click external link (target=_blank auto-removed, navigates in current tab)"
}
```

---

## Carousel / Swiper

### Click pagination dot to select a slide
```json
{
  "type": "click",
  "selector": ".swiper-pagination-bullet:nth-child(2)",
  "selector_type": "css",
  "delay": 1000,
  "wait_for_navigation": false,
  "description": "Switch to carousel slide 2"
}
```

### Click button on active slide
```json
{
  "type": "click",
  "selector": ".swiper-slide-active a.cta-button",
  "selector_type": "css",
  "delay": 500,
  "wait_for_navigation": false,
  "description": "Click CTA button on active carousel slide"
}
```

### Full carousel walkthrough pattern
For each slide N (1 to total):
1. Click `.swiper-pagination-bullet:nth-child(N)` (delay: 1000)
2. Click `.swiper-slide-active .target-element` (delay: 500)
3. (Optional) Take screenshot action

---

## Hover Interactions

### Hover to reveal dropdown menu
```json
{
  "type": "hover",
  "selector": "nav .menu-trigger",
  "selector_type": "css",
  "delay": 1000,
  "wait_for_navigation": false,
  "description": "Hover to reveal dropdown menu"
}
```

### Hover nav item then click dropdown link

Navigation dropdowns hide their sub-links until the parent nav item is hovered. Direct clicks on hidden dropdown links will **fail** because the element is `display:none` or `visibility:hidden`.

**Two-step pattern** (hover parent → click child):
```json
[
  {
    "type": "hover",
    "selector": "nav a[href=\"/products\"]",
    "selector_type": "css",
    "delay": 800,
    "wait_for_navigation": false,
    "description": "Hover Products nav to reveal dropdown"
  },
  {
    "type": "click",
    "selector": "nav a[href=\"/products/api\"]",
    "selector_type": "css",
    "delay": 500,
    "wait_for_navigation": false,
    "description": "Click API sub-link in dropdown"
  }
]
```

**Detection**: Look for these dropdown patterns:
```
nav li:has(ul)                    // nested lists
[class*="dropdown"], [class*="submenu"]
[aria-expanded], [aria-haspopup]
CSS: display:none, visibility:hidden, opacity:0 on child menus
```

**Rules**:
1. **Always hover first** — never try to click a hidden dropdown link directly
2. **Use the parent nav link** as the hover target, not the dropdown container
3. **Delay 800ms** after hover to allow dropdown animation/transition
4. **Each dropdown sub-link needs its own task** in full coverage mode (hover + click = 2 actions, and the click navigates away)

---

### Hover over product card
```json
{
  "type": "hover",
  "selector": ".product-card:nth-child(1)",
  "selector_type": "css",
  "delay": 800,
  "wait_for_navigation": false,
  "description": "Hover over first product card"
}
```

---

## Form Interactions

### Text input
```json
{
  "type": "input",
  "selector": "input[name=\"email\"]",
  "selector_type": "css",
  "value": "test@example.com",
  "delay": 500,
  "description": "Enter email address"
}
```

### Dropdown select
```json
{
  "type": "select",
  "selector": "select[name=\"country\"]",
  "selector_type": "css",
  "value": "CN",
  "delay": 500,
  "description": "Select country"
}
```

### Submit button
```json
{
  "type": "click",
  "selector": "button[type=\"submit\"]",
  "selector_type": "css",
  "delay": 500,
  "wait_for_navigation": false,
  "description": "Submit form"
}
```

---

## Scroll

### Scroll down to load lazy content
```json
{
  "type": "scroll",
  "x": 0,
  "y": 1000,
  "delay": 1000,
  "description": "Scroll down 1000px to load lazy content"
}
```

---

## Keyboard

### Press Enter key
```json
{
  "type": "press_key",
  "value": "Enter",
  "delay": 500,
  "description": "Press Enter to submit"
}
```

### Press Escape to close modal
```json
{
  "type": "press_key",
  "value": "Escape",
  "delay": 500,
  "description": "Press Escape to close modal"
}
```

---

## Tab / Accordion Panels

### Click tab to switch panel
```json
{
  "type": "click",
  "selector": "[role=\"tab\"]:nth-child(2)",
  "selector_type": "css",
  "delay": 800,
  "wait_for_navigation": false,
  "description": "Switch to second tab"
}
```

---

## Wait

### Wait for animation to complete
```json
{
  "type": "wait",
  "delay": 2000,
  "description": "Wait for animation to complete"
}
```

---

## Screenshot

### Intermediate screenshot
```json
{
  "type": "screenshot",
  "description": "Capture current state"
}
```

The `screenshot` action captures the current page state as an additional screenshot within the action sequence. This is useful for:
- Capturing intermediate states during multi-step interactions (e.g., after hovering to show a dropdown, before clicking)
- Documenting the page at specific points in a carousel walkthrough
- Recording state before and after a form submission

Screenshots taken via the `screenshot` action are stored as action step screenshots and can be retrieved via `GET /api/run-action-shots/{table}/{run_id}` or as binary images via `GET /api/run-image/{table}/{run_id}/{field}`.

**Note**: The final screenshot (after all actions complete) is always taken automatically — you don't need a `screenshot` action at the end.

---

## Multi-Step Patterns

### Pattern: Navigate and interact
1. Click nav link (delay: 3000 for SPA)
2. Wait for content to load
3. Interact with page elements

### Pattern: Carousel full walkthrough
For each slide 1..N:
1. Click pagination dot (delay: 1000)
2. Take screenshot or click CTA

### Pattern: Hover menu and click submenu item
1. Hover over menu trigger (delay: 1000)
2. Click submenu item (delay: 500)

### Pattern: Form fill and submit
1. Input each field (delay: 300 between fields)
2. Click submit (delay: 500)
3. Wait for response (delay: 2000)

---

## Carousel Arrow Navigation (No Pagination Dots)

When a carousel has no `.swiper-pagination-bullet` but has next/prev arrow buttons.

### Detect arrow buttons
Look for any of these patterns:
```
button[aria-label="下一张"]       // Chinese "next"
button[aria-label="Next"]         // English
.swiper-button-next               // Standard Swiper nav
button[class*="arrow"]            // Custom arrow components
```

### Distinguish arrows across multiple carousels
If the page has multiple swipers with arrows, distinguish by:
- **Size class**: hero arrows often use `w-full` / `h-full`, smaller carousels use `w-[28px]` / `w-[32px]`
- **Position in DOM**: first swiper's arrows appear first
- Example: `button[aria-label="下一张"][class*="w-full"]` targets the hero carousel specifically

### Click pattern: reach slide N (0-indexed)
```json
// Click next 3 times to reach slide 4, then click CTA
[
  {"type": "click", "selector": "button[aria-label=\"下一张\"][class*=\"w-full\"]", "delay": 800, "wait_for_navigation": false, "description": "Next → slide 2"},
  {"type": "click", "selector": "button[aria-label=\"下一张\"][class*=\"w-full\"]", "delay": 800, "wait_for_navigation": false, "description": "Next → slide 3"},
  {"type": "click", "selector": "button[aria-label=\"下一张\"][class*=\"w-full\"]", "delay": 800, "wait_for_navigation": false, "description": "Next → slide 4"},
  {"type": "click", "selector": ".swiper-slide-active a[href*=\"target-link\"]", "delay": 500, "wait_for_navigation": true, "description": "Click CTA on slide 4"}
]
```

### Preference order
When both pagination dots AND arrows exist, prefer dots (more precise — directly jumps to slide N without sequential clicks).

---

## Full Coverage Task Splitting

When the user requests full coverage of all clickable elements on a page, follow these rules to split elements into inspection tasks.

### Core rule: one navigation = one task

Every element that causes page navigation (SPA route change, external link, target="_blank") needs its **own** inspection task. This is because clicking the element leaves the original page — any subsequent actions would target the destination page, not the original.

### Task structure by element type

| Element Type | Actions per Task | Structure |
|---|---|---|
| Nav link (direct click) | 1 | Click the `a[href]` |
| Carousel CTA (slide N) | N | (N-1) next/dot clicks + 1 CTA click on `.swiper-slide-active` |
| Body button / card | 1 | Click the element (Playwright auto-scrolls into view) |
| Dropdown sub-item | 1-2 | (Optional hover parent) + click sub-item |

### Naming convention

Name tasks as: `{domain} - {section} {element description}`

Examples:
- `example.org - Homepage` (screenshot only)
- `example.org - Nav Agent` (top nav link)
- `example.org - Hero Slide3 Access API` (carousel CTA)
- `example.org - Card Product Alpha` (news card)

### Batch creation

When creating many tasks (10+), use Python to construct JSON bodies — write each to a temp file, then `curl -d @file`. Do NOT use bash heredoc/string interpolation for JSON with CSS selectors (quotes in selectors break the JSON).

```python
import json, tempfile, subprocess, os

def create_task(session, task_data):
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(task_data, f)
        tmpfile = f.name
    result = subprocess.run([
        "curl", "-s", "--fail-with-body",
        "-H", f"Cookie: udiff_session={session}",
        "-H", "Content-Type: application/json",
        "-d", f"@{tmpfile}",
        f"{base_url}/api/inspections"
    ], capture_output=True, text=True)
    os.unlink(tmpfile)
    return json.loads(result.stdout)
```

---

## Pre-Login Actions (Auto Login)

When using the auto-login feature (`POST /api/auto-login`), some login pages require actions before entering credentials — such as accepting terms, closing popups, or switching login methods.

Use the `pre_login_actions` field (array of `PreLoginAction` objects) to define these steps:

### Click a checkbox / agreement
```json
{
  "type": "check",
  "selector": "input[type='checkbox']",
  "selector_type": "css",
  "description": "Accept terms and conditions"
}
```

### Click a button (e.g., switch to password login)
```json
{
  "type": "click",
  "selector": ".switch-to-password",
  "selector_type": "css",
  "description": "Switch to password login tab"
}
```

### Enter text (e.g., fill a CAPTCHA or organization name)
```json
{
  "type": "input",
  "selector": "#org-name",
  "selector_type": "css",
  "value": "MyOrganization",
  "description": "Enter organization name"
}
```

### PreLoginAction fields

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `type` | string | No | `click` | `click`, `check`, or `input` |
| `selector` | string | Yes | — | Element selector |
| `selector_type` | SelectorType | No | `css` | Selector type |
| `value` | string | No | — | Input value (for type=input) |
| `description` | string | No | — | Step description |

Pre-login actions execute **before** username/password entry, in the order specified.

# Page Analysis Methodology

How to analyze a fetched HTML page to discover interactive elements and generate correct inspection actions.

---

## Step 1: Framework Detection

Detect the frontend framework to determine routing behavior.

| Framework | Indicators | Routing |
|-----------|-----------|---------|
| Next.js | `<script id="__NEXT_DATA__">`, `/_next/` in script/link srcs | SPA (client-side) |
| React (CRA) | `<div id="root">`, `react` in bundle names | SPA (client-side) |
| Vue / Nuxt | `<div id="app">`, `__nuxt`, `_nuxt` | SPA (client-side) |
| Plain HTML | No framework markers | Full navigation |

**Impact**: SPA frameworks require `wait_for_navigation: false` for internal links (see selector-rules.md Rule 4).

---

## Step 2: Navigation Structure

Find all navigation elements:

```
<nav> elements → extract all <a> links
<header> → check for nav-like structures
<footer> → extract footer links
```

For each link, record:
- **href**: the target URL
- **text content**: the visible label
- **target attribute**: `_blank` or none
- **origin**: same-origin vs cross-origin (compare with page hostname)
- **position**: header nav, footer, sidebar, inline

---

## Step 3: Interactive Element Discovery

### Cookie Consent / Overlay Banners
Before analyzing other elements, check for cookie consent overlays that will block interaction:
```
[class*="cookie"], [class*="consent"], [class*="gdpr"]
[id*="cookie"], [id*="consent"]
div[role="dialog"] with cookie/consent text
```
If found, record the dismiss button text ("Reject All", "Accept", etc.) and selector. This **must** be the first action in any task. See `action-patterns.md` Cookie Consent section.

### Buttons
- `<button>` elements
- `<a role="button">` elements
- `<input type="submit">`
- Elements with `cursor: pointer` in common class patterns (`.btn`, `.button`, `.cta`)

### Links
- `<a href="...">` — classify by:
  - Internal vs external (hostname comparison)
  - Same-tab vs new-tab (`target="_blank"`)
  - Anchor links (`#section`) vs page links

### Forms
- `<form>` elements with their child inputs
- `<input>`, `<select>`, `<textarea>` elements
- Submit buttons within forms

### Dropdowns / Navigation Submenus
- `<select>` elements (native)
- Custom dropdown patterns (`.dropdown`, `[data-dropdown]`, `aria-expanded`)
- **Nav dropdowns** — nested `<ul>` inside `<nav> <li>`, or elements with `[aria-haspopup]`. These sub-links are **hidden by default** (`display:none`, `visibility:hidden`, `opacity:0`) and only appear when the parent nav item is hovered. Direct clicks on hidden sub-links will fail. See `action-patterns.md` "Hover nav item then click dropdown link" pattern.

---

## Step 4: Dynamic Component Detection

### Carousel / Swiper
Look for:
```
.swiper, .swiper-container, .swiper-wrapper
.swiper-slide (each slide)
.swiper-pagination (pagination container)
.swiper-pagination-bullet (individual dots)
.swiper-button-next, .swiper-button-prev (nav arrows)
```

Count slides: number of `.swiper-slide` elements.
Has pagination: check for `.swiper-pagination`.
Has autoplay: assume yes unless proven otherwise.

### Tabs
```
[role="tablist"], [role="tab"], [role="tabpanel"]
.tab, .tabs, .tab-content
```

### Accordions
```
[role="accordion"]
.accordion, .collapse, .expandable
details/summary elements
```

### Modals
```
[role="dialog"], [aria-modal="true"]
.modal, .dialog, .overlay
```

---

## Step 5: Selector Generation

Priority order for selector strategy:

1. **ID**: `#element-id` — most stable, globally unique
2. **data-testid**: `[data-testid="login-btn"]` — designed for testing
3. **Unique CSS class**: `.unique-component-name` — stable if not hash-generated
4. **Attribute selector**: `a[href="/about"]`, `button[type="submit"]` — stable for functional elements
5. **Structural CSS path**: `nav > ul > li:nth-child(2) > a` — fragile, avoid when possible
6. **Text content**: use `selector_type: "text"` — last resort, ambiguity risk

### Avoid
- Hash-based class names (e.g., `.css-1a2b3c`, `.sc-bZQynM`) — generated at build time, unstable
- `nth-child` beyond 1 level — breaks when DOM structure changes
- Overly specific paths — break on minor layout changes

### Validation
Each generated selector should match exactly ONE element. If ambiguous:
- Add more specificity (parent class, attribute)
- Use `.swiper-slide-active` prefix for carousel elements
- Combine attribute + class: `.nav-link[href="/about"]`

---

## Step 6: Element Classification Summary

After analysis, produce a structured map:

```
Page: https://example.com
Framework: Next.js (SPA routing)
Viewport: 1920x1080

Overlays:
  - Cookie consent banner: yes → dismiss "Reject All" as first action

Navigation:
  - Header nav: 6 links (all internal, SPA)
    - "Products" has dropdown: 3 sub-links (hidden, require hover)
  - Footer: 12 links (8 internal, 4 external with target="_blank")

Interactive:
  - Carousel: 1 Swiper instance, 5 slides, pagination dots present
    - Slide 1: 2 CTA buttons (both target="_blank")
    - Slide 2: 1 CTA button (internal SPA link)
    ...
  - Buttons: 3 standalone CTAs
  - Forms: 1 contact form (3 inputs + submit)

Dynamic:
  - 2 tab panels
  - 1 accordion section
  - Cookie consent modal
```

This map is used by Claude to match the user's natural language description to specific elements and generate the correct actions with proper rules applied.

---

## Step 7: Full Element Enumeration (Full Coverage Mode)

When full coverage is requested, go beyond category summaries — enumerate **every individual clickable element** with actionable detail.

### 7.1 Extract all navigating elements

For every `<a href>` and `<button>` on the page, record:

| Field | Source | Example |
|-------|--------|---------|
| text | Inner text (stripped of tags) | "Access API" |
| href | `href` attribute | `https://platform.example.org/docs/api-reference/text-chat` |
| target | `target` attribute or none | `_blank` |
| section | Where on the page | nav / hero-carousel / body / card-carousel / footer |
| slide_index | If inside a swiper, which slide (0-indexed) | 3 |
| aria_label | `aria-label` if present | "Product Alpha" |

### 7.2 Deduplicate

Desktop and mobile nav often render the same links twice. Collapse by `(href, text[:30])` — keep the first occurrence (desktop, visible at 1920px viewport).

Filter out:
- Static resource links (`.css`, `.js`, `.png`, `.jpeg`, CDN URLs)
- Anchor-only links (`#section`)
- `href="/"` logo link (already covered by homepage baseline)
- Duplicate hrefs within the same page section

### 7.3 Classify navigation type

For each element, determine `wait_for_navigation` and `delay` using the decision tree from `selector-rules.md` Rule 5:

```
Same origin + SPA framework?
  → wait_for_navigation: false, delay: 3000
Same origin + no SPA?
  → wait_for_navigation: true, delay: 500
Cross-origin or target="_blank"?
  → wait_for_navigation: true, delay: 500
```

### 7.4 Map carousel slides

For each swiper on the page:

1. Identify navigation method:
   - Has `.swiper-pagination-bullet` → pagination dots (preferred)
   - Has arrow buttons (`button[aria-label]`, `.swiper-button-next`) → arrow navigation
   - Neither → only first slide accessible

2. Count slides and list elements per slide:
   ```
   Hero Swiper (8 slides, arrows: button[aria-label="下一张"][class*="w-full"]):
     Slide 1: Access API → api-overview (_blank), Learn More → /models/text/m27 (_self)
     Slide 2: Learn More → /news/full-year-2025 (_self)
     Slide 3: Access API → quickstart (_blank), Subscribe → token-plan (_blank)
     ...
   ```

3. For each element on slide N, the action sequence is:
   - Pagination dots: `[dot(N), click CTA]` = 2 actions
   - Arrow buttons: `[next × (N-1), click CTA]` = N actions
   - Slide 1 (default visible): `[click CTA]` = 1 action

### 7.5 Group by section

Produce a structured enumeration:

```
Full coverage for https://www.example.org:

  Nav links (12):
    1. M2.7 → /models/text/m27 (SPA)
    2. About → /about (SPA)
    3. Agent → agent.example.org (_blank)
    ...

  Hero carousel (8 slides, 18 CTAs):
    Slide 1: Access API Now, Try Agent Now, Learn More M2.7
    Slide 2: Learn More Financial
    ...

  Card carousel (11 cards):
    Product Alpha, Product Beta 2.5+, VideoGen 2.3, ...

  Other buttons (1):
    API Platform Login → platform.example.org/login (_blank)

  Total: 42 inspection tasks
```

---

## Step 8: Dynamic Image Identification

Pages often contain images that change between visits (ads, user avatars, random hero images, A/B test banners). These cause false diffs in visual regression testing. Identify and handle them during page analysis.

### When to use `ignore_images: true`

Set `ignore_images: true` when the page has **many** dynamic visual elements and you only care about layout/text changes:
- Marketing landing pages with rotating hero banners
- Pages with randomly served ad placements
- User dashboards showing avatars and profile pictures
- Pages embedding live video/canvas content

This blanks **all** `<img>`, `<video>`, and `<canvas>` elements before comparison.

### When to use `ignore_image_selectors`

Use `ignore_image_selectors` when only **specific** images are dynamic and the rest should still be compared:
- A single ad banner: `[".ad-banner img"]`
- User avatar: `[".user-avatar", ".profile-pic"]`
- Rotating product image: `["#hero-image"]`

```json
"ignore_image_selectors": [".ad-banner img", ".user-avatar"]
```

### When to use `ignore_regions`

Use `ignore_regions` for non-image dynamic content (timestamps, counters, live data) or when you need pixel-precise control:

```json
"ignore_regions": [
  {"x": 100, "y": 50, "width": 200, "height": 30, "label": "timestamp"},
  {"x": 800, "y": 300, "width": 300, "height": 250, "label": "ad slot"}
]
```

### Detection heuristics

During page analysis, flag these as potentially dynamic:
- `<img>` with `src` containing CDN random paths, query strings with timestamps, or `?v=`
- `<img>` inside elements with classes like `ad`, `banner`, `promo`, `sponsor`
- `<video>` and `<canvas>` elements (always dynamic)
- Elements with `background-image` set to CDN URLs with varying parameters
- User-generated content sections (comments, avatars, profile data)

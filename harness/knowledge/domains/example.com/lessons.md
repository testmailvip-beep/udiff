# example.com Lessons

## Lesson: Heavy SPA needs extended wait_after_load
- **Date**: 2025-01-15
- **Problem**: Default 5000ms insufficient for page load
- **Root cause**: Next.js SSR + heavy JS bundles + dynamic content
- **Fix**: Set `wait_after_load: 15000` for all example.com tasks
- **Affected**: all pages
- **Status**: active

## Lesson: Hero carousel — hover, not sequential click
- **Date**: 2025-01-20
- **Problem**: Sequential arrow clicking to reach deep carousel slides was fragile
- **Root cause**: Each arrow click compounds failure risk; animations may not complete
- **Fix**: Hover on carousel area to pause autoplay, then click CTA on active slide. Max 1-2 arrow clicks
- **Affected**: homepage hero banner
- **Status**: active

# Lazy-loaded content causes screenshot height instability

- **Date**: 2025-01-15
- **Problem**: Pages with IntersectionObserver-based lazy loading produce inconsistent full-page screenshots
- **Proposed rule**: Before full-page screenshot capture, perform a warmup scroll to trigger lazy content
- **Validated by**: example.org (26 tasks, improved failure rate after fix)
- **Status**: promoted
- **Promoted to**: Engine-level fix in diff_engine.py. Added to selector-rules.md as Rule 12.

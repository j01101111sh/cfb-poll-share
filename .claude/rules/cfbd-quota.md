---
paths:
  - "stats/**"
  - "**/*cfbd*"
---

# CFBD Quota (`quota-impact`)

- The CFBD free tier is limited to 1,000 calls per month.
- Page requests never call CFBD; only background syncs call it, routed through the single CFBD client.
- Every PR labelled `quota-impact` must state the expected CFBD calls per run and per month in the PR description.

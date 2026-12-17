---
paths:
  - "predictions/**"
  - "rankings/**"
---

# Model Integrity (`model-integrity`)

- No information from after kickoff may reach a pick or a baseline.
- Locked models are immutable; edits must fork a new version.
- Every PR touching `model-integrity` logic must include a test proving no lookahead.

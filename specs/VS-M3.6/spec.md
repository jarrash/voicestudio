# VS-M3.6 — Native Acceptance & Evidence Recovery
## Outcome
Reproduce a single actual pilot under M3.5 diagnostics and preserve observed evidence without fabricating transcript information. Resume other clips only after a validated pilot. If inference remains blocked, recover legacy group-level observations separately, cross-correlate with QA and verify actual source and duration, while maintaining the distinct native acceptance gate.
## Criteria
- Record actual pilot status and don't exhaust attempts blindly; no relaxing memory/word validity gates.
- Legacy CLI accepts exactly five clip records, bounded external raw and stored QA; current file hashes must match QA, actual native durations checked, all prior uncertainty markers match (as order-independent multisets to legacy 3-decimal precision).
- Distinguish source association strength: legacy raw does not embed model/media digests. A marker-free clip has only ID association. Keep segment timing and mark out-of-segment uncertainty rather than changing it.
- Distinct private schema with observed segment text/intervals, not word-timed ASR, verified script, WER or native acceptance; public summary contains counts/status only.
- Synthetic positive/negative tests, independent review and CI. No media or private text in repository; no provider/download/voice generation, no merge/release.
- Human listening against an actually approved reference and two distinct Saudi native reviewers remain required. No new score or professional quality claim unless proven.

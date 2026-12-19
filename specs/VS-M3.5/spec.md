# VS-M3.5 — Adaptive Offline ASR & Native Runtime Validation

## Intent
Attempt bounded local inference for the five existing private diras V5 ads without paid services, model downloads, media uploads, or changing the source. Preserve the M3.4 baseline and record evidence, not manufactured transcripts.

## Acceptance criteria
- Explicitly selected, immutable experimental adaptive profile; sequential resource-admitted processing and exact QA/source/model/runtime binding preserved.
- Sample-aligned four-second ownership windows with up to 0.5s context on either side; actual short encoder cap and selected token cap, strict observed timing validation, explicit incomplete state rather than guessed words.
- Single-clip pilot and explicit resume; final timed-ASR artifact and matching provenance only after five valid clip records.
- Redacted Studio status import, private words and media remain outside the repository.
- Source-only, deterministic Linux bundle with exact inventory/digest verification, preinstalled runtime and no dependency provisioning.
- Synthetic positive and negative tests, independent code review, hosted CI. Actual end-to-end five-clip validation and native human quality review are separate release gates; an implementation test cannot satisfy them.

## Non-goals and gates
No new models, synthesis, cloning, paid provider, transcript invention, automatic repair or production release. Actual Saudi dialect quality and commercial approval remain blocked pending valid observations, approved scripts and native listening. Do not merge or deploy. Administrative required-check enforcement remains unverified/unavailable.

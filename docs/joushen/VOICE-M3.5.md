# M3.5 — Adaptive Offline ASR & Native Runtime Validation
2026-12-19 · isolated branch `joushen/m0-m2-zero-cost` · parent `b8ed775a00c56c187cbc9f530f0dd32543d4a3af`.

## Implemented
- Explicit baseline/adaptive profile and a one-clip pilot limit under the existing resource, lock, resume and binding rules. Candidate ranking accepts only supplied local runtime-compatible model directories matching the exact private QA expected model.bin digest; a different model is not silently substituted.
- Experimental 16 kHz sample-aligned 4-second ownership cores with 0.5-second contextual margins; actual encoder input shortened to at most 500 Mel frames. CPU int8, beam 1, selected raw sequence cap 96, Arabic, no VAD, no previous-text conditioning. Compatibility pinned to faster-whisper 1.2.1, CTranslate2 4.9.4, numpy 2.3.5. This deviates from standard Whisper context and is not established to preserve language quality.
- Keep only observed timestamps with exact sample-derived offsets; midpoint ownership removes contextual repeats. Strict local bounds, ordering, overlap, full coverage and nonempty result requirements fail closed; no invented or clipped timings. Diagnostic categories distinguish several validation failure stages without leaking spoken text.
- Per-clip validated planned/processed window counts, actual successful short encoder invocations and excluded-context counts. Published provenance is bound to queue configuration and canonical timed-ASR digest, but the metrics are worker-reported, not independently authenticated. All five clips and matching private artifacts are required for readiness.
- Studio read-only adaptive status label, schema validation, and generic project isolation. Source-only native ZIP builder, isolated verifier, exact file inventory and digest checking; manifest integrity is not a signature. See `native/README.md` for execution and restrictions. No model/audio/credentials or installer bundled.

## Actual V5 campaign
The five source files and one existing local CT2 model (model.bin: 483,546,902 bytes) matched the earlier QA. No model was fetched. Resource admission uses the existing heuristic (1,503,964,716 bytes worker budget plus 268,435,456 bytes reserve); it is not a kernel-enforced limit. Cgroup-v2 telemetry was not observable.

| Checkpoint | Actual result |
|---|---|
| Initial adaptive D01 pilot | Deferred before worker launch: 1,736,847,360 bytes reported available, below 1,772,400,172-byte admission threshold. Zero attempts consumed. |
| Explicit resumed D01 pilot | Worker reached validation after inference rather than SIGKILL; exited 2 after 14.377s; sampled worker peak RSS 596,672,512 bytes (569 MiB). |
| Prior M3.4 D01 | SIGKILL during full-clip inference; 17.175s, sampled worker peak RSS 793,288,704 bytes (757 MiB). |
| Comparison | Adaptive pilot sampled RSS was lower (~24.8%), but workload/profile and observed exit stages differ; this is not a controlled benchmark, a complete transcript or proof of quality. |
| Durable campaign | D01 failed one attempted worker; D02–D05 pending. 0/5 validated. No timed-ASR artifact or valid word counts. |
| Specific validation failure | Unknown; the pilot used broad `validate` diagnostic before detailed categories and observed-counter/raw-token hardening were added. Subsequent memory was below admission; no blind retry or gate bypass. |
| Quality | Seven historical V5 uncertainty signals remain unconfirmed; approved script, two native ratings and original stems not supplied. No new Saudi dialect or listening score. |
| Paid calls / model downloads / private media uploads | 0 / 0 / 0. |

`execution-evidence-m3.5.json` is the actual redacted durable status, not a synthetic success example. Private queue, hashes, source, ASR and QA stay owner-private. Final hardened code is synthetic-tested and preserves the campaign status; successful real short-encoder end-to-end runtime remains unproven.

## JEOS
Local full suite: 136 Python tests passed; new adaptive tests 8/8, updated execution tests 12/12; Node desktop policy and syntax checks run separately. Independent review identified inferred metrics, package injection/inventory and pre-segmentation token-cap issues; remediation independently rechecked and 8/8 + 12/12 tests passed. No remaining blocking code-review findings, but no independent live inference or native Saudi listening. CI uses synthetic fixtures only. Administrative branch-protection enforcement is unavailable; G0/release remains closed; no main merge, deployment or production release.

## Next decision
M3.6 prioritize native acceptance on an adequately resourced, trusted existing Linux host. Reproduce one actual clip under the final diagnostics; if strict word timing cannot be reconciled, preserve separate clearly labelled observational evidence instead of claiming a verified transcript. Resume only on validated pilot. Existing approved reference comparison and independent native listening remain mandatory before quality or release claims.

### Verified JEOS receipt
- Initial code commit `809126cd37b833d4b915a123f114e55a938efb3b`: [run 50534596499](https://github.com/jarrash/voicestudio/actions/runs/50534596499) failed at Chromium adaptive import. JavaScript serialized exact numeric zero temperature as 0 rather than 0.0; the strict canonical profile rejected it. No acceptance gate bypass.
- Remediation commit `91839d2ddad3478c7e76e2ca70247c1f252d8242`: [run 50534832970](https://github.com/jarrash/voicestudio/actions/runs/50534832970) **success**. 133 Python tests passed, 3 existing decoder integration tests explicitly skipped because preinstalled FFmpeg was unavailable (136/136 local tests passed). 6 Node tests and syntax checks passed. Actual Chromium CDP acceptance passed including adaptive snapshot import, baseline distinction, RTL/LTR, local playback, project isolation, and mobile layout. Synthetic fixtures only. Independent reviewer additionally rechecked the narrow zero-temperature representation fix and passed 12/12 execution tests; queue binding and rejection of booleans and alternate settings preserved.
- Reproducible native source ZIP `VoiceStudio-Native-M3.5.zip`, 44,834 bytes, SHA-256 `e39f93e5d383f32b40d3af7a4a3d1c0a5c34fef6d1dcd498c55f22e3f8e0a121`. Extracted fresh; verified source inventory and `native/run.sh --help` passed. Not runtime/model installation or successful inference proof.
- Required-check branch protection remains unenforced; no administrative access. 0/5 validated actual diras clips; no generation/release authorization. No main merge or production deployment.

# Joushen VoiceStudio M2.1 — Saudi voice quality and isolated transport enforcement

Date: 2026-12-19. Parent checkpoint: `ce5eccff861811ff73ba96d2d4fc5a183940aeab`. Existing public fork; no production deployment, merge or speech-provider upload.

## V4 → V5 comparison (observed)

The supplied V5 masters pre-existed this work. V5 decoded and was benchmarked with the same local cached CT2 model SHA-256, faster-whisper 1.2.1 CPU int8, Arabic forced, beam 5, no VAD and word timestamps as V4. No paid call or synthesis. The numeric ASR confidence is a heuristic, not a perceptual rating, WER, native confidence or dialect classification. See `benchmark-summary.json` and `benchmark-v5-summary.json`.

| Clip | V4 mean | V5 mean | Delta pp | Low-confidence words V4 → V5 |
|---|---:|---:|---:|---:|
| D01 | 78.1% | 80.6% | +2.5 | 2 → 3 |
| D02 | 75.5% | 81.6% | +6.1 | 1 → 0 |
| D03 | 81.1% | 82.5% | +1.4 | 0 → 2 |
| D04 | 73.8% | 80.5% | +6.7 | 1 → 1 |
| D05 | 81.2% | 81.7% | +0.5 | 2 → 1 |
| Weighted by recognized word count | 77.88% | 81.37% | +3.49 | 6/105 → 7/105 |

All five V5 clips are 30 seconds container duration (30.016 s decoded with AAC padding), mono. No full-scale decoded/resampled PCM sample observed. V5 raised mean recognition confidence but worsened the thresholded low-confidence count; therefore no automatic acceptance. Prioritize D01 and D03 for uncertainty (regression in low-confidence words), then all five for brand/CTA, pronunciation, timing and script checks. No original or revised audio was rendered here; raw word-level timestamps and proposed human repair queue stay private, not committed. No approved script or native listening panel was available. The Saudi lexicon is a draft, not a verified pronunciation truth set.

## Commercial model review

Inspected `backend/config/model_licenses.json` at parent checkpoint: 91 model records, zero with `commercial_use=true`. Upstream metadata alone is not permission. Candidate review queue:

| Candidate | Recorded source label | Review |
|---|---|---|
| OmniVoice | CC-BY-NC; separate Higgs/Meta terms | Non-commercial; reject for ad production |
| Fun-CosyVoice3-0.5B-2512 | Apache-2.0 | Unreviewed, incomplete closure; evaluate Arabic coverage before a Saudi test |
| VoxCPM2 | Apache-2.0 | Unreviewed, incomplete closure; verify exact model and Arabic coverage |
| MOSS-TTS-v1.5 | Apache-2.0 | Unreviewed, incomplete closure; verify language coverage and output terms |
| dots.tts-soar | Apache-2.0 | Unreviewed, incomplete closure; verify language coverage and output terms |

No candidate downloaded, generated, or commercially cleared. Legal review requires exact runtime and weight revision, component licences, output/inference rights, provenance, speaker consent and applicable privacy/data controls. Missing local model blocks execution. Cost gate is always on.

## Implementation & runbook

The opt-in `joushen_voice.service` is a minimal, stdlib local transport façade, **not a drop-in replacement for VoiceStudio's upstream GUI, HTTP or MCP service**. Both entrypoints share `VoiceService.dispatch` and accept exactly `voice_status`, `voice_benchmark`, `voice_report` with empty client arguments. The owner selects local directories and V4/V5 at startup; no path, provider, endpoint, cost, fallback or deployment override in requests. All other operations, including TTS, cloning, uploads and download, are refused. Benchmark starts a fixed local Python subprocess with sanitized environment, offline flags, no shell, timeout and no provider credentials. Reports have strict allowlisted fields and provisional outcome; free-form model metadata and transcript text are never emitted. Existing report can't be overwritten, concurrent benchmark rejected. HTTP binds only 127.0.0.1 with bearer token, Host/origin checks, request size/content type checks, no request logging; do not proxy or expose it on a public network. Stdio MCP implements initialize, ping, tools/list and tools/call; notifications do not execute work. Native-code egress is not proven contained by a Python audit hook: run on trusted offline machine with OS-level network isolation for acceptance. Existing upstream application still has its own unrelated routes; global integration requires a separate reviewed architectural change.

```bash
# use existing trusted local artifacts; report must be outside the repo
python -m joushen_voice.service --transport stdio --model-dir /local/model \
  --media-dir /private/ads-v5 --campaign v5 --report /private/report.json
# For loopback HTTP, supply JOUSHEN_VOICE_LOCAL_TOKEN securely in the environment,
# 32+ random characters, then --transport http --port 3911. Never commit a token.
# POST /v1/zero-cost with bearer auth and JSON {"operation":"voice_status","arguments":{}}
PYTHONPATH=. python tests/test_joushen_voice_service.py -v
```

## Acceptance and gate status

- Local V5 ASR: all five processed under zero-cost mode; seven low-confidence tokens total. Native review pending; no corrected audio claimed.
- API/MCP live smoke tests on V5 report: 4/4 HTTP and 4/4 stdio checks passed (authenticated status, aggregate report, forbidden tool, unauthenticated/initialization checks as appropriate). Synthetic unit negatives exercise malformed/oversize, unknown provider, DNS rebind/origin, customer transcript leak, and no provider-key inheritance. After remediation a live MCP `voice_benchmark` request launched the actual local CT2/FFmpeg V5 five-file run; all five completed, aggregate metrics exactly matched the direct benchmark and no provider calls or paid fallback occurred.
- Independent reviewer independently reproduced 31/31 initial model-free tests. Two medium findings: decoded PCM buffered before the duration check; malformed JSON metrics (very large integer, negative/fractional counts, inconsistent null confidence). Two low findings: boolean provider call count accepted; local server socket read lacked timeout. Remediated via 61-second FFmpeg decode bound, typed numeric/magnitude/count/confidence validation, exact integer zero, 10-second accepted-socket timeout and regression tests. Reviewer independently reran final 35/35 targeted tests (20 policy/benchmark + 2 evidence + 13 service), disposition PASS for isolated prototype scope, no remaining blocking code-review finding. No customer media accessed by reviewer. This is not a production approval, native-listening acceptance or signed human review.
- Public fork `main` was unprotected and no rulesets returned; the connector cannot write administrative branch protection; browser control is not available in this session. Required status enforcement remains blocked until owner enables `JEOS voice zero-cost verify` and independent approval in settings. Do not merge or release pending human confirmation, native listen, model clearance, full upstream/security CI and actual required-check negative proof.
- Rollback: stop loopback/stdio process and discard candidate commits; no data migration, no changes to upstream product routes.

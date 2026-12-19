# M3.3 — Saudi Voice Direction Studio

2026-12-19 · isolated `joushen/m0-m2-zero-cost` · parent `fb16c1918a85d26d296cf35590f4202bbd6de854`.

## Delivered
- Arabic/English direction workspace with private SQLite draft persistence and revision conflict handling, five V5 clip boards (P01 for ordinary projects), pace, pauses, intonation and scoped pronunciation dictionary. Drafts never replace dialogue or change the original project script.
- Optional V5 reference record export requires all five saved draft scripts, explicit external approval attestation and a real approval-receipt SHA-256 entered by the operator. The application cannot authenticate the external approval. File is M3.1-compatible, not an approval granted by the studio.
- Explicit local timed-ASR capture command and schema-validated import; timeline only shows imported words for exact selected media hash with all word intervals within actual playback duration. Word timing is ASR evidence, not a script or pronunciation verdict. Backend receives bounded private JSON over authenticated loopback only; no raw media upload. Imported packet, reviewer form and timing data are ephemeral renderer memory; drafts persist. Save downloads privately outside the repository and away from synced folders.
- Original PCM dialogue/music/effects stem intake via local CLI. Validates file integrity, bounds and equal sample rate/frames; this cannot prove source linkage or synchronization. No source separation or mix operation.
- Native reviewer form reconstructs an empty record from a validated M3.1 reference manifest, records explicit independent listening/reference comparisons, all 4 dimensions and each uncertainty disposition, then strictly validates one exported record. User must verify actual source/reference/receipt and reviewer independently. Existing M3.1 `evaluate` recomputes real media/reference binding and requires two distinct records. All records remain operator-recorded and unverified; no commercial release.
- Count-only direction summary and target-specific pending checklist, independent of the existing handoff v2. No execution, upload or paid provider. General 120,000-byte API request limit and 100,000-byte imported JSON file limit; oversized records fail closed.

## Actual V5 checkpoint
| Item | Result |
|---|---|
| Exact prior V5 clip SHA-256 checks | 5/5 matched |
| Cached CT2 model.bin digest vs previous private QA | Matched |
| Prior V5 uncertainty markers | 7, not confirmed errors |
| Fresh full timed ASR | Two local attempts (4 threads then 1 thread) ended with process exit 137; no artifact produced. Resource cause not independently diagnosed. No new transcript or word timestamps claimed. |
| Actual approved reference / two native review records | Not supplied / not supplied |
| Original dialogue/music/effects stems | Not supplied; existing mixed source cannot establish isolated voice quality |
| External paid provider calls / model downloads / media uploads | 0 |
| Release | Blocked |

The prior M2.2 confidence and M3.2 native audio evidence remain historical evidence, not new M3.3 speech-quality ratings. Local model binary matched the prior QA; identity/terms of the cached model and individual config/tokenizer provenance are not independently cleared.

## Local runbook

Use an owner-private directory outside the checkout (0700 and 0600 records on POSIX; suitable ACLs on Windows), trusted installed local executables, and appropriate OS isolation. Do not install or download dependencies/models automatically; import only trusted private files.

```sh
# ASR extraction (existing model and FFmpeg only; no fallback)
python3 -m joushen_voice.direction capture --media-dir /private/ads-v5 \
  --qa /private/qa-v5.json --model-dir /local/cached-ct2 --cpu-threads 1 \
  --output /private/timed-v5.json
# Original supplied stems only, new private result
python3 -m joushen_voice.direction stems --dialogue /private/dialogue.wav \
  --music /private/music.wav --effects /private/effects.wav --output /private/stem-intake.json
# After real external reference approval recorded by the operator:
python3 -m joushen_voice.acceptance prepare --media-dir /private/ads-v5 \
  --qa /private/qa-v5.json --reference /private/voice-reference-record.json \
  --output /private/native-packet.json
# Each independent reviewer completes and exports a separate record;
# both recordings must be actually reviewed and receipts verified.
python3 -m joushen_voice.acceptance evaluate --media-dir /private/ads-v5 \
  --qa /private/qa-v5.json --reference /private/voice-reference-record.json \
  --review /private/reviewer-1.json --review /private/reviewer-2.json \
  --output /private/acceptance-result.json
# Local target intake; use yugmah_podcast_studio for podcast.
python3 -m joushen_voice.direction handoff --input /private/voice-direction-handoff.json \
  --target ai_film_director --output /private/direction-checklist.json
```

Launch the existing local studio as documented in M3.1. Select Voice direction, enter the draft, save the direction, then choose the private local export as needed. On any ordinary project revision, resave the direction draft before exporting; project switching clears imported observations and reviewer data.

## JEOS validation
Local 116 Python tests (9 new: strict draft, project/epoch scope, revisions, source/reference and review gates, timed-observation negative tests, mocked capture orchestration, actual synthetic WAV stem validation), 6 desktop Node tests and syntax checks. Independent review found stale closures after save and disabled/stuck controls after regular project saves; corrected, rerendered persisted direction, repaired revision/load handling, added reviewer discard guard and all-interval duration gate; independent rerun of 115 Python and 6 Node tests passed before final mocked capture regression. Browser acceptance includes two edits to same field, private reference and direction summary exports, timed media hash match, complete synthetic reviewer export, stale revision, generic scope, mobile width and lock. Preinstalled local Chromium command was not executable successfully; hosted CI browser result determines execution status. Existing hosted FFmpeg-specific tests explicitly skip if local binaries unavailable; no install. No actual human acceptance, verified commercial model rights, packaged Electron, production deployment, merge, or administrative branch protection enforcement claimed. G0 remains blocked.

### Verified hosted CI receipt
Code commit `3cf752b030948296945661b5654eea78ea45e64a` — [GitHub Actions run 50531699941](https://github.com/jarrash/voicestudio/actions/runs/50531699941), conclusion **success**. 113 Python tests passed, 3 existing native FFmpeg tests explicitly skipped on the hosted runner (116/116 passed locally); 6 Node tests and syntax checks passed. Real Chromium CDP browser acceptance passed, including M3.3 controls and exports, with no external renderer network requests detected by the test. Synthetic inputs only in CI. Independent code review closed the reported UI issues. Administrative branch protection is not enabled; successful CI is evidence, not enforced merge blocking. No merge, deployment or production authorization.

# M3.7 — Saudi Voice Acceptance / Exact Reference Intake

2026-12-19 · branch `joushen/m0-m2-zero-cost` · parent `550ef6c2eea69adb6c28a07016addb994d1f2abd`.

## Actual source discovery
Located an existing five-page diras storyboard in the owner's private files, created before the V5 QA runs. The source explicitly says concept for approval; it is not marked as the final V5 script. A contextual search did not identify a later exact approved reference or an approval receipt. Visually inspected all five planning pages, manually transcribed dialogue/possible closing voiceover lines only; speaker labels and sound-effect-only cues are not spoken text. The source PDF remains private, and its digest binds the operator transcription, not automated proof of its textual accuracy. Final owner verification is required.

| Clip | Storyboard dialogue/VO candidate slots | Historic ASR segments | Prior QA markers |
|---|---:|---:|---:|
| D01 | 5 | 6 | 3 |
| D02 | 5 | 6 | 0 |
| D03 | 6 | 7 | 2 |
| D04 | 5 | 7 | 1 |
| D05 | 5 | 6 | 1 |
| Total | 26 | 32 | 7 |

Four planned non-dialogue slots (30 total planned slots minus 26 dialogue/VO candidate slots) are excluded from candidate spoken text. Recovered historical utterances differ from the storyboard in opening/extra phrases and closing branding language; source versions and ASR uncertainty may explain differences. No automatic text or time alignment or WER, and no claim of pronunciation errors or newly evaluated dialect quality. One old marker outside its reported containing segment remains visible. D02 legacy association is ID-only due to zero markers.

## Implemented
`joushen_voice.reference_intake` separates an explicitly unapproved, visually transcribed storyboard candidate from historic segment observations and final approved reference. Source dependencies are privately bound: actual PDF byte SHA-256, candidate canonical digest, QA/current source matching, re-created M3.6 actual legacy evidence with native duration validation, and canonical exact draft digest. No ML module used to recover or prepare. Output includes planned vs observed timing distinctly, a blank exact-reference approval template, no inferred word times or quality scores.

The record subcommand reconstructs current draft from identical inputs and requires an independent approval record containing **explicit owner-confirmed, final intended V5 text for all five in order**, matching draft digest and a structured receipt byte digest. The structured receipt binds the exact ordered final clip-text digest, draft digest and owner assertion. Changed text/receipt/draft/QA/media rejects. Receipt checks prove byte/scope consistency only, not signer identity, independent authentication, or that approval actually occurred. Record creation is operator-recorded unverified evidence. It emits a private envelope with existing M3.1 approved-reference and native review packet; review remains pending; generation and release remain false. Do not fabricate receipts or use candidate/legacy text as approval.

## Actual checkpoints
- Prepared real private intake twice (byte-identical, final code), current source hashes rechecked and original decoded durations revalidated. Numerical redacted actual result: `reference-intake-evidence-m3.7.json`.
- Private Markdown script comparison and JSON intake/candidate prepared for owner review. No source PDF or scripts/receipts/asset hashes to GitHub.
- Approved final reference: **0/5**. Independent Saudi native listening: **0/2**. Current complete new timed-ASR: **0/5**. No model retry (last queue attempt preserved), no paid calls, no model downloads or media upload, no synthesis. Operator can now explicitly provide/approve each final intended dialogue. Zero markers does not imply good voice.

## Local runbook
Use trusted checkout, preinstalled FFmpeg/FFprobe, exact source PDF and candidate JSON, historic raw, QA and media in owner-private external paths.
```sh
mkdir -m 700 /private/ref-review
python3 -m joushen_voice.reference_intake prepare \
  --candidate /private/candidate.json --storyboard-pdf /private/storyboard.pdf \
  --raw /private/legacy-v5.txt --qa /private/qa-v5.json --media-dir /private/ads-v5 \
  --allow-legacy-ucx-header --output /private/ref-review/intake.json \
  --summary-output /private/ref-review/summary.json
```
Header opt-in only for known UCX diagnostic. Output files each exclusive atomically published; not a transactional pair.
After genuine external owner approval, the operator prepares an approval JSON with schema `joushen.voice.reference-owner-approval.v1`, exact draft_sha256, owner_approved_exact_v5_text true, the five ordered clips with final intended text, and receipt file SHA-256. The separate receipt JSON must have schema `joushen.voice.owner-reference-receipt.v1`, exact draft_sha256, approved_text_sha256 (canonical digest of ordered clips array), owner_confirmed_exact_v5_text true. Preserve and verify actual external approval evidence separately; this JSON alone does not authenticate owner. Do not construct true attestations without actual owner confirmation.
```sh
python3 -m joushen_voice.reference_intake record \
  --candidate /private/candidate.json --storyboard-pdf /private/storyboard.pdf \
  --raw /private/legacy-v5.txt --qa /private/qa-v5.json --media-dir /private/ads-v5 \
  --allow-legacy-ucx-header --approval /private/approval.json --receipt /private/owner-receipt.json \
  --output /private/ref-review/recorded.json
```
Use the envelope's reference and review_packet with the existing M3.1/M3.3 native review contract. Assess whole clips against approved text with two Saudi native reviewers, naturalness, intelligibility, Saudi fit, brand fidelity (each 1–5, threshold each >=4; any confirmed/uncertain additional error requires review). Actual determination by reviewers, not CLI. No production approval.

## JEOS
156/156 local Python tests, 10 new reference intake tests; 6 Node desktop policy tests. Independent reviewer identified final-text receipt scope gap; remediated with structured receipt exact ordered text digest and draft digest, exact boolean, raw receipt bytes hash. Independent re-review passed 10/10 and no outstanding code blockers; actual owner authentication and native review remain external. Hosted CI synthetic only. Admin branch protection still not enforced; no main merge/deployment; G0 remains closed.

### Verified JEOS receipt
Code commit `35142558d29155004e7a5acc818e078fedac52fd`: [GitHub Actions run 50537901999](https://github.com/jarrash/voicestudio/actions/runs/50537901999) **success**. 153 Python tests passed, 3 existing FFmpeg-native integration tests explicitly skipped on hosted CI (156/156 local passed). 6 Node tests and JS syntax passed; actual existing Chromium CDP UI acceptance passed. 10/10 M3.7 tests also independently passed. Private script-review Markdown, draft JSON and candidate JSON saved in the owner's private files; no private material in GitHub or CI. No owner approval supplied or issued; actual reference 0/5 and Saudi reviewers 0/2. Branch mandatory protection still administratively unenforced. No release authorization.

# M3.2 — Intelligent Voice Repair Engine

2026-12-19 · isolated `joushen/m0-m2-zero-cost` · parent `8010aa9e95c25288a985fac6744448fe8be27a41`.

## What was implemented and measured

| Component | Status / evidence |
|---|---|
| V5 source integrity | 5/5 actual source SHA-256s match private M2.2 QA, source rechecked after decoding; no V6 mixing |
| Signal analysis | 5/5 decoded at native 48 kHz mono, each 30.016 s decoded audio, zero samples at full scale |
| Time-linked review | 7 ASR uncertainty flags with actual decoded-duration bounds; not confirmed pronunciation errors |
| Reference/ASR alignment | Implemented bounded token-level edit alignment, source/model hashes and timestamp validation; synthetic integration passed; actual approved script and complete timed ASR not supplied |
| Envelope | Five whole-mix low-energy spans (one per clip, ≤ -40 dBFS for at least 0.26 s at 20 ms resolution), not speech pauses; no credible isolated speech prosody/pitch/intonation measurement for mixed ads |
| Versioning | Explicit D01 local WAV preview, source/derived SHA-256 and before/after receipt saved separately; repeated two private executions yielded byte-identical WAV |
| Studio | V5-only read-only public numeric repair panel, no write/generation route; new projects do not inherit V5 metrics |
| Security | Forced local MP4 demux, external references disabled, no model/provider, exclusive 0600 private preview and JSON output; no source video replacement, paid route or commercial release |

## Actual whole-mix numeric results (not dialogue quality)
| Clip | RMS dBFS | Sample peak dBFS | ASR uncertainty | Proposed gain dB |
|---|---:|---:|---:|---:|
| D01 | -18.734 | -1.796 | 3 | +0.734 |
| D02 | -18.250 | -1.795 | 0 | +0.250 |
| D03 | -18.624 | -1.785 | 2 | +0.623 |
| D04 | -18.694 | -1.800 | 1 | +0.693 |
| D05 | -18.384 | -1.797 | 1 | +0.384 |

D01 selected for the largest measured gap from the **internal heuristic RMS target** -18 dBFS, not a broadcast specification. PCM24 WAV at 48kHz mono; signal re-read after writing, measured RMS -18.000 dBFS and sample peak -1.062 dBFS. Same decoded duration 30.016 s and exact frame count, 0 full-scale samples. No video remux; no voice isolation, noise removal, dialogue synthesis, pronunciation changes or human listening claim. Slight gain change alone does not establish a better film or acceptable dialect. Private report/preview saved for owner, no media or private hashes/snippets/receipt in public fork. `repair-evidence-m3.2.json` contains numeric-only public evidence.

## Operator runbook
Requires existing FFmpeg/FFprobe (no automatic installation), Python stdlib; output folder outside checkout, POSIX 0700 / outputs 0600, appropriately configured Windows ACLs. Use trusted local binaries and assets; native decoder/OS isolation and user-specific access controls remain outside this prototype. Do not put private evidence into GitHub or synced folders.
```sh
python3 -m joushen_voice.repair --media-dir /private/ads-v5 \
  --qa /private/qa-v5.json --output /private/repair-analysis.json \
  --public-output /private/repair-numeric.json
# Optional explicit non-generative local gain preview (new paths only):
python3 -m joushen_voice.repair --media-dir /private/ads-v5 \
  --qa /private/qa-v5.json --preview-clip D01 --preview-wav /private/D01-gain-draft.wav \
  --output /private/repair-with-preview.json
```
Reference optional; to run dialogue alignment, supply both an M3.1 approved-reference JSON and a local `joushen.voice.timed-asr.v1` record: `schema`, `campaign_version:"v5"`, `mode:"zero_cost_local"`, `provider_calls:0`, exact prior QA `model_bin_sha256`, five ordered clips each `clip_id`, `media_sha256`, `words` (one observed token per row with word/start_s/end_s/confidence). Use actual recorded observations, not fabricated text. Reference and complete ASR are external inputs to this module; no fresh transcript export occurred in this phase. Differences are candidate edits, not adjudicated WER or speech errors. No approved reference => no comparison. Private records remain unauthenticated operator evidence. The actual V5 reference is not present, so human review remains required.

## JEOS validation
Local 107 Python tests including 17 new tests (synthetic signals, reference alignment, actual FFmpeg fixture, marker and source checks, WAV exclusive output/measurement, numeric redaction, deterministic mocked-decoder orchestration); 6 Node desktop tests and JavaScript syntax. Independent review found timestamp-bound and helper provenance gaps, verified both resolved and re-executed 104+6 before the additional CI portability tests. Initial hosted CI lacked FFmpeg/FFprobe, so actual native decoder tests are explicitly skipped there when absent; the identical campaign checks run with deterministic decoded samples (not a decoder test). No installation/download to turn an unavailable tool into a pass. Native FFmpeg testing was completed locally and independently. Existing browser smoke now verifies five repair rows and D01 pilot plus no inherited V5 repair values on new project; final GitHub Actions run determines browser/CI status. No actual Electron packaged runtime, native dialect listening, approved reference, legal model rights, production release or branch-protection enforcement asserted. G0 blocked.

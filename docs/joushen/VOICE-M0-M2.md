# Joushen VoiceStudio — M0/M1/M2 acceptance checkpoint

**Date:** 2026-12-19 | **Scope:** isolated non-production adoption in public fork `jarrash/voicestudio` | **Upstream baseline:** `24370011211af4dd5b58e3844cb4da656849c999` (main). No merge, release, synthesis, paid API, public exposure, new infrastructure or deployment is authorized.

## M0: technical, commercial and governance assessment

- The upstream application is `debpalash/VoiceStudio`; this repository is a public fork. The baseline declares version `0.6.2-beta.1`, Python >=3.11, Bun and Electron, and existing API/MCP/Docker support. Do not replace its code, trademarks, licence or release channels.
- Application licence AGPL-3.0: review network-source-disclosure and derivative-work duties before any proprietary or multi-tenant offering. Model licences are separate from code licences. `docs/licensing/model-inventory.md` states that **no** current model inventory record is commercially cleared. It identifies OmniVoice/OmniVoice-GGUF as non-commercial. Leave all commercial synthesis and publication blocked pending exact model revision, components, weight rights, output scope, speaker consent and legal review. The internal ASR test uses pre-existing cached CT2 weights; the precise upstream revision/terms were not independently verified. No model weights are redistributed.
- Sources in baseline: `README.md`, `package.json`, `pyproject.toml`, `docs/feature-catalog.md`, `docs/languages.md`, `docs/licensing/model-inventory.md`, `docs/install/docker.md`, `docs/speech-platform.md`, `AGENTS.md`.
- Protect creative assets: campaign media, titles beyond coded clip IDs, transcripts, personal voice data, project paths, credentials and model weights remain outside the Git working tree. The public evidence contains only aggregate metrics. No speaker cloning is authorized.
- Apply JEOS small isolated changes, specification and ADR, fail-closed boundaries, tests and independent acceptance. The connected engineering-foundation constitution requires approved scanners, green checks and human review. Central JEOS registry integration, full baseline build, Gitleaks/Semgrep/Trivy and independent approval are pending and must not be declared passed. Main-branch protection read returned 403; required status configuration and enforcement are unverified. No changes to central JEOS or upstream settings were made.

## M1: Saudi Arabic benchmark

Five existing V4 campaign clips, D01–D05, 30 seconds each (decoded audio 30.016 seconds including AAC padding), H.264 video and mono AAC 48 kHz audio. All five decoded successfully. FFmpeg converts only local audio to PCM (16 kHz mono) for the pre-existing faster-whisper 1.2.1/CT2 CPU int8 model, Arabic language forced, beam 5, no VAD, word timestamps enabled. No calls to a speech provider and no synthesis. Evidence: `benchmark-summary.json` (redacted). Word probability is a model heuristic, not WER, dialect identification or a perceptual listening score.

| Clip | Mean ASR confidence | Words <0.5 / words | Peak dBFS | Priority for native listening |
|---|---:|---:|---:|---|
| D01 | 0.781 | 2 / 25 | -1.79 | High |
| D02 | 0.755 | 1 / 20 | -1.80 | High |
| D03 | 0.811 | 0 / 19 | -1.79 | Medium |
| D04 | 0.738 | 1 / 21 | -1.80 | Highest (lowest confidence) |
| D05 | 0.812 | 2 / 20 | -1.78 | High |

The initial private ASR inspection indicated colloquial lexical forms consistent with Gulf/Saudi Arabic and several potentially garbled words including brand/CTA pronunciation. No verbatim campaign dialogue is published. 105 recognized tokens, 6 low confidence; 0 samples at full scale in decoded/resampled PCM. This does not prove the source is free of clipping or other distortion. Speech timing, intended transcript fidelity and accent naturalness remain unverified. With no authorized reference transcript, WER cannot be computed. D04, D02 then D01/D05 should be reviewed; D03 also requires listening despite stronger confidence. Do not interpret high ASR confidence as approval.

### Proposed M1 acceptance (human review required)

Two independent Saudi Arabic native evaluators review clips without seeing ASR confidence first. Compare with approved scripts, annotate timestamps, each unclear or wrong word, Saudi dialect fit (target conversational white Saudi), natural pace, pauses/stress, intelligibility, emotional fit and brand/CTA fidelity. Use a 1–5 rating: target >=4 on each dimension and 100% exact brand/CTA wording after approved repairs. For approved reference text report normalized WER and preserve Saudi vocabulary/diacritics in original review record; target <=10% is a proposed threshold, not an observed result. Test a separate synthetic calibration set of neutral Najdi, Hijazi and Gulf lines after a commercially cleared TTS model is available. No voice cloning or re-generation until provenance/consent and zero-cost local models are cleared. Rerun the same metrics after each repair; do not overwrite originals.

## M2: Zero-Cost Mode (isolated executable path)

The dedicated local benchmark runner is always zero-cost, fail-closed; no toggle or fallback to any paid/remote provider. `joushen_voice/zero_cost.py` rejects non-local operations, release, cloud and network paths; sets offline environment values, requires existing nonempty local model files and installs a Python audit hook blocking socket connections, DNS and datagrams. `benchmark.py` accepts exactly five V4 media files, uses a local FFmpeg protocol allowlist and local model path, and emits a new aggregate JSON outside the repository. It never exports dialogue or audio. There is no HTTP client, API credential or synthesis code in the runner. The OS-level network namespace was unavailable, so Python-level controls are **not** asserted as a native-code or OS-wide sandbox. Run on a trusted offline host or an already available container with OS-level egress denial for production acceptance. Existing VoiceStudio GUI/API/MCP routes are unchanged and **not globally protected by this mode**; full service integration is a separate gated change. Fail if local artifacts or software are missing; do not install or download automatically. Use only trusted owner-provided model files, FFmpeg and Python environment.

```bash
# No installs, downloads or provider calls. Local validated dependencies only.
python -m joushen_voice.benchmark \
  --model-dir /path/to/existing/ct2-model \
  --media-dir /path/to/private-campaign \
  --output /path/outside/repository/new-report.json
# From the repo root (POSIX shell):
PYTHONPATH=. python tests/test_joushen_voice.py -v
PYTHONPATH=. python tests/test_joushen_voice_evidence.py -v
```

Local dependency versions observed: faster-whisper 1.2.1, CTranslate2 4.9.4, NumPy 2.3.5; CPU execution, no GPU provisioning. Do not reuse an unidentified model for commercial work or download alternatives in zero-cost mode. No paid calls, uploads to speech providers, credit spending or generation occurred. Routine compute and storage overhead are separate from provider fees.

## Gate register

| Gate | Outcome |
|---|---|
| M0 technical baseline | Completed, licence/commercial clearance open |
| M1 real five-file ASR and audio probing | Completed; native dialect and approved-script acceptance open |
| M2 isolated local runner | Implemented and exercised; 20 targeted policy/unit/evidence tests passed |
| Mandatory CI | Dedicated workflow configured for isolated branch/PR. Initial remote run #50520098987 failed before any job started; corrected workflow environment context. Run #50520192828 then started successfully but Python unittest discovery imported unrelated upstream `tests/probe` without NumPy; all 19 scoped cases passed, but job failed. Direct execution of the two intended files removes unrelated discovery with no dependency downloads. Revalidation required; enforcement unverified |
| G0 merge / commercial/public release | **BLOCKED**: independent reviewer, human native evaluation, exact licences, full required engineering/security CI and branch rules still needed |

Rollback: discard the isolated branch; no main or upstream product code modified. For local execution stop the process and retain/delete the private evidence under the owner's campaign retention policy. No migration.

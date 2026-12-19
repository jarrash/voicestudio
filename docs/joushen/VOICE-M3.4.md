# M3.4 — Zero-Cost Audio Execution Engine

2026-12-19 · isolated `joushen/m0-m2-zero-cost` · parent `c717bf585bc82ba8da397f461adb09dee6e8b96a`.

## Delivered
- Linux resource-aware CLI queue, discovery of explicitly supplied existing local CT2 directories, model/source/QA/runtime/profile binding, sequential process-per-clip execution and resource admission. No auto-install/download or paid fallbacks.
- Low-memory profile CPU int8, one CLI worker/thread and beam 1, forced Arabic, word timestamps, no VAD, no condition-on-previous-text. Changed beam is a deliberate resource tradeoff; do not compare its confidence to previous beam-5 results as a controlled comparison.
- MemAvailable plus readable cgroup-v2 headroom, heuristic worker RSS budget `2*model.bin bytes + 512 MiB`, 256 MiB reserve, 0.2s samples, 180s timeout. Not a hard memory ceiling or kernel security isolation; sampled peak RSS is for the worker process, **not** full process-tree/system peak. CPU affinity not a CPU quota. cgroup-v2 telemetry unavailable in the actual environment, so usable memory may be overestimated.
- Per-UID namespace-local lock + per-queue lock, inherited worker/FFmpeg locks, subprocess group cleanup and Linux worker parent-death guard. No raw ASR words or child stdout/stderr emitted. Private journal is atomically committed and validated; final publication via Linux atomic no-replace rename. Explicit resume with completed prefix preserved, at most three attempts per clip per queue, no automatic retries. Status reads a non-live snapshot after acquiring the queue lock.
- Source/expected model bin and all required model component digests/lengths plus engine package metadata checked across runs and worker. Trusted preinstalled FFmpeg and native engine required; decoder binary/library provenance and native OS/network policy are not independently authenticated. No commercial model rights implied by discovery.
- Arabic/English read-only studio import for redacted execution snapshots, validates V5 scope, exact summary schema and revision, no command execution route or acceptance elevation.

## Actual private campaign checkpoint
Five V5 source hashes and prior QA/model binary match. Installed engine/model candidate and FFmpeg discovered. Actual M3.4 attempts used the local existing model only.

| Attempt | Observation |
|---|---|
| Prototype supervised D01 | Worker exited, 18.960s, sampled RSS 780,996,608 bytes; original diagnostic did not capture stage/exit code |
| Instrumented D01 | Worker received SIGKILL (subprocess return code -9) **during inference**, after decoding and model load; 17.175s, sampled worker RSS 793,288,704 bytes (~757 MiB) |
| Current durable queue | D01 failed with one attempt in the instrumented queue; D02–D05 pending, 0/5 completed; status re-read under final supervisor code and verified. No further real attempt after SIGKILL. Earlier prototype attempt retained separately. |
| Full timed ASR | **Not produced**. No partial transcript accepted or words fabricated. |
| Local model size and admission | 483,546,902 byte model.bin; ~1,503,964,716-byte estimated worker budget plus 256 MiB reserve. Probe reported 1,981,345,792 bytes available, cgroup v2 not observable, candidate admission technically passed; these are advisory samples. |
| Cause | SIGKILL confirmed, source of kill not established. OOM or external limit is possible, not proven. |
| Prior Saudi V5 markers | 7 historical uncertainty signals, not confirmed errors; no new dialect-quality metric. |
| Paid provider / model download / media upload | 0. |
| Approved reference, two native ratings, stems, commercial release | Not supplied / blocked. |

Public `execution-evidence-m3.4.json` is the actual redacted re-read snapshot. The full queue, model/source hashes, audio, scripts and words stay owner-private. M3.3 trusted reference and native review gates remain unchanged. Model execution observation predates final lifecycle consistency hardening; final code verified the preserved queue and was tested with synthetic workers, not another model attempt.

## Local runbook
The queue requires Linux with readable /proc memory data, trusted installed CT2 runtime and FFmpeg, an existing local model, and an owner-private external job directory. Linux namespace/UID lock does not coordinate other containers, unrelated processes or previous modules. Use OS-level containment and a machine with verified sufficient resources. Windows/macOS execution is not implemented; the local Studio import panel remains separate.

```sh
python3 -m joushen_voice.execution probe --model-dir /local/existing-ct2
mkdir -m 700 /private/v5-execution
python3 -m joushen_voice.execution run \
  --job-dir /private/v5-execution --media-dir /private/ads-v5 \
  --qa /private/qa-v5.json --model-dir /local/existing-ct2 \
  --summary-output /private/v5-execution/summary-first.json
# Retry only after reviewing diagnostic and verifying resource availability, same exact inputs:
python3 -m joushen_voice.execution run \
  --job-dir /private/v5-execution --media-dir /private/ads-v5 \
  --qa /private/qa-v5.json --model-dir /local/existing-ct2 \
  --summary-output /private/v5-execution/summary-resume.json
# Read status (no ASR work) and optionally import snapshot in Voice direction.
python3 -m joushen_voice.execution status \
  --job-dir /private/v5-execution --media-dir /private/ads-v5 \
  --qa /private/qa-v5.json --model-dir /local/existing-ct2 \
  --summary-output /private/v5-execution/summary-status.json
```

`run` exits 3 if work remains, 2 on invalid/preflight failure, 0 when all five valid observations/final artifact are present. A queue whose inputs/runtime/profile change must not reuse previous observations; use a new explicit job directory. At limit the queue stays blocked. `timed-asr.json` appears only if all five complete; inspect and import it in Studio, then compare to the actual approved script and obtain independent human review. No source media alteration.

## JEOS validation
Local test suite: 126 Python tests passed (10 new execution tests), 6 Node desktop tests and JS syntax. New coverage includes synthetic controlled processing, resume/idempotency, admission without consuming attempts, exhaustion, interruption, stale input/model, global and queue lock, atomic output and symlink/permissions, subprocess timeout with real synthetic child, credential-stripped child environment, strict redacted numeric summary and campaign/auth scope. Hosted Chromium test additionally checks five execution rows, SIGKILL snapshot, missing final-file indicator and generic project isolation. Existing FFmpeg-dependent checks skip on hosted CI only where binaries unavailable; local synthetic native fixtures pass. Independent code review and hosted CI receipt recorded separately after execution. Administrative branch protection unavailable, production/G0 closed; no merge/publish/deployment. 

### Verified JEOS receipt
Code commit `9b7e294f6f024af30c56c77e1952ce723c39ea7a`: [GitHub Actions run 50532981088](https://github.com/jarrash/voicestudio/actions/runs/50532981088), conclusion **success**. 123 Python tests passed, 3 existing FFmpeg-specific tests explicitly skipped because hosted binaries were unavailable (126/126 passed locally). 6 Node tests and JS syntax checks passed. Actual Chromium CDP acceptance passed including imported execution snapshot, isolation and mobile layout; no external renderer network requests observed in the test. Independent reviewer identified atomic publication, process locking/lifecycle and worker runtime binding issues, verified remediation and independently passed 10/10 M3.4 tests. No private input or real model was used in CI or independent review. Actual V5 inference remains blocked; required branch-protection enforcement not available. No production authorization.

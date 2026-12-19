# Joushen VoiceStudio M2.2 — Saudi Voice Intelligence Engine

Date: 2026-12-19 | Parent checkpoint: `ff1d95b732512ee2d8bf4905638f7ed992364a27` | isolated public fork branch, no merge, deploy or commercial release.

## Delivered components and observed evidence

| Component | Implemented capability | Observed outcome / gate |
|---|---|---|
| Model selection review | Exact upstream inventory validation, licence/component/runtime gates, local-only comparative score join | 91 records, 5 TTS review candidates, 0 approved flags, 0 selected for generation |
| Saudi pronunciation | Configurable lexicon, NFC/diacritic normalization for matching, exact word boundaries including combining marks; never auto-rewrite | 8 draft entries; 7 review suggestions in 12-line draft calibration preview, no rewrite |
| Native comparison | Two distinct Saudi-native reviewer IDs and separate recorded receipt SHA-256, comparable corpus ID+SHA-256, exact runtime revision, four dimension means and threshold flag | Empty actual native evidence; no synthetic scores treated as real. Original 12-phrase draft corpus spanning proposed white Saudi/Najdi/Hijazi/Gulf targets |
| Word uncertainty | Optional owner-private ASR issue queue with exact timestamps, confidence, campaign clip hash, model hash and scope | Re-ran 5/5 V5 clips, 7 low-confidence words, same V5 aggregate and identical private issue queue across two local executions |
| Voice library | Metadata-only opaque IDs, evidence digests, purpose scope, validity and revocation decisions | Empty voice registry; no enrolled voice, no authenticated consent, no generation permission |

The unchanged upstream registry `backend/config/model_licenses.json`, git blob `42249fa684e04886f7c4794d67d14e23bb87f8c1`, version `2026-10-09.draft1`, SHA-256 `d34f77a5ad971cc478ed1fbb2defbf0f8dbd9e4557450b7cf71d0feb8ce4e2ad`, is the source of the model review evidence. Source labels and flags are not an independent legal opinion. See `model-review-m2.2.json` and upstream `docs/licensing/model-inventory.md`; the inventory is disclosure-only and current inference/output term assessments are unknown or restricted. The new review-only engine refuses generation even when a synthetic fixture has permissive flags, high scores or recorded-consent scope. Local artifacts/weights, exact runtime provenance, output rights, required components and signed separate human clearance remain necessary. Saudi-language capability of candidates is not assumed.

### Model queue (not a speech-quality ranking)

| Candidate | Registry status | Commercial generation |
|---|---|---|
| OmniVoice | Noncommercial | Blocked |
| Fun-CosyVoice3 | Unreviewed | Blocked |
| VoxCPM2 | Unreviewed | Blocked |
| MOSS-TTS-v1.5 | Unreviewed | Blocked |
| dots.tts-soar | Unreviewed; runtime revision unpinned | Blocked |

No models were downloaded, installed, synthesized or rated by native listeners. Scores are null, not zero, and no winner is declared. The 12-phrase calibration corpus is a draft for native verification, not a verified dialect reference. The comparison functionality accepts only operator-recorded zero-cost ratings with two distinct reviewer IDs, distinct review-receipt digests, common calibration ID and SHA-256, and exact candidate runtime revision. It reports a provisional mean, individual dimension means and whether all ratings reach 4/5. The IDs, file hashes and reported ratings do not authenticate reviewer identity, the actual artifact, consent or common listening conditions; human evidence verification remains mandatory.

### Actual V5 uncertainty queue

| Clip | Word-level uncertainty (ASR probability <0.5) |
|---|---:|
| D01 | 3 |
| D02 | 0 |
| D03 | 2 |
| D04 | 1 |
| D05 | 1 |
| Total | 7 |

All results match M2.1 aggregate. The final optional `--private-qa` run was executed using cached local CT2/faster-whisper and FFmpeg only. Output outside the repository was mode 0600 on POSIX, and no overwrite is allowed; helper validates outside-repo path independently. `transcript_exported: false` in the aggregate refers **only to that aggregate**; the optional, explicitly requested owner-private QA JSON contains partial uncertain word snippets and source-media hashes (not complete transcript, not a public file, never in CI or GitHub). Windows operators must also enforce appropriate private directory ACLs. The queue is not a confirmed pronunciation-error detector where reference script or human listening is absent; it flags ASR uncertainty. No audio or text was changed. D02 still requires native listening even though no word falls below the threshold. See redacted counts `qa-evidence-m2.2.json` only. Detailed private QA retained separately for the owner.

### Local runbook

```bash
# Public upstream licence inventory, private local result path required:
python -m joushen_voice.review --output /private/new-model-plan.json models \
  --registry backend/config/model_licenses.json
# Optional comparable records via --evaluations /private/native-ratings.json.
# Compare native ratings only; resulting ranking is review-only, no generation.
python -m joushen_voice.review --output /private/new-lexicon-plan.json lexicon \
  --dictionary docs/joushen/saudi-pronunciation-v0.1.json --text-file /private/approved-text.txt
python -m joushen_voice.review --output /private/new-voice-plan.json voices \
  --registry /private/voice-registry.json --purpose commercial_advertising --as-of 2026-12-19
python -m joushen_voice.benchmark --model-dir /local/existing/ct2 --media-dir /private/ads-v5 \
  --campaign v5 --output /private/new-aggregate.json --private-qa /private/new-issue-queue.json
```

CLI uses only owner-local inputs, Python offline controls, no cloud or paid fallback. M2.2 does not alter existing HTTP/MCP operation allowlists: private snippets remain local CLI only. Existing upstream GUI/API/MCP remain outside this isolated mode; system-level egress isolation is an outstanding deployment requirement. For future voice registry use keep records and evidence outside repository, do not put names, media paths, recordings, consent documents or credentials in a public registry. Example empty template is intentional. A record marked `reviewed` has only recorded scope; revoke or expire it to block even recorded scope, and never interpret that result as legal authority or cloning approval.

### JEOS independent verification

- Initial 59/59 tests passed independently; reviewer observed two low findings: private JSON helper itself should validate outside-repo destination, and aggregate transcript flag needed clarity when optional private queue is emitted. Both addressed. Additionally bound calibration corpus digest and distinct review receipt fingerprints, report dimensions and threshold separately, and preserve the generation-disabled decision. Independent rerun after changes 61/61; final evidence tests against actual upstream registry and redacted docs brought independent result to **64/64** (20 prior policy, 2 prior evidence, 13 service, 26 intelligence, 3 new evidence). Disposition PASS for isolated review-only prototype; no remaining blocking code-review finding within scope. Reviewer did not read campaign footage or private evidence; no self-approval of release.
- Remote workflow `JEOS voice zero-cost verify` extended using scoped, model-free tests and public/redacted evidence only. No credentials, model installs, private media or paid inference. Verify remote run on the committed head; do not claim mandatory branch enforcement without administrative access and actual negative proof.
- **Release remains BLOCKED**: branch protection unavailable, independent human code/merge approval, full upstream/security CI, exact commercial model clearance, native listener/reference acceptance, consent authenticity and upstream-wide runtime enforcement unresolved. No merge to main, no deployment, no generated voice/audio. Rollback: discard candidate commits, no data migration; delete private reports per owner retention schedule.

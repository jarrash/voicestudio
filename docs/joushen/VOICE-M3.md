# M3 — Joushen Voice Production Studio | local preview

2026-12-19 · branch `joushen/m0-m2-zero-cost` · parent `7fe5023bf5886378b00255ffc99f65d5e6f0db40`.

Implemented a separate bilingual local browser workstation in `electron/joushen-studio/`, not an installed upstream Electron feature. The provisional visual treatment uses an original dark/lime textual identity; no official logo assets or external fonts. The stdlib-only Python loopback server exposes a bounded SQLite project store, public M2.2 review data and pronunciation preview. There is no model inference, microphone access, external integration, voice cloning or release endpoint, and no paid provider.

| Workspace | Actual capability | Boundary |
|---|---|---|
| Projects | Create/read/update titles, scripts, target, draft/review; saved revisions | No deletion, accounts, collaboration, or release |
| Saudi pronunciation | M2.2 word-boundary lexicon suggestions; 12 original draft calibration lines available, first sample inserted by explicit action | No auto-rewrite or verified native quality |
| Timeline | Browser-local audio/video file, play/pause/seek, supported audio waveform, optional strict-shape V5 private QA | No server upload; QA marker click requires exact source SHA-256; imported QA is unauthenticated |
| Quality | Redacted V5 public five-clip aggregate (81.4% weighted ASR confidence, 7 uncertainty flags) | Not WER, pronunciation accuracy or acceptance; no scores for new projects |
| A/B | Local audio files and four manual draft ratings; export ratings + SHA-256 pair/completeness | No enrollment, ranking, verified human review, or authorization |
| Models/voices | Review-only 5 candidates from actual 91-entry source inventory; empty voice template | 0 authorized, no commercial legal clearance |
| Handoff | Save then export redacted JSON with project title, state, destination, public metrics and blocked gate | AI Film Director / Yugmah target labels only, not connected services |
| Cost | V5 observed provider call count = 0; no external-provider endpoint | Not a live provider invoice/meter |

## Run locally
Clone the isolated branch and use Python 3.12+; no model downloads, package install, or browser libraries needed to serve.
```sh
mkdir -p "$HOME/.local/share/joushen-voice"
chmod 700 "$HOME/.local/share/joushen-voice"
export JOUSHEN_STUDIO_TOKEN="$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')"
python3 -m joushen_voice.studio --state-dir "$HOME/.local/share/joushen-voice" --port 3923
```
Open http://127.0.0.1:3923 in a local browser, enter the generated token from your terminal's environment. Keep token secret. State must be outside the Git repo, owner-private POSIX 0700 directory/0600 database; on Windows configure appropriate private ACLs separately. Data is not encrypted at rest by this prototype. Do not use a shared or cloud-synced folder for state, media, QA or exports. The bearer token stays in session memory; lock reloads the page. Browser file hashes are identity checks, not signatures. A/B and handoff exports are explicit operator actions to the browser's chosen download location. Localhost is not a multi-user security boundary; native/OS isolation is out of scope.

## Evidence and independent review
- Local: 73 standard-library tests (64 prior + 9 M3), all passed; Node syntax checked. Actual same-process test of HTTP loopback service: GET /, /studio.css, /studio.js and authenticated /api/bootstrap returned HTTP 200. No private campaign media used in new tests.
- Independent reviewer found no external generation or release route, noted medium gaps in A/B sample provenance and QA validation, plus bounded decoding, SQLite error handling, and saved/unsaved handoff. Remediated in source: sample SHA-256 + completeness, strict QA flags and explicit unauthenticated status, metadata-duration gate, generic SQLite error, saved-snapshot export; Windows ACL caveat retained. Independent review was conditional; browser and separate final acceptance still pending.
- Optional browser smoke script `tests/joushen_studio_browser_smoke.py` uses synthetic WAV and QA only. Attempted locally, but installed Chromium launcher pointed to missing executable; no browser screenshot or visual/playback acceptance claimed. Run against disposable private state with local Chromium and Playwright already installed, no downloading or installing paid assets:
  `JOUSHEN_STUDIO_TOKEN="$JOUSHEN_STUDIO_TOKEN" python3 tests/joushen_studio_browser_smoke.py`.
- Mandatory CI workflow extended with M3 unit and JS syntax checks. Branch protection/required status enforcement separate admin task; not claimed active. Production release and generation remain blocked. No PR merge, deployment, paid inference, actual external handoff, or human Saudi dialect listening performed in M3.

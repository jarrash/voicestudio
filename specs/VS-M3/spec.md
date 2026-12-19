# VS-M3 — Joushen Voice Production Studio
Status: implemented local review prototype, **acceptance pending**. Parent: M2.2 `7fe5023bf5886378b00255ffc99f65d5e6f0db40`.

## Requirements and gates
- Bilingual Arabic/English, RTL/LTR, responsive, original Joushen-inspired dark workstation. Local preview, not upstream Electron production integration.
- Local project CRUD (create/read/update, no delete); draft/review statuses, private SQLite, optimistic revision. Do not allow release status.
- Saudi lexicon suggestions use M2.2 engine; no automatic replacement or TTS.
- V5 public aggregate only; reference confidence not pronunciation acceptance, pending native review. New projects must not inherit campaign metrics.
- Local audio/video playback and seek, waveform for supported <=60 s and <=20 MiB input only; private QA read in browser memory, marker seeking requires matching source SHA-256. Imported evidence is not authenticated.
- A/B comparisons use locally selected audio; draft ratings with both sample SHA-256 hashes, completeness flag; no synthetic score as evidence.
- Read-only model candidate and empty consent registry; all generation blocked. Handoff is a local redacted export from saved project, not external integration.
- Zero-Cost: no remote service, model download, fallback, voice enrollment, release, or production merge/deploy; same-origin only, strict host/origin/token, no third-party static assets.
- JEOS: existing isolated branch CI, positive/negative tests, independent review and evidence, no merge until authorized. Browser end-to-end acceptance and branch enforcement must be verified separately.

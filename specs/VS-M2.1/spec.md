# VS-M2.1 specification

- A01: compare all five authorized V5 clips on the same pinned local model/settings as V4. Persist redacted numeric evidence, not raw words or media. Do not call ASR confidence a dialect score.
- A02: native human review and speech replacement are blocked without reference text, licensed local synthesis and speaker permission. Provide private timecoded review queue and draft public lexicon of neutral calibration terms.
- A03: only owner-configured local inputs, no provider keys or arbitrary request paths; deny TTS, cloning, publish, download, paid fallback and unsupported operations. Both HTTP and MCP use same dispatcher.
- A04: HTTP requires local loopback + strong bearer token, exact Host and no Origin, JSON only and bounded body. MCP stdio receives bounded JSON messages. Unknown methods/tool arguments and notifications fail closed or are ignored without executing.
- A05: only typed, redacted report fields; no raw audio, dialogue, arbitrary strings, model paths or credentials. Existing report not overwritten. Positive and negative testing on both transports using synthetic fixtures and live V5 report.
- A06: keep main untouched, run targeted CI on isolated branch, document independent review and explicitly record branch enforcement and full CI gaps. Human approval still mandatory before merge.

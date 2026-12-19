# VS-M0-M2 — acceptance scenarios

Owner: Joushen | Status: implementation checkpoint; no release approval.

- A01 Given the upstream baseline, when the licence inventory is reviewed, then commercial release remains blocked with unreviewed or non-commercial weights.
- A02 Given the five local V4 clips and a pre-existing valid CT2 directory, when the offline command runs, then all five decode and produce redacted aggregate results with zero provider calls and no paid fallback.
- A03 Given a remote route, URL, missing model, symlink input, non-ASR operation, fallback or release request, when validated, then fail closed without calling a provider.
- A04 Given conflicting environment values or attempted Python networking, when Zero-Cost Mode is enabled, then offline values override and connect/DNS/UDP attempts fail.
- A05 Given private campaign data, when reports are generated, then media/dialogue do not enter public evidence, output cannot overwrite or be placed inside the repository, and native approval is pending.
- A06 Given a candidate branch, when mandatory CI executes, then targeted tests and evidence schema pass; independent reviewer and mandatory branch enforcement remain explicit gates.
- A07 Given an Arabic transcript without approved reference or native listening, when benchmark results are recorded, then no dialect/quality pass or WER is fabricated.

Ordered tasks: baseline/read licence → define explicit gates → build local policy and benchmark → run synthetic negative/positive tests → local five-file run → redacted evidence → branch CI → independent review and branch enforcement → separate authorization before merge/release. Local tests use synthetic fixtures; private inputs never enter CI.

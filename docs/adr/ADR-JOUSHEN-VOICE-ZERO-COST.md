# ADR: Isolate the first Zero-Cost Mode from the upstream runtime

Status: proposed / implemented in candidate branch, pending acceptance.

Context: the existing fork exposes many local and optional remote providers and has separate licences for code, models and voices. The request is M0–M2 on five real clips without paid credits. We must not send media to cloud or assume commercial permissions.

Decision: introduce a stand-alone, offline-default, local CT2 ASR CLI. No upstream UI/API route mutation and no credentials; no fallback, downloads, generation or commercial release. Use existing local weights and an explicit path, Python network audit guard and FFmpeg local-protocol restriction. Require separate OS network isolation and a threat model before exposing services. Only aggregate result data is committable via independent review; campaign files stay private.

Alternatives: modify all upstream provider/engine dispatch (too broad and unverified for M0–M2); use cloud speech recognition (violates zero-cost/privacy boundary); run ASR through a remote server (egress and billing uncertainty); do nothing (no empirical baseline).

Consequences: reliable narrow validation and reversible minimal change; no claim that the GUI/API is globally zero-cost or that native-library egress is contained. Native listener and exact model provenance remain blocking. Future integration must preserve denial behavior across API, MCP, queue, UI and adapters plus enforce host/container egress restrictions. Rollback by dropping this branch.

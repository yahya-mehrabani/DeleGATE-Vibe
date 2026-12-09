# ADR-0001: Python 3.12, stdlib-first dependencies

**Status:** proposed (stack assumption A-4) · **Date:** 2026-12-08

## Context
Greenfield repo, no language constraint. Host has Python 3.12.14, Node 22, Go 1.27, Rust. Phase 3
needs subprocess control, git plumbing, JSONL, namespaces via `unshare` exec.

## Decision
Python 3.12 for the core; standard library only plus pytest for tests. No runtime dependencies.

## Alternatives
Node/TS (good async I/O, weaker namespace/proc tooling in stdlib); Go (single binary, but slower to
evolve for this team context); Rust (herdr-core parity, high implementation cost).

## Consequences
Fast, auditable implementation; GIL acceptable at MVP concurrency (threads for supervision,
processes for workers). Revisit if per-worker runner isolation (Phase 1 Option 2) requires it.

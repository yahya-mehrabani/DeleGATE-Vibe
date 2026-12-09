# ADR-0004: Network-allow isolation profile for live agents

- Status: PROPOSED (implemented; awaiting owner ratification)
- Date: 2026-12-08
- Decides: how live coding-agent CLIs that require provider egress can run inside the
  isolation envelope without weakening the default-deny posture.

## Context

OpenCode v2.4.6 (the only real agent installed in the development environment) requires
outbound HTTPS to its model providers. The Phase 3 baseline shipped a single namespace
profile whose network boundary was `deny` (a network namespace; egress must fail). Running
a live agent under that profile fails closed — correctly, but uselessly for real work.

Charter constraints 4/5 and C-003 require: no unattended dispatch without verified,
canary-checked isolation; deterministic policy is the only authority that may permit
network egress; silent boundary relaxation is forbidden.

## Decision

1. `IsolationEnvelope` gains `network="deny" | "allow"` (default `deny`).
   - `deny`: `unshare --net` is appended; the canary asserts a connect to `127.0.0.1:1`
     FAILS.
   - `allow`: no network namespace is created; the canary asserts a connect to
     `1.1.1.1:443` SUCCEEDS. The egress scope is host-level (no per-domain filtering in
     this MVP); this is recorded as a residual risk, not a hidden capability.
2. `PolicyService` gains `network_permitted` (default `False`). A dispatch that wants
   network is denied with `E_NETWORK_NOT_PERMITTED` unless the policy instance explicitly
   permits it. The profile must ALSO be canary-verified for egress — policy permission
   alone is never sufficient, and envelope egress alone is never sufficient.
3. The `allow` profile is used only for live-agent diagnostics and benchmark dispatches;
   mock-worker paths keep `deny`.
4. Per-instance canary verification is unchanged and mandatory in both profiles.

## Consequences

- Live-agent evidence (headless echo, structured output, session resume, edit behavior)
  is now observable inside a verified envelope (Phase 4 probes; see
  `docs/implementation/phase-4-diagnostics-and-profiles.md`).
- The tmpfs-over-`/tmp` boundary means persistent worker state (session stores, XDG dirs)
  must live outside `/tmp`; envelopes whose `state_dir` is under `/tmp` now FAIL
  verification (see the Phase 4 report's amendment to ADR-0003).
- No per-domain egress filtering exists in the MVP: an `allow`-profile worker can reach
  any host the host can reach. Recording this limitation is mandatory in any dispatch
  metadata; narrowing egress is deferred until a proxy/filter backend is evaluated.

## Alternatives considered

- Proxy-based egress allowlist (rejected for MVP: adds a network service and a failure
  mode without an evaluated implementation).
- Disabling live agents entirely (rejected: blocks all real-agent evidence; the charter
  requires bounded, permitted live execution where terms allow).

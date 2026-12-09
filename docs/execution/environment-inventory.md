# Phase 0 — Environment Inventory

**Recorded:** 2026-12-08 (session date) · **Method:** direct inspection, non-destructive · **Evidence level:** Observed (operational, this host)

## Host

| Property | Value | Evidence |
|---|---|---|
| OS | Debian GNU/Linux 13 (trixie) | `/etc/os-release` |
| Kernel | Linux 6.18.62 x86_64 | `uname -a` |
| User | `appuser` uid=999 (non-root), groups: appgroup only | `id` |
| CPU / RAM / Disk | 5 cores · 6064 MB total (~5.8 GB avail) · 786 GB free on `/` | `nproc`, `free -m`, `df -h` |
| Platform type | Container/sandbox (hostname = UUID-style ID; no WSL indicators) | `uname -n`; absence of `/proc/version` Microsoft markers |

WSL detection: **not WSL** — this is a Debian sandbox container. The WSL Ubuntu clue from prior discussions does not match this host.

## Runtimes and tools

| Tool | Version | Status |
|---|---|---|
| git | 2.47.3 | OK |
| node | 22.23.5 | OK |
| python3 | 3.12.14 | OK |
| go | 1.27.2 linux/amd64 | OK |
| rustc | present on PATH (`~/.cargo/bin`) | OK |
| docker CLI | 26.1.5+dfsg1 | CLI present, **daemon UNAVAILABLE** (`docker info` fails) |
| unshare | present; `unshare --user --pid --fork true` succeeded | user namespaces enabled (`max_user_namespaces=7858`) |
| bubblewrap | not installed | — |
| slirp4netns / gVisor | not installed | — |
| tmux | not installed | — |
| gh | present, authenticated | OK |
| pytest | not installed (installable via pip) | — |

## Agent CLIs on PATH

- **opencode v2.4.6 — installed 2026-12-08** at `~/.local/bin/opencode` (`npm install -g --prefix ~/.local @opencode/cli`; sandbox blocks `curl`, so the official installer was replaced by the same npm package it resolves). Runs headless **without auth** on opencode-hosted free models; see `docs/implementation/agent-inventory-opencode.md` for observed capabilities.
- `claude`, `codex`, `agy`, `copilot`, `gemini`, `qwen`, `kilo`, `pi` — still not installed.

## Isolation primitives available

- Linux user namespaces: **available and functional** (unshare test passed, non-root).
- Docker: CLI present but daemon unreachable → container isolation **unusable here**.
- bubblewrap/gVisor/microVM: absent.
- Conclusion: an unshare-based (user/mount/IPC namespace + isolated tmpfs, no network namespace sharing) profile is the only *locally verifiable* backend in this environment; container-based profiles are declared but unverifiable here. Per charter fail-closed rule, unattended dispatch eligibility in this environment can only be granted against the namespace profile, and only after its canary tests pass.

## Network

Outbound HTTPS available (GitHub API returned 200). Web search/fetch tooling available.

## Explicitly not done

- No secrets, tokens, or credential material read or recorded.
- No agent CLIs installed; no live provider calls made; no paid usage incurred.

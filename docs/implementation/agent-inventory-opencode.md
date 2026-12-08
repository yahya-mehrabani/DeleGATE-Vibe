# Agent Inventory — OpenCode CLI (operationally verified)

**Recorded:** 2026-12-08 · **Evidence level: Observed** (installed and exercised on this host) · **Method:** non-destructive discovery + one trivial headless run

## Installation

- Requested method (`curl -fsSL https://opencode.ai/v2/install | bash`) could not run: sandbox blocks `curl`. Installer script fetched and inspected anyway (17.5 KB, bash; resolves `@opencode/cli-<platform>` from the npm registry).
- Equivalent canonical install performed: `npm install -g --prefix ~/.local @opencode/cli` → **opencode v2.4.6** at `~/.local/bin/opencode` (non-root, user prefix; 5 packages).

## Operational capability observations (v2.4.6, this host)

| Capability | Observed result |
|---|---|
| Version | `opencode v2.4.6` |
| Auth requirement | **None** — `opencode auth list` → "No authenticated integrations"; `opencode run` succeeded without any login |
| Default model | `build · big-pickle` (opencode-hosted free model) |
| Free model catalog | `opencode models` lists 13+ `*-free` models incl. `deepseek-v4.1-flash-free`, `mimo-v2.6-flash-free`, `nemotron-3.5-*`, `subq-savant-1.4-free` |
| Headless one-shot | `opencode run "Reply with exactly: OK"` → printed `OK`, **exit 0**, real model response (operational, not mocked) |
| Structured output | `opencode run --format json` → JSONL event stream: `step_start`, `text` (with text + time bounds), `step_finish` with `reason:"stop"`, `cost:0`, `tokens{input,output,reasoning,cache}` |
| Session identity | Every event carries `sessionID` + `messageID`; `-s <id>` / `-c` / `--session` supported; `opencode session` subcommands exist |
| Permission flags | `--auto` (auto-approve non-denied permissions) present — **policy-relevant**: default mode is not auto-approve |
| Server/ACP | `acp`, `api`, `service`, `--standalone`, `--server` subcommands/flags present (not exercised) |
| MCP/plugins | `mcp`, `plugin` subcommands present (not exercised; untrusted-by-default per charter §4.7) |
| Cost | `cost: 0` reported on the free-model run (single trivial prompt); no credentials exist to bill |

## Notes and caveats

- Free-model runs use OpenCode's hosted gateway; provider-side terms apply even without user auth. Per A-3, keep usage bounded to smoke tests until Q-4 budget guidance exists.
- The `subq-savant-1.4-free` model name confirms a "SubQ" entity exists in the OpenCode catalog (relevant to master-prompt Track C references; still not a verified decision-model service).
- Requested-vs-observed model identity: model shown at run start (`build · big-pickle`); per-model identity comparison still pending Phase 4 probes.
- Sandbox quirk recorded: outbound `curl` is blocked; `npm`/Python urllib work.

## DeleGATE integration implications

- OpenCode is now the first **operationally verified** real-agent candidate: B-1 partially closed (one of N candidates).
- Its JSONL envelope maps onto contract C-002 with a thin adapter (`step_finish` + artifact checks for adjudication); session IDs enable resume probes.
- `--auto` must never be used by DeleGATE dispatch unless policy explicitly permits it; default permission mode should be recorded in the adapter profile.

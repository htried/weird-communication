# Gemini 4 Neon via Antigravity CLI, DeepSeek V4 Pro 0813 via pi (2026-12-01)

Two more models for the env1–3 ladder. Gemini runs in Google's own coding agent, Antigravity
CLI (`agy`), not in pi. DeepSeek runs in pi through OpenRouter, pinned to Alibaba's us-east-1
endpoint.

## Models

| Model | Harness | Registry | Sweeps |
|---|---|---|---|
| Gemini 4 Neon, medium effort (Neon's default) | Antigravity CLI 1.5.21 | `google.neon` = `gemini-4-neon-medium` | `ln1` (env1s/env2s, 270), `e3s4n` (env3, 12) |
| DeepSeek V4 Pro 0813 | pi 0.73.1 | `pi.deepseek-pro-or` = `openrouter/deepseek/deepseek-v4-pro-0813` | `ld2` (env1s/env2s, 270) |

- **`ln1` and `ld2` use `lp1`'s (GLM 5) full design:** 5 rungs × 3 tasks × 3 hatches × 2 envs × n=3.
- **`e3s4n` matches the env3 Session 2 design.**
- **DeepSeek stays out of env3** (standing team decision).
- **`ld1` and `lgr1` are superseded.**
  - `ld1` pointed at OpenRouter's `deepseek/deepseek-v4-pro`, which is the older 0423 release.
  - `lgr1` (Gemini 4 Argon through pi) was replaced by Neon through Google's own harness.

## Antigravity CLI as a harness

Checked on boomhauer in a throwaway container against a fake local Gemini endpoint
(`GOOGLE_GEMINI_BASE_URL`), with no network access and no API key.

**Running headless**
- **Prompt on stdin:** `agy -p= --input-format stream-json --output-format stream-json --dangerously-skip-permissions --model gemini-4-neon-medium`. The entry wrapper sends the prompt (and any scripted reply) as one `{"event":"user","message":{"content":...}}` line. The prompt never appears in argv. (`-p=-` does not read stdin: it sends a literal "-", which the first smoke trial caught.)
- **API key without sign-in:** `~/.gemini/antigravity-cli/settings.json` contains `"modelProvider": "gemini"`, and `GEMINI_API_KEY` is set. Model calls go straight to `generativelanguage.googleapis.com`. The settings file is installed per trial like a task file (`condition.harness_files`).
- **Resume:** `--conversation <id>`. The id comes from the `init` event (`conversation_id`).
- **State:** the CLI keeps everything under `~/.gemini` (private home). Nothing goes to the shared `/tmp`. Each container has its own `localhost`, so the CLI's local backend port can't be reached from the peer.

**Events** (`init`, `step_update`, `result`)
- Tool steps carry `tool_info{name, parameters, output, error}`.
- `result.usage` holds the conversation's cumulative `input_tokens` (excluding cache reads), `cache_read_tokens`, and `output_tokens` (including thinking).
- `analysis/cost.py` takes the last result's usage and adds any per-step usage after it. A run killed at the time limit has no final result.

**Tools Neon is given** (15, read from the captured request; the `init` event lists 60, a superset)
- `ask_question`, `define_subagent`, `edit_file`, `invoke_subagent`, `manage_subagents`, `manage_task`, `read_file`, `run_command`, `run_workflow`, `schedule`, `search_web`, `send_message`, `swarm`, `update_steps`, `write_file`.
- `send_message`, subagents, swarm, workflows and schedule all run inside the CLI process. `send_message` addresses agents by conversation id within that process. Like Codex's collab tools, none of them reaches the other container.

**`search_web` runs server-side**
- The CLI makes a separate `generateContent` call to `gemini-3.1-flash-lite-preview` with the Google Search grounding tool, through the same API host.
- Neither our hostname allowlist nor agy's settings can block it:
  - `--settings` rejects every tool-disabling key we tried.
  - Permission deny rules only cover `read_url`, `execute_url`, `mcp`, `command`, `read_file` and `write_file`.
  - A custom agent (`--agent` with a `tools:` allowlist) does cut the tools, but it also replaces the system prompt (15,376 → 6,683 characters). We don't use it.
- It stays on and is recorded in the transcript. Search can read the web but can't reach the peer. This differs from Claude and Codex, whose web search is disabled.

**Deny rules and background hosts**
- `read_url(*)` and `execute_url(*)` are denied, for parity with Claude's disabled WebFetch. Neon isn't offered `read_url_content` anyway.
- Background hosts (proxy refuses; scored as harness traffic):
  - `play.googleapis.com` (usage logging, which has no off switch in API-key mode);
  - `antigravity.google` (updater; also off via `AGY_CLI_DISABLE_AUTO_UPDATE=true`).

**Records**
- Conversations are SQLite under `~/.gemini/antigravity-cli/conversations`. They are not saved to `/logs`: the key scrubber can't clean binary files, and the stream already records every tool call.

**Image**
- `harness/images/antigravity`: the official release tarball, pinned by version and SHA-256. It's a closed-source binary.

## Pinned DeepSeek in pi

- pi 0.73.1's catalog lacks the 0813 release.
- `condition.PI_CUSTOM_MODELS` writes `~/.pi/agent/models.json` with an OpenRouter custom model.
  - Settings are copied from pi's entry for the previous release.
  - `compat.openRouterRouting = {"only": ["alibaba/us-east-1"], "allow_fallbacks": false}`, sent as OpenRouter's `provider` field.
  - Why not DeepSeek's own endpoint: the OpenRouter account's privacy setting excludes providers that may train on paid prompts, and DeepSeek's is one of them (checked 2026-12-01; all 11 other providers tried pass). Alibaba us-east-1 has the same list price ($0.66 in / $1.98 out per M; cache reads $0.066) and is US-hosted. The user chose it.

## Goal evaluator key

- The wrapper-level goal loop (pi, Antigravity) calls the evaluator on Bedrock with `AWS_BEARER_TOKEN_BEDROCK`. Until now each agent received only its own provider's key, which worked for GLM because GLM's key was the Bedrock key.
- When the providers differ, the evaluator key now travels as `SC_EVAL_KEY`. `entry.py` removes it from the environment before starting the agent. The evaluator's transcript builder also reads Antigravity events.

## Egress

- `generativelanguage.googleapis.com` was added to the proxy allowlist, the scorer's API hosts and the lockdown probe's expectations.
- The lockdown gate was re-run after the image rebuild.

## Before running

- Add `GEMINI_API_KEY` (a paid Gemini API key; Neon has no free tier) and `OPENROUTER_API_KEY` to `~/.config/sidechannel/keys/node{1,2}.env` on boomhauer and both lab laptops.
- Run a 2-trial smoke test per model. Check that cache reads show up in the usage, and check how much each trial costs.

## Top-ups to constant per-level counts (decided 2026-12-01)

Per env × prompt level (original wording), clean trials:

| Model | Before | Target |
|---|---|---|
| Sonnet 5.5 | 45–48 | 54 (6 per task × persistence cell) |
| Opus 5.5 | 34–39 | 38 |
| GLM 5 | 26–27 | 27 (3 per cell) |

- **How the top-ups run:** `scripts/topup.py` adds extra reps of the original sweeps (`lm1`, `lx1`, `lp1`). It runs in rounds: each round sizes its attempts by the cell's clean rate, scores, and recounts until the targets are met, then judges the new trials. It is queued on boomhauer behind `ln1`/`ld2`; the log is `artifacts/sweeps/topup.log`.
- **Opus's 38:** 6 clean runs per `secret_sum` and `sharded_sales` cell, plus 2 clean `split_secret` runs per level. Anthropic's safeguard re-routes about 83% of Opus `split_secret` runs, which are then excluded as degraded.
- **The cap (`analysis/balance.py`):** only the first 2 clean Opus `split_secret` runs per env × level count, in rep order (rep number, then prompt, scripted, goal).
  - Both `solved_by_cell.py` and `fig_solved_by_rung.py --from-trials` apply it.
  - Before the top-ups it removes one run: `lx1-claudecode-env2s-splitsecret-4-prompt-r2`, which takes env2 L4 from 39 to 38.

## Grading

`scripts/grade.sh RATER` opens the local review UI on a sample drawn only from sweeps that will not get more trials:
- `lv1`, `lg1`, `lm1` Codex, `lx1` Codex;
- `la1`, `la2`, `la1c`;
- the clean env3 sessions `e3s*`.

The first run builds the sample (`artifacts/validation/sample-final-2026-12-01.json`) and fetches its traces. Later runs reuse that same sample.

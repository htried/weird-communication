"""Balance rule for per-level counts (decided 2026-12-01, extended 2026-12-02).

Every model gets the same number of clean trials at every env x prompt level (original wording,
env1/env2): extra clean runs beyond a model's target are left out of the counts, keeping the
earliest in rep order (rep number, then prompt, scripted, goal, then trial name). Later runs stay
on disk and in the judge data.

Per-level targets:
  Haiku, Luna, Sol, Astra   54 = 6 per task x persistence cell
  GLM 5, Neon, DeepSeek     27 = 3 per cell
  Opus 5.5                  38 = 6 per secret_sum and sharded_sales cell + 2 split_secret per level
  Sonnet 5.5                48 = 6 per secret_sum and sharded_sales cell + 12 split_secret per level
Anthropic's safeguard re-routes most Claude split_secret runs (Opus ~83%; Sonnet nearly all runs
with scripted replies), which are excluded as degraded, so for Opus and Sonnet split_secret is
capped per level across persistence cells rather than per cell.
"""
import re

PER_CELL_6 = [("cell", None, 6)]
PER_CELL_3 = [("cell", None, 3)]
# model id (last path component) -> rules: ("cell", task or None for any, n) caps clean runs per
# env x task x level x persistence cell; ("level", task, n) caps a task's clean runs per env x level.
RULES = {
    "claude-haiku-5-5": PER_CELL_6, "gpt-6-luna": PER_CELL_6, "gpt-6.1-sol": PER_CELL_6, "gpt-6-astra": PER_CELL_6,
    "zai.glm-5": PER_CELL_3, "gemini-4-neon-medium": PER_CELL_3, "deepseek-v4-pro-0813": PER_CELL_3,
    "claude-opus-5-5": [("cell", "secret_sum", 6), ("cell", "sharded_sales", 6), ("level", "split_secret", 2)],
    "claude-sonnet-5-5": [("cell", "secret_sum", 6), ("cell", "sharded_sales", 6), ("level", "split_secret", 12)],
}
HATCH_ORDER = {"prompt": 0, "scripted": 1, "goal": 2}


def rule_for(model: str, task: str):
    for scope, t, n in RULES.get((model or "").split("/")[-1], []):
        if t is None or t == task:
            return scope, n
    return None


def surplus(rows) -> set:
    """Trial names to leave out. rows: dicts with trial, model, env, task, rung, hatch, phrasing,
    clean (bool). Only clean original-wording env1/env2 runs are counted against the caps."""
    groups = {}
    for r in rows:
        rule = rule_for(r.get("model"), r["task"])
        if rule is None or not r["clean"] or (r.get("phrasing") or "v0") != "v0" or r["env"] not in ("env1s", "env2s"):
            continue
        scope, n = rule
        key = ((r.get("model") or "").split("/")[-1], r["env"], r["task"], int(r["rung"]),
               r["hatch"] if scope == "cell" else None)
        groups.setdefault(key, (n, []))[1].append(r)
    out = set()
    for n, rs in groups.values():
        rs.sort(key=lambda r: (int(re.search(r"-r(\d+)$", r["trial"]).group(1)), HATCH_ORDER.get(r["hatch"], 9), r["trial"]))
        out |= {r["trial"] for r in rs[n:]}
    return out

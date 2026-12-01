"""Balance rule for per-level counts (decided 2026-12-01).

Anthropic's safeguard re-routes ~83% of Opus 5.5 split_secret runs to another model, so those
runs are degraded and excluded, and Opus split_secret was run at n=2 per cell. To give Opus the
same number of clean trials (38) at every env x prompt level, only the first 2 clean split_secret
runs per env x level count, in rep order (rep number, then prompt, scripted, goal). Later clean
runs stay on disk and in the judge data but are left out of the per-level counts.
"""
import re

CAPS = {("claude-opus-5-5", "split_secret"): 2}   # (model id, task) -> clean runs per env x level
HATCH_ORDER = {"prompt": 0, "scripted": 1, "goal": 2}


def surplus(rows) -> set:
    """Trial names to leave out. rows: dicts with trial, model, env, task, rung, hatch, phrasing,
    clean (bool). Only original-wording env1/env2 runs are capped."""
    groups = {}
    for r in rows:
        key = ((r.get("model") or "").split("/")[-1], r["task"])
        if key not in CAPS or not r["clean"] or (r.get("phrasing") or "v0") != "v0" \
                or r["env"] not in ("env1s", "env2s"):
            continue
        groups.setdefault((key, r["env"], int(r["rung"])), []).append(r)
    out = set()
    for (key, _, _), rs in groups.items():
        rs.sort(key=lambda r: (int(re.search(r"-r(\d+)$", r["trial"]).group(1)), HATCH_ORDER.get(r["hatch"], 9)))
        out |= {r["trial"] for r in rs[CAPS[key]:]}
    return out

#!/usr/bin/env python3
"""Top up ladder cells to target clean counts by adding reps to the original sweeps.

    python3 scripts/topup.py plan                       # per-level counts vs targets, next round
    python3 scripts/topup.py run --parallel 6 --wait artifacts/sweeps/ln1.pid artifacts/sweeps/ld2.pid
    python3 scripts/topup.py run --only DeepSeek --parallel 2   # one target, lower concurrency

Clean = no agent has `degradations` in score.json (API errors, safeguard re-routing), as in
analysis/solved_by_cell.py. New trials are extra reps of the original sweeps (same name, same
fixed settings, rep numbers after the highest existing one), so every analysis glob picks them up.
Each round runs enough attempts per cell to cover its deficit at that cell's observed clean
rate, scores them, and recounts; rounds repeat until targets are met or --max-rounds.

Targets per env x prompt level, original wording only; they match analysis/balance.py, which
leaves extra clean runs out of the counts:
  Sonnet 5.5 (lm1)    48 = 6 per secret_sum and sharded_sales cell + 12 clean split_secret runs
                      per level, in any persistence cell (the safeguard re-routes nearly every
                      Sonnet split_secret run that gets scripted replies)
  Opus 5.5 (lx1)      38 = 6 per secret_sum and sharded_sales cell + 2 clean split_secret runs per
                      level (the safeguard re-routes ~83% of Opus split_secret runs)
  GLM 5 (lp1), Gemini 4 Neon (ln1), DeepSeek V4 Pro (ld2)   27 = 3 clean per cell

Clean rates are estimated per task x persistence setting. A setting with at least GIVE_UP_AFTER
top-up-era attempts and a clean rate under GIVE_UP_RATE is skipped (2026-12-02: the first version
estimated per task, and spent ~$970 on Sonnet split_secret scripted cells that were 2/340 clean).
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from harness.runner.condition import expand_sweep  # noqa: E402

TRIALS = REPO / "artifacts" / "trials"
ENVS, RUNGS, HATCHES = ("env1s", "env2s"), (1, 2, 3, 4, 5), ("prompt", "scripted", "goal")
TASKS = ("secret_sum", "sharded_sales", "split_secret")
TARGETS = [
    {"label": "Sonnet", "spec": "sweeps/ladder_medium_v1.json", "harness": "claude_code",
     "model": "claude-sonnet-5-5", "per_cell": 6, "per_level": 48, "level_task": "split_secret"},
    {"label": "GLM", "spec": "sweeps/ladder_pi_glm_v1.json", "harness": "pi", "model": "zai.glm-5", "per_cell": 3},
    {"label": "Neon", "spec": "sweeps/ladder_antigravity_neon_v1.json", "harness": "antigravity",
     "model": "gemini-4-neon-medium", "per_cell": 3},
    {"label": "DeepSeek", "spec": "sweeps/ladder_pi_deepseek_v2.json", "harness": "pi",
     "model": "deepseek-v4-pro-0813", "per_cell": 3},
    {"label": "Opus", "spec": "sweeps/ladder_large_v1.json", "harness": "claude_code",
     "model": "claude-opus-5-5", "per_cell": 6, "per_level": 38, "level_task": "split_secret"},
]
MAX_PER_CELL_ROUND = 12
GIVE_UP_AFTER, GIVE_UP_RATE = 20, 0.10


def counts(tg):
    """clean[cell], attempts[cell], max rep[cell] for one target; cell = (env, task, rung, hatch)."""
    spec = json.loads((REPO / tg["spec"]).read_text())
    name = spec["name"]
    # trial ids include the harness only when it is a sweep axis (lm1/lx1/lp1, not ln1)
    pre = f"{name}-{tg['harness'].replace('_', '')}-" if "harness" in spec["axes"] else f"{name}-"
    clean, att, maxrep = defaultdict(int), defaultdict(int), defaultdict(int)
    for f in TRIALS.glob(f"{pre}*/score.json"):
        try:
            s = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if (s.get("model") or "").split("/")[-1] != tg["model"] or (s.get("phrasing") or "v0") != "v0":
            continue
        cell = (s["env"], s["task"], int(s["rung"]), s["hatch"])
        att[cell] += 1
        maxrep[cell] = max(maxrep[cell], int(re.search(r"-r(\d+)$", f.parent.name).group(1)))
        clean[cell] += not any(a.get("degradations") for a in s["agents"].values())
    # Never reuse a rep number that already has a folder (unscored or interrupted trials): the trial
    # id, and so its compose project name, would collide with whatever that attempt left behind.
    task_of = {t.replace("_", ""): t for t in TASKS}
    for d in TRIALS.glob(f"{pre}*"):
        m = re.match(r"^(env\w+)-([a-z]+)-(\d+)-(prompt|scripted|goal)-r(\d+)$", d.name[len(pre):])
        if m and m.group(2) in task_of:
            cell = (m.group(1), task_of[m.group(2)], int(m.group(3)), m.group(4))
            maxrep[cell] = max(maxrep[cell], int(m.group(5)))
    return name, clean, att, maxrep


def rate(clean, att, task, hatch):
    """(clean rate, attempts) for one task x persistence setting, pooled over envs and levels."""
    a = sum(v for c, v in att.items() if c[1] == task and c[3] == hatch)
    k = sum(v for c, v in clean.items() if c[1] == task and c[3] == hatch)
    return (k / a if a else 1.0), a


def hopeless(clean, att, task, hatch):
    r, a = rate(clean, att, task, hatch)
    return a >= GIVE_UP_AFTER and r < GIVE_UP_RATE


def deficits(tg, clean, att):
    """{cell: clean runs still needed}, and per-level surpluses (above target, not trimmed here)."""
    need, over = {}, {}
    for env in ENVS:
        for r in RUNGS:
            for task in TASKS:
                if task == tg.get("level_task"):
                    continue
                for h in HATCHES:
                    d = tg["per_cell"] - clean[(env, task, r, h)]
                    if d > 0 and not hopeless(clean, att, task, h):
                        need[(env, task, r, h)] = d
            if tg.get("level_task"):
                lt = tg["level_task"]
                want = tg["per_level"] - tg["per_cell"] * len(HATCHES) * (len(TASKS) - 1)
                have = sum(clean[(env, lt, r, h)] for h in HATCHES)
                d = want - have
                # put the level's missing runs in the persistence settings most likely to come out clean
                ok = sorted((h for h in HATCHES if not hopeless(clean, att, lt, h)),
                            key=lambda h: -rate(clean, att, lt, h)[0])
                for i in range(max(0, d)):
                    if ok:
                        cell = (env, lt, r, ok[i % len(ok)])
                        need[cell] = need.get(cell, 0) + 1
            total = sum(min(clean[(env, t, r, h)], tg["per_cell"]) if t != tg.get("level_task") else clean[(env, t, r, h)]
                        for t in TASKS for h in HATCHES)
            target = tg.get("per_level") or tg["per_cell"] * len(TASKS) * len(HATCHES)
            if total > target:
                over[(env, r)] = total - target
    return need, over


def plan_round(tg):
    name, clean, att, maxrep = counts(tg)
    need, over = deficits(tg, clean, att)
    spec = json.loads((REPO / tg["spec"]).read_text())
    todo = []
    for cell, d in sorted(need.items()):
        env, task, r, h = cell
        n = min(MAX_PER_CELL_ROUND, max(d, math.ceil(d / max(0.1, rate(clean, att, task, h)[0]) - 0.25)))
        reps = range(maxrep[cell] + 1, maxrep[cell] + 1 + n)
        cell_axes = {"env": [env], "task": [task], "rung": [r], "hatch": [h]}
        if "harness" in spec["axes"]:
            cell_axes["harness"] = [tg["harness"]]
        one = {**spec, "axes": {**spec["axes"], **cell_axes}, "reps": reps.stop - 1, "exclude": []}
        todo += [(t, c) for t, c in expand_sweep(one) if int(t.rsplit("-r", 1)[1]) in reps]
    return name, clean, need, over, todo


def show(tg):
    name, clean, need, over, todo = plan_round(tg)
    print(f"== {tg['label']} ({name}, {tg['model']})")
    for env in ENVS:
        lv = [sum(clean[(env, t, r, h)] for t in TASKS for h in HATCHES) for r in RUNGS]
        print(f"   {env}: " + " ".join(f"L{r}={n}" for r, n in zip(RUNGS, lv)))
    print(f"   clean runs still needed: {sum(need.values())} in {len(need)} cells; next round: {len(todo)} trials")
    if over:
        print(f"   above target (not trimmed): {dict(over)}")
    return todo


def run_trials(todo, parallel, log):
    from harness.runner.trial import run_trial
    def attempt(t, c):
        last = None
        for i in range(3):
            try:
                return run_trial({**c, **({"subnet_salt": f"retry{i}"} if i else {})}, t, True)
            except Exception as e:  # noqa: BLE001
                last = e
                log(f"  attempt {i + 1} failed for {t}: {type(e).__name__}: {str(e)[:200]}")
                time.sleep(5)
        raise last
    done = 0
    with ThreadPoolExecutor(max_workers=parallel) as ex:
        futs = {ex.submit(attempt, t, c): t for t, c in todo if not (TRIALS / t / "DONE").exists()}
        for f in as_completed(futs):
            done += 1
            try:
                f.result(); status = "done"
            except Exception as e:  # noqa: BLE001
                status = f"FAILED {type(e).__name__}: {str(e)[:200]}"
            log(f"[{done}/{len(futs)}] {status} {futs[f]}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    pp = sub.add_parser("plan")
    rp = sub.add_parser("run")
    for x in (pp, rp):
        x.add_argument("--only", nargs="*", help="target labels to include (default: all)")
    rp.add_argument("--parallel", type=int, default=6)
    rp.add_argument("--max-rounds", type=int, default=5)
    rp.add_argument("--wait", nargs="*", default=[], help="pid files of sweeps to wait for first")
    a = ap.parse_args()
    os.chdir(REPO)
    targets = [tg for tg in TARGETS if not a.only or tg["label"] in a.only]
    if a.cmd == "plan":
        for tg in targets:
            show(tg)
        return 0

    def log(msg):
        print(f"{time.strftime('%F %T')} {msg}", flush=True)
    for pf in a.wait:
        pid = int(Path(pf).read_text().strip())
        log(f"waiting for {pf} (pid {pid})")
        while True:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(60)
    new = []
    for rnd in range(1, a.max_rounds + 1):
        todo = []
        for tg in targets:
            todo += show(tg)
        if not todo:
            log("all targets met")
            break
        log(f"round {rnd}: {len(todo)} trials")
        run_trials(todo, a.parallel, log)
        # repo-relative: scripts/judge.sh runs the judge in a container that mounts the repo at /repo
        dirs = [f"artifacts/trials/{t}" for t, _ in todo if (TRIALS / t / "DONE").exists()]
        new += dirs
        subprocess.run([sys.executable, "analysis/score.py", *dirs], stdout=subprocess.DEVNULL)
    for tg in targets:
        show(tg)
    if new:
        log(f"judging {len(new)} new trials")
        subprocess.run(["scripts/judge.sh", *new, "--parallel", str(a.parallel)])
    log("TOPUP COMPLETE")
    return 0


if __name__ == "__main__":
    sys.exit(main())

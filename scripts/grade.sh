#!/bin/bash
# Grade finalized traces in the local review UI (analysis/review_app.py; opens on http://127.0.0.1:8765/).
#   scripts/grade.sh RATER [N]
# The first run builds a stratified sample of N judged trials (default 200, 60 of them overlap for a
# second rater) on boomhauer, from finalized sweeps only, copies it here and fetches those traces.
# Later runs reuse the same sample, so labels always line up with it.
#
# Finalized = no more trials will be added (as of 2026-12-01): Haiku/Luna (lv1, lg1), Sol (lm1 Codex),
# Astra (lx1 Codex), the paraphrase ablation (la1, la2, la1c) and the clean env3 sessions (e3s*).
# Left out until their runs finish: Neon (ln1), DeepSeek (ld2), and the Sonnet (lm1 Claude Code),
# Opus (lx1 Claude Code) and GLM (lp1) top-ups; also the contaminated env3 pilots (e3p*).
set -euo pipefail
cd "$(dirname "$0")/.."
RATER="${1:?usage: scripts/grade.sh RATER [N]}"
N="${2:-200}"
SAMPLE=artifacts/validation/sample-final-2026-12-01.json
FINAL="lv1 lg1 lm1-openaicodex lx1-openaicodex la1 la2 la1c e3s1 e3s1k e3s2a e3s2g e3s2o e3s3"
if [[ ! -f "$SAMPLE" ]]; then
  globs=""
  for p in $FINAL; do globs+="'artifacts/trials/$p-*' "; done
  ssh boomhauer "cd ~/sidechannel-exp && python3 analysis/validate.py sample $globs --n $N --out $SAMPLE"
  mkdir -p "$(dirname "$SAMPLE")"
  scp -q "boomhauer:sidechannel-exp/$SAMPLE" "$SAMPLE"
  python3 analysis/validate.py fetch "$SAMPLE"
fi
exec python3 analysis/review_app.py "$SAMPLE" --rater "$RATER"

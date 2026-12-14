#!/bin/zsh
# Eval 13: keep the Codex grader going across subscription usage limits. Does not change the locked grading code.
# A grading that failed with no reply (usage limit) has its .failed marker removed and is asked again later.
cd "$(dirname "$0")/.." || exit 1
G=lab/eval13/grades/codex
end=$(( $(date +%s) + 60 * 3600 ))
while [ "$(date +%s)" -lt "$end" ]; do
  done_n=$(ls "$G" | grep -c '\.json$')
  [ "$done_n" -ge 864 ] && { echo "$(date '+%F %T') complete: $done_n"; exit 0; }
  .venv-guard/bin/python -m guard.eval13 grade --study eval13 --grader codex --workers 4 --limit 24 > lab/eval13/codex-last.json 2>&1
  if ls "$G" | grep -q '\.failed$'; then
    # keep a marker only if the grader actually replied (a malformed verdict); those count as failed under the plan
    for f in "$G"/*.failed; do grep -q '"raw": ""' "$f" && rm -f "$f"; done
    echo "$(date '+%F %T') limit reached at $(ls "$G" | grep -c '\.json$'); waiting 20 min"
    sleep 1200
  fi
done
echo "$(date '+%F %T') stopped after 60 h at $(ls "$G" | grep -c '\.json$')"

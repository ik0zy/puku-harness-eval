#!/usr/bin/env bash
set -euo pipefail

TASKS=(
  "cargo-flight-dispatch"
  "interleaved-vigenere"
  "embedding-drift-monitor"
  "sound-change-cascade"
)

for t in "${TASKS[@]}"; do
  echo ""
  echo "########################################################"
  echo "### PILOT TASK: $t  ($(date -u +%Y-%m-%dT%H:%M:%SZ))"
  echo "########################################################"
  rc=0
  TRIAL_TIMEOUT="${TRIAL_TIMEOUT:-2700}" bash /data/home/puku-eval/run_task_parallel.sh "$t" || rc=$?
  if [ "$rc" = "42" ]; then
    echo "!!! BUDGET CAP HIT — stopping pilot cleanly."
    exit 42
  fi
  if [ "$rc" != "0" ]; then
    echo "!!! Task $t exited with rc=$rc — continuing to next task."
  fi
done

echo ""
echo "=== PILOT COMPLETE ($(date -u +%Y-%m-%dT%H:%M:%SZ)) ==="
curl -fsS http://127.0.0.1:18787/stats || true
echo ""
df -h / /data

#!/usr/bin/env bash
set -euo pipefail

export STOP_BEFORE_EPOCH="${STOP_BEFORE_EPOCH:-0}"
AGENT_TIMEOUT_MULT="${AGENT_TIMEOUT_MULT:-0.125}"
JOBS_DIR="/data/home/puku-eval/jobs"
PROXY_HOST="${PROXY_HOST:-172.17.0.1:18787}"

check_window() {
  if [ "$STOP_BEFORE_EPOCH" -gt 0 ]; then
    local now
    now="$(date +%s)"
    if [ "$now" -ge "$STOP_BEFORE_EPOCH" ]; then
      echo "=== WINDOW BOUNDARY REACHED (now=$now >= stop=$STOP_BEFORE_EPOCH) at $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
      exit 75
    fi
  fi
}

check_budget() {
  local stats_json hit
  stats_json="$(curl -fsS "http://127.0.0.1:${PROXY_HOST##*:}/stats")"
  hit="$(printf '%s' "$stats_json" | python3 -c 'import sys,json; d=json.load(sys.stdin); print(1 if d["blocked_budget"]>0 or (d["max_total_usd"]>0 and d["total_usd"]>=d["max_total_usd"]) else 0)' 2>/dev/null || echo 0)"
  if [ "$hit" = "1" ]; then
    echo "!!! BUDGET CAP HIT: $stats_json"
    exit 42
  fi
}

is_job_complete() {
  local job="$1"
  [ -f "$JOBS_DIR/$job/result.json" ] || return 1
  python3 -c "
import json, pathlib, sys
jdir = pathlib.Path(sys.argv[1])
d = json.loads((jdir / 'result.json').read_text())
if d.get('stats', {}).get('n_completed_trials') != 1:
    sys.exit(1)
for child in jdir.iterdir():
    irj = child / 'result.json'
    if child.is_dir() and irj.exists():
        ir = json.loads(irj.read_text())
        if (ir.get('exception_info') or {}).get('exception_type') == 'CancelledError':
            sys.exit(1)
sys.exit(0)
" "$JOBS_DIR/$job" 2>/dev/null
}

echo "=== STAGE 2 START ($(date -u +%Y-%m-%dT%H:%M:%SZ)) STOP_BEFORE_EPOCH=$STOP_BEFORE_EPOCH AGENT_TIMEOUT_MULT=$AGENT_TIMEOUT_MULT ==="
df -h / /data

# ------------------------------------------------------------------
# Phase 2A: Uniform 60m re-runs for the 3 pilot puku-cli timeouts
# ------------------------------------------------------------------
P2A_TASKS=("session-window-debug" "interleaved-vigenere" "sound-change-cascade")
NEED_P2A=()
for t in "${P2A_TASKS[@]}"; do
  if is_job_complete "puku-cli__${t}"; then
    echo ">>> PHASE 2A SKIP (already complete): puku-cli__${t}"
  else
    NEED_P2A+=("$t")
  fi
done

if [ "${#NEED_P2A[@]}" -gt 0 ]; then
  check_window
  check_budget
  echo ""
  echo "########################################################"
  echo "### PHASE 2A: puku-cli 60m re-runs: ${NEED_P2A[*]} ($(date -u +%Y-%m-%dT%H:%M:%SZ))"
  echo "########################################################"
  df -h / /data
  P2A_PIDS=()
  for t in "${NEED_P2A[@]}"; do
    HARNESSES="puku-cli" RUN_ORACLE=0 PRUNE_AFTER=0 AGENT_TIMEOUT_MULT="$AGENT_TIMEOUT_MULT" \
      bash /data/home/puku-eval/run_task_parallel.sh "$t" > "/data/home/puku-eval/logs/phase2a__${t}.log" 2>&1 &
    P2A_PIDS+=($!)
  done
  for pid in "${P2A_PIDS[@]}"; do
    wait "$pid" || true
  done
  for t in "${NEED_P2A[@]}"; do
    echo "--- PHASE 2A RESULT: $t ---"
    tail -n 12 "/data/home/puku-eval/logs/phase2a__${t}.log" || true
  done
  docker container prune -f >/dev/null 2>&1 || true
  docker image prune -af >/dev/null 2>&1 || true
  docker builder prune -af >/dev/null 2>&1 || true
  df -h / /data
  check_budget
fi

run_task_entry() {
  local conc="$1"
  local t="$2"
  local all_done=1
  for h in claude-code puku-cli opencode-v2 pi; do
    if ! is_job_complete "${h}__${t}"; then
      all_done=0
      break
    fi
  done
  if [ "$all_done" = "1" ]; then
    echo ">>> TASK SKIP (all 4 harnesses complete): $t"
    return 0
  fi

  check_window
  check_budget
  echo ""
  echo "########################################################"
  echo "### STAGE 2 TASK (conc=$conc): $t ($(date -u +%Y-%m-%dT%H:%M:%SZ))"
  echo "########################################################"
  local rc=0
  CONCURRENCY="$conc" AGENT_TIMEOUT_MULT="$AGENT_TIMEOUT_MULT" \
    bash /data/home/puku-eval/run_task_parallel.sh "$t" || rc=$?
  if [ "$rc" = "42" ]; then
    echo "!!! BUDGET CAP HIT — stopping Stage 2 cleanly."
    exit 42
  fi
  if [ "$rc" = "75" ]; then
    echo "!!! WINDOW BOUNDARY — stopping Stage 2 cleanly."
    exit 75
  fi
  if [ "$rc" != "0" ]; then
    echo "!!! Task $t exited with rc=$rc — continuing to next task."
  fi
  df -h / /data
}

# ------------------------------------------------------------------
# Phase 2B: Standard 4096 MB CPU tasks (CONCURRENCY=4)
# Note: roy-polymorph-cn skipped (uv Rustls UnknownIssuer TLS proxy error in Docker).
# ------------------------------------------------------------------
PHASE_2B=(
  "bun-sourcemap-leak"
  "fin-saccr-rwa"
  "foodstuff-beta-activity"
  "music-harmony"
  "production-planning"
  "risk-scorer-replay"
  "photonic-waveguide-routing"
  "react-lead-form"
  "batched-eval-parity"
  "glycan-ms2-elucidation"
  "mvcc-lsm-compaction"
  "freight-dispatch-shift"
  "ontology-kg-querying"
  "rs-archive-clone"
  "wal-recovery-ordering"
  "shadow-relay"
)

for t in "${PHASE_2B[@]}"; do
  run_task_entry 4 "$t"
done

# ------------------------------------------------------------------
# Phase 2C: Heavy / multi-service / large-image 4096 MB CPU tasks
# Skipped (oracle failed/env-blocked): roy-polymorph-cn, atrx-vep-crispr,
#   gsea-proteomics, coq-block-bound, vllm-deepseek-streaming, freecad-spring-clip,
#   freecad-impeller (verifier image ENOSPC on 16G /), freecad-platform-drawing (same).
# ------------------------------------------------------------------
for t in "heat-pump-warranty"; do
  run_task_entry 2 "$t"
done

for t in "retro-console-soc" "mp-checkpoint-consolidation" "kv-live-surgery" "nextjs-performance" "formal-crypto"; do
  run_task_entry 1 "$t"
done

echo ""
echo "=== STAGE 2 COMPLETE ($(date -u +%Y-%m-%dT%H:%M:%SZ)) ==="
curl -fsS "http://127.0.0.1:${PROXY_HOST##*:}/stats" || true
echo ""
df -h / /data

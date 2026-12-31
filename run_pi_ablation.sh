#!/usr/bin/env bash
set -euo pipefail

export STOP_BEFORE_EPOCH="${STOP_BEFORE_EPOCH:-0}"
AGENT_TIMEOUT_MULT="${AGENT_TIMEOUT_MULT:-0.125}"
PROXY_HOST="${PROXY_HOST:-172.17.0.1:18787}"
TB_ROOT="/data/home/puku-eval/terminal-bench-4.1/tasks"
JOBS_DIR="/data/home/puku-eval/jobs_pi_ablation"
LOGS_DIR="/data/home/puku-eval/logs_pi_ablation"
MAX_OUT_TOKENS="${MAX_OUT_TOKENS:-32000}"
PI_VERSION="${PI_VERSION:-1.11.0}"

mkdir -p "$JOBS_DIR" "$LOGS_DIR"
export PYTHONPATH="/data/home/puku-eval${PYTHONPATH:+:$PYTHONPATH}"

DEFAULT_TASKS=(
  # 1. 14 Harmony-loop tasks first
  "sound-change-cascade"
  "risk-scorer-replay"
  "mp-checkpoint-consolidation"
  "rs-archive-clone"
  "batched-eval-parity"
  "photonic-waveguide-routing"
  "fin-saccr-rwa"
  "kv-live-surgery"
  "interleaved-vigenere"
  "retro-console-soc"
  "freight-dispatch-shift"
  "heat-pump-warranty"
  "shadow-relay"
  "production-planning"
  # 2. 4 non-Harmony 16384-max_tokens-hit tasks
  "foodstuff-beta-activity"
  "music-harmony"
  "ontology-kg-querying"
  "session-window-debug"
  # 3. Remaining 7 valid tasks
  "embedding-drift-monitor"
  "mvcc-lsm-compaction"
  "react-lead-form"
  "bun-sourcemap-leak"
  "cargo-flight-dispatch"
  "glycan-ms2-elucidation"
  "wal-recovery-ordering"
)

if [ "$#" -gt 0 ]; then
  TASKS=("$@")
else
  TASKS=("${DEFAULT_TASKS[@]}")
fi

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

prune_docker() {
  docker container prune -f >/dev/null 2>&1 || true
  docker image prune -af >/dev/null 2>&1 || true
  docker builder prune -af >/dev/null 2>&1 || true
}

echo "=== PI ABLATION START ($(date -u +%Y-%m-%dT%H:%M:%SZ)) model_api=openai-completions max_output_tokens=$MAX_OUT_TOKENS pi_version=$PI_VERSION STOP_BEFORE_EPOCH=$STOP_BEFORE_EPOCH tasks=${#TASKS[@]} ==="
df -h / /data
HOST_CPUS="$(nproc)"

for TASK in "${TASKS[@]}"; do
  JOB="pi-openai32k__${TASK}"
  if is_job_complete "$JOB"; then
    echo ">>> SKIP (already complete): $JOB"
    continue
  fi

  check_window
  check_budget

  TASK_TOML="$TB_ROOT/$TASK/task.toml"
  read -r TASK_CPUS AGENT_TO VER_TO < <(python3 -c "
import tomllib, sys
d = tomllib.loads(open(sys.argv[1]).read())
env = d.get('environment', {})
cpus = env.get('cpus', 1) or 1
agent_to = float(d.get('agent', {}).get('timeout_sec') or 28800.0)
ver_to = float(d.get('verifier', {}).get('timeout_sec') or 600.0)
print(f'{cpus} {int(agent_to)} {int(ver_to)}')
" "$TASK_TOML")

  CPU_OVERRIDE_ARGS=()
  if python3 -c "import sys; sys.exit(0 if float(sys.argv[1]) > float(sys.argv[2]) else 1)" "$TASK_CPUS" "$HOST_CPUS"; then
    CPU_OVERRIDE_ARGS=(--override-cpus "$HOST_CPUS")
    echo ">>> CPU CLAMP: $TASK requests cpus=$TASK_CPUS > host=$HOST_CPUS -> --override-cpus $HOST_CPUS"
  fi

  EFF_AGENT_TO="$(python3 -c "print(int(round(float('$AGENT_TO') * float('$AGENT_TIMEOUT_MULT'))))")"
  HARNESS_OUTER_TO="$(python3 -c "print(max(5400, int('$EFF_AGENT_TO') + int('$VER_TO') + 1200))")"
  BASE_URL="http://${PROXY_HOST}/run/${JOB}/v1"
  LOGF="$LOGS_DIR/${JOB}.log"

  rm -rf "$JOBS_DIR/$JOB"
  echo ""
  echo ">>> LAUNCH: $JOB (cpus=$TASK_CPUS host=$HOST_CPUS eff_agent_to=${EFF_AGENT_TO}s outer_to=${HARNESS_OUTER_TO}s $(date -u +%Y-%m-%dT%H:%M:%SZ))"
  echo ">>> LAUNCH: $JOB ($(date -u +%H:%M:%SZ))" > "$LOGF"

  rc=0
  timeout "$HARNESS_OUTER_TO" harbor run \
    --path "$TB_ROOT/$TASK" \
    --agent pi_fixed:PiFixed \
    --model openai/deepseek-v4p1-flash-1214 \
    --effort max \
    --agent-timeout-multiplier "$AGENT_TIMEOUT_MULT" \
    "${CPU_OVERRIDE_ARGS[@]}" \
    --ak "version=${PI_VERSION}" \
    --ak "base_url=${BASE_URL}" \
    --ak "model_api=openai-completions" \
    --ak "max_output_tokens=${MAX_OUT_TOKENS}" \
    --ae "OPENAI_API_KEY=dummy-local-proxy" \
    --n-concurrent 1 \
    --delete \
    --jobs-dir "$JOBS_DIR" \
    --job-name "$JOB" >> "$LOGF" 2>&1 || rc=$?

  echo ">>> EXIT $rc: $JOB ($(date -u +%H:%M:%SZ))" >> "$LOGF"
  if [ -f "$JOBS_DIR/$JOB/result.json" ]; then
    python3 -c "
import json, pathlib
jdir = pathlib.Path('$JOBS_DIR/$JOB')
d = json.loads((jdir / 'result.json').read_text())
ev = next(iter((d.get('stats') or {}).get('evals', {}).values()), {})
m = (ev.get('metrics') or [{}])[0].get('mean')
exc = None
for c in jdir.iterdir():
    irj = c / 'result.json'
    if c.is_dir() and irj.exists():
        ir = json.loads(irj.read_text())
        exc = (ir.get('exception_info') or {}).get('exception_type')
print(f'>>> RESULT: $JOB rc=$rc reward={m} errors={ev.get(\"n_errors\")} completed={d.get(\"stats\",{}).get(\"n_completed_trials\")} exc={exc}')
" 2>/dev/null || echo ">>> RESULT: $JOB rc=$rc (parse err)"
  else
    echo ">>> RESULT: $JOB rc=$rc NO result.json"
  fi

  prune_docker
  curl -fsS "http://127.0.0.1:${PROXY_HOST##*:}/stats" | python3 -c "import sys,json; d=json.load(sys.stdin); print('>>> PROXY:', {k:d[k] for k in ('total_usd','max_total_usd','remaining_usd','total_requests','error_requests','blocked_budget')})" || true
  df -h / /data
  check_budget
done

echo ""
echo "=== PI ABLATION COMPLETE ($(date -u +%Y-%m-%dT%H:%M:%SZ)) ==="
curl -fsS "http://127.0.0.1:${PROXY_HOST##*:}/stats" || true
echo ""

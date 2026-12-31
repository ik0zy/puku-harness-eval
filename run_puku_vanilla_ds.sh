#!/usr/bin/env bash
set -euo pipefail

# Variant B: Out-of-the-box vanilla Puku CLI (v1.8.71) benchmark on DeepSeek V4.1 Flash.
# Zero binary changes AND zero proxy overrides on `effort` or `max_tokens`.
# Attempts to request max effort, 1M context, and 384k output via official CLI/env flags,
# leaving `tool_use_summaries` ON as shipped. Only model routing (to deepseek-v4p1-flash-1214),
# sticky session headers, `drop_block`, and non-403 retries happen at arena_proxy.py.
#
# Launch arena_proxy.py WITHOUT --min-max-tokens and WITHOUT --force-effort!

PROXY_HOST="${PROXY_HOST:-172.17.0.1:18787}"
TB_ROOT="/data/home/puku-eval/terminal-bench-4.1/tasks"
PUKU_TGZ="/data/home/puku-eval/puku-cli_1.8.71_linux_amd64.tar.gz"
AGENT_TIMEOUT_MULT="${AGENT_TIMEOUT_MULT:-0.125}"
CONCURRENCY="${CONCURRENCY:-1}"
STOP_BEFORE_EPOCH="${STOP_BEFORE_EPOCH:-0}"
PRUNE_AFTER="${PRUNE_AFTER:-1}"
JOBS_DIR="${JOBS_DIR:-/data/home/puku-eval/jobs_puku_vanilla_ds}"
LOGS_DIR="${LOGS_DIR:-/data/home/puku-eval/logs_puku_vanilla_ds}"

DEFAULT_TASKS=(
  "freight-dispatch-shift"
  "photonic-waveguide-routing"
  "retro-console-soc"
  "music-harmony"
  "rs-archive-clone"
  "batched-eval-parity"
  "bun-sourcemap-leak"
  "cargo-flight-dispatch"
  "embedding-drift-monitor"
  "fin-saccr-rwa"
  "foodstuff-beta-activity"
  "glycan-ms2-elucidation"
  "heat-pump-warranty"
  "interleaved-vigenere"
  "kv-live-surgery"
  "mp-checkpoint-consolidation"
  "mvcc-lsm-compaction"
  "ontology-kg-querying"
  "production-planning"
  "react-lead-form"
  "risk-scorer-replay"
  "session-window-debug"
  "shadow-relay"
  "sound-change-cascade"
  "wal-recovery-ordering"
)

if [ "$#" -gt 0 ]; then
  TASKS=("$@")
else
  TASKS=("${DEFAULT_TASKS[@]}")
fi

mkdir -p "$JOBS_DIR" "$LOGS_DIR"
export PYTHONPATH="/data/home/puku-eval${PYTHONPATH:+:$PYTHONPATH}"
HOST_CPUS="$(nproc)"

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
BAD = {'CancelledError', 'AgentSetupTimeoutError', 'EnvironmentStartTimeoutError', 'EnvironmentBuildError'}
for child in jdir.iterdir():
    irj = child / 'result.json'
    if child.is_dir() and irj.exists():
        ir = json.loads(irj.read_text())
        if (ir.get('exception_info') or {}).get('exception_type') in BAD:
            sys.exit(1)
sys.exit(0)
" "$JOBS_DIR/$job" 2>/dev/null
}

prune_docker() {
  if [ "$PRUNE_AFTER" = "1" ]; then
    docker container prune -f >/dev/null 2>&1 || true
    docker image prune -af >/dev/null 2>&1 || true
    docker builder prune -af >/dev/null 2>&1 || true
  fi
}

echo "=== PUKU VANILLA DS START PROXY=$PROXY_HOST CONC=$CONCURRENCY MULT=$AGENT_TIMEOUT_MULT TASKS=${#TASKS[@]} ($(date -u +%Y-%m-%dT%H:%M:%SZ)) ==="
df -h / /data
curl -fsS "http://127.0.0.1:${PROXY_HOST##*:}/health"
echo ""

for TASK in "${TASKS[@]}"; do
  job="puku-cli-vanilla__${TASK}"
  if is_job_complete "$job"; then
    echo ">>> SKIP (already complete): $job"
    continue
  fi

  check_window
  check_budget

  base_url="http://${PROXY_HOST}/run/${job}"
  logf="$LOGS_DIR/${job}.log"
  task_toml="$TB_ROOT/$TASK/task.toml"
  read -r task_cpus agent_to ver_to < <(python3 -c "
import tomllib, sys
d = tomllib.loads(open(sys.argv[1]).read())
env = d.get('environment', {})
cpus = env.get('cpus', 1) or 1
agent_to = float(d.get('agent', {}).get('timeout_sec') or 28800.0)
ver_to = float(d.get('verifier', {}).get('timeout_sec') or 600.0)
print(f'{cpus} {int(agent_to)} {int(ver_to)}')
" "$task_toml")

  cpu_args=()
  if python3 -c "import sys; sys.exit(0 if float(sys.argv[1]) > float(sys.argv[2]) else 1)" "$task_cpus" "$HOST_CPUS"; then
    cpu_args=(--override-cpus "$HOST_CPUS")
  fi

  eff_agent_to="$(python3 -c "print(int(round(float('$agent_to') * float('$AGENT_TIMEOUT_MULT'))))")"
  outer_to="$(python3 -c "print(max(5400, int('$eff_agent_to') + int('$ver_to') + 1200))")"

  echo ""
  echo "########################################################"
  echo "### PUKU VANILLA DS TASK: $TASK ($(date -u +%Y-%m-%dT%H:%M:%SZ))"
  echo "########################################################"
  rm -rf "$JOBS_DIR/$job"
  echo ">>> LAUNCH: $job (cpus=$task_cpus eff_agent_to=${eff_agent_to}s outer_to=${outer_to}s $(date -u +%Y-%m-%dT%H:%M:%SZ))" > "$logf"
  rc=0
  timeout "$outer_to" harbor run \
    --path "$TB_ROOT/$TASK" \
    --agent puku_harbor_agent:PukuCliAgent \
    --model anthropic/deepseek-v4p1-flash-1214 \
    --agent-timeout-multiplier "$AGENT_TIMEOUT_MULT" \
    "${cpu_args[@]}" \
    --ak "reasoning_effort=max" \
    --ak "disable_tool_use_summaries=false" \
    --ak "max_output_tokens=384000" \
    --ak "context_window=1000000" \
    --ak "disable_web_search=true" \
    --ak "puku_tarball=${PUKU_TGZ}" \
    --ak "base_url=${base_url}" \
    --ae "PUKU_AI_API_KEY=dummy-local-proxy" \
    --n-concurrent 1 \
    --delete \
    --jobs-dir "$JOBS_DIR" \
    --job-name "$job" >> "$logf" 2>&1 || rc=$?
  echo ">>> EXIT $rc: $job ($(date -u +%Y-%m-%dT%H:%M:%SZ))" >> "$logf"
  echo ">>> DONE: $job (rc=$rc)"

  if [ -f "$JOBS_DIR/$job/result.json" ]; then
    python3 -c "
import json, pathlib
jdir = pathlib.Path('$JOBS_DIR/$job')
d = json.loads((jdir / 'result.json').read_text())
ev = next(iter((d.get('stats') or {}).get('evals', {}).values()), {})
m = (ev.get('metrics') or [{}])[0].get('mean')
exc = None
for c in jdir.iterdir():
    irj = c / 'result.json'
    if c.is_dir() and irj.exists():
        ir = json.loads(irj.read_text())
        exc = (ir.get('exception_info') or {}).get('exception_type')
print(f'  $job: reward={m} errors={ev.get(\"n_errors\")} completed={d.get(\"stats\",{}).get(\"n_completed_trials\")} exc={exc}')
" 2>/dev/null || echo "  $job (parse err)"
  else
    echo "  $job NO result.json"
  fi

  docker container prune -f >/dev/null 2>&1 || true
  docker image prune -f >/dev/null 2>&1 || true
  ROOT_AVAIL_KB="$(df -k / | awk 'NR==2{print $4}')"
  if [ "${ROOT_AVAIL_KB:-0}" -lt 3670016 ]; then
    docker image prune -af >/dev/null 2>&1 || true
  fi
  prune_docker
  curl -fsS "http://127.0.0.1:${PROXY_HOST##*:}/stats" | python3 -c "import sys,json; d=json.load(sys.stdin); print('>>> PROXY:', {k:d.get(k) for k in ('total_usd','max_total_usd','remaining_usd','inference_requests','count_tokens_requests','error_requests','blocked_budget')})" || true
  df -h / /data
  check_budget
done

echo ""
echo "=== PUKU VANILLA DS COMPLETE ($(date -u +%Y-%m-%dT%H:%M:%SZ)) ==="
curl -fsS "http://127.0.0.1:${PROXY_HOST##*:}/stats" || true
echo ""

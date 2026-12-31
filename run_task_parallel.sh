#!/usr/bin/env bash
set -euo pipefail

TASK="$1"
PROXY_HOST="${PROXY_HOST:-172.17.0.1:18787}"
TB_ROOT="/data/home/puku-eval/terminal-bench-4.1/tasks"
JOBS_DIR="/data/home/puku-eval/jobs"
LOGS_DIR="/data/home/puku-eval/logs"
PUKU_TGZ="/data/home/puku-eval/puku-cli_1.8.71_linux_amd64.tar.gz"
HARNESSES="${HARNESSES:-claude-code puku-cli opencode-v2 pi}"
AGENT_TIMEOUT_MULT="${AGENT_TIMEOUT_MULT:-0.125}"
CONCURRENCY="${CONCURRENCY:-4}"
STOP_BEFORE_EPOCH="${STOP_BEFORE_EPOCH:-0}"
RUN_ORACLE="${RUN_ORACLE:-1}"
PRUNE_AFTER="${PRUNE_AFTER:-1}"

mkdir -p "$JOBS_DIR" "$LOGS_DIR"
export PYTHONPATH="/data/home/puku-eval${PYTHONPATH:+:$PYTHONPATH}"

cleanup_docker() {
  if [ "$PRUNE_AFTER" = "1" ]; then
    docker container prune -f >/dev/null 2>&1 || true
    docker image prune -af >/dev/null 2>&1 || true
    docker builder prune -af >/dev/null 2>&1 || true
  fi
}
trap cleanup_docker EXIT

# Parse task metadata (cpus, agent timeout, verifier timeout)
TASK_TOML="$TB_ROOT/$TASK/task.toml"
HOST_CPUS="$(nproc)"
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
ORACLE_OUTER_TO="$(python3 -c "print(max(1800, int('$VER_TO') + 1800))")"
HARNESS_OUTER_TO="$(python3 -c "print(max(5400, int('$EFF_AGENT_TO') + int('$VER_TO') + 1200))")"

echo ">>> TASK CONFIG: $TASK (cpus=$TASK_CPUS host=$HOST_CPUS eff_agent_to=${EFF_AGENT_TO}s ver_to=${VER_TO}s mult=$AGENT_TIMEOUT_MULT conc=$CONCURRENCY oracle_to=${ORACLE_OUTER_TO}s harness_to=${HARNESS_OUTER_TO}s)"

check_budget() {
  local stats_json hit
  stats_json="$(curl -fsS "http://127.0.0.1:${PROXY_HOST##*:}/stats")"
  hit="$(printf '%s' "$stats_json" | python3 -c 'import sys,json; d=json.load(sys.stdin); print(1 if d["blocked_budget"]>0 or (d["max_total_usd"]>0 and d["total_usd"]>=d["max_total_usd"]) else 0)' 2>/dev/null || echo 0)"
  if [ "$hit" = "1" ]; then
    echo "!!! BUDGET CAP HIT: $stats_json"
    return 42
  fi
  return 0
}

check_budget || exit 42

is_job_complete() {
  local job="$1"
  local rj="$JOBS_DIR/$job/result.json"
  if [ ! -f "$rj" ]; then
    return 1
  fi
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
        exc = (ir.get('exception_info') or {}).get('exception_type')
        if exc == 'CancelledError':
            sys.exit(1)
sys.exit(0)
" "$JOBS_DIR/$job" 2>/dev/null
}

# Optionally run oracle first to validate environment/verifier AND pre-build Docker image once
if [ "$RUN_ORACLE" = "1" ]; then
  oracle_job="oracle-${TASK}"
  if is_job_complete "$oracle_job"; then
    ORACLE_REWARD="$(python3 -c "import json; d=json.load(open('$JOBS_DIR/$oracle_job/result.json')); ev=next(iter(d['stats']['evals'].values())); print(ev['metrics'][0]['mean'])" 2>/dev/null || echo "?")"
    if [ "$ORACLE_REWARD" = "1.0" ]; then
      echo ">>> ORACLE SKIP (already validated 1.0): $oracle_job"
    else
      echo "!!! ORACLE previously scored $ORACLE_REWARD on $TASK — skipping task."
      exit 1
    fi
  else
    echo ">>> ORACLE PRE-BUILD & VALIDATE: $oracle_job ($(date -u +%H:%M:%SZ))"
    rm -rf "$JOBS_DIR/$oracle_job"
    if ! timeout "$ORACLE_OUTER_TO" harbor run \
      --path "$TB_ROOT/$TASK" \
      --agent oracle \
      "${CPU_OVERRIDE_ARGS[@]}" \
      --n-concurrent 1 \
      --delete \
      --jobs-dir "$JOBS_DIR" \
      --job-name "$oracle_job" > "$LOGS_DIR/${oracle_job}.log" 2>&1; then
      echo "!!! ORACLE FAILED on $TASK (see $LOGS_DIR/${oracle_job}.log)"
      tail -n 30 "$LOGS_DIR/${oracle_job}.log" || true
      exit 1
    fi
    ORACLE_REWARD="$(python3 -c "import json; d=json.load(open('$JOBS_DIR/$oracle_job/result.json')); ev=next(iter(d['stats']['evals'].values())); print(ev['metrics'][0]['mean'])" 2>/dev/null || echo "?")"
    echo ">>> ORACLE DONE: $oracle_job reward=$ORACLE_REWARD ($(date -u +%H:%M:%SZ))"
    if [ "$ORACLE_REWARD" != "1.0" ]; then
      echo "!!! ORACLE did not score 1.0 on $TASK ($ORACLE_REWARD) — skipping task."
      exit 1
    fi
  fi
fi

run_one() {
  local h="$1"
  local job="${h}__${TASK}"
  local base_url="http://${PROXY_HOST}/run/${job}"
  local logf="$LOGS_DIR/${job}.log"

  if is_job_complete "$job"; then
    echo ">>> SKIP (already completed): $job"
    return 0
  fi

  rm -rf "$JOBS_DIR/$job"
  echo ">>> LAUNCH: $job ($(date -u +%H:%M:%SZ))" > "$logf"
  local rc=0
  case "$h" in
    claude-code)
      timeout "$HARNESS_OUTER_TO" harbor run \
        --path "$TB_ROOT/$TASK" \
        --agent claude-code \
        --model anthropic/deepseek-v4p1-flash-1214 \
        --effort max \
        --agent-timeout-multiplier "$AGENT_TIMEOUT_MULT" \
        "${CPU_OVERRIDE_ARGS[@]}" \
        --ak "base_url=${base_url}" \
        --ae "ANTHROPIC_API_KEY=dummy-local-proxy" \
        --n-concurrent 1 \
        --delete \
        --jobs-dir "$JOBS_DIR" \
        --job-name "$job" >> "$logf" 2>&1 || rc=$?
      ;;
    puku-cli)
      timeout "$HARNESS_OUTER_TO" harbor run \
        --path "$TB_ROOT/$TASK" \
        --agent puku_harbor_agent:PukuCliAgent \
        --model anthropic/deepseek-v4p1-flash-1214 \
        --agent-timeout-multiplier "$AGENT_TIMEOUT_MULT" \
        "${CPU_OVERRIDE_ARGS[@]}" \
        --ak "reasoning_effort=max" \
        --ak "base_url=${base_url}" \
        --ak "puku_tarball=${PUKU_TGZ}" \
        --ae "PUKU_AI_API_KEY=dummy-local-proxy" \
        --n-concurrent 1 \
        --delete \
        --jobs-dir "$JOBS_DIR" \
        --job-name "$job" >> "$logf" 2>&1 || rc=$?
      ;;
    opencode-v2)
      timeout "$HARNESS_OUTER_TO" harbor run \
        --path "$TB_ROOT/$TASK" \
        --agent opencode_v2_fixed:OpenCodeV2Fixed \
        --model anthropic/deepseek-v4p1-flash-1214 \
        --effort max \
        --agent-timeout-multiplier "$AGENT_TIMEOUT_MULT" \
        "${CPU_OVERRIDE_ARGS[@]}" \
        --ak "base_url=${base_url}/v1" \
        --ae "ANTHROPIC_API_KEY=dummy-local-proxy" \
        --n-concurrent 1 \
        --delete \
        --jobs-dir "$JOBS_DIR" \
        --job-name "$job" >> "$logf" 2>&1 || rc=$?
      ;;
    pi)
      timeout "$HARNESS_OUTER_TO" harbor run \
        --path "$TB_ROOT/$TASK" \
        --agent pi_fixed:PiFixed \
        --model anthropic/deepseek-v4p1-flash-1214 \
        --effort max \
        --agent-timeout-multiplier "$AGENT_TIMEOUT_MULT" \
        "${CPU_OVERRIDE_ARGS[@]}" \
        --ak "base_url=${base_url}" \
        --ak "model_api=anthropic-messages" \
        --ae "ANTHROPIC_API_KEY=dummy-local-proxy" \
        --n-concurrent 1 \
        --delete \
        --jobs-dir "$JOBS_DIR" \
        --job-name "$job" >> "$logf" 2>&1 || rc=$?
      ;;
    *)
      echo "Unknown harness: $h" >> "$logf"
      return 2
      ;;
  esac
  echo ">>> EXIT $rc: $job ($(date -u +%H:%M:%SZ))" >> "$logf"
  echo ">>> DONE: $job (rc=$rc)"
}

# Launch harnesses with concurrency limit
ACTIVE=0
PIDS=()
for h in $HARNESSES; do
  if [ "$CONCURRENCY" -le 1 ]; then
    if ! is_job_complete "${h}__${TASK}" && [ "$STOP_BEFORE_EPOCH" -gt 0 ]; then
      NOW_EPOCH="$(date +%s)"
      if [ "$NOW_EPOCH" -ge "$STOP_BEFORE_EPOCH" ]; then
        echo "=== WINDOW BOUNDARY REACHED between sequential harnesses ($NOW_EPOCH >= $STOP_BEFORE_EPOCH) at $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
        exit 75
      fi
    fi
    run_one "$h" || true
    docker container prune -f >/dev/null 2>&1 || true
    docker image prune -f >/dev/null 2>&1 || true
    ROOT_AVAIL_KB="$(df -k / | awk 'NR==2{print $4}')"
    if [ "${ROOT_AVAIL_KB:-0}" -lt 3670016 ]; then
      docker image prune -af >/dev/null 2>&1 || true
    fi
  else
    while [ "$(jobs -rp | wc -l)" -ge "$CONCURRENCY" ]; do
      wait -n || true
    done
    run_one "$h" &
    PIDS+=($!)
  fi
done

for pid in "${PIDS[@]:-}"; do
  [ -n "$pid" ] && wait "$pid" || true
done

echo "=== TASK $TASK SUMMARY ($(date -u +%H:%M:%SZ)) ==="
for h in $HARNESSES; do
  job="${h}__${TASK}"
  if [ -f "$JOBS_DIR/$job/result.json" ]; then
    python3 -c "
import json, pathlib, sys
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
done

echo "=== PROXY STATS ==="
curl -fsS "http://127.0.0.1:${PROXY_HOST##*:}/stats" | python3 -c "import sys,json; d=json.load(sys.stdin); print({k:d[k] for k in ('total_usd','max_total_usd','remaining_usd','total_requests','error_requests','blocked_budget')})" || true

echo "=== DISK BEFORE PRUNE ==="
df -h / /data

check_budget || exit 42

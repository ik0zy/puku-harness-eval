#!/usr/bin/env bash
set -euo pipefail

# Full-capability DeepSeek V4.1 Flash runner (ALL 5 harnesses on unified Anthropic /v1/messages wire).
# Requires upgraded arena_proxy.py running on PROXY_HOST (default 172.17.0.1:18787) with:
#   --target-model deepseek-v4p1-flash-1214
#   --inject-thinking-drop-block
#   --min-max-tokens 384000
#   (and optional --force-effort max --force-effort-tags "^puku-cli-fc__" for unclamped puku-cli)
#
# Usage:
#   HARNESSES="claude-code-fc opencode-v2-fc dsh-fc pi-fc puku-cli-fc" ./run_fullcap_ds.sh [task ...]

PROXY_HOST="${PROXY_HOST:-172.17.0.1:18787}"
TB_ROOT="/data/home/puku-eval/terminal-bench-4.1/tasks"
PUKU_TGZ="/data/home/puku-eval/puku-cli_1.8.71_linux_amd64.tar.gz"
AGENT_TIMEOUT_MULT="${AGENT_TIMEOUT_MULT:-0.125}"
CONCURRENCY="${CONCURRENCY:-1}"
STOP_BEFORE_EPOCH="${STOP_BEFORE_EPOCH:-0}"
PRUNE_AFTER="${PRUNE_AFTER:-1}"
JOBS_DIR="${JOBS_DIR:-/data/home/puku-eval/jobs_fullcap_ds}"
LOGS_DIR="${LOGS_DIR:-/data/home/puku-eval/logs_fullcap_ds}"
HARNESSES="${HARNESSES:-claude-code-fc opencode-v2-fc dsh-fc pi-fc puku-cli-fc}"

DEFAULT_TASKS=(
  "batched-eval-parity"
  "bun-sourcemap-leak"
  "cargo-flight-dispatch"
  "embedding-drift-monitor"
  "fin-saccr-rwa"
  "foodstuff-beta-activity"
  "freight-dispatch-shift"
  "glycan-ms2-elucidation"
  "heat-pump-warranty"
  "interleaved-vigenere"
  "kv-live-surgery"
  "mp-checkpoint-consolidation"
  "music-harmony"
  "mvcc-lsm-compaction"
  "ontology-kg-querying"
  "photonic-waveguide-routing"
  "production-planning"
  "react-lead-form"
  "retro-console-soc"
  "risk-scorer-replay"
  "rs-archive-clone"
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

echo "=== FULLCAP DS START PROXY=$PROXY_HOST CONC=$CONCURRENCY MULT=$AGENT_TIMEOUT_MULT TASKS=${#TASKS[@]} HARNESSES=($HARNESSES) ($(date -u +%Y-%m-%dT%H:%M:%SZ)) ==="
df -h / /data
curl -fsS "http://127.0.0.1:${PROXY_HOST##*:}/health"
echo ""

run_one() {
  local task="$1"
  local h="$2"
  local job="${h}__${task}"
  local base_url="http://${PROXY_HOST}/run/${job}"
  local logf="$LOGS_DIR/${job}.log"

  local task_toml="$TB_ROOT/$task/task.toml"
  read -r task_cpus agent_to ver_to < <(python3 -c "
import tomllib, sys
d = tomllib.loads(open(sys.argv[1]).read())
env = d.get('environment', {})
cpus = env.get('cpus', 1) or 1
agent_to = float(d.get('agent', {}).get('timeout_sec') or 28800.0)
ver_to = float(d.get('verifier', {}).get('timeout_sec') or 600.0)
print(f'{cpus} {int(agent_to)} {int(ver_to)}')
" "$task_toml")

  local cpu_args=()
  if python3 -c "import sys; sys.exit(0 if float(sys.argv[1]) > float(sys.argv[2]) else 1)" "$task_cpus" "$HOST_CPUS"; then
    cpu_args=(--override-cpus "$HOST_CPUS")
  fi

  local eff_agent_to outer_to
  eff_agent_to="$(python3 -c "print(int(round(float('$agent_to') * float('$AGENT_TIMEOUT_MULT'))))")"
  outer_to="$(python3 -c "print(max(5400, int('$eff_agent_to') + int('$ver_to') + 1200))")"

  rm -rf "$JOBS_DIR/$job"
  echo ">>> LAUNCH: $job (cpus=$task_cpus eff_agent_to=${eff_agent_to}s outer_to=${outer_to}s $(date -u +%Y-%m-%dT%H:%M:%SZ))" > "$logf"
  local rc=0
  case "$h" in
    claude-code-fc)
      timeout "$outer_to" harbor run \
        --path "$TB_ROOT/$task" \
        --agent claude-code \
        --model anthropic/deepseek-v4p1-flash-1214 \
        --effort max \
        --agent-timeout-multiplier "$AGENT_TIMEOUT_MULT" \
        "${cpu_args[@]}" \
        --ak "version=2.1.358" \
        --ak "disable_web_search=true" \
        --ak "base_url=${base_url}" \
        --ae "ANTHROPIC_API_KEY=dummy-local-proxy" \
        --ae "CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000" \
        --ae "CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT=1" \
        --ae "CLAUDE_CODE_MAX_CONTEXT_TOKENS=1048576" \
        --ae "CLAUDE_CODE_AUTO_COMPACT_WINDOW=1000000" \
        --ae "CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1" \
        --n-concurrent 1 \
        --delete \
        --jobs-dir "$JOBS_DIR" \
        --job-name "$job" >> "$logf" 2>&1 || rc=$?
      ;;
    opencode-v2-fc)
      timeout "$outer_to" harbor run \
        --path "$TB_ROOT/$task" \
        --agent opencode_v2_fixed:OpenCodeV2Fixed \
        --model anthropic/deepseek-v4p1-flash-1214 \
        --effort max \
        --agent-timeout-multiplier "$AGENT_TIMEOUT_MULT" \
        "${cpu_args[@]}" \
        --ak "version=2.6.7" \
        --ak "disable_web_search=true" \
        --ak "context_window=1048576" \
        --ak "max_output_tokens=384000" \
        --ak "require_signature=false" \
        --ak "base_url=${base_url}" \
        --ae "ANTHROPIC_API_KEY=dummy-local-proxy" \
        --n-concurrent 1 \
        --delete \
        --jobs-dir "$JOBS_DIR" \
        --job-name "$job" >> "$logf" 2>&1 || rc=$?
      ;;
    dsh-fc)
      timeout "$outer_to" harbor run \
        --path "$TB_ROOT/$task" \
        --agent deepseek_harness_fixed:DeepSeekHarnessFixed \
        --model anthropic/deepseek-v4p1-flash-1214 \
        --api-format anthropic_messages \
        --effort max \
        --agent-timeout-multiplier "$AGENT_TIMEOUT_MULT" \
        "${cpu_args[@]}" \
        --ak "version=0.3.0-rc.4" \
        --ak "context_window=1048576" \
        --ak "max_tokens=384000" \
        --ak "disable_web_search=true" \
        --ak "base_url=${base_url}" \
        --ae "ANTHROPIC_API_KEY=dummy-local-proxy" \
        --n-concurrent 1 \
        --delete \
        --jobs-dir "$JOBS_DIR" \
        --job-name "$job" >> "$logf" 2>&1 || rc=$?
      ;;
    dsh-fc-oai)
      timeout "$outer_to" harbor run \
        --path "$TB_ROOT/$task" \
        --agent deepseek_harness_fixed:DeepSeekHarnessFixed \
        --model openai/deepseek-v4p1-flash-1214 \
        --effort max \
        --agent-timeout-multiplier "$AGENT_TIMEOUT_MULT" \
        "${cpu_args[@]}" \
        --ak "version=0.3.0-rc.4" \
        --ak "context_window=1048576" \
        --ak "max_tokens=384000" \
        --ak "disable_web_search=true" \
        --ak "base_url=${base_url}/v1" \
        --ae "OPENAI_API_KEY=dummy-local-proxy" \
        --n-concurrent 1 \
        --delete \
        --jobs-dir "$JOBS_DIR" \
        --job-name "$job" >> "$logf" 2>&1 || rc=$?
      ;;
    pi-fc)
      timeout "$outer_to" harbor run \
        --path "$TB_ROOT/$task" \
        --agent pi_fixed:PiFixed \
        --model anthropic/deepseek-v4p1-flash-1214 \
        --effort max \
        --agent-timeout-multiplier "$AGENT_TIMEOUT_MULT" \
        "${cpu_args[@]}" \
        --ak "version=1.11.0" \
        --ak "model_api=anthropic-messages" \
        --ak "context_window=1048576" \
        --ak "max_output_tokens=384000" \
        --ak "base_url=${base_url}" \
        --ae "ANTHROPIC_API_KEY=dummy-local-proxy" \
        --n-concurrent 1 \
        --delete \
        --jobs-dir "$JOBS_DIR" \
        --job-name "$job" >> "$logf" 2>&1 || rc=$?
      ;;
    pi-fc-oai)
      timeout "$outer_to" harbor run \
        --path "$TB_ROOT/$task" \
        --agent pi_fixed:PiFixed \
        --model openai/deepseek-v4p1-flash-1214 \
        --effort max \
        --agent-timeout-multiplier "$AGENT_TIMEOUT_MULT" \
        "${cpu_args[@]}" \
        --ak "version=1.11.0" \
        --ak "model_api=openai-completions" \
        --ak "context_window=1048576" \
        --ak "max_output_tokens=384000" \
        --ak "base_url=${base_url}/v1" \
        --ae "OPENAI_API_KEY=dummy-local-proxy" \
        --n-concurrent 1 \
        --delete \
        --jobs-dir "$JOBS_DIR" \
        --job-name "$job" >> "$logf" 2>&1 || rc=$?
      ;;
    puku-cli-fc)
      timeout "$outer_to" harbor run \
        --path "$TB_ROOT/$task" \
        --agent puku_harbor_agent:PukuCliAgent \
        --model anthropic/deepseek-v4p1-flash-1214 \
        --agent-timeout-multiplier "$AGENT_TIMEOUT_MULT" \
        "${cpu_args[@]}" \
        --ak "reasoning_effort=max" \
        --ak "disable_tool_use_summaries=true" \
        --ak "max_output_tokens=64000" \
        --ak "context_window=500k" \
        --ak "disable_web_search=true" \
        --ak "puku_tarball=${PUKU_TGZ}" \
        --ak "base_url=${base_url}" \
        --ae "PUKU_AI_API_KEY=dummy-local-proxy" \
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
  echo ">>> EXIT $rc: $job ($(date -u +%Y-%m-%dT%H:%M:%SZ))" >> "$logf"
  echo ">>> DONE: $job (rc=$rc)"
}

for TASK in "${TASKS[@]}"; do
  PENDING=()
  for h in $HARNESSES; do
    if is_job_complete "${h}__${TASK}"; then
      echo ">>> SKIP (already complete): ${h}__${TASK}"
    else
      PENDING+=("$h")
    fi
  done
  if [ "${#PENDING[@]}" -eq 0 ]; then
    continue
  fi

  check_window
  check_budget
  eff_conc="$CONCURRENCY"
  case "$TASK" in
    rs-archive-clone|mp-checkpoint-consolidation|mvcc-lsm-compaction|shadow-relay|kv-live-surgery)
      eff_conc=1
      ;;
  esac
  echo ""
  echo "########################################################"
  echo "### FULLCAP DS TASK: $TASK (${PENDING[*]}) conc=$eff_conc ($(date -u +%Y-%m-%dT%H:%M:%SZ))"
  echo "########################################################"

  PIDS=()
  WINDOW_HIT=0
  for h in "${PENDING[@]}"; do
    if [ "$eff_conc" -le 1 ]; then
      check_window
      check_budget
      run_one "$TASK" "$h" || true
      docker container prune -f >/dev/null 2>&1 || true
      docker image prune -f >/dev/null 2>&1 || true
      ROOT_AVAIL_KB="$(df -k / | awk 'NR==2{print $4}')"
      if [ "${ROOT_AVAIL_KB:-0}" -lt 3670016 ]; then
        docker image prune -af >/dev/null 2>&1 || true
      fi
    else
      while [ "$(jobs -rp | wc -l)" -ge "$eff_conc" ]; do
        wait -n || true
      done
      if [ "$STOP_BEFORE_EPOCH" -gt 0 ] && [ "$(date +%s)" -ge "$STOP_BEFORE_EPOCH" ]; then
        WINDOW_HIT=1
        break
      fi
      check_budget
      run_one "$TASK" "$h" &
      PIDS+=($!)
    fi
  done
  for pid in "${PIDS[@]:-}"; do
    [ -n "$pid" ] && wait "$pid" || true
  done

  echo "=== TASK $TASK SUMMARY ==="
  for h in $HARNESSES; do
    job="${h}__${TASK}"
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
  done

  prune_docker
  curl -fsS "http://127.0.0.1:${PROXY_HOST##*:}/stats" | python3 -c "import sys,json; d=json.load(sys.stdin); print('>>> PROXY:', {k:d.get(k) for k in ('total_usd','max_total_usd','remaining_usd','inference_requests','count_tokens_requests','error_requests','blocked_budget')})" || true
  df -h / /data
  check_budget
  if [ "$WINDOW_HIT" = "1" ]; then
    echo "=== WINDOW BOUNDARY REACHED (now=$(date +%s) >= stop=$STOP_BEFORE_EPOCH) at $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
    exit 75
  fi
done

echo ""
echo "=== FULLCAP DS COMPLETE ($(date -u +%Y-%m-%dT%H:%M:%SZ)) ==="
curl -fsS "http://127.0.0.1:${PROXY_HOST##*:}/stats" || true
echo ""

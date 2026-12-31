#!/usr/bin/env bash
set -euo pipefail

TASK="$1"
PROXY_HOST="${PROXY_HOST:-172.17.0.1:18787}"
TB_ROOT="/data/home/puku-eval/terminal-bench-4.1/tasks"
JOBS_DIR="/data/home/puku-eval/jobs"
PUKU_TGZ="/data/home/puku-eval/puku-cli_1.8.71_linux_amd64.tar.gz"
HARNESSES="${HARNESSES:-claude-code puku-cli opencode-v2 pi}"
TRIAL_TIMEOUT="${TRIAL_TIMEOUT:-1200}"
AGENT_TIMEOUT_MULT="${AGENT_TIMEOUT_MULT:-0.05}" # 0.05 * 28800s = 1440s (24m) cap if task has 28800s

mkdir -p "$JOBS_DIR"
export PYTHONPATH="/data/home/puku-eval${PYTHONPATH:+:$PYTHONPATH}"

# Check proxy health before starting
curl -fsS "http://127.0.0.1:${PROXY_HOST##*:}/health" >/dev/null

for h in $HARNESSES; do
  job="${h}__${TASK}"
  if [ -f "$JOBS_DIR/$job/result.json" ]; then
    echo ">>> SKIP (already done): $job"
    continue
  fi
  rm -rf "$JOBS_DIR/$job"
  echo ""
  echo "========================================================"
  echo ">>> START: $job  ($(date -u +%H:%M:%SZ))"
  echo "========================================================"
  base_url="http://${PROXY_HOST}/run/${job}"

  case "$h" in
    claude-code)
      timeout "$TRIAL_TIMEOUT" harbor run \
        --path "$TB_ROOT/$TASK" \
        --agent claude-code \
        --model anthropic/deepseek-v4p1-flash-1214 \
        --effort max \
        --ak "base_url=${base_url}" \
        --ae "ANTHROPIC_API_KEY=dummy-local-proxy" \
        --n-concurrent 1 \
        --delete \
        --jobs-dir "$JOBS_DIR" \
        --job-name "$job" || echo "!!! EXIT $? on $job"
      ;;
    puku-cli)
      timeout "$TRIAL_TIMEOUT" harbor run \
        --path "$TB_ROOT/$TASK" \
        --agent puku_harbor_agent:PukuCliAgent \
        --model anthropic/deepseek-v4p1-flash-1214 \
        --ak "reasoning_effort=max" \
        --ak "base_url=${base_url}" \
        --ak "puku_tarball=${PUKU_TGZ}" \
        --ae "PUKU_AI_API_KEY=dummy-local-proxy" \
        --n-concurrent 1 \
        --delete \
        --jobs-dir "$JOBS_DIR" \
        --job-name "$job" || echo "!!! EXIT $? on $job"
      ;;
    opencode-v2)
      timeout "$TRIAL_TIMEOUT" harbor run \
        --path "$TB_ROOT/$TASK" \
        --agent opencode-v2 \
        --model anthropic/deepseek-v4p1-flash-1214 \
        --effort max \
        --ak "base_url=${base_url}" \
        --ae "ANTHROPIC_API_KEY=dummy-local-proxy" \
        --n-concurrent 1 \
        --delete \
        --jobs-dir "$JOBS_DIR" \
        --job-name "$job" || echo "!!! EXIT $? on $job"
      ;;
    pi)
      timeout "$TRIAL_TIMEOUT" harbor run \
        --path "$TB_ROOT/$TASK" \
        --agent pi \
        --model anthropic/deepseek-v4p1-flash-1214 \
        --effort max \
        --ak "base_url=${base_url}" \
        --ak "model_api=anthropic-messages" \
        --ae "ANTHROPIC_API_KEY=dummy-local-proxy" \
        --n-concurrent 1 \
        --delete \
        --jobs-dir "$JOBS_DIR" \
        --job-name "$job" || echo "!!! EXIT $? on $job"
      ;;
    *)
      echo "Unknown harness: $h" >&2
      exit 2
      ;;
  esac

  echo ">>> STATS AFTER $job:"
  curl -fsS "http://127.0.0.1:${PROXY_HOST##*:}/stats" || true
  echo ""
  # Stop early if budget cap reached
  BUDGET_HIT="$(curl -fsS "http://127.0.0.1:${PROXY_HOST##*:}/stats" | python3 -c 'import sys,json; d=json.load(sys.stdin); print(1 if d["blocked_budget"]>0 or (d["max_total_usd"]>0 and d["total_usd"]>=d["max_total_usd"]) else 0)' 2>/dev/null || echo 0)"
  if [ "$BUDGET_HIT" = "1" ]; then
    echo "!!! BUDGET CAP HIT — stopping loop."
    exit 42
  fi
done

# Keep disk clean between tasks
docker image prune -af >/dev/null 2>&1 || true
docker builder prune -af >/dev/null 2>&1 || true
echo "=== DISK AFTER $TASK ==="
df -h / /data

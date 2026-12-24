#!/usr/bin/env bash
# Runs one of the backend Lambdas now and prints its result as a GitHub annotation.
#   infra/run-job.sh evening '{"refresh_universe": true}'     the evening scan (data load + Universe/Radar/Opportunity)
#   infra/run-job.sh morning | market | growth | filings | backtest
# Needs AWS credentials (the deploy workflow's). Fails when the function raised an error.
set -euo pipefail
job="${1:?job name: evening, morning, market, growth, filings or backtest}"
payload="${2:-}"
[ -n "$payload" ] || payload="{}"
fn="${NAME:-algo-trading}-$job"
out="$(mktemp)"
# The evening and backtest jobs return "partial": true when they ran out of time (first load of ~500 stocks); the next
# run continues where they stopped, so run it again, up to MAX_RUNS times.
for run in $(seq 1 "${MAX_RUNS:-3}"); do
  echo "Run $run: invoking $fn with $payload (can take up to 15 minutes)"
  meta=$(aws lambda invoke --function-name "$fn" --payload "$payload" --cli-binary-format raw-in-base64-out \
    --cli-read-timeout 960 --log-type None --query FunctionError --output text "$out")
  body=$(head -c 60000 "$out" | tr '\n' ' ')
  echo "$body"
  if [ "$meta" != "None" ] && [ -n "$meta" ]; then
    echo "::error title=$fn failed::$body"
    exit 1
  fi
  partial=$(python3 -c 'import json,sys; print(str(json.load(open(sys.argv[1])).get("partial", False)).lower())' "$out" 2>/dev/null || echo false)
  [ "$partial" = "true" ] || break
  payload="{}"  # the universe refresh is already due/forced; later runs only continue the downloads
done
echo "::notice title=$fn result::$body"
{
  echo "### $fn"
  echo '```json'
  python3 -m json.tool "$out" 2>/dev/null | head -c 20000 || cat "$out"
  echo '```'
} >> "${GITHUB_STEP_SUMMARY:-/dev/null}"

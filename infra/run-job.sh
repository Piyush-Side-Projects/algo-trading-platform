#!/usr/bin/env bash
# Runs one of the backend Lambdas now and prints its result as a GitHub annotation.
#   infra/run-job.sh evening '{"refresh_universe": true}'     the evening scan (data load + Universe/Radar/Opportunity)
#   infra/run-job.sh morning | market
# Needs AWS credentials (the deploy workflow's). Fails when the function raised an error.
set -euo pipefail
job="${1:?job name: evening, morning or market}"
payload="${2:-}"
[ -n "$payload" ] || payload="{}"
fn="${NAME:-algo-trading}-$job"
out="$(mktemp)"
echo "Invoking $fn with $payload (can take up to 15 minutes)"
meta=$(aws lambda invoke --function-name "$fn" --payload "$payload" --cli-binary-format raw-in-base64-out \
  --cli-read-timeout 960 --log-type None --query FunctionError --output text "$out")
body=$(head -c 3500 "$out" | tr '\n' ' ')
echo "$body"
if [ "$meta" != "None" ] && [ -n "$meta" ]; then
  echo "::error title=$fn failed::$body"
  exit 1
fi
echo "::notice title=$fn result::$body"
{
  echo "### $fn"
  echo '```json'
  python3 -m json.tool "$out" 2>/dev/null | head -c 20000 || cat "$out"
  echo '```'
} >> "${GITHUB_STEP_SUMMARY:-/dev/null}"

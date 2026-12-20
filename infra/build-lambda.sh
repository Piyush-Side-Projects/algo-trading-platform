#!/usr/bin/env bash
# Builds the Lambda package: backend/app plus the runtime wheels for Lambda's Linux (python3.13, x86_64, glibc 2.34).
# Output: build/lambda.zip at the repo root. Used by .github/workflows/deploy-aws.yml; also works locally.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
out="$root/build/lambda"
rm -rf "$out" "$root/build/lambda.zip"
mkdir -p "$out"
python -m pip install --quiet --target "$out" --implementation cp --python-version 3.13 --only-binary=:all: \
  --platform manylinux_2_34_x86_64 --platform manylinux_2_28_x86_64 --platform manylinux_2_27_x86_64 \
  --platform manylinux_2_17_x86_64 --platform manylinux2014_x86_64 \
  -r "$root/backend/requirements.txt"
cp -r "$root/backend/app" "$out/app"
find "$out" -name "__pycache__" -type d -prune -exec rm -rf {} +
(cd "$out" && zip -qr9X "$root/build/lambda.zip" .)
echo "built build/lambda.zip ($(du -h "$root/build/lambda.zip" | cut -f1) zipped, $(du -sh "$out" | cut -f1) unzipped)"

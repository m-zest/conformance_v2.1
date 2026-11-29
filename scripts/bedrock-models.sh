#!/usr/bin/env bash
# Lists the models Amazon Bedrock offers this account in the configured region, using the Bedrock
# API key from .env. The key is read from .env and sent only to the AWS endpoint; it is never printed.
#
#   ./scripts/bedrock-models.sh            # Anthropic models and inference profiles
#   ./scripts/bedrock-models.sh Qwen       # another provider
set -euo pipefail
cd "$(dirname "$0")/.."

provider="${1:-Anthropic}"
value() { { grep -m1 "^$1=" .env 2>/dev/null || true; } | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//'; }
region="$(value AWS_REGION_NAME)"
region="${region:-eu-central-1}"
token="$(value AWS_BEARER_TOKEN_BEDROCK)"
if [ -z "$token" ]; then
  echo "No AWS_BEARER_TOKEN_BEDROCK in .env. Run ./scripts/setup-routing.sh with AWS_AUTH=apikey first." >&2
  exit 1
fi

call() {
  curl -sS --max-time 30 -w '\n%{http_code}' -H "Authorization: Bearer ${token}" \
    "https://bedrock.${region}.amazonaws.com$1"
}

show() {
  local title="$1" body="$2" code="$3" kind="$4"
  echo "== ${title} (${region}) =="
  if [ "$code" != "200" ]; then
    echo "HTTP ${code}: $(echo "$body" | head -c 300)"
    echo "The API key may not allow listing. Check in the AWS console instead: Bedrock, Model catalog, region ${region}."
    return
  fi
  BODY="$body" python3 - "$kind" "$provider" <<'PY'
import json, os, sys
kind, provider = sys.argv[1], sys.argv[2].lower()
data = json.loads(os.environ["BODY"])
if kind == "models":
    rows = [m for m in data.get("modelSummaries", []) if provider in m.get("providerName", "").lower()]
    for m in sorted(rows, key=lambda m: m["modelId"]):
        status = (m.get("modelLifecycle") or {}).get("status", "")
        types = ",".join(m.get("inferenceTypesSupported", []))
        print(f"  {m['modelId']:55s} {status:8s} {types}")
    print(f"  {len(rows)} models")
else:
    rows = [p for p in data.get("inferenceProfileSummaries", []) if provider in p.get("inferenceProfileId", "").lower()
            or provider in p.get("inferenceProfileName", "").lower()]
    for p in sorted(rows, key=lambda p: p["inferenceProfileId"]):
        print(f"  {p['inferenceProfileId']:55s} {p.get('status', '')}")
    print(f"  {len(rows)} inference profiles (use these IDs for cross-region models such as eu.anthropic.*)")
PY
}

out="$(call "/foundation-models?byProvider=${provider}")"
show "Foundation models: ${provider}" "$(echo "$out" | sed '$d')" "$(echo "$out" | tail -1)" models
out="$(call "/inference-profiles?typeEquals=SYSTEM_DEFINED&maxResults=1000")"
show "Inference profiles: ${provider}" "$(echo "$out" | sed '$d')" "$(echo "$out" | tail -1)" profiles

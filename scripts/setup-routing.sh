#!/usr/bin/env bash
# Adds routing to an existing installation: LiteLLM with the model tiers, and the gateway settings.
# Run it after scripts/setup-live.sh, then: docker compose up -d --build
#
#   ./scripts/setup-routing.sh
#
# Answers can be given in advance, for example:
#   ROUTING_TIERS=bedrock AWS_REGION_NAME=eu-central-1 AWS_AUTH=role ./scripts/setup-routing.sh
#
# Routing stays off for every policy until you set a policy's routing mode to shadow or enforce.
# Llama Guard is switched off while routing runs. Keys are written to .env (readable only by you).
set -eu

cd "$(dirname "$0")/.."
ENV_FILE=.env
[ -f "$ENV_FILE" ] || { echo "No $ENV_FILE yet. Run ./scripts/setup-live.sh first."; exit 1; }
chmod 600 "$ENV_FILE"

secret() {
  if command -v openssl >/dev/null 2>&1; then openssl rand -hex "${1:-24}"
  else python3 -c "import secrets, sys; print(secrets.token_hex(int(sys.argv[1])))" "${1:-24}"; fi
}

ask() {   # ask VAR "question" default [hidden]
  local var="$1" question="$2" default="${3:-}" hidden="${4:-}" reply=""
  if [ -n "${!var:-}" ]; then return 0; fi
  if [ -t 0 ]; then
    if [ -n "$hidden" ]; then read -r -s -p "$question: " reply; echo
    else read -r -p "$question${default:+ [$default]}: " reply; fi
  fi
  printf -v "$var" '%s' "${reply:-$default}"
}

current() { sed -n "s/^$1=//p" "$ENV_FILE" | tail -1; }

set_var() {   # set KEY=value in .env, replacing a commented or existing line
  local key="$1" value="$2" tmp
  tmp="$(mktemp)"
  awk -v k="$key" -v v="$value" '
    $0 ~ "^#?" k "=" { if (!done) { print k "=" v; done = 1 }; next }
    { print }
    END { if (!done) print k "=" v }
  ' "$ENV_FILE" > "$tmp" && cat "$tmp" > "$ENV_FILE" && rm -f "$tmp"
}

echo "Conformance routing setup. Press Enter to accept the value in brackets."
echo
echo "Tiers:"
echo "  bedrock    Amazon Bedrock in the EU: Claude, gpt-oss, Qwen and Devstral (deploy/litellm/config.bedrock.yaml)"
echo "  direct     Groq and Anthropic APIs with your own keys (deploy/litellm/config.yaml)"
echo "  simulator  every model is the bundled simulator: checks the setup, measures nothing"
ask ROUTING_TIERS "Tiers" "bedrock"

profiles="$(current COMPOSE_PROFILES | tr ',' '\n' | grep -v -x -e guard -e local-tier -e '' | paste -sd, - || true)"
case "$ROUTING_TIERS" in
  bedrock)
    ask AWS_REGION_NAME "AWS region for Bedrock" "eu-central-1"
    echo "AWS credentials:"
    echo "  role    the IAM role of this EC2 server (nothing to enter; set the metadata hop limit to 2)"
    echo "  keys    an AWS access key ID and secret access key"
    echo "  apikey  a Bedrock API key"
    ask AWS_AUTH "Credentials" "role"
    case "$AWS_AUTH" in
      role) ;;
      keys)
        ask AWS_ACCESS_KEY_ID "AWS access key ID" ""
        ask AWS_SECRET_ACCESS_KEY "AWS secret access key (not shown)" "" hidden
        [ -n "$AWS_ACCESS_KEY_ID" ] && [ -n "$AWS_SECRET_ACCESS_KEY" ] || { echo "Both values are needed."; exit 1; }
        set_var AWS_ACCESS_KEY_ID "${AWS_ACCESS_KEY_ID// /}"
        set_var AWS_SECRET_ACCESS_KEY "${AWS_SECRET_ACCESS_KEY// /}"
        ;;
      apikey)
        ask AWS_BEARER_TOKEN_BEDROCK "Bedrock API key (not shown)" "" hidden
        [ -n "$AWS_BEARER_TOKEN_BEDROCK" ] || { echo "A Bedrock API key is needed."; exit 1; }
        set_var AWS_BEARER_TOKEN_BEDROCK "${AWS_BEARER_TOKEN_BEDROCK// /}"
        ;;
      *) echo "Unknown credentials choice: $AWS_AUTH"; exit 1 ;;
    esac
    set_var AWS_REGION_NAME "$AWS_REGION_NAME"
    set_var ROUTING_TIERS_CONFIG config.bedrock.yaml
    ;;
  direct)
    ask ROUTING_GROQ_API_KEY "Groq API key (not shown)" "" hidden
    [ -n "$ROUTING_GROQ_API_KEY" ] || { echo "A Groq key is needed."; exit 1; }
    ask ROUTING_ANTHROPIC_API_KEY "Anthropic API key (not shown)" "" hidden
    [ -n "$ROUTING_ANTHROPIC_API_KEY" ] || { echo "An Anthropic key is needed."; exit 1; }
    set_var ROUTING_GROQ_API_KEY "${ROUTING_GROQ_API_KEY// /}"
    set_var ROUTING_ANTHROPIC_API_KEY "${ROUTING_ANTHROPIC_API_KEY// /}"
    set_var ROUTING_TIERS_CONFIG config.yaml
    ;;
  simulator)
    set_var ROUTING_TIERS_CONFIG config.simulator.yaml
    ;;
  *) echo "Unknown tiers: $ROUTING_TIERS"; exit 1 ;;
esac
if [ "$ROUTING_TIERS" != simulator ]; then
  echo
  echo "The data residency tier runs a small coding model in Ollama on this server (about 2 GB of memory and"
  echo "1 GB of disk). The evaluation does not need it. Without it, keep data residency off in routing policies."
  ask LOCAL_TIER "Run the local residency model? (y/n)" "n"
  [ "$LOCAL_TIER" = "y" ] && profiles="${profiles:+$profiles,}local-tier"
fi
[ -n "$(current EVAL_UID)" ] || set_var EVAL_UID "$(id -u)"
[ -n "$(current EVAL_GID)" ] || set_var EVAL_GID "$(id -g)"

files="$(current COMPOSE_FILE)"
files="${files:-docker-compose.yml}"
case ":$files:" in *":docker-compose.routing.yml:"*) ;; *) files="$files:docker-compose.routing.yml" ;; esac
set_var COMPOSE_FILE "$files"
set_var COMPOSE_PROFILES "$profiles"
set_var GUARD_LLM_ENABLED false
[ -n "$(current LITELLM_MASTER_KEY)" ] || set_var LITELLM_MASTER_KEY "sk-$(secret 24)"

cat <<EOT

Written to $ENV_FILE.

  Tiers          $ROUTING_TIERS (deploy/litellm/$(current ROUTING_TIERS_CONFIG))
  Compose files  $files
  Profiles       ${profiles:-none}
  Llama Guard    off

Start or update the stack:

  docker compose up -d --build

Check that every model answers:

  make eval-check

Routing is now available but off for every policy. Switch a policy to shadow first: it records what the
router would choose and changes nothing. docs/ROUTING.md explains the modes, docs/EVALUATION.md the evaluation.
EOT

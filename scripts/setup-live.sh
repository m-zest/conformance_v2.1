#!/usr/bin/env bash
# Prepares a live installation: writes .env with strong random secrets, your model provider
# and the live compose files. Run it once on the server, then: docker compose up -d --build
#
#   ./scripts/setup-live.sh
#
# Every question can be answered in advance with an environment variable of the same name,
# for example:  PROVIDER=groq API_KEY=gsk_... SERVER_ADDRESS=10.0.0.5 ./scripts/setup-live.sh
# An existing .env is never replaced unless FORCE=1 is set; a backup is kept.
set -eu

cd "$(dirname "$0")/.."
ENV_FILE=.env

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

set_var() {   # set KEY=value in .env, replacing a commented or existing line
  local key="$1" value="$2" tmp
  tmp="$(mktemp)"
  awk -v k="$key" -v v="$value" '
    $0 ~ "^#?" k "=" { if (!done) { print k "=" v; done = 1 }; next }
    { print }
    END { if (!done) print k "=" v }
  ' "$ENV_FILE" > "$tmp" && mv "$tmp" "$ENV_FILE"
}

if [ -f "$ENV_FILE" ] && [ "${FORCE:-0}" != "1" ]; then
  echo "$ENV_FILE already exists. Run again with FORCE=1 to replace it (a backup is kept)."
  exit 1
fi
if [ -f "$ENV_FILE" ]; then
  backup="$ENV_FILE.backup-$(date +%Y%m%d-%H%M%S)"
  cp "$ENV_FILE" "$backup"
  echo "Kept the previous settings in $backup"
fi
cp .env.example "$ENV_FILE"
chmod 600 "$ENV_FILE"

echo "Conformance live setup. Press Enter to accept the value in brackets."
echo
ask COMPANY_NAME "Company name" ""
ask COMPANY_DOMAIN "Email domain of your company" "example.com"
ask SERVER_ADDRESS "Address people use to reach this server (host name or IP)" "localhost"
ask ADMIN_EMAIL "Console administrator email" "admin@${COMPANY_DOMAIN}"
echo
echo "Model provider for the chatbot:"
echo "  groq      free tier, OpenAI compatible        gemini   Google Gemini, free tier"
echo "  openai    OpenAI                              azure    Azure OpenAI"
echo "  ollama    a local model on this server        simulator  no model, echoes the request (testing only)"
ask PROVIDER "Provider" "groq"

COMPOSE_FILES="docker-compose.yml:docker-compose.live.yml"
PROFILES=""
case "$PROVIDER" in
  groq)   BASE_URL="https://api.groq.com/openai/v1"; DEFAULT_MODEL="openai/gpt-oss-20b" ;;
  gemini) BASE_URL="https://generativelanguage.googleapis.com/v1beta/openai"; DEFAULT_MODEL="" ;;
  openai) BASE_URL="https://api.openai.com/v1"; DEFAULT_MODEL="gpt-4o-mini" ;;
  azure)  ask BASE_URL "Azure OpenAI endpoint, for example https://<resource>.openai.azure.com/openai/v1" ""
          DEFAULT_MODEL="" ;;
  ollama) BASE_URL=""; DEFAULT_MODEL="" ;;
  simulator) BASE_URL="http://simulator:9000/v1"; DEFAULT_MODEL="simulator-small"; PROFILES="simulator" ;;
  *) echo "Unknown provider: $PROVIDER"; exit 1 ;;
esac

if [ "$PROVIDER" = "ollama" ]; then
  ask GPU "Does this server have an NVIDIA GPU with the NVIDIA Container Toolkit? (y/n)" "n"
  if [ "$GPU" = "y" ]; then
    COMPOSE_FILES="$COMPOSE_FILES:docker-compose.local-llm.yml:docker-compose.gpu.yml"; DEFAULT_LOCAL="llama3.1:8b"
  else
    COMPOSE_FILES="$COMPOSE_FILES:docker-compose.local-llm.yml"; DEFAULT_LOCAL="llama3.2:3b"
  fi
  ask MODEL "Local chat model" "$DEFAULT_LOCAL"
  set_var LOCAL_CHAT_MODEL "$MODEL"
else
  if [ "$PROVIDER" != "simulator" ]; then
    ask API_KEY "API key for $PROVIDER (not shown)" "" hidden
    [ -n "$API_KEY" ] || { echo "An API key is needed for $PROVIDER."; exit 1; }
    set_var OPENAI_API_KEY "$API_KEY"
  fi
  ask MODEL "Model name" "$DEFAULT_MODEL"
  [ -n "$MODEL" ] || { echo "A model name is needed. List the provider's models, then run again."; exit 1; }
  set_var OPENAI_BASE_URL "$BASE_URL"
  [ "$PROVIDER" = "azure" ] && set_var OPENAI_AUTH_STYLE api-key
  set_var DEMO_APP_MODEL "$MODEL"
  ask GUARD "Run Llama Guard on this server to flag unsafe requests? Needs about 2 GB more memory (y/n)" "$([ "$PROVIDER" = simulator ] && echo n || echo y)"
  if [ "$GUARD" = "y" ]; then
    set_var GUARD_LLM_ENABLED true
    PROFILES="${PROFILES:+$PROFILES,}guard"
  fi
fi

ADMIN_PASSWORD="$(secret 12)"
set_var COMPOSE_FILE "$COMPOSE_FILES"
[ -n "$PROFILES" ] && set_var COMPOSE_PROFILES "$PROFILES"
set_var DEMO_MODE false
set_var DEMO_SEED false
set_var STARTER_DATA true
set_var M365_COPILOT_MODE disabled
set_var GITHUB_COPILOT_MODE disabled
set_var COMPANY_DOMAIN "$COMPANY_DOMAIN"
[ -n "$COMPANY_NAME" ] && set_var COMPANY_NAME "$COMPANY_NAME"
set_var ADMIN_EMAIL "$ADMIN_EMAIL"
set_var ADMIN_PASSWORD "$ADMIN_PASSWORD"
set_var SECRET_KEY "$(secret 32)"
set_var POSTGRES_PASSWORD "$(secret 24)"
set_var DEMO_APP_KEY "gw_$(secret 24)"
set_var OPENLIT_DB_PASSWORD "$(secret 24)"
# NATS reads these values as config tokens: they must start with a letter, not a digit.
set_var NATS_RECEIVER_PASSWORD "nats$(secret 24)"
set_var NATS_ENGINE_PASSWORD "nats$(secret 24)"
set_var DASHBOARD_URL "http://${SERVER_ADDRESS}:8080"
set_var GATEWAY_PUBLIC_URL "http://${SERVER_ADDRESS}:8000"
set_var OPENLIT_URL "http://${SERVER_ADDRESS}:3000"
set_var OTEL_DEPLOYMENT_ENVIRONMENT production
set_var LOG_FORMAT json

cat <<EOF

Written to $ENV_FILE (readable only by you). Keep a copy of it somewhere safe.

  Console administrator   $ADMIN_EMAIL
  Password                $ADMIN_PASSWORD     (random; also in .env as ADMIN_PASSWORD)

Start everything (the first build takes 10 to 15 minutes):

  docker compose up -d --build

Then open:
  Chatbot          http://${SERVER_ADDRESS}:8090
  Console          http://${SERVER_ADDRESS}:8080
  Observability    http://${SERVER_ADDRESS}:3000   (after the first start, run ./scripts/set-openlit-password.sh)
  Request form     http://${SERVER_ADDRESS}:8080/request

docs/LIVE.md explains what to try and what to expect.
EOF

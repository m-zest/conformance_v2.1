#!/usr/bin/env bash
# Adds routing to an existing installation: LiteLLM with the model tiers, and the gateway settings.
# Run it after scripts/setup-live.sh, then: docker compose up -d --build
#
#   ./scripts/setup-routing.sh
#
# Answers can be given in advance, for example:
#   ROUTING_TIERS=live ROUTING_GROQ_API_KEY=gsk_... ROUTING_LARGE_API_KEY=sk-ant-... ./scripts/setup-routing.sh
#
# Routing stays off for every policy until you set a policy's routing mode to shadow or enforce.
# Llama Guard is switched off while routing runs. The keys are written to .env (readable only by you).
set -eu

cd "$(dirname "$0")/.."
ENV_FILE=.env
[ -f "$ENV_FILE" ] || { echo "No $ENV_FILE yet. Run ./scripts/setup-live.sh first."; exit 1; }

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
echo "  live       small and medium on Groq, large on Claude Sonnet 5.5, local on this server (deploy/litellm/config.yaml)"
echo "  simulator  every tier is the bundled simulator: checks the setup, measures nothing"
ask ROUTING_TIERS "Tiers" "live"

profiles="$(current COMPOSE_PROFILES | tr ',' '\n' | grep -v -x -e guard -e local-tier -e '' | paste -sd, - || true)"
case "$ROUTING_TIERS" in
  live)
    ask ROUTING_GROQ_API_KEY "Groq API key for the small and medium tiers (not shown)" "" hidden
    [ -n "$ROUTING_GROQ_API_KEY" ] || { echo "A Groq key is needed for the live tiers."; exit 1; }
    ask ROUTING_LARGE_API_KEY "Anthropic API key for the large tier (not shown)" "" hidden
    [ -n "$ROUTING_LARGE_API_KEY" ] || { echo "A key for the large tier is needed."; exit 1; }
    set_var ROUTING_GROQ_API_KEY "${ROUTING_GROQ_API_KEY// /}"
    set_var ROUTING_LARGE_API_KEY "${ROUTING_LARGE_API_KEY// /}"
    set_var ROUTING_TIERS_CONFIG config.yaml
    profiles="${profiles:+$profiles,}local-tier"
    ;;
  simulator)
    set_var ROUTING_TIERS_CONFIG config.simulator.yaml
    ;;
  *) echo "Unknown tiers: $ROUTING_TIERS"; exit 1 ;;
esac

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

Routing is now available but off for every policy. Switch a policy to shadow first: it records what the
router would choose and changes nothing. docs/ROUTING.md explains the modes.
EOT

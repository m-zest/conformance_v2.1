#!/usr/bin/env bash
# Replaces OpenLIT's default sign-in (user@openlit.io / openlituser) with a strong random password.
# Run once after the first `docker compose up -d`, while the openlit container is running:
#
#   ./scripts/set-openlit-password.sh
#
# The password is stored in .env as OPENLIT_ADMIN_PASSWORD (readable only by you) and printed once.
# It is hashed with bcrypt in a throwaway container; the plain password never reaches OpenLIT's logs.
# OpenLIT keeps the password across restarts and upgrades (its start-up seed does not reset it).
set -eu

cd "$(dirname "$0")/.."
ENV_FILE=.env
[ -f "$ENV_FILE" ] || { echo "No $ENV_FILE. Run ./scripts/setup-live.sh first."; exit 1; }
docker compose ps --status running --services 2>/dev/null | grep -qx openlit \
  || { echo "The openlit service is not running. Start the stack first: docker compose up -d"; exit 1; }

if [ -n "${OPENLIT_ADMIN_PASSWORD:-}" ]; then
  password="$OPENLIT_ADMIN_PASSWORD"
else
  password="$(openssl rand -base64 24 | tr -d '/+=' | cut -c1-20)"
fi

hash="$(printf '%s' "$password" | docker run --rm -i python:3.12-slim sh -c \
  'pip install -q --disable-pip-version-check bcrypt==4.2.1 >/dev/null 2>&1 && python -c "
import sys, bcrypt
secret = sys.stdin.read().encode()
print(bcrypt.hashpw(secret, bcrypt.gensalt(10)).decode().replace(\"\$2b\$\", \"\$2a\$\", 1))"')"
case "$hash" in
  '$2a$10$'*) ;;
  *) echo "Could not hash the password (is Docker Hub reachable for python:3.12-slim?)."; exit 1 ;;
esac

docker compose exec -T -e OPENLIT_PASSWORD_HASH="$hash" openlit sh -c 'cd /app/client && node -e "
const { PrismaClient } = require(\"@prisma/client\");
const prisma = new PrismaClient();
prisma.user.update({ where: { email: \"user@openlit.io\" }, data: { password: process.env.OPENLIT_PASSWORD_HASH } })
  .then(() => prisma.\$disconnect())
  .catch((e) => { console.error(e.message); process.exit(1); });"'

tmp="$(mktemp)"
awk -v v="$password" '
  /^#?OPENLIT_ADMIN_PASSWORD=/ { if (!done) { print "OPENLIT_ADMIN_PASSWORD=" v; done = 1 }; next }
  { print }
  END { if (!done) print "OPENLIT_ADMIN_PASSWORD=" v }
' "$ENV_FILE" > "$tmp" && cat "$tmp" > "$ENV_FILE" && rm -f "$tmp"

echo "OpenLIT sign-in changed."
echo "  User       user@openlit.io"
echo "  Password   $password   (also in .env as OPENLIT_ADMIN_PASSWORD)"

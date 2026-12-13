#!/usr/bin/env bash
# Store the long-lived (1 year) Claude token for the claude_chat module and record its install date.
#
#   1. run:  claude setup-token      (opens a browser login, prints sk-ant-oat01-...)
#   2. run:  scripts/set-claude-token.sh             and paste the token
#
# Options:
#   --created YYYY-MM-DD   the token was created on another day (default: today)
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

created="$(date +%F)"
if [ "${1:-}" = "--created" ]; then
  created="${2:?--created needs a date, e.g. 2026-12-08}"
  date -d "$created" +%F >/dev/null 2>&1 || die "Not a valid date: $created"
  created="$(date -d "$created" +%F)"
fi

[ -f "$ENV_FILE" ] || die ".env not found. Run scripts/install.sh first."

echo "Paste the token printed by 'claude setup-token' (input is hidden), then press Enter:"
read -rs token
token="$(printf '%s' "$token" | tr -d '[:space:]')"
[[ "$token" =~ ^sk-ant-[A-Za-z0-9_-]+$ ]] || die "That does not look like a Claude token (expected sk-ant-...)."

env_set CLAUDE_CODE_OAUTH_TOKEN "$token"
mkdir -p "$PROJECT_DIR/state"
printf '{"created_at": "%s", "lifetime_days": 365}\n' "$created" > "$PROJECT_DIR/state/claude_token.json"
info "Token saved to .env; install date $created, expires $(date -d "$created + 365 days" +%F)."

if systemctl is-enabled "$SERVICE" >/dev/null 2>&1; then
  sudo systemctl restart "$SERVICE" && info "Restarted $SERVICE."
fi

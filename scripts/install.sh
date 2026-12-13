#!/usr/bin/env bash
# Install (or update) MiniBot on this Ubuntu machine. Safe to run again at any time.
#   - Python virtualenv in .venv   (isolated from system / other projects)
#   - systemd service mini-bot     (starts on boot, restarts on crash)
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cd "$PROJECT_DIR"

[ "$(id -u)" -ne 0 ] || die "Run as your normal user, not root."
command -v python3 >/dev/null || die "python3 is missing: sudo apt install python3 python3-venv"
python3 -c 'import ensurepip' 2>/dev/null || die "python3-venv is missing: sudo apt install python3-venv"

if [ ! -f "$ENV_FILE" ]; then
  cp docs/env-template/.env.example "$ENV_FILE"
  info "Created .env from docs/env-template/.env.example."
fi
chmod 600 "$ENV_FILE"

# AgentSpace backend on this same machine: take its token so agent_status works at once.
backend_env="$PROJECT_DIR/../agent-space/backend/.env"
if [ -z "$(env_get AGENT_SPACE_TOKEN)" ] && [ -n "$(env_get AGENT_SPACE_TOKEN "$backend_env")" ]; then
  env_set AGENT_SPACE_TOKEN "$(env_get AGENT_SPACE_TOKEN "$backend_env")"
  info "Copied AGENT_SPACE_TOKEN from the local AgentSpace backend."
fi

info "Installing Python packages into .venv"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt

unit="/etc/systemd/system/$SERVICE.service"
info "Installing systemd unit $unit"
sed -e "s|__USER__|$(id -un)|g" -e "s|__HOME__|$HOME|g" -e "s|__DIR__|$PROJECT_DIR|g" \
    systemd/mini-bot.service.template | sudo tee "$unit" >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable "$SERVICE" >/dev/null
sudo systemctl restart "$SERVICE"
sleep 3
if systemctl is-active --quiet "$SERVICE"; then
  info "$SERVICE is running and will start on every boot."
  echo "    logs:   journalctl -u $SERVICE -f"
  sudo journalctl -u "$SERVICE" -n 12 --no-pager -o cat | grep -E "module|MiniBot running" || true
else
  sudo journalctl -u "$SERVICE" -n 20 --no-pager || true
  die "$SERVICE failed to start (log above)."
fi

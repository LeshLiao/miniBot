#!/usr/bin/env bash
# Remove the systemd service. Leaves the project folder (.env, state, workspace) untouched.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

unit="/etc/systemd/system/$SERVICE.service"
if [ -f "$unit" ]; then
  sudo systemctl disable --now "$SERVICE" >/dev/null 2>&1 || true
  sudo rm -f "$unit"
  sudo systemctl daemon-reload
  info "Removed $SERVICE."
fi
info "Done. Delete $PROJECT_DIR to remove the rest."

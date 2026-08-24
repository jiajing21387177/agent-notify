#!/usr/bin/env bash
# Remove the agent-notify CLI symlink. Does not delete your config.
set -euo pipefail
rm -f "$HOME/.local/bin/agent-notify"
echo "Removed $HOME/.local/bin/agent-notify"
echo "Config kept at $HOME/.config/agent-notify"
echo "Installed files kept at $HOME/.local/share/agent-notify"
echo "To drop skills: agent-notify skill uninstall --profile"
echo "Or: python3 $HOME/.local/share/agent-notify/agent_notify.py skill uninstall --profile"

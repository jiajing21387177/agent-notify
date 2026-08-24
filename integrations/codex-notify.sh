#!/bin/sh
# Forward Codex notify events to agent-notify, preserving the previous notify target.
set -u
FORWARD="${HOME}/.local/share/agent-notify/integrations/codex-forward.py"
NOTIFY="${HOME}/.local/bin/agent-notify"
python3 "$FORWARD" "$@" >/dev/null 2>&1 &
exec "$NOTIFY" hook --agent codex "$@"

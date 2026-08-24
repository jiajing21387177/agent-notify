#!/usr/bin/env bash
# Install agent-notify for the current user.
#
# One-liner:
#   curl -fsSL https://raw.githubusercontent.com/jiajing21387177/agent-notify/main/install.sh | bash
#
# From a clone:
#   ./install.sh
#   ./install.sh --skill-project
#   ./install.sh --cli-only
set -euo pipefail

REPO="${AGENT_NOTIFY_REPO:-jiajing21387177/agent-notify}"
REF="${AGENT_NOTIFY_REF:-main}"
SHARE="${AGENT_NOTIFY_SHARE:-$HOME/.local/share/agent-notify}"

log() { printf 'agent-notify: %s\n' "$*" >&2; }
die() { printf 'agent-notify: %s\n' "$*" >&2; exit 1; }

need_python() {
  if command -v python3 >/dev/null 2>&1; then
    return 0
  fi
  die "python3 is required. Install Python 3.9+ and re-run."
}

script_dir() {
  # When piped to bash, BASH_SOURCE may be empty or /dev/fd/*.
  local src="${BASH_SOURCE[0]:-}"
  if [[ -z "$src" || "$src" == /dev/fd/* || "$src" == /proc/self/fd/* ]]; then
    printf ''
    return
  fi
  cd "$(dirname "$src")" && pwd
}

is_checkout() {
  local dir="$1"
  [[ -n "$dir" && -f "$dir/agent_notify.py" && -f "$dir/skill/SKILL.md" ]]
}

copy_tree() {
  local src="$1"
  local dest="$2"
  mkdir -p "$dest/skill" "$dest/integrations"
  cp "$src/agent_notify.py" "$dest/agent_notify.py"
  cp "$src/skill/SKILL.md" "$dest/skill/SKILL.md"
  cp "$src/config.example.yaml" "$dest/config.example.yaml"
  cp "$src/integrations/codex-notify.sh" "$dest/integrations/codex-notify.sh"
  cp "$src/integrations/codex-forward.py" "$dest/integrations/codex-forward.py"
  if [[ -f "$src/README.md" ]]; then
    cp "$src/README.md" "$dest/README.md"
  fi
  chmod +x "$dest/agent_notify.py" "$dest/integrations/codex-notify.sh" "$dest/integrations/codex-forward.py"
}

fetch_release() {
  local tmp
  tmp="$(mktemp -d)"
  CLEANUP="$tmp"

  if command -v git >/dev/null 2>&1; then
    log "cloning github.com/${REPO}@${REF}"
    git clone --depth 1 --branch "$REF" "https://github.com/${REPO}.git" "$tmp/src"
    printf '%s' "$tmp/src"
    return
  fi

  if command -v curl >/dev/null 2>&1; then
    log "downloading github.com/${REPO}@${REF} tarball"
    curl -fsSL "https://github.com/${REPO}/archive/refs/heads/${REF}.tar.gz" | tar -xz -C "$tmp"
    local extracted
    extracted="$(find "$tmp" -maxdepth 1 -type d -name 'agent-notify-*' | head -n 1)"
    [[ -n "$extracted" ]] || die "failed to extract release tarball"
    printf '%s' "$extracted"
    return
  fi

  die "need git or curl to download agent-notify"
}

HERE="$(script_dir)"
CLEANUP=""
if is_checkout "$HERE"; then
  SRC="$HERE"
  log "installing from checkout $SRC"
else
  need_python
  SRC="$(fetch_release)"
fi

need_python
copy_tree "$SRC" "$SHARE"
log "files copied to $SHARE"
if [[ -n "$CLEANUP" ]]; then
  rm -rf "$CLEANUP"
fi

forwarded=()
for arg in "$@"; do
  if [[ "$arg" == "--skill-project" ]]; then
    forwarded+=(--project)
  else
    forwarded+=("$arg")
  fi
done

if ((${#forwarded[@]})); then
  exec python3 "$SHARE/agent_notify.py" install "${forwarded[@]}"
else
  exec python3 "$SHARE/agent_notify.py" install
fi

# agent-notify

Desktop + sound notifications for AI coding agents.

```text
Claude Code ─┐
Codex ───────┤
Gemini ──────┼──► agent-notify ──► macOS / Windows / Linux / WSL
Grok ────────┘
```

Agents call one command. They do not need to know how your OS plays sound.

```bash
agent-notify approval --agent claude --message "Need approval for database migration"
agent-notify done --agent codex --message "Order service refactoring completed"
agent-notify error --agent grok --message "Typecheck failed after retry"
```

Requires **Python 3.9+**. No pip packages.

## Install

### One-liner

```bash
curl -fsSL https://raw.githubusercontent.com/jiajing21387177/agent-notify/main/install.sh | bash
```

That installs the CLI onto `PATH`, writes `~/.config/agent-notify/config.yaml` if missing, wires available agent hooks, and installs the **profile** skill (`~/.claude/skills`, `~/.grok/skills`, …).

### From a clone

```bash
git clone https://github.com/jiajing21387177/agent-notify.git
cd agent-notify
./install.sh
```

### Options

```bash
./install.sh --cli-only              # binary + PATH only
./install.sh --no-hooks              # skip Claude / Gemini / Codex / Grok hooks
./install.sh --no-skills             # skip skill install
./install.sh --skill-project         # also copy the skill into the current repo
./install.sh --project               # same: project skill in $PWD
```

`install.sh` forwards extra flags to `agent-notify install`.

After install:

```bash
which agent-notify
agent-notify doctor
agent-notify test approval
```

If the command is missing, open a new terminal or `source ~/.zshrc` / `source ~/.bashrc`.

## Skills

Two layers:

1. **CLI + hooks** (machine-level) — still notify if the model forgets
2. **Skill** — tells the model *when* to call `agent-notify`

### Profile (all projects on this machine)

```bash
agent-notify skill install --profile
```

Links into:

- `~/.claude/skills/agent-notify`
- `~/.grok/skills/agent-notify`
- `~/.gemini/skills/agent-notify`
- `~/.agents/skills/agent-notify`
- `~/.cursor/skills/agent-notify`

Codex also gets a `[[skills.config]]` entry in `~/.codex/config.toml` when that file exists.

### Project (commit with the repo)

```bash
cd /path/to/your/repo
agent-notify skill install --project
```

Copies `SKILL.md` into:

- `.agents/skills/agent-notify/`
- `.claude/skills/agent-notify/`
- `.grok/skills/agent-notify/`
- `.gemini/skills/agent-notify/`
- `.cursor/skills/agent-notify/`

If `AGENTS.md`, `CLAUDE.md`, or `GEMINI.md` already exist, a short marked block is appended. Those copies are safe to commit so teammates’ agents pick up the skill even before they install the CLI (the command itself still needs to be installed to actually ding).

Both:

```bash
agent-notify skill install --profile --project
agent-notify skill status
agent-notify skill uninstall --project
agent-notify skill uninstall --profile
```

## CLI

```bash
agent-notify approval
agent-notify done
agent-notify error
agent-notify info
```

| Flag | Meaning |
| --- | --- |
| `--agent NAME` | `claude`, `codex`, `gemini`, `grok`, … |
| `--message TEXT` | Banner body |
| `--title TEXT` | Override title |
| `--silent` | No sound |
| `--no-desktop` | No banner |
| `--force` | Bypass throttle |
| `--strict` | Exit non-zero if notify fails |

Notification is **best-effort**. Without `--strict`, failures exit 0 so an agent task is not aborted.

| Event | Desktop | Sound |
| --- | --- | --- |
| `approval` | yes | Glass (macOS) / notify sound |
| `error` | yes | Basso |
| `done` | yes | Tink (short). Several agents finishing at once only chime once |
| `info` | yes | off by default |

## Config

`~/.config/agent-notify/config.yaml`

```yaml
events:
  approval:
    sound: true
    desktop: true
    sound_name: Glass
  done:
    sound: true
    desktop: true
    sound_name: Tink
  info:
    sound: false
    desktop: true
```

```bash
agent-notify config
agent-notify config edit
```

Custom sounds: drop `approval.wav` / `done.wav` / `error.wav` in `~/.config/agent-notify/sounds/`.

## Hooks

Installed by default (`./install.sh`). Skip with `--no-hooks`.

- **Claude Code** — `Notification`, `PermissionRequest`, `TaskCompleted`, `StopFailure`, `Elicitation` in `~/.claude/settings.json`. Not `Stop` (too noisy).
- **Grok** — `~/.grok/hooks/agent-notify.json`
- **Gemini CLI** — `Notification` in `~/.gemini/settings.json`
- **Codex** — wraps `notify` in `~/.codex/config.toml` and keeps any previous notify target (for example Computer Use)

Duplicate model+hook notifications are throttled.

## Platform

| Host | Desktop | Sound |
| --- | --- | --- |
| macOS | `osascript` | `afplay` + system sounds |
| Windows | PowerShell toast | Windows notify wav |
| WSL | `powershell.exe` on the Windows host | Windows sounds, not Linux pulse |
| Linux | `notify-send` | `paplay` / `canberra-gtk-play` |

## Uninstall

```bash
./uninstall.sh
agent-notify skill uninstall --profile
```

Config in `~/.config/agent-notify` is kept.

## License

MIT

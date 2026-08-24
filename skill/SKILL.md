---
name: agent-notify
description: Notify the human via desktop banner and sound when you need approval, finish a main task, hit an unrecoverable error, or need information. Use whenever the user may have stepped away from the computer.
---

# agent-notify

The user often leaves the machine while you work. When they need to come back, call `agent-notify`. Do not wait for them to notice the terminal.

This is a local CLI. You do not need to know how macOS, Windows, WSL, or Linux play sound. Just run the command.

Notification is best-effort. The command itself already swallows notification failures and exits 0. Never abort the user's task because notify failed.

## When to notify

### Approval — highest priority

Call this when you cannot continue without a human:

- Destructive or hard-to-undo action needs confirmation
- Package install, migration, deploy, or similar needs approval
- You need the user to choose between meaningful options
- You are blocked on missing credentials, secrets, or private info

```bash
agent-notify approval --agent <agent> --message "<short reason>"
```

### Done — normal priority

Call this once when the **main user-requested task** is finished, not after every small step.

```bash
agent-notify done --agent <agent> --message "<one-line summary>"
```

### Error — highest priority

Call this when you are stuck and cannot usefully continue.

```bash
agent-notify error --agent <agent> --message "<short error summary>"
```

### Info — low priority, no sound by default

Optional status that is useful if the user is away, but not urgent.

```bash
agent-notify info --agent <agent> --message "<short status>"
```

## Agent names

Use the CLI you are:

| You are        | `--agent` |
| -------------- | --------- |
| Claude Code    | `claude`  |
| Codex          | `codex`   |
| Gemini CLI     | `gemini`  |
| Grok           | `grok`    |

If unsure, omit `--agent`.

## Message style

Keep `--message` to one short sentence. Write it so a person glancing at a banner understands what to do.

Good:

```bash
agent-notify approval --agent claude --message "需要批准执行 database migration"
agent-notify done --agent codex --message "Order service refactoring completed"
agent-notify error --agent grok --message "Typecheck failed after retry"
```

Bad: pasting logs, stack traces, or a full report.

## Do not spam

- One `done` at the end of the overall task, not after every file edit
- Do not send `info` in a loop
- If you already notified `approval` for the same decision, do not send it again immediately
- Lifecycle hooks may also notify; duplicate suppression is built in, so still call notify when *you* need the human

## Do not

- Implement your own `osascript`, `afplay`, `notify-send`, or PowerShell toast
- Treat a notify failure as a task failure
- Call `done` when you are still waiting on the user

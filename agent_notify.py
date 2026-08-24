#!/usr/bin/env python3
"""agent-notify — machine-level desktop + sound notifications for AI coding agents.

Best-effort: notification failures never fail the caller unless --strict is set.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

VERSION = "1.1.0"

INSTALL_ROOT = Path.home() / ".local" / "share" / "agent-notify"
CONFIG_DIR = Path.home() / ".config" / "agent-notify"
CACHE_DIR = Path.home() / ".cache" / "agent-notify"
BIN_DIR = Path.home() / ".local" / "bin"
CONFIG_PATH = CONFIG_DIR / "config.yaml"
STATE_PATH = CACHE_DIR / "state.json"
LOG_PATH = CACHE_DIR / "agent-notify.log"
SOUNDS_DIR = CONFIG_DIR / "sounds"
CODEX_ORIGINAL_PATH = CONFIG_DIR / "codex-original-notify.json"

EVENTS = ("approval", "done", "error", "info")
HOOK_CMD_MARKER = "agent-notify hook"

DEFAULT_TITLES = {
    "approval": "Waiting for your approval",
    "done": "Task completed",
    "error": "Agent encountered an error",
    "info": "Agent update",
}

AGENT_DISPLAY = {
    "claude": "Claude Code",
    "codex": "Codex",
    "gemini": "Gemini CLI",
    "grok": "Grok",
    "cursor": "Cursor",
}

EVENT_EMOJI = {
    "approval": "🔔",
    "done": "✅",
    "error": "⚠️",
    "info": "ℹ️",
}

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "events": {
        "approval": {
            "sound": True,
            "desktop": True,
            "sound_name": "Glass",
        },
        "done": {
            "sound": True,
            "desktop": True,
            "sound_name": "Tink",
        },
        "error": {
            "sound": True,
            "desktop": True,
            "sound_name": "Basso",
        },
        "info": {
            "sound": False,
            "desktop": True,
            "sound_name": "Purr",
        },
    },
    "throttle": {
        "duplicate_window_seconds": 45,
        "sound_cooldown_seconds": {
            "approval": 8,
            "error": 8,
            "done": 12,
            "info": 30,
        },
        "desktop_cooldown_seconds": {
            "approval": 0,
            "error": 0,
            "done": 8,
            "info": 20,
        },
    },
    "agent_names": dict(AGENT_DISPLAY),
}

MAC_SYSTEM_SOUNDS = Path("/System/Library/Sounds")


# ---------------------------------------------------------------------------
# tiny YAML (mappings / scalars only — enough for this config)
# ---------------------------------------------------------------------------

def _parse_scalar(raw: str) -> Any:
    s = raw.strip()
    if s in ("", "~", "null"):
        return None
    if s.lower() == "true":
        return True
    if s.lower() == "false":
        return False
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    try:
        if s.startswith("0") and s not in ("0", "0.0") and "." not in s:
            return s
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        return s


def parse_simple_yaml(text: str) -> dict[str, Any]:
    lines: list[tuple[int, str]] = []
    for raw in text.splitlines():
        if (not raw.strip()) or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        lines.append((indent, raw.strip()))

    def parse_block(index: int, indent: int) -> tuple[dict[str, Any], int]:
        result: dict[str, Any] = {}
        while index < len(lines):
            i, content = lines[index]
            if i < indent:
                break
            if i > indent:
                index += 1
                continue
            if ":" not in content:
                index += 1
                continue
            key, rest = content.split(":", 1)
            key = key.strip()
            rest = rest.strip()
            if rest:
                result[key] = _parse_scalar(rest)
                index += 1
            else:
                child, index = parse_block(index + 1, i + 2)
                result[key] = child
        return result, index

    data, _ = parse_block(0, 0)
    return data


def dump_simple_yaml(data: dict[str, Any], indent: int = 0) -> str:
    lines: list[str] = []
    pad = "  " * indent
    for key, value in data.items():
        if isinstance(value, dict):
            lines.append(f"{pad}{key}:")
            lines.append(dump_simple_yaml(value, indent + 1).rstrip("\n"))
        elif isinstance(value, bool):
            lines.append(f"{pad}{key}: {'true' if value else 'false'}")
        elif value is None:
            lines.append(f"{pad}{key}: null")
        elif isinstance(value, str):
            if any(ch in value for ch in ":#\n\"'"):
                escaped = value.replace("\\", "\\\\").replace('"', '\\"')
                lines.append(f'{pad}{key}: "{escaped}"')
            else:
                lines.append(f"{pad}{key}: {value}")
        else:
            lines.append(f"{pad}{key}: {value}")
    return "\n".join(lines) + "\n"


def deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


# ---------------------------------------------------------------------------
# filesystem helpers
# ---------------------------------------------------------------------------

def ensure_dirs() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    SOUNDS_DIR.mkdir(parents=True, exist_ok=True)
    BIN_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> dict[str, Any]:
    ensure_dirs()
    if not CONFIG_PATH.exists():
        return json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        user = parse_simple_yaml(CONFIG_PATH.read_text(encoding="utf-8"))
        return deep_merge(DEFAULT_CONFIG, user)
    except Exception as exc:
        log(f"config parse failed, using defaults: {exc}")
        return json.loads(json.dumps(DEFAULT_CONFIG))


def write_default_config(force: bool = False) -> None:
    ensure_dirs()
    if CONFIG_PATH.exists() and not force:
        return
    CONFIG_PATH.write_text(
        "# agent-notify configuration\n"
        "# See README: ~/.local/share/agent-notify/README.md\n\n"
        + dump_simple_yaml(DEFAULT_CONFIG),
        encoding="utf-8",
    )


def log(message: str) -> None:
    try:
        ensure_dirs()
        line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {message}\n"
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(line)
        if LOG_PATH.stat().st_size > 1_000_000:
            rotated = LOG_PATH.with_suffix(".log.old")
            LOG_PATH.replace(rotated)
    except Exception:
        pass


def flock_state():
    ensure_dirs()
    lock_path = CACHE_DIR / "state.lock"
    fh = lock_path.open("a+")
    try:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
    except Exception:
        pass
    return fh


def load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return {"identities": {}, "sounds": {}, "desktops": {}}
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"identities": {}, "sounds": {}, "desktops": {}}
        data.setdefault("identities", {})
        data.setdefault("sounds", {})
        data.setdefault("desktops", {})
        return data
    except Exception:
        return {"identities": {}, "sounds": {}, "desktops": {}}


def save_state(state: dict[str, Any]) -> None:
    cutoff = time.time() - 3600
    for bucket in ("identities", "sounds", "desktops"):
        state[bucket] = {
            k: v for k, v in state.get(bucket, {}).items() if float(v) >= cutoff
        }
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    tmp.replace(STATE_PATH)


# ---------------------------------------------------------------------------
# environment / platform
# ---------------------------------------------------------------------------

def is_wsl() -> bool:
    if os.environ.get("WSL_DISTRO_NAME"):
        return True
    try:
        return "microsoft" in Path("/proc/version").read_text(encoding="utf-8").lower()
    except Exception:
        return False


def detect_platform() -> str:
    system = platform.system().lower()
    if system == "darwin":
        return "macos"
    if system == "windows" or os.name == "nt":
        return "windows"
    if system == "linux":
        if is_wsl() and shutil.which("powershell.exe"):
            return "wsl-windows"
        return "linux"
    return system or "unknown"


def detect_agent(explicit: str | None) -> str:
    if explicit:
        return explicit.strip().lower()
    env = os.environ
    if env.get("GROK_SESSION_ID") or env.get("GROK_HOOK_EVENT"):
        return "grok"
    if env.get("GEMINI_SESSION_ID") or env.get("GEMINI_PROJECT_DIR"):
        return "gemini"
    if env.get("CODEX_THREAD_ID") or env.get("CODEX_SANDBOX_NETWORK") or env.get("CODEX_CI"):
        return "codex"
    if env.get("CLAUDE_CODE") or env.get("CLAUDECODE") or env.get("CLAUDE_PLUGIN_ROOT"):
        return "claude"
    # Grok also sets CLAUDE_PROJECT_DIR; check last and only if no grok vars.
    if env.get("CLAUDE_PROJECT_DIR") and not env.get("GROK_WORKSPACE_ROOT"):
        return "claude"
    return "agent"


def display_agent_name(agent: str, config: dict[str, Any]) -> str:
    names = config.get("agent_names") or AGENT_DISPLAY
    return str(names.get(agent, agent.title() if agent else "Agent"))


def source_root() -> Path:
    here = Path(__file__).resolve().parent
    if (here / "skill" / "SKILL.md").is_file():
        return here
    return INSTALL_ROOT


def skill_source() -> Path:
    return source_root() / "skill"


def cli_path() -> Path:
    linked = BIN_DIR / "agent-notify"
    if linked.exists():
        return linked
    return source_root() / "agent_notify.py"


PROFILE_SKILL_DIRS = [
    Path.home() / ".claude" / "skills" / "agent-notify",
    Path.home() / ".grok" / "skills" / "agent-notify",
    Path.home() / ".gemini" / "skills" / "agent-notify",
    Path.home() / ".agents" / "skills" / "agent-notify",
    Path.home() / ".cursor" / "skills" / "agent-notify",
]

PROJECT_SKILL_RELATIVE = [
    Path(".agents") / "skills" / "agent-notify",
    Path(".claude") / "skills" / "agent-notify",
    Path(".grok") / "skills" / "agent-notify",
    Path(".gemini") / "skills" / "agent-notify",
    Path(".cursor") / "skills" / "agent-notify",
]

PROJECT_DOC_FILES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")
PROJECT_DOC_MARKER_START = "<!-- agent-notify -->"
PROJECT_DOC_MARKER_END = "<!-- /agent-notify -->"
PROJECT_DOC_BLOCK = """<!-- agent-notify -->
When you need the user to come back to the computer, run `agent-notify`.

- Waiting for approval: `agent-notify approval --agent <agent> --message "<short reason>"`
- Main task finished: `agent-notify done --agent <agent> --message "<one-line summary>"`
- Stuck: `agent-notify error --agent <agent> --message "<short error>"`

See the `agent-notify` skill. Notification is best-effort and must not fail the task.
<!-- /agent-notify -->
"""


# ---------------------------------------------------------------------------
# identity / throttle
# ---------------------------------------------------------------------------

def normalize_message(message: str) -> str:
    return " ".join((message or "").strip().lower().split())[:240]


def identity_key(event: str, agent: str, cwd: str, message: str) -> str:
    raw = f"{event}|{agent}|{cwd}|{normalize_message(message)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def throttle_decision(
    config: dict[str, Any],
    event: str,
    agent: str,
    cwd: str,
    message: str,
    force: bool,
) -> tuple[bool, bool, bool]:
    """Return (send_desktop, play_sound, record_identity). False,False means drop."""
    throttle = config.get("throttle") or {}
    dup_window = float(throttle.get("duplicate_window_seconds", 45))
    sound_cd_map = throttle.get("sound_cooldown_seconds") or {}
    desk_cd_map = throttle.get("desktop_cooldown_seconds") or {}
    sound_cd = float(sound_cd_map.get(event, 10))
    desk_cd = float(desk_cd_map.get(event, 0))

    ident = identity_key(event, agent, cwd, message)
    now = time.time()
    if event in ("done", "info"):
        sound_key = f"sound:{event}"
    else:
        sound_key = f"sound:{event}:{agent}"
    desk_key = f"desktop:{event}:{agent}:{cwd}"
    lock = flock_state()
    try:
        state = load_state()
        send_desktop = True
        play_sound = True
        if not force:
            last_ident = float(state["identities"].get(ident, 0))
            if dup_window > 0 and now - last_ident < dup_window:
                log(f"suppress duplicate {event} agent={agent} ident={ident}")
                return False, False, False

            last_sound = float(state["sounds"].get(sound_key, 0))
            if sound_cd > 0 and now - last_sound < sound_cd:
                play_sound = False

            last_desk = float(state["desktops"].get(desk_key, 0))
            if desk_cd > 0 and now - last_desk < desk_cd:
                send_desktop = False

            if not send_desktop and not play_sound:
                return False, False, False

        state["identities"][ident] = now
        if play_sound:
            state["sounds"][sound_key] = now
        if send_desktop:
            state["desktops"][desk_key] = now
        save_state(state)
        return send_desktop, play_sound, True
    finally:
        try:
            lock.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# backends
# ---------------------------------------------------------------------------

def applescript_escape(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace('"', '\\"')


def resolve_sound_file(event: str, event_cfg: dict[str, Any]) -> Path | None:
    explicit = event_cfg.get("sound_file")
    if explicit:
        path = Path(os.path.expanduser(str(explicit)))
        if path.exists():
            return path
    for name in (f"{event}.wav", f"{event}.aiff", f"{event}.mp3"):
        candidate = SOUNDS_DIR / name
        if candidate.exists():
            return candidate
    sound_name = event_cfg.get("sound_name")
    if sound_name:
        mac = MAC_SYSTEM_SOUNDS / f"{sound_name}.aiff"
        if mac.exists():
            return mac
        user_sound = Path.home() / "Library" / "Sounds" / f"{sound_name}.wav"
        if user_sound.exists():
            return user_sound
        user_aiff = Path.home() / "Library" / "Sounds" / f"{sound_name}.aiff"
        if user_aiff.exists():
            return user_aiff
    return None


def play_sound_macos(event_cfg: dict[str, Any], event: str) -> None:
    sound_file = resolve_sound_file(event, event_cfg)
    if sound_file and shutil.which("afplay"):
        subprocess.Popen(
            ["afplay", str(sound_file)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return
    sound_name = event_cfg.get("sound_name") or "Tink"
    # Fallback: play the system sound file if named.
    mac = MAC_SYSTEM_SOUNDS / f"{sound_name}.aiff"
    if mac.exists() and shutil.which("afplay"):
        subprocess.Popen(
            ["afplay", str(mac)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def desktop_macos(title: str, message: str, sound_name: str | None) -> None:
    # Sound is handled separately so throttle can suppress audio independently
    # of the banner. Keep the notification itself silent.
    script = (
        f'display notification "{applescript_escape(message)}" '
        f'with title "{applescript_escape(title)}"'
    )
    subprocess.run(
        ["osascript", "-e", script],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=8,
    )


def desktop_linux(title: str, message: str) -> None:
    if shutil.which("notify-send"):
        subprocess.run(
            ["notify-send", title, message, "--app-name=agent-notify"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
        )
        return
    raise RuntimeError("notify-send not found")


def play_sound_linux(event_cfg: dict[str, Any], event: str) -> None:
    sound_file = resolve_sound_file(event, event_cfg)
    for player in ("paplay", "pw-play", "canberra-gtk-play", "aplay", "ffplay"):
        if not shutil.which(player):
            continue
        if player == "canberra-gtk-play":
            cmd = [player, "-i", "message-new-instant"]
        elif player == "ffplay" and sound_file:
            cmd = [player, "-nodisp", "-autoexit", "-loglevel", "quiet", str(sound_file)]
        elif sound_file:
            cmd = [player, str(sound_file)]
        else:
            continue
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return


def _powershell_exe() -> str | None:
    return shutil.which("powershell.exe") or shutil.which("powershell")


def desktop_windows(title: str, message: str) -> None:
    ps = _powershell_exe()
    if not ps:
        raise RuntimeError("powershell not found")
    title_b64 = __import__("base64").b64encode(title.encode("utf-8")).decode("ascii")
    msg_b64 = __import__("base64").b64encode(message.encode("utf-8")).decode("ascii")
    script = f"""
$title = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{title_b64}'))
$msg = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{msg_b64}'))
try {{
  [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
  $xml = New-Object Windows.Data.Xml.Dom.XmlDocument
  $template = @"
<toast><visual><binding template="ToastGeneric"><text>$title</text><text>$msg</text></binding></visual></toast>
"@
  $xml.LoadXml($template)
  $toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
  [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('agent-notify').Show($toast)
}} catch {{
  Add-Type -AssemblyName System.Windows.Forms | Out-Null
  $n = New-Object System.Windows.Forms.NotifyIcon
  $n.Icon = [System.Drawing.SystemIcons]::Information
  $n.Visible = $true
  $n.ShowBalloonTip(5000, $title, $msg, [System.Windows.Forms.ToolTipIcon]::Info)
  Start-Sleep -Milliseconds 800
  $n.Dispose()
}}
"""
    subprocess.run(
        [ps, "-NoProfile", "-NonInteractive", "-Command", script],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=15,
    )


def play_sound_windows(event_cfg: dict[str, Any], event: str) -> None:
    ps = _powershell_exe()
    if not ps:
        return
    sound_file = resolve_sound_file(event, event_cfg)
    wav = str(sound_file) if sound_file else r"C:\Windows\Media\Windows Notify System Generic.wav"
    # In WSL, convert path if wslpath exists
    if is_wsl() and sound_file and shutil.which("wslpath"):
        try:
            wav = subprocess.check_output(
                ["wslpath", "-w", str(sound_file)], text=True, timeout=3
            ).strip()
        except Exception:
            wav = r"C:\Windows\Media\Windows Notify System Generic.wav"
    if event == "error":
        wav_fallback = r"C:\Windows\Media\Windows Foreground.wav"
    elif event == "approval":
        wav_fallback = r"C:\Windows\Media\Windows Notify System Generic.wav"
    else:
        wav_fallback = r"C:\Windows\Media\Windows Notify.wav"
    script = f"""
$paths = @({json.dumps(wav)}, {json.dumps(wav_fallback)})
foreach ($p in $paths) {{
  if (Test-Path $p) {{
    (New-Object Media.SoundPlayer $p).PlaySync()
    break
  }}
}}
[console]::Beep(880, 180) | Out-Null
"""
    subprocess.Popen(
        [ps, "-NoProfile", "-NonInteractive", "-Command", script],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def dispatch_notify(
    plat: str,
    title: str,
    message: str,
    event: str,
    event_cfg: dict[str, Any],
    send_desktop: bool,
    play_sound: bool,
) -> None:
    if plat == "macos":
        if send_desktop:
            desktop_macos(title, message, None)
        if play_sound:
            play_sound_macos(event_cfg, event)
        return
    if plat in ("windows", "wsl-windows"):
        if send_desktop:
            desktop_windows(title, message)
        if play_sound:
            play_sound_windows(event_cfg, event)
        return
    if plat == "linux":
        if send_desktop:
            desktop_linux(title, message)
        if play_sound:
            play_sound_linux(event_cfg, event)
        return
    raise RuntimeError(f"unsupported platform: {plat}")


# ---------------------------------------------------------------------------
# core notify
# ---------------------------------------------------------------------------

def notify(
    event: str,
    *,
    agent: str = "agent",
    message: str = "",
    title: str | None = None,
    silent: bool = False,
    no_desktop: bool = False,
    force: bool = False,
    cwd: str | None = None,
    source: str = "cli",
    quiet: bool = False,
    strict: bool = False,
) -> int:
    try:
        return _notify_inner(
            event,
            agent=agent,
            message=message,
            title=title,
            silent=silent,
            no_desktop=no_desktop,
            force=force,
            cwd=cwd,
            source=source,
            quiet=quiet,
        )
    except SystemExit as exc:
        code = int(exc.code or 0)
        return 1 if strict and code else 0 if not strict else code
    except Exception as exc:
        log(f"notify failed: {exc}")
        if not quiet:
            print(f"agent-notify: failed ({exc})", file=sys.stderr)
        return 1 if strict else 0


def _notify_inner(
    event: str,
    *,
    agent: str,
    message: str,
    title: str | None,
    silent: bool,
    no_desktop: bool,
    force: bool,
    cwd: str | None,
    source: str,
    quiet: bool,
) -> int:
    if event not in EVENTS:
        if not quiet:
            print(f"agent-notify: unknown event {event!r}; ignored", file=sys.stderr)
        return 0

    config = load_config()
    if not config.get("enabled", True) and not force:
        log(f"disabled; skip {event}")
        return 0

    event_cfg = dict((config.get("events") or {}).get(event) or {})
    agent = (agent or "agent").strip().lower()
    cwd = cwd or os.getcwd()
    body = (message or "").strip() or DEFAULT_TITLES[event]
    display = display_agent_name(agent, config)
    emoji = EVENT_EMOJI.get(event, "🔔")
    banner = title.strip() if title else f"{emoji} {display}"

    want_desktop = bool(event_cfg.get("desktop", True)) and not no_desktop
    want_sound = bool(event_cfg.get("sound", event != "info")) and not silent

    send_desktop, play_sound, _ = throttle_decision(
        config, event, agent, cwd, body, force=force
    )
    send_desktop = send_desktop and want_desktop
    play_sound = play_sound and want_sound

    if not send_desktop and not play_sound:
        log(f"throttled {event} agent={agent} source={source}")
        if not quiet:
            print(f"agent-notify: throttled {event} ({display})", file=sys.stderr)
        return 0

    plat = detect_platform()
    dispatch_notify(plat, banner, body, event, event_cfg, send_desktop, play_sound)
    log(
        f"sent event={event} agent={agent} source={source} "
        f"desktop={send_desktop} sound={play_sound} plat={plat}"
    )
    if not quiet:
        extras = []
        if send_desktop:
            extras.append("desktop")
        if play_sound:
            extras.append("sound")
        print(
            f"agent-notify: {event} → {display} ({', '.join(extras) or 'suppressed'})",
            file=sys.stderr,
        )
    return 0


# ---------------------------------------------------------------------------
# hook adapter
# ---------------------------------------------------------------------------

def _first(*values: Any) -> Any:
    for value in values:
        if value is None:
            continue
        if value == "":
            continue
        return value
    return None


def _read_hook_payload(argv: list[str]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    stdin_data = ""
    if not sys.stdin.isatty():
        try:
            stdin_data = sys.stdin.read()
        except Exception:
            stdin_data = ""
    if stdin_data.strip():
        try:
            parsed = json.loads(stdin_data)
            if isinstance(parsed, dict):
                payload = parsed
        except json.JSONDecodeError:
            pass
    if payload:
        return payload
    for arg in reversed(argv):
        text = arg.strip()
        if not text.startswith("{"):
            continue
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return {}


def map_hook_event(payload: dict[str, Any]) -> tuple[str | None, str]:
    event_name = str(
        _first(
            payload.get("hook_event_name"),
            payload.get("hookEventName"),
            payload.get("type"),
            "",
        )
        or ""
    )
    ntype = str(
        _first(
            payload.get("notification_type"),
            payload.get("notificationType"),
            "",
        )
        or ""
    )
    message = str(
        _first(
            payload.get("message"),
            payload.get("last-assistant-message"),
            payload.get("lastAssistantMessage"),
            payload.get("errorDetails"),
            payload.get("error"),
            payload.get("reason"),
            "",
        )
        or ""
    )
    if isinstance(payload.get("details"), dict):
        details = payload["details"]
        message = message or str(details.get("message") or details.get("tool") or "")

    key = event_name.replace("-", "_").replace(" ", "_").lower()
    nkey = ntype.replace("-", "_").replace(" ", "").lower()

    if key in {"agent_turn_complete", "turn_complete", "task_complete"}:
        return "done", message or DEFAULT_TITLES["done"]
    if key in {"approval_requested", "request_approval", "approval"}:
        return "approval", message or DEFAULT_TITLES["approval"]

    if key in {"notification"}:
        if nkey in {
            "permission_prompt",
            "toolpermission",
            "tool_permission",
            "elicitation",
            "permissionprompt",
        } or "permission" in nkey or "approval" in nkey:
            return "approval", message or DEFAULT_TITLES["approval"]
        if nkey in {"idle_prompt", "idleprompt", "task_complete", "taskcompleted"}:
            return "done", message or "Agent is waiting for you"
        if "error" in nkey:
            return "error", message or DEFAULT_TITLES["error"]
        if nkey:
            return "info", message or ntype
        return "info", message or DEFAULT_TITLES["info"]

    if key in {
        "permissionrequest",
        "permission_request",
        "elicitation",
        "permissiondenied",
        "permission_denied",
    }:
        return "approval", message or DEFAULT_TITLES["approval"]

    if key in {"taskcompleted", "task_completed", "teammateidle", "teammate_idle"}:
        return "done", message or DEFAULT_TITLES["done"]

    if key in {"stopfailure", "stop_failure", "posttoolusefailure"}:
        return "error", message or DEFAULT_TITLES["error"]

    # Ignore per-turn Stop / AfterAgent / Session* to avoid spam.
    return None, message


def cmd_hook(args: argparse.Namespace, extra: list[str]) -> int:
    payload = _read_hook_payload(extra)
    event, message = map_hook_event(payload)
    if not event:
        log(f"hook ignored keys={list(payload)[:8]}")
        return 0
    cwd = str(_first(payload.get("cwd"), payload.get("workspaceRoot"), os.getcwd()))
    agent = detect_agent(args.agent)
    if args.message:
        message = args.message
    return notify(
        event,
        agent=agent,
        message=message,
        title=args.title,
        silent=args.silent,
        no_desktop=args.no_desktop,
        force=args.force,
        cwd=cwd,
        source="hook",
        quiet=True,
        strict=args.strict,
    )


# ---------------------------------------------------------------------------
# install / doctor / config
# ---------------------------------------------------------------------------

def hook_command() -> str:
    return f"{cli_path()} hook"


def _replace_or_add_hook_group(
    hooks_obj: dict[str, Any], event: str, matcher: str | None, command: str, timeout: Any
) -> None:
    groups = list(hooks_obj.get(event) or [])
    kept = []
    for group in groups:
        inner = []
        for handler in group.get("hooks") or []:
            cmd = str(handler.get("command") or "")
            if HOOK_CMD_MARKER in cmd:
                continue
            inner.append(handler)
        if inner:
            new_group = dict(group)
            new_group["hooks"] = inner
            kept.append(new_group)
    handler = {"type": "command", "command": command, "timeout": timeout}
    group: dict[str, Any] = {"hooks": [handler]}
    if matcher:
        group["matcher"] = matcher
    kept.append(group)
    hooks_obj[event] = kept


def install_claude_hooks(command: str) -> str:
    settings_path = Path.home() / ".claude" / "settings.json"
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if settings_path.exists():
        try:
            data = json.loads(settings_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return "claude settings.json is not valid JSON; skipped"
    hooks = data.setdefault("hooks", {})
    _replace_or_add_hook_group(hooks, "Notification", "permission_prompt|idle_prompt", command, 8)
    _replace_or_add_hook_group(hooks, "PermissionRequest", None, command, 8)
    _replace_or_add_hook_group(hooks, "TaskCompleted", None, command, 8)
    _replace_or_add_hook_group(hooks, "StopFailure", None, command, 8)
    _replace_or_add_hook_group(hooks, "Elicitation", None, command, 8)
    settings_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return f"updated {settings_path}"


def install_grok_hooks(command: str) -> str:
    hooks_dir = Path.home() / ".grok" / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    path = hooks_dir / "agent-notify.json"
    data = {
        "hooks": {
            "Notification": [
                {
                    "matcher": "permission_prompt|idle_prompt|task_complete",
                    "hooks": [{"type": "command", "command": command, "timeout": 8}],
                }
            ],
            "StopFailure": [
                {
                    "hooks": [{"type": "command", "command": command, "timeout": 8}],
                }
            ],
        }
    }
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return f"wrote {path}"


def install_gemini_hooks(command: str) -> str:
    settings_path = Path.home() / ".gemini" / "settings.json"
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if settings_path.exists():
        try:
            data = json.loads(settings_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return "gemini settings.json is not valid JSON; skipped"
    hooks = data.setdefault("hooks", {})
    # Gemini timeout is milliseconds.
    _replace_or_add_hook_group(hooks, "Notification", None, command, 8000)
    settings_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return f"updated {settings_path}"


def install_codex_notify() -> str:
    config_path = Path.home() / ".codex" / "config.toml"
    if not config_path.exists():
        return "no ~/.codex/config.toml; skipped"
    text = config_path.read_text(encoding="utf-8")
    wrapper = INSTALL_ROOT / "integrations" / "codex-notify.sh"
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    src_wrapper = source_root() / "integrations" / "codex-notify.sh"
    src_forward = source_root() / "integrations" / "codex-forward.py"
    dest_forward = INSTALL_ROOT / "integrations" / "codex-forward.py"
    if src_wrapper.exists() and src_wrapper.resolve() != wrapper.resolve():
        shutil.copy2(src_wrapper, wrapper)
    if wrapper.exists():
        wrapper.chmod(0o755)
    if src_forward.exists() and src_forward.resolve() != dest_forward.resolve():
        shutil.copy2(src_forward, dest_forward)
    if dest_forward.exists():
        dest_forward.chmod(0o755)

    original_cmd: list[str] | None = None
    if CODEX_ORIGINAL_PATH.exists():
        try:
            original_cmd = json.loads(CODEX_ORIGINAL_PATH.read_text(encoding="utf-8"))
        except Exception:
            original_cmd = None

    import re

    match = re.search(r'(?m)^notify\s*=\s*\[(.*?)\]\s*$', text)
    if match:
        current = match.group(0)
        if "codex-notify.sh" in current:
            pass
        else:
            original_cmd = re.findall(r'"([^"]*)"', match.group(1))
            CODEX_ORIGINAL_PATH.write_text(json.dumps(original_cmd), encoding="utf-8")
            text = re.sub(
                r'(?m)^notify\s*=\s*\[.*?\]\s*$',
                f'notify = ["{wrapper}"]',
                text,
                count=1,
            )
            backup = config_path.with_suffix(".toml.agent-notify.bak")
            if not backup.exists():
                backup.write_text(config_path.read_text(encoding="utf-8"), encoding="utf-8")
            config_path.write_text(text, encoding="utf-8")
    else:
        if not original_cmd:
            original_cmd = []
            CODEX_ORIGINAL_PATH.write_text(json.dumps(original_cmd), encoding="utf-8")
        text = f'notify = ["{wrapper}"]\n\n' + text
        config_path.write_text(text, encoding="utf-8")
    return f"wrapped Codex notify via {wrapper}"


def install_codex_skill(skill_path: Path | None = None) -> str:
    config_path = Path.home() / ".codex" / "config.toml"
    skill = str((skill_path or INSTALL_ROOT / "skill" / "SKILL.md").resolve())
    if not config_path.exists():
        return "no ~/.codex/config.toml; skipped skill"
    text = config_path.read_text(encoding="utf-8")
    if skill in text or "agent-notify/skill/SKILL.md" in text:
        return "codex skill already listed"
    block = (
        "\n[[skills.config]]\n"
        f'path = "{skill}"\n'
        "enabled = true\n"
    )
    config_path.write_text(text.rstrip() + "\n" + block, encoding="utf-8")
    return "added Codex skills.config entry"


def sync_install_root() -> str:
    src = source_root()
    INSTALL_ROOT.mkdir(parents=True, exist_ok=True)
    (INSTALL_ROOT / "skill").mkdir(parents=True, exist_ok=True)
    (INSTALL_ROOT / "integrations").mkdir(parents=True, exist_ok=True)
    if src.resolve() != INSTALL_ROOT.resolve():
        shutil.copy2(src / "agent_notify.py", INSTALL_ROOT / "agent_notify.py")
        skill_md = src / "skill" / "SKILL.md"
        if skill_md.exists():
            shutil.copy2(skill_md, INSTALL_ROOT / "skill" / "SKILL.md")
        example = src / "config.example.yaml"
        if example.exists():
            shutil.copy2(example, INSTALL_ROOT / "config.example.yaml")
        for name in ("codex-notify.sh", "codex-forward.py"):
            item = src / "integrations" / name
            if item.exists():
                shutil.copy2(item, INSTALL_ROOT / "integrations" / name)
    (INSTALL_ROOT / "agent_notify.py").chmod(0o755)
    return f"synced {INSTALL_ROOT}"


def _write_skill_dir(dest_dir: Path, *, link: bool) -> str:
    dest_dir.parent.mkdir(parents=True, exist_ok=True)
    target = INSTALL_ROOT / "skill"
    if link:
        if dest_dir.is_symlink() or dest_dir.exists():
            if dest_dir.is_symlink() and dest_dir.resolve() == target.resolve():
                return f"skill already linked at {dest_dir}"
            if dest_dir.is_symlink():
                dest_dir.unlink()
            elif dest_dir.is_dir() and not any(dest_dir.iterdir()):
                dest_dir.rmdir()
            else:
                return f"left existing {dest_dir} in place"
        dest_dir.symlink_to(target, target_is_directory=True)
        return f"linked {dest_dir}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(skill_source() / "SKILL.md", dest_dir / "SKILL.md")
    return f"copied skill to {dest_dir}"


def _remove_skill_dir(dest_dir: Path) -> str:
    if dest_dir.is_symlink():
        dest_dir.unlink()
        return f"removed link {dest_dir}"
    skill_md = dest_dir / "SKILL.md"
    if dest_dir.is_dir() and skill_md.exists():
        skill_md.unlink()
        leftover = [p for p in dest_dir.iterdir() if p.name != ".DS_Store"]
        if not leftover:
            dest_dir.rmdir()
        return f"removed {dest_dir}"
    return f"no skill at {dest_dir}"


def upsert_project_docs(project: Path) -> list[str]:
    notes = []
    for name in PROJECT_DOC_FILES:
        path = project / name
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        if PROJECT_DOC_MARKER_START in text:
            notes.append(f"{name} already mentions agent-notify")
            continue
        path.write_text(text.rstrip() + "\n\n" + PROJECT_DOC_BLOCK, encoding="utf-8")
        notes.append(f"updated {path}")
    return notes


def strip_project_docs(project: Path) -> list[str]:
    notes = []
    for name in PROJECT_DOC_FILES:
        path = project / name
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        start = text.find(PROJECT_DOC_MARKER_START)
        end = text.find(PROJECT_DOC_MARKER_END)
        if start < 0 or end < 0:
            continue
        end += len(PROJECT_DOC_MARKER_END)
        new = (text[:start] + text[end:]).strip() + "\n"
        path.write_text(new, encoding="utf-8")
        notes.append(f"removed agent-notify block from {path}")
    return notes


def install_profile_skills() -> list[str]:
    notes = [_write_skill_dir(path, link=True) for path in PROFILE_SKILL_DIRS]
    notes.append(install_codex_skill(INSTALL_ROOT / "skill" / "SKILL.md"))
    return notes


def uninstall_profile_skills() -> list[str]:
    return [_remove_skill_dir(path) for path in PROFILE_SKILL_DIRS]


def install_project_skills(project: Path) -> list[str]:
    project = project.resolve()
    notes = [
        _write_skill_dir(project / rel, link=False) for rel in PROJECT_SKILL_RELATIVE
    ]
    notes.extend(upsert_project_docs(project))
    return notes


def uninstall_project_skills(project: Path) -> list[str]:
    project = project.resolve()
    notes = [_remove_skill_dir(project / rel) for rel in PROJECT_SKILL_RELATIVE]
    notes.extend(strip_project_docs(project))
    return notes


def install_path_snippet() -> list[str]:
    marker = "# >>> agent-notify >>>"
    snippet = (
        "\n# >>> agent-notify >>>\n"
        "case \":$PATH:\" in\n"
        '  *:"$HOME/.local/bin":*) ;;\n'
        '  *) export PATH="$HOME/.local/bin:$PATH" ;;\n'
        "esac\n"
        "# <<< agent-notify <<<\n"
    )
    notes = []
    for name in (".zshrc", ".bashrc", ".bash_profile"):
        path = Path.home() / name
        if name == ".bash_profile" and (Path.home() / ".bashrc").exists():
            continue
        if not path.exists() and name != ".zshrc":
            continue
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        if marker in existing:
            notes.append(f"{path} already has PATH snippet")
            continue
        path.write_text(existing.rstrip() + "\n" + snippet, encoding="utf-8")
        notes.append(f"appended PATH snippet to {path}")
    return notes


def install_bin() -> str:
    ensure_dirs()
    src = INSTALL_ROOT / "agent_notify.py"
    dest = BIN_DIR / "agent-notify"
    src.chmod(0o755)
    if dest.is_symlink() or dest.exists():
        dest.unlink()
    dest.symlink_to(src)
    return f"linked {dest} -> {src}"


def cmd_install(args: argparse.Namespace) -> int:
    write_default_config(force=False)
    cli_only = bool(args.cli_only)
    do_hooks = not cli_only and not args.no_hooks
    do_profile_skills = not cli_only and not args.no_skills
    notes = [
        sync_install_root(),
        install_bin(),
        *install_path_snippet(),
    ]
    if do_hooks:
        command = hook_command()
        notes.extend(
            [
                install_claude_hooks(command),
                install_grok_hooks(command),
                install_gemini_hooks(command),
                install_codex_notify(),
            ]
        )
    if do_profile_skills:
        notes.extend(install_profile_skills())
    if args.project is not None:
        project = Path(args.project or ".").expanduser().resolve()
        notes.extend(install_project_skills(project))
    for note in notes:
        print(note)
    print("agent-notify installed")
    return 0


def cmd_skill(args: argparse.Namespace, extra: list[str]) -> int:
    action = (extra[0] if extra else "status").lower()
    rest = extra[1:]
    want_project = args.project is not None or "--project" in rest
    want_profile = bool(args.profile) or "--profile" in rest or not want_project
    project = Path(args.project or ".").expanduser().resolve()
    if action == "install":
        notes: list[str] = []
        if want_profile:
            notes.extend(install_profile_skills())
        if want_project:
            notes.extend(install_project_skills(project))
        for note in notes:
            print(note)
        return 0
    if action == "uninstall":
        notes = []
        if want_profile:
            notes.extend(uninstall_profile_skills())
        if want_project:
            notes.extend(uninstall_project_skills(project))
        for note in notes:
            print(note)
        return 0
    if action == "status":
        print(f"skill source: {skill_source()}")
        print("profile:")
        for path in PROFILE_SKILL_DIRS:
            print(f"  {'yes' if path.exists() else 'no '}  {path}")
        print(f"project {project}:")
        for rel in PROJECT_SKILL_RELATIVE:
            path = project / rel
            print(f"  {'yes' if path.exists() else 'no '}  {path}")
        return 0
    print("usage: agent-notify skill [install|uninstall|status] [--profile] [--project [DIR]]", file=sys.stderr)
    return 2


def cmd_doctor() -> int:
    plat = detect_platform()
    print(f"agent-notify {VERSION}")
    print(f"platform:        {plat} ({platform.system()} {platform.release()})")
    print(f"python:          {sys.executable} ({sys.version.split()[0]})")
    print(f"cli:             {cli_path()} ({'ok' if cli_path().exists() else 'MISSING'})")
    print(f"config:          {CONFIG_PATH} ({'ok' if CONFIG_PATH.exists() else 'missing — defaults'})")
    print(f"state:           {STATE_PATH}")
    print(f"log:             {LOG_PATH}")
    print(f"PATH has bin:    {'yes' if str(BIN_DIR) in os.environ.get('PATH', '') else 'NO — restart shell or run install'}")
    which = shutil.which("agent-notify")
    print(f"which:           {which or 'not found on PATH'}")
    print("tools:")
    for name in (
        "osascript",
        "afplay",
        "notify-send",
        "paplay",
        "powershell.exe",
        "claude",
        "gemini",
        "codex",
        "grok",
    ):
        path = shutil.which(name)
        print(f"  {name:16} {path or '—'}")
    print("integrations:")
    checks = {
        "claude settings": Path.home() / ".claude" / "settings.json",
        "grok hooks": Path.home() / ".grok" / "hooks" / "agent-notify.json",
        "gemini settings": Path.home() / ".gemini" / "settings.json",
        "codex wrapper": INSTALL_ROOT / "integrations" / "codex-notify.sh",
        "skill": skill_source() / "SKILL.md",
    }
    for label, path in checks.items():
        ok = path.exists()
        extra = ""
        if ok and path.suffix == ".json":
            try:
                extra = " (hook installed)" if HOOK_CMD_MARKER in path.read_text(encoding="utf-8") else " (file present, hook marker missing)"
            except Exception:
                extra = ""
        print(f"  {label:16} {'ok' if ok else 'missing'}{extra}")
    print("sound files:")
    for event in EVENTS:
        cfg = (load_config().get("events") or {}).get(event) or {}
        resolved = resolve_sound_file(event, cfg)
        print(f"  {event:16} {resolved or cfg.get('sound_name') or '—'}")
    return 0


def cmd_config(action: str) -> int:
    write_default_config(force=False)
    if action in ("show", ""):
        print(CONFIG_PATH.read_text(encoding="utf-8"))
        return 0
    if action == "path":
        print(CONFIG_PATH)
        return 0
    if action == "init":
        if CONFIG_PATH.exists():
            print(f"already exists: {CONFIG_PATH}")
        else:
            write_default_config(force=True)
            print(f"wrote {CONFIG_PATH}")
        return 0
    if action == "edit":
        editor = os.environ.get("EDITOR") or os.environ.get("VISUAL")
        if not editor:
            if shutil.which("nano"):
                editor = "nano"
            else:
                editor = "open"
        if editor == "open":
            subprocess.run(["open", "-e", str(CONFIG_PATH)], check=False)
        else:
            subprocess.run([editor, str(CONFIG_PATH)], check=False)
        return 0
    print("usage: agent-notify config [show|path|init|edit]", file=sys.stderr)
    return 2


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

HELP = f"""agent-notify {VERSION} — notify you when an AI agent needs you

Usage:
  agent-notify <event> [options]
  agent-notify hook [options]
  agent-notify config [show|path|init|edit]
  agent-notify test [event]
  agent-notify doctor
  agent-notify install [--cli-only] [--no-hooks] [--no-skills] [--project [DIR]]
  agent-notify skill install [--profile] [--project [DIR]]
  agent-notify skill uninstall [--profile] [--project [DIR]]
  agent-notify skill status [--project [DIR]]

Events:
  approval   Agent needs you (highest priority sound + banner)
  done       Agent finished a task (short sound + banner)
  error      Unrecoverable error (highest priority)
  info       Status update (banner, no sound by default)

Options:
  --agent NAME       claude | codex | gemini | grok | ...
  --message TEXT     Body of the notification
  --title TEXT       Override title
  --silent           Do not play sound
  --no-desktop       Do not show a desktop banner
  --force            Bypass throttle / dedup
  --cwd PATH         Working directory used for dedup identity
  --strict           Exit non-zero if notification fails
  --profile          Skill install: user profile (~/.claude, ~/.grok, …)
  --project [DIR]    Skill install: this repo (default: current directory)
  --cli-only         Install the CLI only (no hooks, no skills)
  --no-hooks         Skip Claude / Gemini / Codex / Grok hooks
  --no-skills        Skip skill installation
  -h, --help         Show this help

Examples:
  agent-notify approval --agent claude --message "需要批准 npm install"
  agent-notify done --agent codex --message "Order service refactoring completed"
  agent-notify skill install --profile
  agent-notify skill install --project
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("command", nargs="?", default=None)
    parser.add_argument("rest", nargs="*")
    parser.add_argument("--agent")
    parser.add_argument("--message", "-m")
    parser.add_argument("--title")
    parser.add_argument("--silent", action="store_true")
    parser.add_argument("--no-desktop", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--cwd")
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--project", nargs="?", const=".")
    parser.add_argument("--cli-only", action="store_true")
    parser.add_argument("--no-hooks", action="store_true")
    parser.add_argument("--no-skills", action="store_true")
    parser.add_argument("-h", "--help", action="store_true")
    parser.add_argument("--version", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args, unknown = parser.parse_known_args(argv)
    extra = list(args.rest) + unknown

    if args.version:
        print(VERSION)
        return 0
    if args.help or not args.command:
        print(HELP)
        return 0

    command = args.command.lower()
    try:
        if command in EVENTS:
            return notify(
                command,
                agent=detect_agent(args.agent),
                message=args.message or " ".join(extra),
                title=args.title,
                silent=args.silent,
                no_desktop=args.no_desktop,
                force=args.force,
                cwd=args.cwd,
                source="cli",
                quiet=False,
                strict=args.strict,
            )
        if command == "hook":
            return cmd_hook(args, extra)
        if command == "config":
            action = extra[0] if extra else "show"
            return cmd_config(action)
        if command == "doctor":
            return cmd_doctor()
        if command == "install":
            return cmd_install(args)
        if command == "skill":
            return cmd_skill(args, extra)
        if command == "test":
            event = extra[0] if extra else None
            targets = [event] if event in EVENTS else list(EVENTS)
            code = 0
            for item in targets:
                result = notify(
                    item,
                    agent=detect_agent(args.agent) if args.agent else "agent",
                    message=args.message or f"Test {item} notification",
                    title=args.title,
                    silent=args.silent,
                    no_desktop=args.no_desktop,
                    force=True,
                    cwd=args.cwd,
                    source="test",
                    quiet=False,
                    strict=args.strict,
                )
                code = code or result
                time.sleep(0.4)
            return code
        print(
            f"agent-notify: unknown command {command!r}; ignored",
            file=sys.stderr,
        )
        return 1 if args.strict else 0
    except Exception as exc:
        log(f"fatal: {exc}")
        print(f"agent-notify: {exc}", file=sys.stderr)
        return 1 if args.strict else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        sys.exit(0)
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception as exc:
        log(f"unhandled: {exc}")
        sys.exit(0)

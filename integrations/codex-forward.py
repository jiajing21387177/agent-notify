#!/usr/bin/env python3
"""Forward Codex notify payloads to the previous notify command, if any."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

path = Path.home() / ".config" / "agent-notify" / "codex-original-notify.json"
try:
    orig = json.loads(path.read_text(encoding="utf-8"))
except Exception:
    orig = []
if orig:
    subprocess.Popen(
        list(orig) + sys.argv[1:],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

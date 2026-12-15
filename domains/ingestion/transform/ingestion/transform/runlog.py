"""Run-log helpers."""

from __future__ import annotations

from pathlib import Path


def memory_note() -> str:
    """Resident and peak memory of this process, for the run log (Linux; empty elsewhere)."""
    try:
        fields = dict(
            line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines()
        )
        return f" [rss {fields['VmRSS'].strip()}, peak {fields['VmHWM'].strip()}]"
    except (OSError, KeyError):
        return ""

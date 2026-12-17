"""Unified dispatch tables for ASH-AI offline metrics and Windows inspectors."""

from __future__ import annotations

import math
import re
import subprocess
from typing import Callable, Dict, List, Optional, Tuple


def _parse_vectors(raw: str) -> Optional[Tuple[List[float], List[float]]]:
    parts = re.split(r"[|;]", raw, maxsplit=1)
    if len(parts) < 2:
        return None
    va = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", parts[0])]
    vb = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", parts[1])]
    if not va or not vb or len(va) != len(vb):
        return None
    return va, vb


def _wave_hedges(va: List[float], vb: List[float]) -> float:
    return sum(
        (1.0 - (min(abs(a), abs(b)) / max(abs(a), abs(b))))
        if max(abs(a), abs(b)) > 0 else 0.0
        for a, b in zip(va, vb)
    )


def _motyka(va: List[float], vb: List[float]) -> float:
    den = sum(abs(a) + abs(b) for a, b in zip(va, vb))
    return (sum(max(abs(a), abs(b)) for a, b in zip(va, vb)) / den) if den else 0.0


def _ruzicka(va: List[float], vb: List[float]) -> float:
    den = sum(max(abs(a), abs(b)) for a, b in zip(va, vb))
    return (sum(min(abs(a), abs(b)) for a, b in zip(va, vb)) / den) if den else 0.0


def _clark(va: List[float], vb: List[float]) -> float:
    return math.sqrt(
        sum(
            ((abs(a - b) / (abs(a) + abs(b))) ** 2)
            if (abs(a) + abs(b)) > 0 else 0.0
            for a, b in zip(va, vb)
        )
    )


def _pearson(va: List[float], vb: List[float]) -> float:
    n = len(va)
    ma = sum(va) / n
    mb = sum(vb) / n
    num = sum((a - ma) * (b - mb) for a, b in zip(va, vb))
    da = math.sqrt(sum((a - ma) ** 2 for a in va))
    db = math.sqrt(sum((b - mb) ** 2 for b in vb))
    return (num / (da * db)) if (da > 0 and db > 0) else 0.0


METRIC_DISPATCH: Dict[str, Tuple[str, Callable[[List[float], List[float]], float]]] = {
    "wavehedges": ("WaveHedges", _wave_hedges),
    "motyka": ("Motyka", _motyka),
    "ruzicka": ("Ruzicka", _ruzicka),
    "clark": ("Clark", _clark),
    "pearson": ("Pearson", _pearson),
}

INSPECTOR_DISPATCH: List[Tuple[str, str, str]] = [
    (
        r"\blistening\s+ports?\s+summary\b",
        "Listening ports summary",
        "Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | "
        "Select-Object -ExpandProperty LocalPort -Unique | Sort-Object | Select-Object -First 12",
    ),
    (
        r"\btop\s+memory\s+processes?\b",
        "Top memory processes",
        "Get-Process -ErrorAction SilentlyContinue | Sort-Object WorkingSet64 -Descending | "
        "Select-Object -First 6 | ForEach-Object { \"$($_.ProcessName)=$([math]::Round($_.WorkingSet64/1MB,1))MB\" }",
    ),
    (
        r"\btop\s+cpu\s+processes?\b",
        "Top CPU processes",
        "Get-Process -ErrorAction SilentlyContinue | Sort-Object CPU -Descending | "
        "Select-Object -First 6 | ForEach-Object { \"$($_.ProcessName)=$([math]::Round($_.CPU,1))s\" }",
    ),
    (
        r"\bstartup\s+apps?\s+summary\b",
        "Startup apps summary",
        "Get-CimInstance Win32_StartupCommand -ErrorAction SilentlyContinue | "
        "Select-Object -First 8 | ForEach-Object { $_.Name }",
    ),
    (
        r"\bbattery\s+health\s+summary\b",
        "Battery health summary",
        "Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | "
        "ForEach-Object { \"Charge=$($_.EstimatedChargeRemaining)% Status=$($_.BatteryStatus)\" }",
    ),
]


def handle_dispatch_command(command: str, run_fn=subprocess.run) -> Optional[str]:
    """Handle table-driven offline metrics and Windows inspectors."""
    cmd = command.strip()
    low = cmd.lower()

    m = re.match(
        r"^(wave\s*-?hedges|motyka|ruzicka|clark|pearson)(?:\s+-?(?:dist(?:ance)?|sim(?:ilarity)?|corr(?:elation)?))?\s+(.+)$",
        cmd,
        re.I | re.DOTALL,
    )
    if m:
        key = re.sub(r"[\s-]+", "", m.group(1).lower())
        parsed = _parse_vectors(m.group(2))
        if not parsed:
            return f"Master, {METRIC_DISPATCH[key][0]} requires two non-empty equal-length vectors separated by '|'."
        va, vb = parsed
        label, fn = METRIC_DISPATCH[key]
        val = fn(va, vb)
        out = f"{val:.6f}".rstrip("0").rstrip(".") or "0"
        run_fn(
            ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $args[0]", out],
            capture_output=True, timeout=4, creationflags=0x08000000,
        )
        print(f"\n[{label} ({len(va)}D)] {out} (copied to clipboard)", flush=True)
        return f"{label} ({len(va)}D): {out} (copied to your clipboard), Master."

    for pattern, title, ps_cmd in INSPECTOR_DISPATCH:
        if re.search(pattern, low):
            res = run_fn(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True, text=True, timeout=8, creationflags=0x08000000,
            )
            items = [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]
            if items:
                joined = ", ".join(items)
                print(f"\n=== {title.upper()} ===\n  - " + "\n  - ".join(items), flush=True)
                return f"{title}: {joined}, Master."
            return f"Master, I couldn't retrieve {title.lower()} right now."

    return None

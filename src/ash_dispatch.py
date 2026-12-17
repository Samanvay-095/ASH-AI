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
    (
        r"\bsystem\s+health\s+snapshot\b",
        "System health snapshot",
        "$os=Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue; "
        "$cpu=(Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue | Measure-Object LoadPercentage -Average).Average; "
        "if($os){ \"CPU=$([math]::Round($cpu,1))% FreeRAM=$([math]::Round($os.FreePhysicalMemory/1MB,2))GB/$([math]::Round($os.TotalVisibleMemorySize/1MB,2))GB\" }",
    ),
    (
        r"\bdisk\s+space\s+summary\b",
        "Disk space summary",
        "Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' -ErrorAction SilentlyContinue | "
        "ForEach-Object { \"$($_.DeviceID) $([math]::Round($_.FreeSpace/1GB,1))GB free / $([math]::Round($_.Size/1GB,1))GB\" }",
    ),
    (
        r"\bnetwork\s+adapters?\s+summary\b",
        "Network adapters summary",
        "Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object Status -eq 'Up' | "
        "Select-Object -First 6 | ForEach-Object { \"$($_.Name)=$($_.LinkSpeed)\" }",
    ),
    (
        r"\bgpu\s+status\s+summary\b",
        "GPU status summary",
        "Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | "
        "Select-Object -First 4 | ForEach-Object { \"$($_.Name) ($($_.Status))\" }",
    ),
]


def handle_dispatch_command(command: str, run_fn=subprocess.run) -> Optional[str]:
    """Handle table-driven offline metrics, clipboard utilities, and Windows inspectors."""
    cmd = command.strip()
    low = cmd.lower()

    if re.search(r"\b(?:dispatch\s+help|list\s+dispatch\s+commands)\b", low):
        metrics = ", ".join(sorted(METRIC_DISPATCH.keys()))
        inspectors = ", ".join(title for _, title, _ in INSPECTOR_DISPATCH)
        return (
            f"Dispatch metrics: {metrics}. "
            f"Inspectors: {inspectors}. "
            f"Utilities: who is on port <port>, clipboard stats, Master."
        )

    if re.search(r"\bclipboard\s+stats?\b", low):
        res = run_fn(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
            capture_output=True, text=True, timeout=4, creationflags=0x08000000,
        )
        raw = (res.stdout or "").strip()
        if not raw:
            return "Your clipboard is empty right now, Master."
        lines = raw.replace("\r\n", "\n").splitlines()
        words = re.findall(r"\S+", raw)
        unique_words = len({w.lower() for w in words})
        return (
            f"Clipboard stats: {len(lines)} lines, {len(words)} words "
            f"({unique_words} unique), {len(raw)} chars, Master."
        )

    m_port = re.search(r"\b(?:who\s+is\s+on|check)\s+port\s+(\d{1,5})\b", low)
    if m_port:
        port = int(m_port.group(1))
        if not (1 <= port <= 65535):
            return "Master, port number must be between 1 and 65535."
        ps_port = (
            f"Get-NetTCPConnection -LocalPort {port} -ErrorAction SilentlyContinue | "
            "Select-Object -First 6 | ForEach-Object { "
            "$p=Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue; "
            "\"$($_.State):$($p.ProcessName)(PID $($_.OwningProcess))\" }"
        )
        res = run_fn(
            ["powershell", "-NoProfile", "-Command", ps_port],
            capture_output=True, text=True, timeout=8, creationflags=0x08000000,
        )
        items = [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]
        if items:
            joined = ", ".join(items)
            print(f"\n=== PORT {port} ===\n  - " + "\n  - ".join(items), flush=True)
            return f"Port {port}: {joined}, Master."
        return f"Nothing appears to be listening on port {port}, Master."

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

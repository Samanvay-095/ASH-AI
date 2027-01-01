"""ASH Screen — "Living ember" per-pixel alpha layered HUD (numpy + software Qt).

- Pure software rendering (numpy float32 HDR + 2-scale additive bloom -> premultiplied BGRA
  into a Windows layered window). Zero GPU VRAM, low CPU.
- Frameless, transparent, draggable floating shape (no window box, no title bar, no rings, no blue).
- Red square hanko seal (灰) nestled right beside the shape; serif font (Yu Mincho -> Georgia/SimSun).
- Soft feathered dark smoky caption readable on bright wallpapers; CPU/RAM/GPU hidden until hover.
- Display-only (no action buttons), no network ports, no internet, no conversation saved to disk.
- "hide screen" closes the HUD process; if it crashes or closes, ASH keeps working unaffected.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
from typing import Any

import numpy as np
import psutil

# Palette
COL_EMBER = "#FFB454"
COL_ORANGE = "#FF8A3D"
COL_MAPLE = "#C2434F"
COL_ASH = "#D9CFC4"
COL_TEAL = "#8FC4B8"
COL_COLD_GREY = "#7A7F85"

RGB_EMBER = np.array([1.00, 0.706, 0.329], dtype=np.float32)
RGB_DEEP_ORANGE = np.array([0.98, 0.355, 0.055], dtype=np.float32)
RGB_RICH_EMBER = np.array([1.00, 0.560, 0.145], dtype=np.float32)
RGB_ORANGE = np.array([1.00, 0.541, 0.239], dtype=np.float32)
RGB_MAPLE = np.array([0.761, 0.263, 0.310], dtype=np.float32)
RGB_ASH = np.array([0.851, 0.812, 0.769], dtype=np.float32)
RGB_ASH_BRIGHT = np.array([0.945, 0.918, 0.882], dtype=np.float32)
RGB_TEAL = np.array([0.561, 0.769, 0.722], dtype=np.float32)
RGB_TEAL_DEEP = np.array([0.235, 0.495, 0.455], dtype=np.float32)
RGB_COLD = np.array([0.478, 0.498, 0.522], dtype=np.float32)

STATE_LABELS: dict[str, str] = {
    "idle": "Standby",
    "standby": "Standby",
    "listening": "Listening",
    "thinking": "Thinking",
    "speaking": "Speaking",
    "error": "Error",
    "offline": "Error",
    "ollama_off": "Error",
}

STATE_STYLE: dict[str, dict[str, Any]] = {
    "Standby":   {"motion": "mound",  "accent": COL_EMBER,     "label": "Standby"},
    "Listening": {"motion": "inward", "accent": COL_TEAL,      "label": "Listening"},
    "Thinking":  {"motion": "enso",   "accent": COL_ORANGE,    "label": "Thinking"},
    "Speaking":  {"motion": "flame",  "accent": COL_EMBER,     "label": "Speaking"},
    "Error":     {"motion": "cold",   "accent": COL_COLD_GREY, "label": "Error"},
}

SHOW_SCREEN_RE = re.compile(
    r"^(?:please\s+)?(?:show|open|display)\s+(?:the\s+)?(?:(?:ash|jarvis)\s+)?screen\s*[.?!]*$",
    re.I,
)
HIDE_SCREEN_RE = re.compile(
    r"^(?:please\s+)?(?:hide|close|dismiss)\s+(?:the\s+)?(?:(?:ash|jarvis)\s+)?screen\s*[.?!]*$",
    re.I,
)


def parse_jarvis_screen_command(command: str) -> str | None:
    """Return 'show', 'hide', or None. Never matches 'check my screen' or 'watch my screen'."""
    raw = str(command or "").strip()
    if not raw:
        return None
    if SHOW_SCREEN_RE.match(raw):
        return "show"
    if HIDE_SCREEN_RE.match(raw):
        return "hide"
    return None


def normalize_hud_state(state: str) -> str:
    return STATE_LABELS.get(str(state or "").strip().lower(), "Standby")


def _clean_text(text: str, max_len: int = 240) -> str:
    s = " ".join(str(text or "").split()).strip()
    if len(s) > max_len:
        return s[: max_len - 3].rstrip() + "..."
    return s


def compute_scaled_layout(
    dpi_scale: float,
    screen_w: int,
    screen_h: int,
    base_w: int = 460,
    base_h: int = 510,
) -> tuple[int, int, float]:
    eff = max(0.85, min(2.5, float(dpi_scale or 1.0)))
    max_w = max(360, int(screen_w * 0.90))
    max_h = max(420, int(screen_h * 0.86))
    w = int(round(base_w * eff))
    h = int(round(base_h * eff))
    if w > max_w or h > max_h:
        fit = min(max_w / float(base_w), max_h / float(base_h))
        eff = max(0.75, fit)
        w = int(round(base_w * eff))
        h = int(round(base_h * eff))
    return w, h, eff


def read_system_metrics(cpu_interval: float | None = None) -> dict[str, Any]:
    """Read CPU %, RAM GB/%, and GPU VRAM MB (best-effort, no GPU allocation)."""
    cpu_pct = 0.0
    ram_used_gb = 0.0
    ram_total_gb = 0.0
    ram_pct = 0.0
    gpu_used_mb: int | None = None
    gpu_total_mb: int | None = None

    try:
        cpu_pct = float(psutil.cpu_percent(interval=cpu_interval))
    except Exception:
        pass
    try:
        vm = psutil.virtual_memory()
        ram_used_gb = round(vm.used / (1024 ** 3), 1)
        ram_total_gb = round(vm.total / (1024 ** 3), 1)
        ram_pct = float(vm.percent)
    except Exception:
        pass
    try:
        flags = 0x08000000 if os.name == "nt" else 0
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=1.5,
            creationflags=flags,
        )
        if r.returncode == 0 and r.stdout.strip():
            parts = [p.strip() for p in r.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 2:
                gpu_used_mb = int(float(parts[0]))
                gpu_total_mb = int(float(parts[1]))
    except Exception:
        pass

    return {
        "cpu_pct": cpu_pct,
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
        "ram_pct": ram_pct,
        "gpu_used_mb": gpu_used_mb,
        "gpu_total_mb": gpu_total_mb,
    }


# ==============================================================================
# Procedural Per-Pixel Software Renderer (numpy HDR + 2-scale additive bloom)
# ==============================================================================

def _blur_2d(arr: np.ndarray, passes: int = 3) -> np.ndarray:
    """Fast vectorized separable Gaussian-like blur on 2D or 3D float32 arrays."""
    squeeze = (arr.ndim == 2)
    out = arr[..., None] if squeeze else arr
    for _ in range(passes):
        p = np.pad(out, ((0, 0), (1, 1), (0, 0)), mode="edge")
        out = 0.25 * p[:, :-2] + 0.50 * p[:, 1:-1] + 0.25 * p[:, 2:]
        p = np.pad(out, ((1, 1), (0, 0), (0, 0)), mode="edge")
        out = 0.25 * p[:-2, :] + 0.50 * p[1:-1, :] + 0.25 * p[2:, :]
    return out[..., 0] if squeeze else out


def _upsample_smooth(small: np.ndarray, h: int, w: int, factor: int) -> np.ndarray:
    up = np.repeat(np.repeat(small, factor, axis=0), factor, axis=1)[:h, :w]
    return _blur_2d(up, passes=2)


def _value_noise(h: int, w: int, scale: int, seed: int, smooth_passes: int = 2) -> np.ndarray:
    rng = np.random.default_rng(seed)
    gh = max(3, h // scale + 3)
    gw = max(3, w // scale + 3)
    grid = rng.random((gh, gw), dtype=np.float32)
    ys = np.linspace(0, gh - 1.001, h, dtype=np.float32)
    xs = np.linspace(0, gw - 1.001, w, dtype=np.float32)
    y0 = ys.astype(np.int32)
    x0 = xs.astype(np.int32)
    fy = (ys - y0)[:, None]
    fx = (xs - x0)[None, :]
    fy = fy * fy * fy * (fy * (fy * 6.0 - 15.0) + 10.0)
    fx = fx * fx * fx * (fx * (fx * 6.0 - 15.0) + 10.0)
    v00 = grid[y0[:, None], x0[None, :]]
    v10 = grid[y0[:, None] + 1, x0[None, :]]
    v01 = grid[y0[:, None], x0[None, :] + 1]
    v11 = grid[y0[:, None] + 1, x0[None, :] + 1]
    out = (v00 * (1 - fx) + v01 * fx) * (1 - fy) + (v10 * (1 - fx) + v11 * fx) * fy
    return _blur_2d(out, passes=smooth_passes) if smooth_passes > 0 else out


class LivingEmberRenderer:
    """Renders per-pixel RGBA premultiplied frames for all 5 Living Ember states."""

    def __init__(self, width: int = 320, height: int = 280) -> None:
        self.w = int(width)
        self.h = int(height)
        self.cx = self.w * 0.5
        self.cy = self.h * 0.54
        self._rng = np.random.default_rng(1337)

        yy, xx = np.mgrid[0:self.h, 0:self.w].astype(np.float32)
        self._xx = xx
        self._yy = yy

        # Precompute smooth velvety ash mound + deep-orange cracks
        self._init_mound()
        # Precompute ash-white brush-textured open ink circle (ensō)
        self._init_enso()
        # Precompute seamless flame turbulence field
        self._init_flame_field()
        # Precompute particle pools
        self._init_particles()

    def _init_mound(self) -> None:
        h, w = self.h, self.w
        rng = np.random.default_rng(53)
        # Smooth multi-octave organic texture + true pixel-level fine ash dust (ZERO blocky grid)
        n1 = _value_noise(h, w, 46, 11, smooth_passes=4)
        n2 = _value_noise(h, w, 22, 23, smooth_passes=3)
        fine = np.clip(_blur_2d(rng.normal(0.5, 0.22, (h, w)).astype(np.float32), passes=1), 0.0, 1.0)
        micro = np.clip(rng.normal(0.0, 0.045, (h, w)).astype(np.float32), -0.10, 0.12)
        fbm = 0.55 * n1 + 0.30 * n2 + 0.15 * fine

        dx = (self._xx - self.cx) / (w * 0.35)
        base_y = self.cy + h * 0.26
        # Smooth organic volcanic ash dome
        ridge = 0.08 * np.sin(dx * 3.1 + 0.6) + 0.04 * np.cos(dx * 5.3)
        crest = base_y - (h * 0.35) * np.exp(-1.75 * dx * dx) * (0.82 + 0.26 * fbm + ridge)
        top_edge = np.clip((self._yy - crest) / 5.5, 0.0, 1.0)
        bot_skirt = base_y + (h * 0.032) * (n1 - 0.4) - (dx * dx) * (h * 0.028)
        bot_edge = np.clip((bot_skirt - self._yy) / 9.0, 0.0, 1.0)
        side_fade = np.clip(1.30 - np.abs(dx) * 0.90, 0.0, 1.0)
        mound_mask = _blur_2d((top_edge * bot_edge * side_fade).astype(np.float32), passes=1)

        # Velvety charred ash shading with subtle rim light and fine ash dust
        depth = np.clip((self._yy - crest) / (h * 0.36), 0.0, 1.0)
        rim = np.exp(-((self._yy - crest - 4.0) / 8.5) ** 2) * 0.14
        shade = np.clip(0.16 + 0.22 * fbm + 0.08 * fine + rim - 0.12 * depth + micro, 0.06, 0.58)
        mound_rgb = np.zeros((h, w, 3), dtype=np.float32)
        mound_rgb[..., 0] = shade * 0.96
        mound_rgb[..., 1] = shade * 0.89
        mound_rgb[..., 2] = shade * 0.84

        # Jagged glowing fissures carved into the mound
        crack_map = np.zeros((h, w), dtype=np.float32)
        rng_c = np.random.default_rng(77)
        branches = [
            (self.cx - 42, base_y - 14, self.cx + 10, base_y - 54, 2.1),
            (self.cx + 6,  base_y - 50, self.cx + 46, base_y - 12, 2.0),
            (self.cx - 16, base_y - 32, self.cx + 18, base_y - 10, 2.4),
            (self.cx - 54, base_y - 7,  self.cx - 16, base_y - 24, 1.7),
            (self.cx - 4,  base_y - 70, self.cx + 4,  base_y - 34, 1.9),
            (self.cx + 18, base_y - 34, self.cx + 56, base_y - 9,  1.6),
            (self.cx - 28, base_y - 10, self.cx + 2,  base_y - 18, 2.0),
        ]
        for x0, y0, x1, y1, width in branches:
            steps = 64
            ts = np.linspace(0.0, 1.0, steps)
            jx = np.cumsum(rng_c.normal(0.0, 1.25, steps))
            jy = np.cumsum(rng_c.normal(0.0, 1.05, steps))
            jx -= np.linspace(jx[0], jx[-1], steps)
            jy -= np.linspace(jy[0], jy[-1], steps)
            pxs = x0 + (x1 - x0) * ts + jx
            pys = y0 + (y1 - y0) * ts + jy
            for k in range(steps):
                ix, iy = int(round(pxs[k])), int(round(pys[k]))
                rad = int(math.ceil(width + 2))
                y_lo, y_hi = max(0, iy - rad), min(h, iy + rad + 1)
                x_lo, x_hi = max(0, ix - rad), min(w, ix + rad + 1)
                if y_lo >= y_hi or x_lo >= x_hi:
                    continue
                d2 = (self._xx[y_lo:y_hi, x_lo:x_hi] - pxs[k]) ** 2 + (self._yy[y_lo:y_hi, x_lo:x_hi] - pys[k]) ** 2
                w_local = width * (0.65 + 0.50 * math.sin(ts[k] * math.pi))
                val = np.exp(-d2 / max(0.55, w_local * w_local))
                crack_map[y_lo:y_hi, x_lo:x_hi] = np.maximum(crack_map[y_lo:y_hi, x_lo:x_hi], val)

        crack_map *= np.clip(mound_mask * 1.45 - 0.18, 0.0, 1.0)
        self._mound_mask = mound_mask
        self._mound_rgb = mound_rgb
        self._crack_map = crack_map
        self._mound_base_y = base_y

        # Smooth low ash bed for Speaking state
        bed_dx = (self._xx - self.cx) / (w * 0.25)
        bed_dy = (self._yy - (base_y - 3)) / (h * 0.068)
        bed = np.exp(-(bed_dx * bed_dx * 1.4 + bed_dy * bed_dy * 2.2)) * (0.72 + 0.35 * fbm)
        self._bed_mask = _blur_2d(np.clip(bed, 0.0, 1.0).astype(np.float32), passes=1)

    def _init_enso(self) -> None:
        h, w = self.h, self.w
        dx = self._xx - self.cx
        dy = self._yy - (self.cy - 4.0)
        r = np.sqrt(dx * dx + dy * dy)
        # Starts near upper-left (135 deg) sweeping clockwise 0..1
        ang = (np.arctan2(dy, dx) + math.radians(135.0)) % (2.0 * math.pi)
        u = ang / (2.0 * math.pi)

        # Organic hand-drawn radius + thick loaded head tapering to a delicate dry-brush tail
        r_base = min(w, h) * 0.345 + 3.0 * np.sin(ang * 2.0 + 0.5) - 2.0 * np.cos(ang * 3.0)
        thick = (
            13.5 * np.exp(-((u - 0.15) / 0.24) ** 2)
            + 8.0 * np.exp(-((u - 0.52) / 0.28) ** 2)
            + 3.6 * (1.0 - u) + 1.8
        )
        thick = np.clip(thick, 2.0, 16.0)

        dr = (r - r_base) / thick
        profile = np.exp(-2.1 * dr * dr)

        # Authentic bristle fibers along the stroke + smooth dry-paper grain
        bristles = 0.62 + 0.38 * np.sin(dr * 15.0 + 2.2 * np.sin(ang * 5.0)) * np.cos(dr * 9.0 - ang * 3.0)
        paper = _value_noise(h, w, 10, 91, smooth_passes=1)
        dry_cut = np.clip((u - 0.66) * 1.35, 0.0, 0.52)
        ink_density = profile * np.clip(bristles * (0.78 + 0.36 * paper) - dry_cut * (1.0 - paper), 0.0, 1.0)
        # Near-complete circle leaving an authentic ~28-degree open gap at the end
        entry = np.clip(u / 0.03, 0.0, 1.0)
        tail = np.clip((0.92 - u) / 0.06, 0.0, 1.0)
        self._enso_u = u.astype(np.float32)
        self._enso_ink = np.clip(ink_density * entry * tail * 1.55, 0.0, 1.0).astype(np.float32)
        self._enso_shadow = _blur_2d(np.clip(profile * entry * tail * 0.72, 0.0, 1.0).astype(np.float32), passes=2)

    def _init_flame_field(self) -> None:
        h, w = self.h, self.w
        # Smooth periodic vertical turbulence field for dense volumetric flame
        n_coarse = _value_noise(h, w, 32, 201, smooth_passes=3)
        n_med = _value_noise(h, w, 16, 211, smooth_passes=2)
        self._fl_noise = (0.62 * n_coarse + 0.38 * n_med).astype(np.float32)

    def _init_particles(self) -> None:
        r = self._rng
        # Standby falling ash flakes + rising warm embers (280)
        n_sb = 280
        self._sb_x = r.uniform(self.w * 0.08, self.w * 0.92, n_sb).astype(np.float32)
        self._sb_y = r.uniform(0.0, self.h * 0.92, n_sb).astype(np.float32)
        self._sb_spd = r.uniform(8.0, 24.0, n_sb).astype(np.float32)
        self._sb_ph = r.uniform(0.0, 6.28, n_sb).astype(np.float32)
        self._sb_hot = (r.random(n_sb) < 0.24)

        # Listening inward swirling flakes (340)
        n_li = 340
        self._li_ang = r.uniform(0.0, 6.283, n_li).astype(np.float32)
        self._li_ph = r.uniform(0.0, 1.0, n_li).astype(np.float32)
        self._li_spd = r.uniform(0.18, 0.42, n_li).astype(np.float32)
        self._li_rad = r.uniform(0.75, 1.15, n_li).astype(np.float32)
        self._li_teal = (r.random(n_li) < 0.68)

        # Thinking spiraling ember/ash particles (260)
        n_th = 260
        self._th_ang = r.uniform(0.0, 6.283, n_th).astype(np.float32)
        self._th_rad = r.uniform(0.08, 0.90, n_th).astype(np.float32)
        self._th_spd = r.uniform(0.65, 1.60, n_th).astype(np.float32)
        self._th_kind = r.choice(np.array([0, 1, 2], dtype=np.int32), n_th, p=[0.40, 0.32, 0.28])

        # Speaking flame particles (480) + rising sparks (80)
        n_fl = 480
        self._fl_ph = r.uniform(0.0, 1.0, n_fl).astype(np.float32)
        self._fl_spd = r.uniform(0.45, 0.95, n_fl).astype(np.float32)
        self._fl_lat = r.normal(0.0, 1.0, n_fl).astype(np.float32)
        self._fl_sway = r.uniform(0.0, 6.28, n_fl).astype(np.float32)
        self._fl_h = r.uniform(0.76, 1.16, n_fl).astype(np.float32)

        n_sp = 80
        self._sp_ph = r.uniform(0.0, 1.0, n_sp).astype(np.float32)
        self._sp_spd = r.uniform(0.55, 1.25, n_sp).astype(np.float32)
        self._sp_x = r.normal(0.0, 24.0, n_sp).astype(np.float32)
        self._sp_sw = r.uniform(0.0, 6.28, n_sp).astype(np.float32)

    def _splat_points(
        self,
        buf: np.ndarray,
        xs: np.ndarray,
        ys: np.ndarray,
        colors: np.ndarray,
        intensities: np.ndarray,
        spread: int = 1,
        irregular: bool = False,
    ) -> None:
        h, w = self.h, self.w
        xi = np.rint(xs).astype(np.int32)
        yi = np.rint(ys).astype(np.int32)
        ok = (xi >= spread) & (xi < w - spread) & (yi >= spread) & (yi < h - spread) & (intensities > 0.01)
        if not np.any(ok):
            return
        xi, yi = xi[ok], yi[ok]
        col = colors[ok] * intensities[ok, None]
        if spread <= 0:
            np.add.at(buf, (yi, xi), col)
            return
        if irregular:
            offsets = ((0, 0, 1.0), (0, 1, 0.56), (1, 0, 0.42), (-1, 1, 0.28))
        elif spread == 1:
            offsets = ((0, 0, 1.0), (0, 1, 0.48), (0, -1, 0.48), (1, 0, 0.48), (-1, 0, 0.48))
        else:
            offsets = (
                (0, 0, 1.0), (0, 1, 0.72), (0, -1, 0.72), (1, 0, 0.72), (-1, 0, 0.72),
                (1, 1, 0.48), (1, -1, 0.48), (-1, 1, 0.48), (-1, -1, 0.48),
                (0, 2, 0.28), (0, -2, 0.28), (2, 0, 0.28), (-2, 0, 0.28),
            )
        for dy, dx, wt in offsets:
            np.add.at(buf, (yi + dy, xi + dx), col * wt)

    def render_state_rgba(self, state: str, t: float, state_age: float = 10.0) -> np.ndarray:
        """Render a single state into float32 (H, W, 4) straight RGBA in 0..1."""
        h, w = self.h, self.w
        pigment = np.zeros((h, w, 3), dtype=np.float32)
        alpha = np.zeros((h, w), dtype=np.float32)
        glow = np.zeros((h, w, 3), dtype=np.float32)

        if state in ("Standby", "Error"):
            cold = (state == "Error")
            m = self._mound_mask
            pigment += self._mound_rgb * m[..., None]
            alpha = np.maximum(alpha, m * 0.96)

            if cold:
                cm = self._crack_map * 0.30
                pigment += cm[..., None] * RGB_COLD
                ys = (self._sb_y[:90] + t * self._sb_spd[:90] * 0.35) % (h * 0.88)
                xs = self._sb_x[:90] + np.sin(t * 0.5 + self._sb_ph[:90]) * 6.0
                cols = np.broadcast_to(RGB_COLD, (90, 3))
                self._splat_points(pigment, xs, ys, cols, np.full(90, 0.42, dtype=np.float32), spread=1, irregular=True)
                alpha = np.maximum(alpha, np.max(pigment, axis=2) * 0.85)
            else:
                pulse = 0.78 + 0.22 * math.sin(t * 1.45)
                cm = np.clip(self._crack_map * pulse, 0.0, 1.0)
                # Deep orange glowing cracks (interpolated maple -> deep orange -> rich ember, NEVER white)
                c_mask = np.clip(cm * 1.35, 0.0, 1.0)[..., None]
                c_hot = np.clip((cm - 0.38) * 1.55, 0.0, 1.0)[..., None]
                c_edge = np.clip((cm - 0.12) * 1.50, 0.0, 1.0)[..., None]
                crack_rgb = (
                    (1.0 - c_edge) * RGB_MAPLE
                    + c_edge * ((1.0 - c_hot) * RGB_DEEP_ORANGE + c_hot * RGB_RICH_EMBER)
                )
                pigment = pigment * (1.0 - c_mask * 0.65) + c_mask * crack_rgb * 0.48
                glow += (c_mask ** 1.15) * crack_rgb * 0.86

                # 280 falling irregular ash flakes + rising deep-orange micro-embers
                ys = (self._sb_y + t * self._sb_spd) % (h * 0.90)
                xs = self._sb_x + np.sin(t * 0.85 + self._sb_ph) * 10.0
                fade = np.sin(np.clip(ys / (h * 0.90), 0.0, 1.0) * math.pi)
                ash_mask = ~self._sb_hot
                hot_mask = self._sb_hot
                ash_cols = np.broadcast_to(RGB_ASH, (int(np.sum(ash_mask)), 3))
                ash_int = fade[ash_mask] * (0.34 + 0.32 * np.sin(t * 1.1 + self._sb_ph[ash_mask]) ** 2)
                self._splat_points(pigment, xs[ash_mask], ys[ash_mask], ash_cols, ash_int, spread=1, irregular=True)

                hot_y = (self._mound_base_y - 12.0 - ((self._sb_y[hot_mask] + t * self._sb_spd[hot_mask] * 1.35) % (h * 0.70)))
                hot_x = self.cx + (self._sb_x[hot_mask] - self.cx) * 0.50 + np.sin(t * 1.5 + self._sb_ph[hot_mask]) * 13.0
                hot_int = np.clip(1.0 - (self._mound_base_y - hot_y) / (h * 0.70), 0.0, 1.0) * 0.95
                hot_cols = np.broadcast_to(RGB_ORANGE, (int(np.sum(hot_mask)), 3))
                self._splat_points(glow, hot_x, hot_y, hot_cols, hot_int, spread=1)
                alpha = np.maximum(alpha, np.clip(np.max(pigment, axis=2) * 1.15, 0.0, 1.0))

        elif state == "Listening":
            # NO RINGS: smaller, softer pale-teal core (no white blob) + 340 swirling inward flakes
            dx = self._xx - self.cx
            dy = self._yy - (self.cy - 6.0)
            d2 = dx * dx + dy * dy
            p = 1.0 + 0.07 * math.sin(t * 2.5)
            core_halo = np.exp(-d2 / ((25.0 * p) ** 2))
            core_soft = np.exp(-d2 / ((11.0 * p) ** 2))
            glow += core_halo[..., None] * RGB_TEAL_DEEP * 0.42 + core_soft[..., None] * RGB_TEAL * 0.56

            prog = (self._li_ph + t * self._li_spd) % 1.0
            max_r = min(w, h) * 0.44 * self._li_rad
            rad = max_r * ((1.0 - prog) ** 1.12) + 8.0
            ang = self._li_ang + prog * 2.60 + 0.25 * np.sin(t * 1.3 + self._li_ang * 2.0)
            xs = self.cx + rad * np.cos(ang)
            ys = (self.cy - 6.0) + rad * np.sin(ang) * 0.90
            # Fade smoothly before reaching exact center so core never blows out to white
            inten = (np.sin(prog * math.pi) ** 0.95) * (0.50 + 0.45 * prog)

            t_m = self._li_teal
            a_m = ~t_m
            t_cols = RGB_TEAL_DEEP * (1.0 - prog[t_m, None] * 0.65) + RGB_TEAL * (prog[t_m, None] * 0.65)
            self._splat_points(glow, xs[t_m], ys[t_m], t_cols, inten[t_m] * 0.78, spread=1, irregular=True)
            a_cols = RGB_ASH * (1.0 - prog[a_m, None] * 0.55) + RGB_TEAL * (prog[a_m, None] * 0.55)
            self._splat_points(pigment, xs[a_m], ys[a_m], a_cols, inten[a_m] * 0.78, spread=1, irregular=True)
            alpha = np.maximum(alpha, np.clip(np.max(pigment, axis=2) * 1.08, 0.0, 1.0))

        elif state == "Thinking":
            # Clearly visible ash-white brush-textured open ink circle (near-complete ensō)
            # Sweeps smoothly from 0.18 -> 0.92 on entry, then gently breathes near-complete
            if state_age < 1.0:
                draw_u = 0.18 + 0.74 * (state_age ** 0.85)
            else:
                draw_u = 0.88 + 0.04 * math.sin(t * 0.95)
            reveal = np.clip((draw_u - self._enso_u) / 0.045, 0.0, 1.0)
            ink = self._enso_ink * reveal
            shadow = self._enso_shadow * reveal

            # Subtle dark under-halo so ash-white brush stays sharp on light wallpapers too
            dark_under = np.array([0.07, 0.06, 0.055], dtype=np.float32)
            brush_col = RGB_ASH * 0.45 + RGB_ASH_BRIGHT * 0.55
            pigment += shadow[..., None] * dark_under * 0.75 + ink[..., None] * brush_col
            glow += (ink ** 1.6)[..., None] * RGB_ASH * 0.24
            alpha = np.maximum(alpha, np.clip(shadow * 0.55 + ink * 0.96, 0.0, 1.0))

            # Subtle warm ember glow at the leading brush tip
            tip_ang = draw_u * 2.0 * math.pi - math.radians(135.0)
            tip_r = min(w, h) * 0.345
            tx = self.cx + tip_r * math.cos(tip_ang)
            ty = (self.cy - 4.0) + tip_r * math.sin(tip_ang)
            tip_d2 = (self._xx - tx) ** 2 + (self._yy - ty) ** 2
            glow += np.exp(-tip_d2 / 58.0)[..., None] * RGB_EMBER * 0.65

            # Soft ember heart + 260 spiraling ember/ash particles inside the ink circle
            d2 = (self._xx - self.cx) ** 2 + (self._yy - (self.cy - 4.0)) ** 2
            glow += np.exp(-d2 / (15.0 ** 2))[..., None] * RGB_DEEP_ORANGE * 0.72 + np.exp(-d2 / (7.5 ** 2))[..., None] * RGB_EMBER * 0.78

            inner_r = min(w, h) * 0.25
            p_r = inner_r * ((self._th_rad + 0.12 * np.sin(t * 0.9 + self._th_ang)) % 1.0)
            p_a = self._th_ang + t * self._th_spd * (1.25 - 0.55 * (p_r / inner_r))
            xs = self.cx + p_r * np.cos(p_a)
            ys = (self.cy - 4.0) + p_r * np.sin(p_a)
            inten = 0.55 + 0.45 * np.sin(t * 2.1 + self._th_ang) ** 2

            for kind, col, target, mult in (
                (0, RGB_EMBER, glow, 0.95),
                (1, RGB_ORANGE, glow, 0.85),
                (2, RGB_ASH, pigment, 0.82),
            ):
                km = (self._th_kind == kind)
                c_arr = np.broadcast_to(col, (int(np.sum(km)), 3))
                self._splat_points(target, xs[km], ys[km], c_arr, inten[km] * mult, spread=1, irregular=(kind == 2))
            alpha = np.maximum(alpha, np.clip(np.max(pigment, axis=2) * 1.1, 0.0, 1.0))

        else:
            # Speaking: smooth ash bed + DENSE volumetric turbulent flame body + 480 particles + 80 sparks
            bm = self._bed_mask
            pigment += self._mound_rgb * bm[..., None] * 0.92
            alpha = np.maximum(alpha, bm * 0.88)
            glow += (bm ** 1.5)[..., None] * RGB_DEEP_ORANGE * 0.48

            # Scrolling volumetric flame silhouette (clear flame shape, NO hard outlines)
            scroll_y = int(t * 52.0) % h
            turb = np.roll(self._fl_noise, -scroll_y, axis=0)
            turb2 = np.roll(self._fl_noise, -(scroll_y * 2) % h, axis=0)

            flame_base = self._mound_base_y - 4.0
            flame_h = h * 0.67
            ny = (flame_base - self._yy) / flame_h  # 0 at base -> 1 at tip
            ny_c = np.clip(ny, 0.0, 1.15)

            # Flickering curved flame spine + secondary licking side-tongues
            sway_main = (
                12.5 * (ny_c ** 1.35) * np.sin(t * 3.9 - ny_c * 4.8)
                + 6.0 * ny_c * np.sin(t * 6.3 - ny_c * 8.2)
                + (turb - 0.5) * 24.0 * (ny_c ** 0.85)
            )
            half_w = 46.0 * (np.clip(ny + 0.08, 0.0, 1.0) ** 0.42) * (np.clip(1.04 - ny, 0.0, 1.0) ** 0.78) + 3.5
            fx = (self._xx - (self.cx + sway_main)) / np.maximum(3.0, half_w)

            # Secondary smaller tongue on right/left for organic silhouette
            sway_side = sway_main * 0.65 + 16.0 * math.sin(t * 2.7 + 0.9) * (ny_c ** 0.9)
            fx_side = (self._xx - (self.cx + sway_side + 14.0 * (1.0 - ny_c * 0.5))) / np.maximum(3.0, half_w * 0.62)
            v_main = np.clip((ny + 0.06) / 0.14, 0.0, 1.0) * np.clip((1.04 - ny) / 0.22, 0.0, 1.0)
            v_side = np.clip((ny + 0.02) / 0.14, 0.0, 1.0) * np.clip((0.76 - ny) / 0.22, 0.0, 1.0)

            body = np.exp(-1.55 * fx * fx) * v_main * (0.76 + 0.44 * turb)
            tongue = np.exp(-1.85 * fx_side * fx_side) * v_side * (0.65 + 0.55 * turb2) * 0.65
            dens = np.clip(np.maximum(body, tongue), 0.0, 1.25)

            # Layered temperature color: warm ember inner heart -> orange mid -> deep maple outer tips
            w_inner = np.clip((dens - 0.58) * 1.9 * (1.0 - ny_c * 0.68), 0.0, 1.0)[..., None]
            w_mid = np.clip((dens - 0.22) * 1.5 * (1.0 - ny_c * 0.25), 0.0, 1.0)[..., None]
            flame_rgb = (
                (1.0 - w_mid) * RGB_MAPLE
                + w_mid * ((1.0 - w_inner) * RGB_ORANGE + w_inner * RGB_EMBER)
            )
            dens_m = np.clip(dens, 0.0, 1.0)[..., None]
            pigment += dens_m * flame_rgb * 0.62
            glow += (dens_m ** 1.15) * flame_rgb * 0.78
            alpha = np.maximum(alpha, np.clip(dens * 0.94, 0.0, 1.0))

            # 480 moving glowing flame particles flowing inside the flame body
            age = (self._fl_ph + t * self._fl_spd) % 1.0
            ys = (flame_base - 4.0) - age * (flame_h * 0.94 * self._fl_h)
            env = np.sin(age * math.pi) ** 0.55 * (1.0 - 0.62 * age)
            p_sway = 11.5 * (age ** 1.35) * np.sin(t * 3.9 - age * 4.8 + self._fl_sway * 0.30)
            xs = self.cx + self._fl_lat * (28.0 * env + 3.0) + p_sway
            p_col = RGB_EMBER * (1.0 - age[:, None] * 0.65) + RGB_ORANGE * (age[:, None] * 0.65)
            p_int = (np.sin(age * math.pi) ** 0.7) * 0.36
            self._splat_points(glow, xs, ys, p_col, p_int, spread=1)

            # 80 bright rising sparks floating up above the flame
            sp_age = (self._sp_ph + t * self._sp_spd) % 1.0
            sp_y = (flame_base - 26.0) - sp_age * (h * 0.78)
            sp_x = self.cx + self._sp_x * (0.52 + 0.95 * sp_age) + np.sin(t * 3.2 + self._sp_sw + sp_age * 4.5) * 12.0
            sp_int = (1.0 - sp_age) ** 0.75 * 1.15
            sp_col = RGB_EMBER * (1.0 - sp_age[:, None] * 0.45) + RGB_ORANGE * (sp_age[:, None] * 0.45)
            self._splat_points(glow, sp_x, sp_y, sp_col, sp_int, spread=1)

        # 2-scale additive glow / bloom pass (pure numpy, smooth with zero blockiness)
        g2 = _blur_2d(glow[::2, ::2], passes=3)
        bloom_tight = _upsample_smooth(g2, h, w, 2)
        g4 = _blur_2d(glow[::4, ::4], passes=4)
        bloom_wide = _upsample_smooth(g4, h, w, 4)

        total_glow = glow + bloom_tight * 0.80 + bloom_wide * 0.50
        # Hue-preserving soft tone map so deep orange and soft teal never wash out to white
        max_g = np.max(total_glow, axis=2, keepdims=True)
        scale_g = np.where(max_g > 1e-5, 1.0 / (1.0 + 0.48 * max_g), 1.0)
        mapped_glow = total_glow * scale_g

        rgb = np.clip(pigment + mapped_glow, 0.0, 1.0)
        glow_alpha = np.clip(np.max(mapped_glow, axis=2) * 1.15, 0.0, 1.0)
        out_alpha = np.clip(alpha + glow_alpha * (1.0 - alpha), 0.0, 1.0)

        out = np.empty((h, w, 4), dtype=np.float32)
        out[..., :3] = rgb
        out[..., 3] = out_alpha
        return out

    def to_premultiplied_bgra(self, rgba: np.ndarray) -> np.ndarray:
        """Convert float32 straight RGBA (0..1) into contiguous uint8 premultiplied BGRA for Qt/Win32."""
        a = np.clip(rgba[..., 3:4], 0.0, 1.0)
        rgb_pm = np.clip(rgba[..., :3] * a, 0.0, 1.0)
        bgra = np.empty((self.h, self.w, 4), dtype=np.uint8)
        bgra[..., 0] = (rgb_pm[..., 2] * 255.0 + 0.5).astype(np.uint8)
        bgra[..., 1] = (rgb_pm[..., 1] * 255.0 + 0.5).astype(np.uint8)
        bgra[..., 2] = (rgb_pm[..., 0] * 255.0 + 0.5).astype(np.uint8)
        bgra[..., 3] = (a[..., 0] * 255.0 + 0.5).astype(np.uint8)
        return np.ascontiguousarray(bgra)


# ==============================================================================
# Non-Blocking Crash-Resilient Subprocess Controller
# ==============================================================================

class JarvisScreenController:
    """Non-blocking, crash-resilient controller for the Living Ember HUD subprocess."""

    def __init__(self, script_path: Path | None = None, python_exe: str | None = None) -> None:
        self._script = script_path or Path(__file__).resolve()
        self._python = python_exe or sys.executable
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._queue: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=32)
        self._worker: threading.Thread | None = None
        self._last_state: str = "Standby"
        self._last_command: str = ""
        self._last_reply: str = ""

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def _ensure_worker(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._worker = threading.Thread(target=self._writer_loop, name="ash-ember-hud-ipc", daemon=True)
        self._worker.start()

    def _enqueue(self, payload: dict[str, Any]) -> None:
        self._ensure_worker()
        try:
            self._queue.put_nowait(payload)
        except queue.Full:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self._queue.put_nowait(payload)
            except queue.Full:
                pass

    def _writer_loop(self) -> None:
        while True:
            payload = self._queue.get()
            with self._lock:
                proc = self._proc
            if proc is None or proc.poll() is not None or proc.stdin is None:
                continue
            try:
                line = json.dumps(payload, ensure_ascii=True) + "\n"
                proc.stdin.write(line)
                proc.stdin.flush()
            except Exception:
                with self._lock:
                    if self._proc is proc:
                        self._proc = None

    def show(self) -> bool:
        with self._lock:
            running = self._proc is not None and self._proc.poll() is None
            if not running:
                try:
                    flags = 0x08000000 if os.name == "nt" else 0
                    self._proc = subprocess.Popen(
                        [self._python, str(self._script)],
                        stdin=subprocess.PIPE,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        text=True,
                        encoding="utf-8",
                        bufsize=1,
                        creationflags=flags,
                    )
                except Exception:
                    self._proc = None
                    return False
        self._enqueue({"type": "state", "state": self._last_state})
        if self._last_command or self._last_reply:
            self._enqueue({"type": "transcript", "command": self._last_command, "reply": self._last_reply})
        self._enqueue({"type": "show"})
        return True

    def hide(self) -> None:
        """'hide screen' closes the HUD process cleanly."""
        self.close()

    def set_state(self, state: str) -> None:
        if str(state or "").strip().lower() == "quit":
            self.close()
            return
        self._last_state = normalize_hud_state(state)
        if self.is_running():
            self._enqueue({"type": "state", "state": self._last_state})

    def set_transcript(self, command: str, reply: str) -> None:
        self._last_command = _clean_text(command, max_len=200)
        self._last_reply = _clean_text(reply, max_len=260)
        if self.is_running():
            self._enqueue({"type": "transcript", "command": self._last_command, "reply": self._last_reply})

    def close(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                if proc.stdin:
                    proc.stdin.write(json.dumps({"type": "quit"}) + "\n")
                    proc.stdin.flush()
                    proc.stdin.close()
            except Exception:
                pass


_CONTROLLER = JarvisScreenController()


def get_controller() -> JarvisScreenController:
    return _CONTROLLER


def handle_jarvis_screen_command(command: str) -> str | None:
    action = parse_jarvis_screen_command(command)
    if action == "show":
        ok = _CONTROLLER.show()
        return "Showing the ASH screen, Master." if ok else "I couldn't start the ASH screen right now, Master."
    if action == "hide":
        _CONTROLLER.hide()
        return "ASH screen closed, Master."
    return None


def notify_state(state: str) -> None:
    try:
        _CONTROLLER.set_state(state)
    except Exception:
        pass


def notify_transcript(command: str, reply: str) -> None:
    try:
        _CONTROLLER.set_transcript(command, reply)
    except Exception:
        pass


# ==============================================================================
# Software Layered Window (PyQt6 Raster QWidget + WA_TranslucentBackground)
# ==============================================================================

def _pick_qt_fonts(qfontdb: Any) -> tuple[str, str]:
    fams = {f.lower(): f for f in qfontdb.families()}
    text_font = "Georgia"
    for cand in ("yu mincho", "yu mincho demibold", "georgia", "times new roman"):
        if cand in fams:
            text_font = fams[cand]
            break
    cjk_font = text_font
    for cand in ("yu mincho", "yu mincho demibold", "simsun", "ms mincho", "meiryo"):
        if cand in fams:
            cjk_font = fams[cand]
            break
    return text_font, cjk_font


def run_hud_app(
    screenshot_path: str | None = None,
    demo_state: str | None = None,
    dark_backdrop: bool = False,
    measure_cpu_s: float = 0.0,
) -> None:
    os.environ.setdefault("QT_OPENGL", "software")
    os.environ.setdefault("QT_QUICK_BACKEND", "software")

    from PyQt6.QtCore import QPoint, QRectF, Qt, QTimer
    from PyQt6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QPen
    from PyQt6.QtWidgets import QApplication, QWidget

    QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseSoftwareOpenGL)
    app = QApplication(sys.argv[:1])

    text_font_name, cjk_font_name = _pick_qt_fonts(QFontDatabase)

    demo_norm = normalize_hud_state(demo_state) if demo_state else "Standby"
    demo_replies = {
        "Standby": "Embers resting quietly. Say Hey Ash whenever you need me.",
        "Listening": "Listening closely, Master.",
        "Thinking": "Gathering thoughts from the local model...",
        "Speaking": "A black hole is a region of spacetime where gravity is so strong that nothing, not even light, can escape.",
        "Error": "Local model (Ollama) is offline. Ember cooled to ash.",
    }

    psutil.cpu_percent(interval=None)
    metrics_var = read_system_metrics(cpu_interval=0.15)
    inbox: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=64)
    stop_ev = threading.Event()
    self_proc = psutil.Process()
    self_proc.cpu_percent(interval=None)

    def _stdin_reader() -> None:
        try:
            for line in sys.stdin:
                if stop_ev.is_set():
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                    if isinstance(msg, dict):
                        inbox.put_nowait(msg)
                except Exception:
                    continue
        except Exception:
            pass

    if not screenshot_path:
        threading.Thread(target=_stdin_reader, daemon=True).start()

    def _metrics_loop() -> None:
        while not stop_ev.is_set():
            m = read_system_metrics(cpu_interval=0.35)
            metrics_var.update(m)
            stop_ev.wait(2.2)

    threading.Thread(target=_metrics_loop, daemon=True).start()

    backdrop_win = None
    if dark_backdrop:
        backdrop_win = QWidget()
        backdrop_win.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool)
        backdrop_win.setStyleSheet("background-color: #0E1014;")
        backdrop_win.resize(520, 560)

    class LivingEmberWindow(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle("ASH")
            self.setWindowFlags(
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.Tool
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setMouseTracking(True)

            self.resize(460, 505)
            self._renderer = LivingEmberRenderer(width=320, height=280)
            self._bgra_buf: np.ndarray | None = None
            self._state = demo_norm
            self._prev_state = demo_norm
            self._blend = 1.0
            self._state_age = 10.0 if demo_state else 0.0
            self._t = 0.0
            self._hovered = False
            self._hover_alpha = 0.0
            self._drag_offset: QPoint | None = None
            self._cmd = "what is a black hole" if demo_state else ""
            self._reply = demo_replies.get(demo_norm, "Standing by.") if demo_state else "Standing by."

            self._timer = QTimer(self)
            self._timer.timeout.connect(self._tick)
            self._timer.start(55)

        def enterEvent(self, event: Any) -> None:
            self._hovered = True
            super().enterEvent(event)

        def leaveEvent(self, event: Any) -> None:
            self._hovered = False
            super().leaveEvent(event)

        def mousePressEvent(self, event: Any) -> None:
            if event.button() == Qt.MouseButton.LeftButton:
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

        def mouseMoveEvent(self, event: Any) -> None:
            if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
                self.move(event.globalPosition().toPoint() - self._drag_offset)

        def mouseReleaseEvent(self, event: Any) -> None:
            self._drag_offset = None

        def _tick(self) -> None:
            while True:
                try:
                    msg = inbox.get_nowait()
                except queue.Empty:
                    break
                mtype = msg.get("type")
                if mtype == "state":
                    nxt = normalize_hud_state(str(msg.get("state", "Standby")))
                    if nxt != self._state:
                        self._prev_state = self._state
                        self._state = nxt
                        self._blend = 0.0
                        self._state_age = 0.0
                elif mtype == "transcript":
                    self._cmd = _clean_text(str(msg.get("command", "")), max_len=200)
                    self._reply = _clean_text(str(msg.get("reply", "")), max_len=260)
                elif mtype in ("hide", "quit"):
                    stop_ev.set()
                    app.quit()
                    return
                elif mtype == "show":
                    self.show()
                    self.raise_()

            if self._blend < 1.0:
                self._blend = min(1.0, self._blend + 0.12)
            self._state_age += 0.055
            target_h = 1.0 if self._hovered else 0.0
            self._hover_alpha += (target_h - self._hover_alpha) * 0.22
            self._t += 0.06
            self.update()

        def _draw_shadowed_text(
            self,
            p: QPainter,
            rect: QRectF,
            flags: Qt.AlignmentFlag,
            text: str,
            color: QColor,
        ) -> None:
            p.setPen(QColor(8, 6, 5, 210))
            p.drawText(rect.translated(1.0, 1.0), flags, text)
            p.setPen(color)
            p.drawText(rect, flags, text)

        def paintEvent(self, event: Any) -> None:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

            w = self.width()

            # 1. Per-pixel RGBA Living Ember shape (smooth cross-fade between states)
            curr_rgba = self._renderer.render_state_rgba(self._state, self._t, self._state_age)
            if self._blend < 0.99 and self._prev_state != self._state:
                prev_rgba = self._renderer.render_state_rgba(self._prev_state, self._t, 10.0)
                rgba = prev_rgba * (1.0 - self._blend) + curr_rgba * self._blend
            else:
                rgba = curr_rgba
            self._bgra_buf = self._renderer.to_premultiplied_bgra(rgba)
            qimg = QImage(
                self._bgra_buf.data,
                self._renderer.w,
                self._renderer.h,
                self._renderer.w * 4,
                QImage.Format.Format_ARGB32_Premultiplied,
            )

            art_w, art_h = 392, 344
            art_x = (w - art_w) // 2 - 8
            art_y = 4
            p.drawImage(QRectF(art_x, art_y, art_w, art_h), qimg)

            # 2. Red square hanko seal (灰) nestled right beside the shape
            seal_sz = 34
            sx = art_x + art_w - 58
            sy = art_y + 214
            p.setPen(QPen(QColor("#8E2C36"), 1.5))
            p.setBrush(QColor(COL_MAPLE))
            p.drawRoundedRect(QRectF(sx, sy, seal_sz, seal_sz), 3.0, 3.0)
            seal_font = QFont(cjk_font_name, 16)
            seal_font.setBold(True)
            p.setFont(seal_font)
            p.setPen(QColor("#F5EFE8"))
            p.drawText(QRectF(sx, sy - 1, seal_sz, seal_sz), Qt.AlignmentFlag.AlignCenter, "灰")

            # 3. Soft feathered dark smoky cushion (NO hard box, stays readable on pure white wallpaper)
            cap_w = 346.0
            cap_x = (w - cap_w) / 2.0
            cap_y = 336.0
            cap_h = 114.0 + (42.0 if self._hover_alpha > 0.05 else 0.0)

            p.setPen(Qt.PenStyle.NoPen)
            for pad, rad, alpha_v in ((18.0, 34.0, 26), (11.0, 28.0, 56), (5.0, 22.0, 108), (0.0, 18.0, 212)):
                p.setBrush(QColor(14, 11, 10, alpha_v))
                p.drawRoundedRect(
                    QRectF(cap_x - pad, cap_y - pad * 0.75, cap_w + pad * 2.0, cap_h + pad * 1.5),
                    rad,
                    rad,
                )

            accent = QColor(STATE_STYLE.get(self._state, STATE_STYLE["Standby"])["accent"])
            st_font = QFont(text_font_name, 11)
            st_font.setBold(True)
            p.setFont(st_font)
            self._draw_shadowed_text(
                p,
                QRectF(cap_x + 8, cap_y + 4, cap_w - 16, 22),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                self._state,
                accent,
            )

            cmd_font = QFont(text_font_name, 9)
            cmd_font.setItalic(True)
            p.setFont(cmd_font)
            cmd_txt = f"“{self._cmd}”" if self._cmd else ""
            if cmd_txt:
                self._draw_shadowed_text(
                    p,
                    QRectF(cap_x + 12, cap_y + 26, cap_w - 24, 24),
                    Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                    cmd_txt,
                    QColor(228, 219, 208, 235),
                )

            rep_font = QFont(text_font_name, 10)
            p.setFont(rep_font)
            rep_y = cap_y + (48 if cmd_txt else 30)
            self._draw_shadowed_text(
                p,
                QRectF(cap_x + 12, rep_y, cap_w - 24, 64),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                self._reply,
                QColor(250, 246, 240, 250),
            )

            # 4. CPU / RAM / GPU as three thin brush strokes — hidden until mouse hover
            if self._hover_alpha > 0.05:
                ha = int(240 * self._hover_alpha)
                ty = cap_y + 116
                bw = (cap_w - 44) / 3.0
                cpu = float(metrics_var.get("cpu_pct", 0.0))
                ram_p = float(metrics_var.get("ram_pct", 0.0))
                gpu_u = metrics_var.get("gpu_used_mb")
                gpu_t = metrics_var.get("gpu_total_mb")
                gpu_p = (100.0 * gpu_u / gpu_t) if (gpu_u is not None and gpu_t) else 0.0
                gpu_lbl = f"GPU {gpu_u}M" if gpu_u is not None else "GPU N/A"

                items = (
                    (f"CPU {cpu:.0f}%", cpu, COL_EMBER),
                    (f"RAM {ram_p:.0f}%", ram_p, COL_ORANGE),
                    (gpu_lbl, gpu_p, COL_MAPLE),
                )
                tf = QFont(text_font_name, 8)
                p.setFont(tf)
                for idx, (lbl, pct, col_hex) in enumerate(items):
                    bx = cap_x + 10 + idx * (bw + 12)
                    p.setPen(QColor(225, 215, 204, ha))
                    p.drawText(QRectF(bx, ty, bw, 14), Qt.AlignmentFlag.AlignLeft, lbl)
                    p.setPen(QPen(QColor(82, 74, 68, int(ha * 0.7)), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    p.drawLine(int(bx), int(ty + 20), int(bx + bw), int(ty + 20))
                    c = QColor(col_hex)
                    c.setAlpha(ha)
                    fill_w = max(4.0, bw * max(0.0, min(100.0, pct)) / 100.0)
                    p.setPen(QPen(c, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    p.drawLine(int(bx), int(ty + 20), int(bx + fill_w), int(ty + 20))

            p.end()

    win = LivingEmberWindow()
    screen = app.primaryScreen()
    if screen is not None:
        sg = screen.availableGeometry()
        if backdrop_win is not None:
            bx = sg.x() + (sg.width() - backdrop_win.width()) // 2
            by = sg.y() + (sg.height() - backdrop_win.height()) // 2
            backdrop_win.move(bx, by)
            backdrop_win.show()
            win.move(bx + (backdrop_win.width() - win.width()) // 2, by + (backdrop_win.height() - win.height()) // 2)
        else:
            win.move(sg.x() + sg.width() - win.width() - 36, sg.y() + (sg.height() - win.height()) // 2)
    win.show()
    win.raise_()

    if screenshot_path:
        wait_ms = max(950, int(measure_cpu_s * 1000))
        def _capture_and_exit() -> None:
            try:
                app.processEvents()
                cpu_sample = self_proc.cpu_percent(interval=None) / max(1, (psutil.cpu_count() or 1))
                target = backdrop_win if backdrop_win is not None else win
                dpr = float(target.devicePixelRatioF())
                gx, gy = int(round(target.x() * dpr)), int(round(target.y() * dpr))
                gw, gh = int(round(target.width() * dpr)), int(round(target.height() * dpr))
                ps_cmd = (
                    "Add-Type -AssemblyName System.Drawing; "
                    f"$bmp = New-Object System.Drawing.Bitmap({gw}, {gh}); "
                    "$g = [System.Drawing.Graphics]::FromImage($bmp); "
                    f"$g.CopyFromScreen({gx}, {gy}, 0, 0, $bmp.Size); "
                    "$g.Dispose(); "
                    f"$bmp.Save('{screenshot_path.replace(chr(39), chr(39)*2)}', [System.Drawing.Imaging.ImageFormat]::Png); "
                    "$bmp.Dispose()"
                )
                flags = 0x08000000 if os.name == "nt" else 0
                subprocess.run(
                    ["powershell", "-NoProfile", "-Command", ps_cmd],
                    check=True, capture_output=True, text=True, timeout=10, creationflags=flags,
                )
                print(
                    f"EMBER_V3[{demo_norm}]: win={gw}x{gh} hud_cpu={cpu_sample:.2f}% "
                    f"sys_cpu={metrics_var.get('cpu_pct', 0.0):.1f}% path={screenshot_path}"
                )
            finally:
                stop_ev.set()
                app.quit()

        QTimer.singleShot(wait_ms, _capture_and_exit)

    app.exec()
    stop_ev.set()


if __name__ == "__main__":
    ss = None
    st = None
    backdrop = "--backdrop" in sys.argv
    meas = 0.0
    if "--screenshot" in sys.argv:
        idx = sys.argv.index("--screenshot")
        if idx + 1 < len(sys.argv):
            ss = sys.argv[idx + 1]
    if "--state" in sys.argv:
        idx = sys.argv.index("--state")
        if idx + 1 < len(sys.argv):
            st = sys.argv[idx + 1]
    if "--measure-s" in sys.argv:
        idx = sys.argv.index("--measure-s")
        if idx + 1 < len(sys.argv):
            meas = float(sys.argv[idx + 1])
    run_hud_app(screenshot_path=ss, demo_state=st, dark_backdrop=backdrop, measure_cpu_s=meas)

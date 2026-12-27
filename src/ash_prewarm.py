import os, sys, time
from pathlib import Path

def _load_configured_model(config_path: Path | None = None) -> str:
    try:
        import ash_understand as _au_cfg
        return _au_cfg.get_configured_model(config_path or _au_cfg.CONFIG_PATH)
    except Exception:
        return "qwen3.5:4b"


os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

if "--now" not in sys.argv:
    time.sleep(8)

t0 = time.monotonic()

# 1. Warm Python/PyTorch/Whisper/Kokoro DLLs into OS file cache
import httpx
from faster_whisper import WhisperModel
from openjarvis.speech.kokoro_tts import KokoroTTSBackend

# 2. Stream cached HuggingFace weights into Windows Standby RAM cache
cache_dir = Path.home() / ".cache" / "huggingface" / "hub"
if cache_dir.exists():
    for p in cache_dir.rglob("*"):
        try:
            if p.is_file() and p.stat().st_size > 1_000_000:
                with p.open("rb") as f:
                    while f.read(4 * 1024 * 1024):
                        pass
        except Exception:
            pass

# 3. Pre-load qwen3.5:4b into RTX 4060 VRAM
try:
    httpx.post(
        "http://127.0.0.1:11434/api/chat",
        json={"model": _load_configured_model(), "messages": [], "keep_alive": "30m"},
        timeout=30.0,
    )
except Exception:
    pass

print(f"Ash pre-warm complete in {time.monotonic() - t0:.1f}s")

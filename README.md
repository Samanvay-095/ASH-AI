# ASH AI

A privacy-first, low-latency local desktop AI assistant built on top of **OpenJarvis**, **Ollama**, **faster-whisper**, and **Kokoro-82M** on Windows 11 (RTX 4060 8 GB VRAM).

## Architecture

```mermaid
flowchart LR
    A["Voice Wake (Hey Ash / Jarvis) or Enter-to-Type"] --> B["faster-whisper small.en + Silero VAD"]
    B --> C{"Fast Action Router"}
    C -->|System / Gmail / Calendar / Spotify / WhatsApp / Vision / Timers| D["Local Python & OS Handlers"]
    C -->|General Chat| E["Direct Ollama API (qwen3.5:4b, <1s)"]
    C -->|Multi-step / Tool Agent| F["OpenJarvis Orchestrator (:8000)"]
    D & E & F --> G["Kokoro-82M TTS (af_bella, Space/Esc interruptible)"]
```

## Key Features
- **Hands-Free + Instant Typing:** Parallel offline startup (~4.8s warm, pre-warmed at Windows login via ash_prewarm.py), faster-whisper (small.en + Silero VAD), 12s follow-up window, and <64ms Enter-to-type mode.
- **Sub-Second Local Chat:** Direct Ollama chat with qwen3.5:4b (0.81s-1.05s, 100% GPU) + compact personal memory injection.
- **On-Demand Gmail & Calendar:** Fast itertools.islice inbox/calendar summarization (~6.8s), direct browser email opening, and natural-language Gmail compose drafting.
- **Local Screen Vision & OCR:** 960x540 JPEG capture analyzed locally via qwen3.5:4b (~2.9s), plus screen-to-clipboard OCR.
- **Windows & Media Controls:** Battery, disk, RTX 4060 temp/VRAM telemetry, volume/mute/lock, Spotify album-context playback, WhatsApp desktop notification reader & voice-confirmed sender, and spoken timers.
- **8:00 AM IST Spoken Briefing:** Scheduled daily digest combining Gmail, Google Calendar, and Hacker News via Kokoro TTS.

## Local LLM Benchmarks (RTX 4060 Laptop 8 GB VRAM)

| Model | Size | GPU Offload | Throughput / Latency | Role |
|---|---|---|---|---|
| qwen3.5:4b | 3.4 GB | 100% GPU | 0.81s-1.05s chat, 2.9s vision | Voice chat, vision, memory extraction |
| rafw007/qwen35-claude-coder:4b | 5.4 GB | 100% GPU | ~69 tok/s (65k ctx) | Local coding via Claude Code |
| qwen3.5-32k:latest | 7.3 GB | 76% GPU / 24% CPU | Too slow for interactive use | Benchmarked & skipped |

## Key Engineering Fixes (patches/openjarvis_fixes.patch)
1. **Strict JSON Memory Extraction:** Fixed reasoning-tag contamination in memory/extractor.py (231/231 tests passing in tests/memory/).
2. **Windows OAuth URL Truncation:** Replaced cmd /c start with os.startfile(url) in core/utils.py so & query parameters are preserved.
3. **Bounded Gmail Sync:** Replaced full-mailbox list(c.sync()) drain with itertools.islice(c.sync(...), 5), cutting email checks from hanging to 6.8s.
4. **Spotify Context Playback:** Passed context_uri + offset so next track works cleanly.

## Setup
1. Install OpenJarvis (uv sync --extra server --extra voice --extra speech) and Ollama (ollama pull qwen3.5:4b).
2. Copy config.example.toml to ~/.openjarvis/config.toml and configure your OAuth connectors.
3. Run python src/ash_wake.py (or add src/ash_prewarm.py to Windows Startup).

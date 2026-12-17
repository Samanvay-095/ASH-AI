# ASH AI -- Local-First Windows 11 Voice Operator & Autonomous Coding Agent

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Platform Windows 11](https://img.shields.io/badge/Platform-Windows%2011-0078D6?logo=windows&logoColor=white)
![GPU RTX 4060](https://img.shields.io/badge/GPU-RTX%204060%208GB-76B900?logo=nvidia&logoColor=white)
![MCP v2](https://img.shields.io/badge/MCP-SDK%20v2-00E5FF)
![Local LLM Ollama](https://img.shields.io/badge/Local%20LLM-Ollama%20Qwen3.5-000000)

**ASH AI** is a modular, locally hosted Windows 11 desktop AI operator built on top of OpenJarvis. Engineered for low-latency offline voice interaction on an RTX 4060 (8 GB VRAM), ASH combines local speech-to-text, neural TTS, zero-hallucination system intelligence, an autonomous multi-file coding agent, a hybrid SQLite RAG knowledge vault, a live PyQt6 HUD overlay, and a multi-server **Model Context Protocol (MCP v2)** client.

---

## System Architecture

```mermaid
flowchart TB
    Input["Voice Wake Word and Keyboard<br/>faster-whisper small.en"] --> Core["ash_wake.py<br/>Intent Router and Lazy Loader"]
    Core --> Ops["ash_ops.py<br/>Ash Code v2, Git Copilot, OS Operator"]
    Core --> Sys["ash_sys.py<br/>Disk, RAM, GPU, App Telemetry"]
    Core --> Vault["ash_vault.py<br/>SQLite FTS5 + nomic-embed-text RAG"]
    Core --> MCP["ash_mcp.py<br/>MCP v2 Client - stdio and HTTP"]
    Core --> Brain["Hybrid LLM Router<br/>Ollama qwen3.5:4b and OpenRouter"]
    MCP --> LocalMCP["ash_mcp_local.py<br/>fetch_url, query_sqlite, clipboard"]
    MCP --> ExtMCP["External MCP Servers<br/>mcp-server-git and Playwright"]
    Ops -.->|UDP 50555| HUD["ash_hud.py<br/>PyQt6 Holodesk Orb and Banner"]
    Vault -.->|UDP 50555| HUD
    MCP -.->|UDP 50555| HUD
    Core --> Voice["Kokoro-82M Neural TTS - af_bella"]
```

---

## Core Engineering Highlights

* **Zero-Hallucination Ground Truth (`ash_sys.py` & `ash_ops.py`):** Hardware metrics (GPU VRAM/utilization, RAM, fixed drives, app folder sizes) and path lookups run deterministic local OS probes before answering.
* **Autonomous `Ash Code v2` Agent (`ash_ops.py`):** 12-step self-healing ReAct coding loop with symbol-indexed repo mapping (`repo_map`), unified diffs, sequential undo stack, C++/Python/Web scaffolding, project runner, and VS Code jump-to-line (`code --reuse-window --goto`).
* **Confirmation-Gated Safety & Git Copilot:** Destructive OS actions and `git commit`/`push` require explicit confirmation and scan diffs for secret leaks prior to staging.
* **Hybrid SQLite Knowledge Vault (`ash_vault.py`):** Combines SQLite **FTS5 BM25** search with local **Ollama `nomic-embed-text`** cosine similarity, indexing PDFs, codebases, Markdown notes, and YouTube lectures with `[MM:SS]` citations.
* **Plug-and-Play MCP v2 Client (`ash_mcp.py` + `ash_mcp_local.py`):** Connects to multiple `stdio` and Streamable HTTP MCP servers in `mcp_servers.json` (`mcp-server-git`, Playwright Edge automation, and Ash's local SQLite/web/clipboard server).
* **Focus-Safe PyQt6 Holodesk HUD (`ash_hud.py`):** Non-intrusive desktop orb + top-center `AshAgentBanner` on UDP `50555` for real-time agent progress without stealing focus.

## Measured Performance (RTX 4060 8 GB, Windows 11)

| Operation | Measured Latency | Mode |
| :--- | :---: | :--- |
| Desktop Cold Boot (staggered STT -> TTS/LLM) | **~3.9-7.6 s** | Local Offline Cache |
| Workspace Switch / Folder Locator / VS Code Jump | **0.00-0.06 s** | Deterministic Python |
| Repo Symbol Map (`show repo map`) | **~0.86 s** | Local AST/Regex Indexer |
| Fast Local Turn (`qwen3.5:4b`, `think=False`) | **~0.8-2.0 s** | Local Ollama |
| MCP Multi-Server Discovery (`stdio` JSON-RPC) | **~2.4 s** | MCP SDK v2 |

## Repository Layout

* `src/ash_wake.py` -- Wake-word loop, lazy router, Heavy Brain fallback, Kokoro TTS
* `src/ash_ops.py` -- `Ash Code v2`, VS Code jump-to-line, project scaffolder/runner, Git Copilot
* `src/ash_sys.py` -- Live disk distribution, folder sizing, RAM/GPU telemetry
* `src/ash_vault.py` -- Hybrid SQLite FTS5 + vector RAG & YouTube digester
* `src/ash_mcp.py` & `src/ash_mcp_local.py` -- Multi-server MCP v2 client & local `MCPServer`
* `src/ash_hud.py` & `src/ash_prewarm.py` -- PyQt6 Holodesk HUD, UDP `50555` banner, staggered pre-warmer

Built by [Samanvay Singh Thakur](https://github.com/Samanvay-095).

<!-- ASH-UTILITIES-START -->
## Built-In Offline Utilities & Windows Inspectors

Verified with **335 passing pytest tests** (`0` SyntaxWarnings) across `evals/test_policy.py`, `evals/test_context.py`, `evals/test_tasks.py`, and `evals/test_wake_router.py`.

### Offline Utilities (Clipboard-Ready)
* **Encoders & Decoders:** Base64, URL (`url encode` / `url decode`), JWT (`jwt decode`), Base-N (`to hex` / `from bin`), NATO phonetic (`nato <text>`)
* **Text & Data Tools:** JSON keys & dot-path extractor (`json keys`, `json get a.b`), CSV/TSV inspector (`csv info`, `csv headers`), Regex tester (`regex test <pat> :: <txt>`), line deduplicator & sorter (`dedupe lines`, `sort lines`), identifier case converter (`to snake` / `to camel` / `to kebab`), slugifier & filename sanitizer (`slugify`, `safe filename`), link/email extractor (`extract links`, `extract emails`), text stats & reading time (`text stats`)
* **Security & Generators:** Cryptographic hashes (`hash sha256` / `md5` / `sha1` / `sha512`), UUID v4 & random tokens (`generate uuid`, `random token 32`), password strength & entropy (`password strength`)
* **Math, Time & Networking:** Unit converter (`convert 100 c to f`), percentage & ratio calculator (`percent 15 of 240`, `ratio 1920 1080`), Unix epoch & ISO converter (`unix now`, `from epoch`), cron explainer (`explain cron 0 9 * * 1-5`), IPv4 CIDR/subnet calculator (`subnet 192.168.1.0/24`)

### Windows System Inspectors (PowerShell-Powered)
* **Hardware & OS:** OS version & build (`windows version`), CPU specs (`cpu info`), GPU & graphics drivers (`gpu info`), physical RAM modules (`ram info`), BIOS & motherboard (`bios info`), displays & resolution (`display info`), battery & power plans (`battery info`, `power plan`)
* **Storage & Processes:** Disk space (`disk space`), top RAM processes (`top ram`), installed software (`installed apps <query>`), Windows services (`service status <name>`), scheduled tasks (`scheduled tasks`), system event errors (`system errors`), environment variables & PATH (`env var PATH`, `path entries`)
* **Networking & Peripherals:** Active network adapters & IP/MAC (`network adapters`), listening TCP ports (`listening ports`, `check port 11434`), Wi-Fi signal & profile (`wifi info`), Bluetooth devices (`bluetooth devices`), audio endpoints (`audio devices`)
<!-- ASH-UTILITIES-END -->

## Modular Dispatch Architecture (`src/ash_dispatch.py`)

ASH-AI uses a lightweight lookup-table dispatcher (`src/ash_dispatch.py`, ~5 ms cold import) hooked directly into `src/ash_wake.py` for instant offline math, clipboard utilities, and Windows system/hardware inspections.

- **Offline Vector Metrics**: `wavehedges`, `motyka`, `ruzicka`, `clark`, `pearson` (plus legacy set/string metrics in `ash_wake.py`)
- **Windows Inspectors**: `system health snapshot`, `disk space summary`, `gpu status summary`, `network adapters summary`, `top memory processes`, `top cpu processes`, `listening ports summary`, `startup apps summary`, `battery health summary`
- **Interactive Utilities**: `who is on port <port>`, `clipboard stats`, `dispatch help`
- **Full Command Reference**: See [`docs/DISPATCH_COMMANDS.md`](docs/DISPATCH_COMMANDS.md)

### Verification & Test Suite

The repository is backed by **785 automated tests** covering policy, context, tasks, wake routing, and parametrized end-to-end dispatch checks:

```powershell
& $venvPy -m pytest evals/test_policy.py evals/test_context.py evals/test_tasks.py evals/test_wake_router.py evals/test_dispatch.py -q
```

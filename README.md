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
    Input["Voice Wake Word ('Hey Ash' / 'Jarvis')<br/>faster-whisper (small.en) + Keyboard"] --> Core["ash_wake.py<br/>Intent Router & Lazy Loader"]
    Core --> Ops["ash_ops.py<br/>Ash Code v2 (12-step ReAct)<br/>Git Copilot & Safe OS Operator"]
    Core --> Sys["ash_sys.py<br/>Live Disk, RAM, GPU & App Telemetry"]
    Core --> Vault["ash_vault.py<br/>Hybrid RAG (SQLite FTS5 +<br/>nomic-embed-text) & YouTube Digest"]
    Core --> MCP["ash_mcp.py<br/>MCP v2 Client (stdio + HTTP)"]
    Core --> Brain["Hybrid LLM Router<br/>Local qwen3.5:4b <-> OpenRouter"]
    MCP --> LocalMCP["ash_mcp_local.py<br/>fetch_url | query_sqlite | clipboard"]
    MCP --> ExtMCP["External MCP Servers<br/>mcp-server-git | Playwright"]
    Ops -. "UDP 50555" .-> HUD["ash_hud.py<br/>PyQt6 Holodesk Orb & Banner"]
    Vault -. "UDP 50555" .-> HUD
    MCP -. "UDP 50555" .-> HUD
    Core --> Voice["Kokoro-82M TTS (af_bella)"]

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

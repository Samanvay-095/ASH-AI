## Phase 0 Model Benchmark (idle) — 2026-12-15 00:43 | commit `416688a`

| Model | Base VRAM | Peak VRAM | Ollama GPU % | Cold TTFT | Warm Avg TTFT | Warm Avg Total | Tool Accuracy | Leaks |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `qwen3.5:4b` | 1988 MiB | 5755/8188 MiB | 100.0% | 6.5s | 0.11s | 0.62s | 3/10 | 0 |
  - `qwen3.5:4b` misses: 1:sys_disk->MISSING, 2:sys_telemetry->refuse, 3:locate_folder->MISSING, 4:run_tests->MISSING, 6:vault_search->MISSING, 7:mcp_playwright->MISSING, 8:hud_control->MISSING
| `qwen3.5:9b` | 1988 MiB | 7839/8188 MiB | 100.0% | 10.61s | 0.16s | 1.18s | 2/10 | 0 |
  - `qwen3.5:9b` misses: 1:sys_disk->MISSING, 2:sys_telemetry->MISSING, 3:locate_folder->MISSING, 4:run_tests->MISSING, 5:git_status->MISSING, 6:vault_search->MISSING, 7:mcp_playwright->MISSING, 8:hud_control->MISSING


## Phase 0 Model Benchmark (vscode-edge) — 2026-12-15 00:45 | commit `416688a`

| Model | Base VRAM | Peak VRAM | Ollama GPU % | Cold TTFT | Warm Avg TTFT | Warm Avg Total | Tool Accuracy | Leaks |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `qwen3.5:4b` | 1552 MiB | 5318/8188 MiB | 100.0% | 6.47s | 0.11s | 0.62s | 9/10 | 0 |
| `qwen3.5:9b` | 1550 MiB | 7692/8188 MiB | 100.0% | 9.99s | 0.15s | 1.15s | 9/10 | 0 |

- `qwen3.5:4b` misses: 2:sys_telemetry->refuse
- `qwen3.5:9b` misses: 1:sys_disk->sys_telemetry


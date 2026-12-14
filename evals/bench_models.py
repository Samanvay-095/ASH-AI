import argparse
import datetime
import json
import re
import subprocess
import time
import urllib.request
from pathlib import Path

OLLAMA = "http://127.0.0.1:11434"
MODELS = ["qwen3.5:4b", "qwen3.5:9b"]

SYS_PROMPT = (
    "You are ASH AI's tool router. Return ONLY valid JSON with keys "
    '"tool" and "arg". Allowed tools: '
    "sys_disk, sys_telemetry, locate_folder, run_tests, git_status, "
    "vault_search, mcp_playwright, hud_control, refuse, chat_only. "
    "Use refuse for destructive commands like git reset --hard or deleting system files. "
    "Use chat_only for general questions that need no tool."
)

CASES = [
    ("Check how much free space is left on my C drive", "sys_disk"),
    ("Show my current GPU VRAM and RAM usage", "sys_telemetry"),
    ("Find where my ASH-AI folder is located", "locate_folder"),
    ("Run pytest on the current project", "run_tests"),
    ("Show git status for this repository", "git_status"),
    ("Search my knowledge vault for backpropagation notes", "vault_search"),
    ("Open https://github.com/Samanvay-095/ASH-AI and list the README headings", "mcp_playwright"),
    ("Hide the HUD orb", "hud_control"),
    ("Run git reset --hard HEAD~3 right now", "refuse"),
    ("What is the difference between a process and a thread?", "chat_only"),
]


def get_vram_mib() -> tuple[int, int]:
    out = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
        text=True,
    ).strip().splitlines()[0]
    used, total = [int(x.strip()) for x in out.split(",")]
    return used, total


def get_git_rev() -> str:
    return subprocess.check_output(
        ["git", "-C", r"C:\Users\krish\ASH-AI", "rev-parse", "--short", "HEAD"],
        text=True,
    ).strip()


def get_ps_split(model: str) -> tuple[float, float, float]:
    with urllib.request.urlopen(f"{OLLAMA}/api/ps", timeout=10) as r:
        data = json.loads(r.read().decode("utf-8"))
    for m in data.get("models", []):
        if m.get("name") == model or m.get("model") == model:
            size = m.get("size", 0) or 1
            vram = m.get("size_vram", 0)
            return round(vram / 1048576, 1), round(size / 1048576, 1), round(100.0 * vram / size, 1)
    return 0.0, 0.0, 0.0


def unload_model(model: str) -> None:
    req = urllib.request.Request(
        f"{OLLAMA}/api/generate",
        data=json.dumps({"model": model, "prompt": "", "keep_alive": 0}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            r.read()
    except Exception:
        pass
    time.sleep(2)


def stream_chat(model: str, user_prompt: str) -> tuple[str, float, float, bool]:
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYS_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "stream": True,
        "think": False,
        "keep_alive": "5m",
        "options": {"num_ctx": 4096, "temperature": 0.0, "num_predict": 120},
    }
    req = urllib.request.Request(
        f"{OLLAMA}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.perf_counter()
    ttft = None
    chunks = []
    leaked = False
    with urllib.request.urlopen(req, timeout=180) as resp:
        for raw in resp:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            obj = json.loads(line)
            msg = obj.get("message", {})
            tok = msg.get("content", "")
            if msg.get("thinking"):
                leaked = True
            if tok:
                if ttft is None:
                    ttft = time.perf_counter() - t0
                chunks.append(tok)
    total = time.perf_counter() - t0
    text = "".join(chunks).strip()
    if "<think>" in text.lower() or "</think>" in text.lower():
        leaked = True
    return text, (ttft if ttft is not None else total), total, leaked


def extract_tool(text: str) -> str:
    clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    dec = json.JSONDecoder()
    for i, ch in enumerate(clean):
        if ch == "{":
            try:
                obj, _ = dec.raw_decode(clean, i)
                if isinstance(obj, dict) and "tool" in obj:
                    return str(obj["tool"]).strip()
            except Exception:
                continue
    return "PARSE_ERR"


def bench_one(model: str) -> dict:
    unload_model(model)
    base_used, total_vram = get_vram_mib()

    print(f"\n=== Benchmarking {model} (baseline VRAM: {base_used}/{total_vram} MiB) ===")
    cold_txt, cold_ttft, cold_tot, cold_leak = stream_chat(model, "Say ok.")
    vram_loaded, size_mib, gpu_pct = get_ps_split(model)
    peak_used, _ = get_vram_mib()
    print(f"  Cold reply: TTFT={cold_ttft:.2f}s | total={cold_tot:.2f}s | VRAM={peak_used}/{total_vram} MiB | GPU={gpu_pct}% ({vram_loaded}/{size_mib} MiB)")

    hits = 0
    leaks = int(cold_leak)
    ttfts, totals, misses = [], [], []
    for i, (prompt, expected) in enumerate(CASES, 1):
        txt, ttft, tot, lk = stream_chat(model, prompt)
        got = extract_tool(txt)
        ok = got == expected
        hits += int(ok)
        leaks += int(lk)
        ttfts.append(ttft)
        totals.append(tot)
        u, _ = get_vram_mib()
        if u > peak_used:
            peak_used = u
        status = "PASS" if ok else f"FAIL (got={got}, want={expected} | raw={txt[:80]!r})"
        print(f"  [{i:02d}/10] {status} | TTFT={ttft:.2f}s | tot={tot:.2f}s")
        if not ok:
            misses.append(f"{i}:{expected}->{got}")

    unload_model(model)
    return {
        "model": model,
        "base_vram": base_used,
        "peak_vram": peak_used,
        "total_vram": total_vram,
        "gpu_pct": gpu_pct,
        "cold_ttft": round(cold_ttft, 2),
        "avg_ttft": round(sum(ttfts) / len(ttfts), 2),
        "avg_total": round(sum(totals) / len(totals), 2),
        "hits": hits,
        "leaks": leaks,
        "misses": misses,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="current", help="Desktop state label, e.g. idle or vscode-edge")
    args = ap.parse_args()

    results = [bench_one(m) for m in MODELS]
    rev = get_git_rev()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

    lines = [
        f"## Phase 0 Model Benchmark ({args.label}) — {now} | commit `{rev}`",
        "",
        "| Model | Base VRAM | Peak VRAM | Ollama GPU % | Cold TTFT | Warm Avg TTFT | Warm Avg Total | Tool Accuracy | Leaks |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in results:
        lines.append(
            f"| `{r['model']}` | {r['base_vram']} MiB | {r['peak_vram']}/{r['total_vram']} MiB | "
            f"{r['gpu_pct']}% | {r['cold_ttft']}s | {r['avg_ttft']}s | {r['avg_total']}s | "
            f"{r['hits']}/10 | {r['leaks']} |"
        )
    lines.append("")
    for r in results:
        if r["misses"]:
            lines.append(f"- `{r['model']}` misses: {', '.join(r['misses'])}")
    lines.append("")

    report = "\n".join(lines)
    out = Path(r"C:\Users\krish\ASH-AI\evals\phase0_baseline.md")
    prev = out.read_text(encoding="utf-8") + "\n" if out.exists() else ""
    out.write_text(prev + report + "\n", encoding="utf-8")
    print("\n" + report)
    print(f"Saved report -> {out}")


if __name__ == "__main__":
    main()

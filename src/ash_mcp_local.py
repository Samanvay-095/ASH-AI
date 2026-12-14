from __future__ import annotations

import logging
import re
import sqlite3
import subprocess
from html import unescape
from pathlib import Path

import httpx
try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

logging.getLogger("mcp").setLevel(logging.ERROR)

mcp = MCPServer("ash-local")
VAULT_DB = Path.home() / ".openjarvis" / "knowledge_vault.db"
_WRITE_SQL_RE = re.compile(
    r"\b(?:INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|DETACH|VACUUM|REINDEX)\b",
    re.IGNORECASE,
)


@mcp.tool()
def fetch_url(url: str, max_chars: int = 6000) -> str:
    """Fetch a webpage or documentation URL and return clean readable text."""
    clean_url = url.strip()
    if not clean_url.startswith(("http://", "https://")):
        return "ERROR: URL must start with http:// or https://"
    try:
        r = httpx.get(
            clean_url,
            follow_redirects=True,
            timeout=15.0,
            headers={"User-Agent": "ASH-AI-MCP/1.0"},
        )
        r.raise_for_status()
        body = r.text
        title_m = re.search(r"<title[^>]*>(.*?)</title>", body, re.IGNORECASE | re.DOTALL)
        title = unescape(re.sub(r"\s+", " ", title_m.group(1))).strip() if title_m else clean_url
        body = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", body, flags=re.IGNORECASE | re.DOTALL)
        body = re.sub(r"<[^>]+>", "\n", body)
        body = unescape(body)
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in body.splitlines()]
        text = "\n".join(ln for ln in lines if ln)
        cap = max(500, min(int(max_chars or 6000), 12000))
        return f"TITLE: {title}\nURL: {r.url}\n\n{text[:cap]}"
    except Exception as exc:
        return f"ERROR fetching {clean_url}: {exc}"


@mcp.tool()
def query_sqlite(sql: str, db_path: str = "vault", limit: int = 25) -> str:
    """Run a safe read-only SELECT or PRAGMA query on a local SQLite database (default 'vault' = Ash Knowledge Vault)."""
    q = sql.strip().rstrip(";")
    if not re.match(r"^(?:SELECT|PRAGMA|WITH|EXPLAIN)\b", q, re.IGNORECASE):
        return "BLOCKED: Only read-only SELECT, PRAGMA, WITH, or EXPLAIN queries are permitted."
    if _WRITE_SQL_RE.search(q) or ";" in q:
        return "BLOCKED: Write operations and multi-statement SQL are not allowed."

    target = VAULT_DB if db_path.strip().lower() in ("", "vault", "knowledge_vault") else Path(db_path).expanduser().resolve()
    if not target.exists():
        return f"ERROR: Database not found at {target}"

    try:
        conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
        cur = conn.execute(q)
        cols = [d[0] for d in (cur.description or [])]
        cap = max(1, min(int(limit or 25), 100))
        rows = cur.fetchmany(cap)
        conn.close()
        if not rows:
            return f"Query returned 0 rows from {target.name}."
        header = " | ".join(cols) if cols else "result"
        lines = [header, "-" * min(len(header), 80)]
        for row in rows:
            lines.append(" | ".join(str(v)[:140] for v in row))
        return "\n".join(lines)
    except Exception as exc:
        return f"SQL ERROR: {exc}"


@mcp.tool()
def get_clipboard() -> str:
    """Read current text from the Windows clipboard."""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
            capture_output=True, text=True, timeout=5, creationflags=0x08000000,
        )
        txt = (r.stdout or "").strip()
        return txt[:4000] if txt else "(clipboard is empty)"
    except Exception as exc:
        return f"ERROR reading clipboard: {exc}"


@mcp.tool()
def set_clipboard(text: str) -> str:
    """Copy text directly to the Windows clipboard."""
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
            input=text, text=True, capture_output=True, timeout=5, creationflags=0x08000000,
        )
        return f"Copied {len(text)} characters to clipboard."
    except Exception as exc:
        return f"ERROR writing clipboard: {exc}"


if __name__ == "__main__":
    mcp.run()

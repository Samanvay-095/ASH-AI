from __future__ import annotations

import array
import datetime
import json
import math
import os
import re
import socket
import sqlite3
import time
import urllib.parse
from pathlib import Path
from typing import Any

VAULT_DIR = Path.home() / "Documents" / "Ash_Vault"
YT_NOTES_DIR = VAULT_DIR / "YouTube"
DB_PATH = Path.home() / ".openjarvis" / "knowledge_vault.db"
OPENROUTER_CONFIG = Path.home() / ".openjarvis" / "openrouter.json"
HUD_UDP_PORT = 50555
EMBED_MODEL = "nomic-embed-text"
CONFIG_PATH = Path.home() / ".openjarvis" / "config.toml"

def _get_vault_model(config_path: Path = CONFIG_PATH, default: str = "qwen3.5:4b") -> str:
    try:
        import ash_understand as _und
        return _und.get_configured_model(config_path=config_path, default=default)
    except Exception:
        pass
    try:
        import tomllib
        if config_path.is_file():
            data = tomllib.loads(config_path.read_text(encoding="utf-8-sig"))
            m = str((data.get("intelligence") or {}).get("default_model") or "").strip()
            if m:
                return m
    except Exception:
        pass
    return default

_INDEXABLE_EXTS = {
    ".pdf", ".md", ".txt", ".py", ".cpp", ".c", ".h", ".hpp",
    ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".json", ".csv",
}
_SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules", "build", "dist"}


def _hud_emit(state: str, detail: str = "") -> None:
    try:
        payload = json.dumps({
            "state": state,
            "status": detail,
            "agent_step": detail,
            "speaker": "Ash Vault",
            "ts": time.time(),
        }).encode("utf-8")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(payload, ("127.0.0.1", HUD_UDP_PORT))
    except Exception:
        pass


def _ensure_vault() -> sqlite3.Connection:
    VAULT_DIR.mkdir(parents=True, exist_ok=True)
    YT_NOTES_DIR.mkdir(parents=True, exist_ok=True)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_key TEXT UNIQUE NOT NULL,
            title TEXT NOT NULL,
            kind TEXT NOT NULL,
            path_or_url TEXT NOT NULL,
            mtime REAL DEFAULT 0,
            size_bytes INTEGER DEFAULT 0,
            indexed_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id INTEGER NOT NULL,
            loc TEXT NOT NULL,
            content TEXT NOT NULL,
            embedding BLOB,
            FOREIGN KEY(source_id) REFERENCES sources(id) ON DELETE CASCADE
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
            content,
            loc UNINDEXED,
            source_title UNINDEXED,
            chunk_id UNINDEXED
        );
        """
    )
    conn.commit()
    return conn


def _embed_text(text: str) -> bytes | None:
    import httpx

    snippet = text.strip()[:2500]
    if not snippet:
        return None
    try:
        r = httpx.post(
            "http://127.0.0.1:11434/api/embed",
            json={"model": EMBED_MODEL, "input": snippet, "options": {"num_gpu": 0}},
            timeout=15.0,
        )
        if r.status_code == 200:
            embs = r.json().get("embeddings")
            if embs and isinstance(embs[0], list) and embs[0]:
                return array.array("f", embs[0]).tobytes()
    except Exception:
        pass
    try:
        r = httpx.post(
            "http://127.0.0.1:11434/api/embeddings",
            json={"model": EMBED_MODEL, "prompt": snippet, "options": {"num_gpu": 0}},
            timeout=15.0,
        )
        if r.status_code == 200:
            emb = r.json().get("embedding")
            if isinstance(emb, list) and emb:
                return array.array("f", emb).tobytes()
    except Exception:
        pass
    return None


def _cosine_sim(a_bytes: bytes, b_bytes: bytes) -> float:
    va = array.array("f")
    vb = array.array("f")
    va.frombytes(a_bytes)
    vb.frombytes(b_bytes)
    if len(va) != len(vb) or not va:
        return 0.0
    dot = sum(x * y for x, y in zip(va, vb))
    na = math.sqrt(sum(x * x for x in va))
    nb = math.sqrt(sum(y * y for y in vb))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _chunk_text(text: str, max_chars: int = 950, overlap: int = 140) -> list[str]:
    cleaned = re.sub(r"\r\n?", "\n", text).strip()
    if not cleaned:
        return []
    paras = [p.strip() for p in re.split(r"\n{2,}", cleaned) if p.strip()]
    chunks: list[str] = []
    buf = ""
    for p in paras:
        if len(p) > max_chars:
            if buf:
                chunks.append(buf.strip())
                buf = ""
            step = max(200, max_chars - overlap)
            for i in range(0, len(p), step):
                part = p[i : i + max_chars].strip()
                if part:
                    chunks.append(part)
            continue
        if len(buf) + len(p) + 2 <= max_chars:
            buf = f"{buf}\n\n{p}".strip() if buf else p
        else:
            if buf:
                chunks.append(buf.strip())
            tail = buf[-overlap:] if overlap and len(buf) > overlap else ""
            buf = f"{tail}\n{p}".strip() if tail else p
    if buf:
        chunks.append(buf.strip())
    return chunks


def _delete_source(conn: sqlite3.Connection, source_id: int) -> None:
    chunk_ids = [row[0] for row in conn.execute("SELECT id FROM chunks WHERE source_id = ?", (source_id,))]
    if chunk_ids:
        placeholders = ",".join("?" for _ in chunk_ids)
        conn.execute(f"DELETE FROM chunks_fts WHERE chunk_id IN ({placeholders})", chunk_ids)
    conn.execute("DELETE FROM chunks WHERE source_id = ?", (source_id,))
    conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))


def _embed_batch(texts: list[str], batch_size: int = 16) -> list[bytes | None]:
    import httpx

    results: list[bytes | None] = [None] * len(texts)
    for start in range(0, len(texts), batch_size):
        batch = [t.strip()[:2500] for t in texts[start : start + batch_size]]
        try:
            r = httpx.post(
                "http://127.0.0.1:11434/api/embed",
                json={"model": EMBED_MODEL, "input": batch, "options": {"num_gpu": 0}},
                timeout=30.0,
            )
            if r.status_code == 200:
                embs = r.json().get("embeddings")
                if isinstance(embs, list) and len(embs) == len(batch):
                    for i, vec in enumerate(embs):
                        if isinstance(vec, list) and vec:
                            results[start + i] = array.array("f", vec).tobytes()
                    continue
        except Exception:
            pass
        if start == 0:
            first = _embed_text(batch[0])
            if first is None:
                return results
            results[0] = first
            for i in range(1, len(batch)):
                results[i] = _embed_text(batch[i])
    return results


def _upsert_source_chunks(
    conn: sqlite3.Connection,
    source_key: str,
    title: str,
    kind: str,
    path_or_url: str,
    chunks: list[tuple[str, str]],
    mtime: float = 0.0,
    size_bytes: int = 0,
) -> int:
    row = conn.execute("SELECT id FROM sources WHERE source_key = ?", (source_key,)).fetchone()
    if row:
        _delete_source(conn, row[0])

    try:
        import ash_memory as _am_v
        title = _am_v.scrub_secrets(str(title))
        path_or_url = _am_v.scrub_secrets(str(path_or_url))
        chunks = [(loc, _am_v.scrub_secrets(str(content))) for loc, content in chunks]
    except Exception:
        pass

    now_iso = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = conn.execute(
        "INSERT INTO sources (source_key, title, kind, path_or_url, mtime, size_bytes, indexed_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (source_key, title, kind, path_or_url, mtime, size_bytes, now_iso),
    )
    source_id = cur.lastrowid

    embs = _embed_batch([content for _, content in chunks])
    inserted = 0
    for (loc, content), emb in zip(chunks, embs):
        c_cur = conn.execute(
            "INSERT INTO chunks (source_id, loc, content, embedding) VALUES (?, ?, ?, ?)",
            (source_id, loc, content, emb),
        )
        chunk_id = c_cur.lastrowid
        conn.execute(
            "INSERT INTO chunks_fts (content, loc, source_title, chunk_id) VALUES (?, ?, ?, ?)",
            (content, loc, title, chunk_id),
        )
        inserted += 1

    conn.commit()
    return inserted



def _extract_file_chunks(path: Path) -> list[tuple[str, str]]:
    ext = path.suffix.lower()
    out: list[tuple[str, str]] = []
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        for idx, page in enumerate(reader.pages, 1):
            try:
                raw = (page.extract_text() or "").strip()
            except Exception:
                raw = ""
            if not raw:
                continue
            for part_idx, chunk in enumerate(_chunk_text(raw), 1):
                loc = f"Page {idx}" if part_idx == 1 else f"Page {idx}.{part_idx}"
                out.append((loc, chunk))
        return out

    raw_text = path.read_text(encoding="utf-8", errors="replace")
    lines = raw_text.splitlines()
    if not lines:
        return []
    step = 40
    for start in range(0, len(lines), step):
        end = min(len(lines), start + step + 5)
        block = "\n".join(lines[start:end]).strip()
        if block:
            for chunk in _chunk_text(block, max_chars=1100, overlap=100):
                out.append((f"Lines {start + 1}-{end}", chunk))
    return out


def index_path(target: Path | None = None, force: bool = False) -> str:
    root = (target or VAULT_DIR).resolve()
    if not root.exists():
        VAULT_DIR.mkdir(parents=True, exist_ok=True)
        return f"Master, path {root} was not found. Drop PDFs or notes into {VAULT_DIR} and run index vault."

    files: list[Path] = []
    if root.is_file():
        if root.suffix.lower() in _INDEXABLE_EXTS:
            files = [root]
    else:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            for fn in filenames:
                p = Path(dirpath) / fn
                if p.suffix.lower() in _INDEXABLE_EXTS:
                    files.append(p)

    if not files:
        return f"Master, there are no PDF, Markdown, text, or code files in {root} yet. Drop your notes there and say index vault."

    conn = _ensure_vault()
    indexed_files = 0
    skipped_files = 0
    total_chunks = 0
    total = len(files)

    _hud_emit("thinking", f"Ash Vault: scanning {total} file(s)...")
    for idx, fpath in enumerate(files, 1):
        stat = fpath.stat()
        key = str(fpath.resolve()).lower()
        row = conn.execute("SELECT mtime, size_bytes FROM sources WHERE source_key = ?", (key,)).fetchone()
        if not force and row and abs(row[0] - stat.st_mtime) < 1.0 and row[1] == stat.st_size:
            skipped_files += 1
            continue

        _hud_emit("thinking", f"Ash Vault [{idx}/{total}]: indexing {fpath.name}")
        try:
            chunks = _extract_file_chunks(fpath)
            if not chunks:
                print(f"[Ash Vault] Skipped (no text): {fpath.name}")
                continue
            n = _upsert_source_chunks(
                conn,
                source_key=key,
                title=fpath.name,
                kind=fpath.suffix.lower().lstrip("."),
                path_or_url=str(fpath.resolve()),
                chunks=chunks,
                mtime=stat.st_mtime,
                size_bytes=stat.st_size,
            )
            indexed_files += 1
            total_chunks += n
            print(f"[Ash Vault] Indexed {fpath.name} ({n} chunks)")
        except Exception as exc:
            print(f"[Ash Vault] Error indexing {fpath.name}: {exc}")

    conn.close()
    _hud_emit("speaking", f"Ash Vault: indexed {indexed_files} file(s) ({total_chunks} chunks)")
    if indexed_files == 0 and skipped_files > 0:
        return f"Master, all {skipped_files} files in {root.name} are already up to date in your vault."
    return (
        f"Done, Master. Indexed {indexed_files} file{'s' if indexed_files != 1 else ''} "
        f"({total_chunks} searchable chunks) and skipped {skipped_files} unchanged file{'s' if skipped_files != 1 else ''}."
    )


def _extract_yt_id(text: str) -> str | None:
    patterns = [
        r"(?:v=|/v/|/embed/|/shorts/|/live/)([A-Za-z0-9_-]{11})",
        r"youtu\.be/([A-Za-z0-9_-]{11})",
    ]
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            return m.group(1)
    return None


def _fetch_yt_title(video_id: str) -> str:
    import httpx

    url = f"https://www.youtube.com/watch?v={video_id}"
    try:
        oembed = f"https://www.youtube.com/oembed?url={urllib.parse.quote(url, safe='')}&format=json"
        r = httpx.get(oembed, timeout=8.0)
        if r.status_code == 200:
            title = str(r.json().get("title", "")).strip()
            if title:
                return title
    except Exception:
        pass
    return f"YouTube_{video_id}"


def _fetch_yt_transcript(video_id: str) -> list[dict[str, Any]]:
    from youtube_transcript_api import YouTubeTranscriptApi

    langs = ["en", "en-IN", "en-US", "en-GB", "hi"]
    # Support youtube-transcript-api >= 1.0 (instance API) and 0.6.x (class API)
    if hasattr(YouTubeTranscriptApi, "fetch"):
        api = YouTubeTranscriptApi()
        try:
            fetched = api.fetch(video_id, languages=langs)
        except Exception:
            tlist = api.list(video_id)
            first = next(iter(tlist))
            fetched = first.fetch()
        rows = []
        for item in fetched:
            if isinstance(item, dict):
                rows.append({"text": str(item.get("text", "")), "start": float(item.get("start", 0.0))})
            else:
                rows.append({"text": str(getattr(item, "text", "")), "start": float(getattr(item, "start", 0.0))})
        return rows

    try:
        raw = YouTubeTranscriptApi.get_transcript(video_id, languages=langs)
    except Exception:
        tlist = YouTubeTranscriptApi.list_transcripts(video_id)
        first = next(iter(tlist))
        raw = first.fetch()
    return [{"text": str(x.get("text", "")), "start": float(x.get("start", 0.0))} for x in raw]


def _fmt_ts(seconds: float) -> str:
    sec = max(0, int(seconds))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _call_vault_llm(system_prompt: str, user_prompt: str, max_tokens: int = 900) -> str:
    import httpx

    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        try:
            import ash_policy as _ap
            api_key = (_ap.get_secret("openrouter_api_key") or "").strip()
        except Exception:
            pass
    models = ["openrouter/free"]
    if OPENROUTER_CONFIG.exists():
        try:
            cfg = json.loads(OPENROUTER_CONFIG.read_text(encoding="utf-8-sig"))
            api_key = str(cfg.get("api_key", "") or api_key).strip()
            ms = [str(m).strip() for m in (cfg.get("models") or []) if str(m).strip()]
            if ms:
                models = ms
        except Exception:
            pass

    msgs = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    if api_key:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/Samanvay-095/ASH-AI",
            "X-Title": "ASH AI Knowledge Vault",
        }
        or_max = max(max_tokens, 1400)
        for mid in models[:3]:
            try:
                r = httpx.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers=headers,
                    json={"model": mid, "messages": msgs, "max_tokens": or_max, "temperature": 0.2},
                    timeout=18.0,
                )
                if r.status_code == 200:
                    msg = r.json()["choices"][0]["message"]
                    txt = (msg.get("content") or "").strip()
                    txt = re.sub(r"<think>.*?</think>", "", txt, flags=re.DOTALL).strip()
                    if txt:
                        return txt
                    print(f"[Ash Vault skip {mid}: empty content]")
                else:
                    print(f"[Ash Vault skip {mid}: HTTP {r.status_code}]")
            except Exception as exc:
                print(f"[Ash Vault skip {mid}: {exc}]")
                continue

    try:
        r = httpx.post(
            "http://127.0.0.1:11434/api/chat",
            json={
                "model": _get_vault_model(),
                "messages": msgs,
                "stream": False,
                "think": False,
                "options": {"temperature": 0.2, "num_predict": max_tokens},
            },
            timeout=35.0,
        )
        r.raise_for_status()
        msg = r.json().get("message", {})
        txt = (msg.get("content") or "").strip()
        txt = re.sub(r"<think>.*?</think>", "", txt, flags=re.DOTALL).strip()
        if txt:
            return txt
    except Exception as exc:
        print(f"[Ash Vault Ollama error: {exc}]")
    return ""



def digest_youtube(command: str) -> str:
    vid = _extract_yt_id(command)
    if not vid:
        return "Master, please include a valid YouTube video URL to digest."

    url = f"https://www.youtube.com/watch?v={vid}"
    _hud_emit("thinking", f"Ash Vault [1/3]: fetching YouTube {vid}...")
    title = _fetch_yt_title(vid)

    try:
        segments = _fetch_yt_transcript(vid)
    except Exception as exc:
        _hud_emit("idle", "Ash Vault: transcript unavailable")
        return f"Master, I could not fetch captions for {title}: {exc}"

    if not segments:
        _hud_emit("idle", "Ash Vault: empty transcript")
        return f"Master, {title} returned an empty transcript."

    # Group transcript lines into timestamped ~950-char chunks
    chunks: list[tuple[str, str]] = []
    md_sections: list[str] = []
    buf: list[str] = []
    buf_len = 0
    chunk_start = segments[0]["start"]

    for seg in segments:
        piece = re.sub(r"\s+", " ", seg["text"]).strip()
        if not piece:
            continue
        if not buf:
            chunk_start = seg["start"]
        buf.append(piece)
        buf_len += len(piece) + 1
        if buf_len >= 900:
            ts = _fmt_ts(chunk_start)
            body = " ".join(buf)
            chunks.append((f"@{ts}", body))
            md_sections.append(f"### [{ts}]\n{body}\n")
            buf, buf_len = [], 0
    if buf:
        ts = _fmt_ts(chunk_start)
        body = " ".join(buf)
        chunks.append((f"@{ts}", body))
        md_sections.append(f"### [{ts}]\n{body}\n")

    _hud_emit("thinking", f"Ash Vault [2/3]: indexing {len(chunks)} lecture chunks...")
    conn = _ensure_vault()
    n = _upsert_source_chunks(
        conn,
        source_key=f"yt:{vid}",
        title=f"[YouTube] {title}",
        kind="youtube",
        path_or_url=url,
        chunks=chunks,
        mtime=time.time(),
        size_bytes=sum(len(c[1]) for c in chunks),
    )
    conn.close()

    # Save readable Markdown transcript into Ash_Vault/YouTube
    safe_name = re.sub(r"[^A-Za-z0-9 _-]+", "", title).strip()[:65] or vid
    md_path = YT_NOTES_DIR / f"{safe_name}_{vid}.md"
    md_doc = f"# {title}\n\n- Source: {url}\n- Indexed: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}\n- Chunks: {n}\n\n" + "\n".join(md_sections)
    md_path.write_text(md_doc, encoding="utf-8")

    _hud_emit("thinking", "Ash Vault [3/3]: summarizing key takeaways...")
    sample_text = "\n\n".join(f"[{loc}] {txt}" for loc, txt in chunks[:8])[:6500]
    summary = _call_vault_llm(
        "You are Ash, a sharp technical study assistant for Master. Summarize this YouTube lecture transcript into "
        "4-6 concise bullet points citing exact [MM:SS] timestamps, followed by one 1-sentence spoken takeaway.",
        f"LECTURE TITLE: {title}\n\nTRANSCRIPT EXCERPTS:\n{sample_text}",
        max_tokens=550,
    )

    if not summary:
        summary = "\n".join(f"- [{loc}] {txt[:180].strip()}..." for loc, txt in chunks[:5])
    print(f"\n=== Ash Vault YouTube Digest: {title} ===\nSaved Markdown: {md_path}\nIndexed: {n} timestamped chunks\n\n{summary}\n=========================================\n")
    _hud_emit("speaking", f"Ash Vault: digested {title[:34]}")
    return f"Done, Master. I digested {title} into {n} searchable timestamped chunks and saved the transcript to your Ash Vault. Full timestamped summary is printed in your console."


def query_vault(question: str, top_k: int = 5) -> str:
    conn = _ensure_vault()
    count = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    if count == 0:
        conn.close()
        return f"Master, your Knowledge Vault is empty. Drop PDFs or notes into {VAULT_DIR} and say index vault, or digest a YouTube lecture URL."

    _hud_emit("thinking", "Ash Vault: searching hybrid index...")
    scores: dict[int, float] = {}

    # 1. FTS5 BM25 keyword search
    tokens = [w for w in re.findall(r"[A-Za-z0-9_]+", question) if len(w) >= 2]
    if tokens:
        fts_query = " OR ".join(f'"{t}"' for t in tokens[:10])
        try:
            fts_rows = conn.execute(
                "SELECT chunk_id FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT 18",
                (fts_query,),
            ).fetchall()
            for rank, (cid,) in enumerate(fts_rows, 1):
                scores[cid] = scores.get(cid, 0.0) + 1.0 / (50.0 + rank)
        except sqlite3.OperationalError:
            pass

    # 2. Vector semantic similarity search (Ollama nomic-embed-text)
    q_emb = _embed_text(question)
    if q_emb:
        vec_hits: list[tuple[float, int]] = []
        for cid, blob in conn.execute("SELECT id, embedding FROM chunks WHERE embedding IS NOT NULL"):
            if blob:
                sim = _cosine_sim(q_emb, blob)
                if sim > 0.25:
                    vec_hits.append((sim, cid))
        vec_hits.sort(reverse=True)
        for rank, (_, cid) in enumerate(vec_hits[:18], 1):
            scores[cid] = scores.get(cid, 0.0) + 1.25 / (50.0 + rank)

    if not scores:
        conn.close()
        _hud_emit("idle", "Ash Vault: no matches")
        return "Master, I found no matching passages in your Knowledge Vault for that query."

    top_ids = [cid for cid, _ in sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_k]]
    placeholders = ",".join("?" for _ in top_ids)
    rows = conn.execute(
        f"""
        SELECT c.id, s.title, c.loc, c.content
        FROM chunks c JOIN sources s ON s.id = c.source_id
        WHERE c.id IN ({placeholders})
        """,
        top_ids,
    ).fetchall()
    conn.close()

    by_id = {r[0]: r for r in rows}
    ordered = [by_id[cid] for cid in top_ids if cid in by_id]

    context_blocks = [f"[{title} | {loc}]\n{content}" for _, title, loc, content in ordered]
    sources_line = ", ".join(dict.fromkeys(f"{title} ({loc})" for _, title, loc, _ in ordered))

    _hud_emit("thinking", "Ash Vault: synthesizing grounded answer...")
    answer = _call_vault_llm(
        "You are Ash answering Master strictly from retrieved Knowledge Vault excerpts. "
        "Cite exact source filenames and page numbers or timestamps in brackets like [File.pdf | Page 4] or [[YouTube] Title | @04:12]. "
        "Keep your answer concise, accurate, and natural for speech (2-5 sentences unless a list is requested). "
        "If the excerpts do not contain the answer, state that clearly without guessing.",
        f"QUESTION: {question}\n\nRETRIEVED VAULT EXCERPTS:\n\n" + "\n\n---\n\n".join(context_blocks),
        max_tokens=500,
    )

    if not answer:
        preview = ordered[0][3][:260].replace("\n", " ").strip()
        answer = f"Master, I found matching passages in {sources_line}. Top excerpt: {preview}"
    print(f"\n=== Ash Vault Grounded Answer ===\nSources: {sources_line}\n\n{answer}\n=================================\n")
    _hud_emit("speaking", "Ash Vault: answer ready")
    return answer


def vault_status() -> str:
    conn = _ensure_vault()
    rows = conn.execute(
        """
        SELECT s.title, s.kind, COUNT(c.id), SUM(CASE WHEN c.embedding IS NOT NULL THEN 1 ELSE 0 END)
        FROM sources s LEFT JOIN chunks c ON c.source_id = s.id
        GROUP BY s.id ORDER BY s.indexed_at DESC
        """
    ).fetchall()
    conn.close()

    if not rows:
        return f"Master, your Knowledge Vault at {VAULT_DIR} is ready but currently empty. Drop PDFs or notes there and say index vault, or digest a YouTube link."

    total_chunks = sum(r[2] for r in rows)
    vec_chunks = sum(r[3] or 0 for r in rows)
    print(f"\n--- Ash Knowledge Vault ({VAULT_DIR}) ---")
    for title, kind, cnt, vcnt in rows:
        print(f"- [{kind}] {title} ({cnt} chunks, {vcnt} embedded)")
    print("-----------------------------------------")
    return (
        f"Master, your Knowledge Vault holds {len(rows)} source{'s' if len(rows) != 1 else ''} "
        f"with {total_chunks} searchable chunks ({vec_chunks} vector-embedded). Full list is in your console."
    )


def remove_from_vault(name_query: str) -> str:
    q = name_query.strip().lower()
    if not q:
        return "Master, specify which source name you want to remove from the vault."
    conn = _ensure_vault()
    rows = conn.execute("SELECT id, title FROM sources").fetchall()
    matches = [(sid, title) for sid, title in rows if q in title.lower()]
    if not matches:
        conn.close()
        return f"Master, I found no vault source matching {name_query}."
    for sid, _ in matches:
        _delete_source(conn, sid)
    conn.commit()
    conn.close()
    names = ", ".join(t for _, t in matches)
    return f"Removed {len(matches)} source{'s' if len(matches) != 1 else ''} from your Knowledge Vault: {names}."


def handle_command(command: str) -> str | None:
    raw = command.strip()
    low = raw.lower().strip(" .!?")

    # 1. Open vault folder
    if re.match(r"^(?:open|show)\s+(?:my\s+)?(?:knowledge\s+|ash\s+)?vault(?:\s+folder)?$", low):
        VAULT_DIR.mkdir(parents=True, exist_ok=True)
        os.startfile(str(VAULT_DIR))
        return f"Opened your Ash Vault folder at {VAULT_DIR}, Master."

    # 2. Vault status / list
    if re.search(r"\b(?:vault\s+status|list\s+(?:my\s+)?vault|what(?:'s|\s+is)\s+in\s+(?:my\s+)?vault|show\s+(?:my\s+)?vault\s+sources)\b", low):
        return vault_status()

    # 3. Remove source from vault
    m_rm = re.match(r"^(?:remove|delete)\s+(.+?)\s+from\s+(?:my\s+)?(?:knowledge\s+)?vault$", raw, re.IGNORECASE)
    if m_rm:
        return remove_from_vault(m_rm.group(1))

    # 4. Digest YouTube lecture URL
    if _extract_yt_id(raw) and re.search(r"\b(?:digest|index|learn|summarize|save|add|ingest|study|notes?)\b", low):
        return digest_youtube(raw)

    # 5. Index vault or explicit path
    if re.search(r"\b(?:re-?index|sync|refresh|update)\s+(?:my\s+)?(?:knowledge\s+|ash\s+)?vault\b", low):
        return index_path(VAULT_DIR, force="reindex" in low or "re-index" in low)

    m_idx = re.match(r"^(?:index|ingest|add\s+to\s+vault)\s+([A-Za-z]:\\[^\r\n\"']+)$", raw, re.IGNORECASE)
    if m_idx:
        return index_path(Path(m_idx.group(1).strip()), force=True)

    # 6. Query the Knowledge Vault
    m_ask = re.match(
        r"^(?:ask\s+(?:my\s+)?vault|search\s+(?:my\s+)?vault|vault\s+search|from\s+(?:my\s+)?(?:vault|notes)|in\s+(?:my\s+)?(?:vault|notes))\s*[:,-]?\s+(.+)$",
        raw,
        re.IGNORECASE,
    )
    if m_ask:
        return query_vault(m_ask.group(1).strip())

    if re.search(r"\b(?:in\s+my\s+vault|from\s+my\s+vault|from\s+my\s+notes|what\s+do\s+my\s+notes\s+say\s+about|what\s+did\s+the\s+(?:lecture|video)\s+say\s+about)\b", low):
        return query_vault(raw)

    return None


if __name__ == "__main__":
    print(vault_status())

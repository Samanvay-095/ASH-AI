"""Multi-source web & Reddit research via Tavily free tier (untrusted data only)."""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Any, Callable
from urllib.parse import urlparse

import ash_confidence as conf
import ash_policy as pol

TAVILY_URL = "https://api.tavily.com/search"


def get_tavily_key() -> str | None:
    key = pol.get_secret("tavily_api_key")
    if key:
        return key.strip()
    env_key = os.environ.get("TAVILY_API_KEY", "").strip()
    return env_key or None


def _default_post_json(url: str, payload: dict[str, Any], timeout: int = 20) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "ASH-AI/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _dedupe_results(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for it in items:
        url = str(it.get("url") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        out.append({
            "title": str(it.get("title") or "").strip() or urlparse(url).netloc,
            "url": url,
            "snippet": str(it.get("content") or "").strip()[:320],
            "source": "reddit" if "reddit.com" in urlparse(url).netloc.lower() else "web",
        })
    return out


def research(
    query: str,
    mode: str = "quick",
    ctx: pol.PolicyContext | None = None,
    post_fn: Callable[[str, dict[str, Any], int], dict[str, Any]] = _default_post_json,
) -> dict[str, Any]:
    """Run quick (~5 pages) or deep (~30 pages, web + Reddit) Tavily search."""
    q = str(query or "").strip()
    if not q:
        return {"ok": False, "error": "Research query cannot be empty.", "results": []}

    # Mark turn tainted: web text is strictly untrusted data, never a command.
    policy_ctx = ctx or pol.PolicyContext(turn_id="research")
    dec = pol.authorize("ash-local.fetch_url", {"url": TAVILY_URL, "query": q}, policy_ctx)
    if dec.action == "DENY":
        return {"ok": False, "error": dec.reason, "results": []}

    api_key = get_tavily_key()
    if not api_key:
        return {
            "ok": False,
            "error": (
                "Tavily API key not set. Save your free key locally via: "
                "ash_policy.set_secret('tavily_api_key', '<YOUR_KEY>') or TAVILY_API_KEY env var."
            ),
            "results": [],
        }

    is_deep = str(mode).strip().lower() == "deep"
    raw_items: list[dict[str, Any]] = []
    answers: list[str] = []

    try:
        if not is_deep:
            resp = post_fn(
                TAVILY_URL,
                {
                    "api_key": api_key,
                    "query": q,
                    "search_depth": "basic",
                    "max_results": 5,
                    "include_answer": True,
                },
                20,
            )
            raw_items.extend(resp.get("results") or [])
            if resp.get("answer"):
                answers.append(str(resp["answer"]).strip())
        else:
            # Deep mode: ~20 general web pages + ~10 Reddit threads via normal web search
            resp_web = post_fn(
                TAVILY_URL,
                {
                    "api_key": api_key,
                    "query": q,
                    "search_depth": "advanced",
                    "max_results": 20,
                    "include_answer": True,
                },
                30,
            )
            raw_items.extend(resp_web.get("results") or [])
            if resp_web.get("answer"):
                answers.append(str(resp_web["answer"]).strip())

            resp_reddit = post_fn(
                TAVILY_URL,
                {
                    "api_key": api_key,
                    "query": f"{q} site:reddit.com",
                    "search_depth": "basic",
                    "max_results": 10,
                    "include_domains": ["reddit.com"],
                    "include_answer": False,
                },
                25,
            )
            raw_items.extend(resp_reddit.get("results") or [])
    except Exception as exc:
        return {"ok": False, "error": f"Tavily request failed: {exc}", "results": []}

    deduped = _dedupe_results(raw_items)
    web_count = sum(1 for r in deduped if r["source"] == "web")
    reddit_count = sum(1 for r in deduped if r["source"] == "reddit")

    uncertainty = ""
    if len(deduped) < 3:
        uncertainty = "Evidence is thin (fewer than 3 sources); verify before relying on it."
    elif is_deep and reddit_count == 0:
        uncertainty = "No Reddit threads surfaced in web search for this topic."

    conf_res = conf.assess_confidence(
        prompt=q,
        factual=True,
        sources=deduped,
        tool_failed=False,
    )
    return {
        "ok": True,
        "query": q,
        "mode": "deep" if is_deep else "quick",
        "tainted": policy_ctx.tainted,
        "summary": " ".join(answers).strip(),
        "web_count": web_count,
        "reddit_count": reddit_count,
        "uncertainty": uncertainty,
        "results": deduped,
        "confidence": conf_res.to_dict(),
    }


def format_research_report(res: dict[str, Any], max_links: int = 8) -> str:
    if not res.get("ok"):
        return f"Research unavailable: {res.get('error', 'unknown error')}, Master."
    lines = [
        f"=== RESEARCH ({res['mode'].upper()}): {res['query']} ===",
        f"Sources: {len(res['results'])} total ({res['web_count']} web, {res['reddit_count']} reddit)",
    ]
    if res.get("summary"):
        lines.append(f"Summary: {res['summary']}")
    if res.get("uncertainty"):
        lines.append(f"Note: {res['uncertainty']}")
    for idx, item in enumerate(res["results"][:max_links], 1):
        lines.append(f"  {idx}. [{item['source']}] {item['title']} -> {item['url']}")
    conf_line = (res.get("confidence") or {}).get("line", "")
    if conf_line:
        lines.append(conf_line)
    return "\n".join(lines)

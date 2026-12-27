"""Deterministic, evidence-grounded confidence labels (High / Medium / Low)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import datetime
import json
from pathlib import Path
from ash_paths import get_repo_root
import re
from typing import Any
import urllib.parse

RANK = {"Low": 1, "Medium": 2, "High": 3}

_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of",
    "with", "by", "from", "as", "is", "are", "was", "were", "be", "been", "it",
    "its", "this", "that", "these", "those", "has", "have", "had", "will", "would",
    "can", "could", "not", "no", "we", "they", "he", "she", "you", "our", "their",
})

_CASUAL_EXACT = frozenset({
    "hi", "hey", "hello", "yo", "sup", "thanks", "thank you", "thx", "ty",
    "ok", "okay", "cool", "nice", "great", "bye", "goodbye", "gn", "goodnight",
    "good night", "good morning", "gm", "good evening", "how are you",
    "whats up", "what's up", "lol", "haha", "welcome", "np",
})

_CASUAL_PREFIX_RE = re.compile(
    r"^(?:tell me a joke|write a (?:poem|story|haiku|song|essay|email|message)|"
    r"draft an? (?:email|message)|open |launch |start |close |play |pause |"
    r"set a? timer|remind me|good (?:morning|night|evening|afternoon))\b",
    re.I,
)

_TIME_SENSITIVE_RE = re.compile(
    r"\b(?:today|tonight|now|currently|right now|latest|newest|recent|recently|"
    r"current price|price of|stock price|weather|score|standings|released?|"
    r"version|ceo of|president of|prime minister|this week|this month|yesterday|"
    r"live|breaking|news)\b",
    re.I,
)
_YEAR_RE = re.compile(r"\b((?:19|20)\d{2})\b")

CONFIDENCE_LINE_RE = re.compile(
    r"(?im)^\s*\[?Confidence:\s*(?:High|Medium|Low)\b[^\n]*\]?\s*$"
)


@dataclass(frozen=True)
class ConfidenceResult:
    level: str | None  # "High" | "Medium" | "Low" | None
    reason: str
    show: bool
    independent_sites: int = 0
    duplicates_merged: int = 0

    def format_line(self) -> str:
        if not self.show or not self.level:
            return ""
        return f"Confidence: {self.level} ({self.reason})"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["line"] = self.format_line()
        return d


def is_factual_prompt(prompt: str) -> bool:
    text = re.sub(r"[!?.,]+$", "", str(prompt or "").strip()).strip()
    if not text:
        return False
    low = " ".join(text.lower().split())
    if low in _CASUAL_EXACT:
        return False
    if _CASUAL_PREFIX_RE.search(low):
        return False
    if len(low.split()) <= 2 and low.rstrip("s") in {"hi", "hey", "hello", "bye", "thank", "ok", "okay", "gn", "gm"}:
        return False
    return True


def is_time_sensitive_prompt(prompt: str, *, today: datetime.date | None = None) -> bool:
    s = str(prompt or "")
    if _TIME_SENSITIVE_RE.search(s):
        return True
    cur_year = (today or datetime.date.today()).year
    for m in _YEAR_RE.finditer(s):
        if int(m.group(1)) >= cur_year - 1:
            return True
    return False


def _extract_domain(url: str) -> str:
    try:
        host = (urllib.parse.urlparse(str(url or "").strip()).hostname or "").lower().rstrip(".")
    except Exception:
        return ""
    for prefix in ("www.", "m.", "amp.", "mobile."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    return host


def _content_tokens(item: dict[str, Any]) -> list[str]:
    blob = f"{item.get('title') or ''} {item.get('content') or item.get('snippet') or ''}".lower()
    words = re.findall(r"[a-z0-9]+", blob)
    return [w for w in words if len(w) > 2 and w not in _STOPWORDS]


def _shingles(words: list[str], k: int = 3) -> set[tuple[str, ...]]:
    if len(words) < k:
        return {tuple(words)} if words else set()
    return {tuple(words[i : i + k]) for i in range(len(words) - k + 1)}


def _is_near_duplicate_copy(words_a: list[str], words_b: list[str]) -> bool:
    if not words_a or not words_b:
        return False
    # Exact shared 6-word run catches syndicated press-release leads across outlets
    if len(words_a) >= 6 and len(words_b) >= 6:
        sh6_a = _shingles(words_a, 6)
        sh6_b = _shingles(words_b, 6)
        if sh6_a & sh6_b:
            return True
    set_a, set_b = set(words_a), set(words_b)
    union = set_a | set_b
    if not union:
        return False
    jaccard = len(set_a & set_b) / len(union)
    if jaccard >= 0.60:
        return True
    sh3_a, sh3_b = _shingles(words_a, 3), _shingles(words_b, 3)
    if sh3_a and sh3_b:
        sh_jacc = len(sh3_a & sh3_b) / len(sh3_a | sh3_b)
        if sh_jacc >= 0.45:
            return True
    return False


def count_independent_sources(sources: list[dict[str, Any]] | None) -> tuple[int, int]:
    """Count distinct domains while collapsing near-duplicate press-release copies."""
    if not sources:
        return 0, 0
    seen_domains: set[str] = set()
    kept_tokens: list[list[str]] = []
    duplicates_merged = 0

    for item in sources:
        if not isinstance(item, dict):
            continue
        dom = _extract_domain(str(item.get("url") or ""))
        if not dom:
            continue
        if dom in seen_domains:
            duplicates_merged += 1
            continue
        words = _content_tokens(item)
        if words and any(_is_near_duplicate_copy(words, prev) for prev in kept_tokens):
            seen_domains.add(dom)
            duplicates_merged += 1
            continue
        seen_domains.add(dom)
        kept_tokens.append(words)

    return len(kept_tokens), duplicates_merged


def assess_confidence(
    *,
    prompt: str = "",
    factual: bool | None = None,
    tool_verified: bool = False,
    tool_covers_claim: bool = False,
    tool_label: str = "verified by local tool",
    sources: list[dict[str, Any]] | None = None,
    model_count: int = 0,
    judge_conflict: bool = False,
    tool_failed: bool = False,
    time_sensitive: bool | None = None,
    unverified_extra_claims: bool = False,
) -> ConfidenceResult:
    """Compute a grounded High / Medium / Low label using the weakest-signal rule."""
    is_fact = is_factual_prompt(prompt) if factual is None else bool(factual)
    if not is_fact:
        return ConfidenceResult(level=None, reason="casual or non-factual", show=False)

    indep_sites, dupes = count_independent_sources(sources)
    is_ts = is_time_sensitive_prompt(prompt) if time_sensitive is None else bool(time_sensitive)

    signals: list[tuple[str, str]] = []

    # 1. Primary evidence signal (real proof beats model agreement)
    covered_by_tool = bool(tool_verified and tool_covers_claim)
    if covered_by_tool:
        signals.append(("High", tool_label or "verified by local tool"))
    elif indep_sites >= 2:
        signals.append(("High", f"{indep_sites} independent sites"))
    elif indep_sites == 1:
        reason = "1 independent site (duplicate copy merged)" if dupes else "single live source"
        signals.append(("Medium", reason))
    elif model_count >= 2:
        signals.append(("Medium", "model consensus only; no live source"))
    elif model_count == 1:
        signals.append(("Medium", "model memory only; no live source"))
    else:
        signals.append(("Low", "no tool or source proof"))

    # 2. Weakening signals ? weakest signal always pulls the whole label down
    if tool_failed:
        signals.append(("Low", "tool or search failed"))
    if judge_conflict:
        signals.append(("Low", "council models conflicted"))
    if is_ts and not covered_by_tool and indep_sites == 0:
        signals.append(("Low", "time-sensitive answer without live source"))
    if unverified_extra_claims:
        signals.append(("Medium", "includes claims outside tool check"))

    weakest_level, weakest_reason = min(signals, key=lambda pair: RANK[pair[0]])
    return ConfidenceResult(
        level=weakest_level,
        reason=weakest_reason,
        show=True,
        independent_sites=indep_sites,
        duplicates_merged=dupes,
    )


def strip_confidence_for_speech(text: str) -> str:
    """Remove confidence label lines so TTS never reads them aloud."""
    cleaned = CONFIDENCE_LINE_RE.sub("", str(text or ""))
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def record_confidence_mistake(
    case_id: str,
    prompt: str,
    given_level: str,
    expected_max_level: str,
    note: str,
    evidence: dict[str, Any] | None = None,
    log_path: Path | None = None,
) -> Path:
    """Append a real-world wrong-confidence case for regression testing."""
    target = log_path or ((get_repo_root() / "evals") / "confidence_mistakes.jsonl")
    target.parent.mkdir(parents=True, exist_ok=True)
    def _scrub_obj(val: Any) -> Any:
        try:
            import ash_memory as _am_c
            _sc = _am_c.scrub_secrets
        except Exception:
            return val
        if isinstance(val, str):
            return _sc(val)
        if isinstance(val, dict):
            return {str(k): _scrub_obj(v) for k, v in val.items()}
        if isinstance(val, list):
            return [_scrub_obj(v) for v in val]
        if isinstance(val, tuple):
            return [_scrub_obj(v) for v in val]
        return val

    entry = {
        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "id": str(case_id),
        "prompt": _scrub_obj(str(prompt)),
        "given_level": str(given_level),
        "expected_max_level": str(expected_max_level),
        "note": _scrub_obj(str(note)),
        "evidence": _scrub_obj(evidence or {}),
    }
    with target.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=True) + "\n")
    return target

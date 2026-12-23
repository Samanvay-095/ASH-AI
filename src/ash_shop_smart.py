"""Smart Amazon.in product filtering, ranking, brand preferences, and offline HTML parsing."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
from typing import Any

import ash_policy as pol

SHOP_PREFS_PATH = pol.RUNTIME_DIR / "shop_prefs.json"
AMAZON_HOST = "www.amazon.in"

# Pure-ASCII Unicode escapes so files stay encoding-safe on Windows PowerShell 5.1
RUPEE = "\u20b9"
TIMES = "\u00d7"
RSQUO = "\u2019"
EACUTE = "\u00e9"

_ASIN_RE = re.compile(r"^[A-Z0-9]{10}$")
_ASIN_URL_RE = re.compile(r"/(?:dp|gp/product)/([A-Z0-9]{10})(?:[/?#]|$)", re.I)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_UNCLOSED_TAG_RE = re.compile(r"<[A-Za-z/][^>]*$")
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]+")

# Queries where makeup filtering must NEVER run
_COSMETIC_QUERY_EXEMPT_RE = re.compile(
    r"\b(?:makeup|make[-\s]?up|cosmetics?|face|eyebrows?|lipstick|eyeliner|mascara|skincare)\b",
    re.I,
)

# Stationery query cues: makeup rejection ONLY applies when a query matches stationery
_STATIONERY_QUERY_RE = re.compile(
    r"\b(?:pen|pens|highlighter|highlighters|marker|markers|notebook|notebooks|longbook|"
    r"pencil|pencils|eraser|erasers|sharpener|stapler|staples|stationery|stationary|"
    r"sketch\s*pen|crayon|crayons|gel\s*pen|ball\s*pen|roller\s*ball|refill|refills|"
    r"sticky\s*notes?|diary|journal|register|notepad|ruler|compass|geometry\s*box|"
    r"correction\s*tape|whitener|fountain\s*pen)\b",
    re.I,
)

# Highlighter-specific positive title check (only for stationery highlighter queries)
_HIGHLIGHTER_QUERY_RE = re.compile(r"\b(?:highlighters?|hi-?lighters?|hilighters?|textliners?)\b", re.I)
_HIGHLIGHTER_TITLE_RE = re.compile(r"\b(?:highlighters?|hi-?lighters?|hilighters?|textliners?)\b", re.I)

# Strong unambiguous makeup/cosmetic markers:
# NEVER reject on "ml", "shade", "glitter", "face", or "blush" alone.
_STRONG_MAKEUP_RE = re.compile(
    r"\b(?:makeup|make[-\s]?up|cosmetic|cosmetics|lipstick|lip\s*gloss|lip\s*balm|lip\s*tint|"
    r"eyeshadow|eye\s*shadow|eyeliner|eye\s*liner|mascara|concealer|bronzer|"
    r"contour|compact\s*powder|skincare|skin\s*care|primer|illuminator|shimmer\s*brick|"
    r"face\s*studio|face\s*highlighter|face\s*makeup|face\s*palette|face\s*glow|body\s*oil|"
    r"glow\s*oil|roll\s*['" + RSQUO + r"]?n['" + RSQUO + r"]?\s*glow|strobe\s*cream|liquid\s*highlighter|"
    r"maybelline|lakme|lakm[e" + EACUTE + r"]|swiss\s*beauty|nykaa|sugar\s*cosmetics|faces\s*canada|"
    r"insight\s*cosmetics|mars\s*cosmetics|renee\s*cosmetics|blue\s*heaven)\b",
    re.I,
)

# Requested quantity extraction from search query
_REQ_QTY_EXPLICIT_RE = re.compile(r"\b(?:qty|quantity)\s*[:=]?\s*(\d+)\b", re.I)
_REQ_QTY_PACK_RE = re.compile(r"\b(?:pack|set)\s+of\s+(\d+)\b", re.I)
_REQ_QTY_UNIT_RE = re.compile(r"\b(\d+)\s*(?:pcs?|pieces?|units?|nos\.?|packs?)\b", re.I)
_REQ_QTY_LEAD_RE = re.compile(r"^\s*(\d+)\s+([A-Za-z]+)\b")
_REQ_DIM_OR_IN_RE = re.compile(r"^\s*\d+\s*(?:[xX" + TIMES + r"]\s*\d+|-\s*in\s*-\s*\d+|\s+in\s+\d+)", re.I)

# Words following a leading number that are product specs, NOT requested quantity
_NON_QTY_SPEC_WORDS = frozenset({
    "page", "pages", "pg", "pgs", "sheet", "sheets", "gsm",
    "gb", "mb", "tb", "kb", "ghz", "mhz", "hz", "fps", "rpm",
    "colour", "colours", "color", "colors", "shade", "shades",
    "ml", "l", "ltr", "ltrs", "litre", "litres", "liter", "liters",
    "g", "gm", "gms", "gram", "grams", "kg", "kgs", "oz", "lb", "lbs",
    "mm", "cm", "m", "meter", "meters", "metre", "metres", "inch", "inches", "ft", "feet",
    "w", "watt", "watts", "v", "volt", "volts", "a", "amp", "amps", "mah",
    "subject", "subjects", "way", "in", "x", "by", "star", "stars",
    "rs", "inr", "rupee", "rupees", "year", "years", "month", "months", "day", "days",
    "pin", "pins", "port", "ports", "ply", "layer", "layers", "core", "cores",
    "point", "tip", "gen", "bar", "psi", "db", "k", "p", "d",
})

# Pack / unit parsers for product titles (compound packs before simple packs)
_COMPOUND_PACK_RE = re.compile(
    r"\b(?:set|pack)\s+of\s+(\d+)\s*[x" + TIMES + r"\*]\s*(\d+)\s*(?:packs?|sets?|boxes?|units?)?\b",
    re.I,
)
_COMPOUND_REV_RE = re.compile(
    r"\b(\d+)\s*[x" + TIMES + r"\*]\s*(\d+)\s*(?:pcs?|pieces?|pens?|packs?|sheets?|pages?|units?|pads?|boxes?)\b",
    re.I,
)
_COUNT_PACK_RE = re.compile(
    r"\b(?:(?:pack|set|box|combo|kit|bundle)\s+of\s+(\d+)|"
    r"(\d+)\s*(?:pcs?|pieces?|units?|nos\.?|pens?|highlighters?|markers?|notebooks?|pads?|rolls?|sticks?|bars?))\b",
    re.I,
)
_WEIGHT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(kg|kilograms?|g|gm|gms|grams?)\b", re.I)
_VOLUME_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(l|ltr|litre|litres|liter|liters|ml)\b", re.I)
_SHEETS_RE = re.compile(r"\b(\d+)\s*(sheets?|pages?)\b", re.I)

_RATING_RE = re.compile(r"(\d(?:\.\d)?)\s*(?:out\s+of\s+5|stars?)", re.I)
_COUNT_SHORT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*([kKmM])\+?")

_CUR = "(?:" + re.escape(RUPEE) + r"|rs\.?|inr)"
_AMT = r"(\d+(?:,\d+)*(?:\.\d{1,2})?)"

# Delivery parsing regexes (strict priority: explicit fee FIRST, then conditional free, then unconditional free)
_DELIV_STATED_FEE_BEFORE_RE = re.compile(
    _CUR + r"\s*" + _AMT + r"\s+(?:standard\s+|fast\s+|express\s+)?(?:delivery|shipping)\b",
    re.I,
)
_DELIV_STATED_FEE_AFTER_RE = re.compile(
    r"\b(?:delivery|shipping)\s*(?:charge|charges|fee|cost)?\s*(?:is|of|:|-)?\s*" + _CUR + r"\s*" + _AMT,
    re.I,
)
_DELIV_FREE_THRESHOLD_RE = re.compile(
    r"\bfree\s+(?:standard\s+)?(?:delivery|shipping)\b[^.\n]{0,100}?"
    r"(?:\b(?:over|above|of)\s+" + _CUR + r"?\s*" + _AMT
    + r"|\bon\s+" + _CUR + r"\s*" + _AMT + r"(?:\s+of\b)?)",
    re.I,
)
_DELIV_FREE_CONDITIONAL_RE = re.compile(
    r"\bfree\s+(?:standard\s+)?(?:delivery|shipping)\b[^.\n]{0,60}?\b(?:first\s+order|prime|orders?\s+over|orders?\s+above|minimum\s+order)\b",
    re.I,
)
_DELIV_FREE_UNCOND_RE = re.compile(r"\bfree\s+(?:standard\s+)?(?:delivery|shipping)\b|^free$", re.I)
_DELIV_BARE_AMOUNT_RE = re.compile(r"^\s*" + _CUR + r"\s*" + _AMT + r"\s*$", re.I)

BAYESIAN_PRIOR_M = 50.0
BAYESIAN_PRIOR_C = 4.2


@dataclass(frozen=True)
class ShopPrefs:
    liked_brands: tuple[str, ...] = ()
    blocked_brands: tuple[str, ...] = ()
    blocked_sellers: tuple[str, ...] = ()


@dataclass(frozen=True)
class SmartProduct:
    asin: str
    title: str
    url: str
    price_inr: float
    delivery_inr: float | None
    rating: float | None
    review_count: int
    seller: str = ""
    fulfilled_by_amazon: bool = False
    is_sponsored: bool = False
    brand: str = ""
    unit_qty: float | None = None
    unit_type: str = "unknown"
    bayesian_score: float = 0.0
    low_data: bool = False
    badges: tuple[str, ...] = ()
    is_preferred_brand: bool = False
    delivery_free_over_inr: float | None = None

    @property
    def known_landed_total_inr(self) -> float | None:
        if self.delivery_inr is None:
            return None
        return self.price_inr + self.delivery_inr

    @property
    def landed_total_inr(self) -> float:
        """Price plus known delivery (callers must check delivery_inr is not None before treating as final)."""
        return self.price_inr + (self.delivery_inr if self.delivery_inr is not None else 0.0)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["known_landed_total_inr"] = (
            round(self.known_landed_total_inr, 2) if self.known_landed_total_inr is not None else None
        )
        return d


def _clean_text(raw: Any, max_len: int = 200) -> str:
    text = str(raw or "")
    text = _HTML_TAG_RE.sub(" ", text)
    text = _UNCLOSED_TAG_RE.sub("", text)
    text = _ZERO_WIDTH_RE.sub("", text)
    text = _CTRL_RE.sub(" ", text)
    text = " ".join(text.split())
    if len(text) > max_len:
        return text[: max_len - 3].rstrip() + "..."
    return text


def normalize_asin_strict(raw: Any) -> str | None:
    s = str(raw or "").strip().upper()
    if _ASIN_RE.match(s):
        return s
    m = _ASIN_URL_RE.search(str(raw or ""))
    if m:
        return m.group(1).upper()
    return None


def build_checked_product_url(asin: str) -> str:
    clean = normalize_asin_strict(asin)
    if not clean:
        raise ValueError(f"Invalid Amazon ASIN: {asin!r}")
    return f"https://{AMAZON_HOST}/dp/{clean}"


def parse_price_value(raw: Any) -> float | None:
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if val > 0 else None
    text = str(raw or "").replace(",", "")
    m = re.search(r"(\d+(?:\.\d{1,2})?)", text)
    if not m:
        return None
    val = float(m.group(1))
    return val if val > 0 else None


def parse_review_count(raw: Any) -> int:
    if isinstance(raw, int):
        return max(0, raw)
    if isinstance(raw, float):
        return max(0, int(raw))
    text = str(raw or "").strip().replace(",", "")
    if not text:
        return 0
    m_short = _COUNT_SHORT_RE.search(text)
    if m_short:
        num = float(m_short.group(1))
        unit = m_short.group(2).lower()
        mult = 1000 if unit == "k" else 1_000_000
        return max(0, int(round(num * mult)))
    m_int = re.search(r"(\d+)", text)
    return max(0, int(m_int.group(1))) if m_int else 0


def parse_rating_value(raw: Any) -> float | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return min(5.0, max(0.0, val)) if val > 0 else None
    s = str(raw).strip()
    m = _RATING_RE.search(s) or re.search(r"(\d(?:\.\d+)?)", s)
    if not m:
        return None
    val = float(m.group(1))
    if val <= 0 or val > 5.0:
        return None
    return val


def parse_delivery_inr(raw: Any, *, item_price_inr: float | None = None) -> float | None:
    """Parse delivery fee safely:
    1. Stated fee (e.g. 'Rs 40 delivery') always wins first.
    2. 'FREE delivery on orders over X' is 0.0 ONLY if item_price_inr >= X; else None (unknown).
    3. Unconditional 'FREE delivery' is 0.0.
    4. Anything unclear returns None (unknown - never guess).
    """
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return max(0.0, val) if val >= 0 else None
    text = _clean_text(raw, 240)
    if not text:
        return None
    low = text.lower()
    if "unknown" in low or "n/a" in low:
        return None

    # 1. Explicit stated delivery fee comes FIRST
    m_fee = _DELIV_STATED_FEE_BEFORE_RE.search(text) or _DELIV_STATED_FEE_AFTER_RE.search(text)
    if m_fee:
        return max(0.0, float(m_fee.group(1).replace(",", "")))

    # 2. Conditional free delivery over threshold X (e.g. "over Rs 499" or "on Rs 499 of items")
    m_thresh = _DELIV_FREE_THRESHOLD_RE.search(text)
    if m_thresh:
        amt_str = m_thresh.group(1) or m_thresh.group(2)
        threshold = float(amt_str.replace(",", ""))
        if item_price_inr is not None and float(item_price_inr) >= threshold:
            return 0.0
        return None

    # 3. Other conditional free delivery (Prime / first order) -> unknown for logged-out user
    if _DELIV_FREE_CONDITIONAL_RE.search(text):
        return None

    # 4. Unconditional free delivery
    if _DELIV_FREE_UNCOND_RE.search(text):
        return 0.0

    # 5. Bare currency string (e.g. "INR 40")
    m_bare = _DELIV_BARE_AMOUNT_RE.match(text)
    if m_bare:
        return max(0.0, float(m_bare.group(1).replace(",", "")))

    return None


def parse_delivery_free_threshold(raw: Any) -> float | None:
    """Return the Rs X threshold when text states free delivery over/on Rs X, else None."""
    text = _clean_text(raw, 240)
    if not text:
        return None
    if _DELIV_STATED_FEE_BEFORE_RE.search(text) or _DELIV_STATED_FEE_AFTER_RE.search(text):
        return None
    m = _DELIV_FREE_THRESHOLD_RE.search(text)
    if not m:
        return None
    amt_str = m.group(1) or m.group(2)
    return float(amt_str.replace(",", ""))


def bayesian_rating(rating: float | None, review_count: int) -> float:
    """Exact Bayesian weighted rating: (reviews*rating + 50*4.2) / (reviews + 50)."""
    if rating is None or rating <= 0:
        return 0.0
    r = max(0, int(review_count))
    return (r * float(rating) + BAYESIAN_PRIOR_M * BAYESIAN_PRIOR_C) / (r + BAYESIAN_PRIOR_M)


def is_stationery_query(query: str) -> bool:
    return bool(_STATIONERY_QUERY_RE.search(str(query or "")))


def is_wrong_category_item(query: str, title: str) -> bool:
    """Reject makeup/cosmetics ONLY on stationery queries; for highlighter queries require highlighter/hi-lighter/hilighter/textliner."""
    q = str(query or "")
    t = str(title or "")
    if _COSMETIC_QUERY_EXEMPT_RE.search(q):
        return False
    if not is_stationery_query(q):
        return False
    if _STRONG_MAKEUP_RE.search(t):
        return True
    if _HIGHLIGHTER_QUERY_RE.search(q) and not _HIGHLIGHTER_TITLE_RE.search(t):
        return True
    return False


def parse_requested_quantity(query: str) -> int | None:
    """Extract requested quantity ONLY from explicit count phrasing (qty 2, 2 pcs, 2 highlighter pens).
    Never extract specs like '200 page', '32 gb', or '4 colour'.
    """
    q = str(query or "").strip()
    if not q:
        return None

    for pat in (_REQ_QTY_EXPLICIT_RE, _REQ_QTY_PACK_RE, _REQ_QTY_UNIT_RE):
        m = pat.search(q)
        if m:
            val = int(m.group(1))
            if 1 <= val <= 500:
                return val

    if not _REQ_DIM_OR_IN_RE.match(q):
        m_lead = _REQ_QTY_LEAD_RE.match(q)
        if m_lead:
            val = int(m_lead.group(1))
            next_word = m_lead.group(2).lower()
            if 1 <= val <= 500 and next_word not in _NON_QTY_SPEC_WORDS:
                return val

    return None


def parse_pack_unit(title: str) -> tuple[float | None, str]:
    """Extract normalized (unit_qty, unit_type) from a product title without guessing."""
    t = str(title or "")
    if not t:
        return None, "unknown"

    m = _COMPOUND_PACK_RE.search(t)
    if m:
        qty = int(m.group(1)) * int(m.group(2))
        if qty > 0:
            return float(qty), "count"

    m = _COMPOUND_REV_RE.search(t)
    if m:
        qty = int(m.group(1)) * int(m.group(2))
        if qty > 0:
            return float(qty), "count"

    m = _COUNT_PACK_RE.search(t)
    if m:
        val = int(m.group(1) or m.group(2))
        if val > 0:
            return float(val), "count"

    m = _WEIGHT_RE.search(t)
    if m:
        num = float(m.group(1))
        unit = m.group(2).lower()
        if num > 0:
            return (num * 1000.0 if unit.startswith("kg") or unit.startswith("kilo") else num), "weight_g"

    m = _VOLUME_RE.search(t)
    if m:
        num = float(m.group(1))
        unit = m.group(2).lower()
        if num > 0:
            return (num if unit == "ml" else num * 1000.0), "volume_ml"

    m = _SHEETS_RE.search(t)
    if m:
        num = float(m.group(1))
        if num > 0:
            return num, "sheets"

    return None, "unknown"


# ---------------------------------------------------------------------------
# Brand & Seller Preferences (shop_prefs.json)
# ---------------------------------------------------------------------------

def _dedupe_ci(items: list[str]) -> tuple[str, ...]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        clean = _clean_text(raw, 60)
        key = clean.lower()
        if clean and key not in seen:
            seen.add(key)
            out.append(clean)
    return tuple(out)


def load_shop_prefs(path: Path = SHOP_PREFS_PATH) -> ShopPrefs:
    if not path.is_file():
        return ShopPrefs()
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            return ShopPrefs()
        return ShopPrefs(
            liked_brands=_dedupe_ci(list(data.get("liked_brands") or [])),
            blocked_brands=_dedupe_ci(list(data.get("blocked_brands") or [])),
            blocked_sellers=_dedupe_ci(list(data.get("blocked_sellers") or [])),
        )
    except Exception:
        return ShopPrefs()


def save_shop_prefs(prefs: ShopPrefs, path: Path = SHOP_PREFS_PATH) -> ShopPrefs:
    clean = ShopPrefs(
        liked_brands=_dedupe_ci(list(prefs.liked_brands)),
        blocked_brands=_dedupe_ci(list(prefs.blocked_brands)),
        blocked_sellers=_dedupe_ci(list(prefs.blocked_sellers)),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "liked_brands": list(clean.liked_brands),
                "blocked_brands": list(clean.blocked_brands),
                "blocked_sellers": list(clean.blocked_sellers),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return clean


def update_shop_prefs(
    *,
    like_brand: str | None = None,
    block_brand: str | None = None,
    block_seller: str | None = None,
    path: Path = SHOP_PREFS_PATH,
) -> ShopPrefs:
    prefs = load_shop_prefs(path)
    liked = list(prefs.liked_brands)
    blocked_b = list(prefs.blocked_brands)
    blocked_s = list(prefs.blocked_sellers)

    if like_brand:
        b = _clean_text(like_brand, 60)
        if b:
            liked.append(b)
            blocked_b = [x for x in blocked_b if x.lower() != b.lower()]
    if block_brand:
        b = _clean_text(block_brand, 60)
        if b:
            blocked_b.append(b)
            liked = [x for x in liked if x.lower() != b.lower()]
    if block_seller:
        s = _clean_text(block_seller, 80)
        if s:
            blocked_s.append(s)

    return save_shop_prefs(
        ShopPrefs(
            liked_brands=tuple(liked),
            blocked_brands=tuple(blocked_b),
            blocked_sellers=tuple(blocked_s),
        ),
        path=path,
    )


def _matches_brand(name_list: tuple[str, ...], title: str, brand: str = "") -> str | None:
    hay = f"{brand} {title}".lower()
    for entry in name_list:
        needle = entry.strip().lower()
        if not needle:
            continue
        if re.search(rf"\b{re.escape(needle)}\b", hay):
            return entry
    return None


def _matches_seller(blocked_sellers: tuple[str, ...], seller: str) -> bool:
    if not seller:
        return False
    low = seller.lower()
    return any(b.lower() in low for b in blocked_sellers if b.strip())


# ---------------------------------------------------------------------------
# Offline Saved-Page HTML Parsers (Pure stdlib, zero network calls)
# ---------------------------------------------------------------------------

def _extract_delivery_snippet(full_text: str) -> str:
    """Pull delivery phrase from combined card/block text so split spans stay intact."""
    t = _clean_text(full_text, 4000)
    if not t:
        return ""
    for pat in (
        _DELIV_STATED_FEE_BEFORE_RE,
        _DELIV_STATED_FEE_AFTER_RE,
        _DELIV_FREE_THRESHOLD_RE,
        _DELIV_FREE_CONDITIONAL_RE,
        _DELIV_FREE_UNCOND_RE,
    ):
        m = pat.search(t)
        if m:
            start = max(0, m.start() - 10)
            end = min(len(t), m.end() + 80)
            return t[start:end].strip()
    return ""


class _AmazonSearchHTMLParser(HTMLParser):
    """Parse saved Amazon.in search result HTML cards without external dependencies."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cards: list[dict[str, Any]] = []
        self._in_card = False
        self._card_depth = 0
        self._cur: dict[str, Any] = {}
        self._strike_depth = 0
        self._in_h2 = False
        self._h2_buf: list[str] = []
        self._in_price_whole = False
        self._price_whole_buf: list[str] = []
        self._in_price_frac = False
        self._price_frac_buf: list[str] = []
        self._in_rating_alt = False
        self._rating_buf: list[str] = []
        self._in_rev_span = False
        self._rev_buf: list[str] = []
        self._in_sponsor_tag = False
        self._sponsor_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        amap = {k.lower(): (v or "") for k, v in attrs}
        cls = amap.get("class", "")
        cls_tokens = set(cls.split())

        if not self._in_card:
            if tag == "div" and amap.get("data-component-type") == "s-search-result" and amap.get("data-asin"):
                asin = normalize_asin_strict(amap.get("data-asin", ""))
                if asin:
                    self._in_card = True
                    self._card_depth = 1
                    self._strike_depth = 0
                    self._cur = {
                        "asin": asin,
                        "h2_parts": [],
                        "price_whole": "",
                        "price_frac": "",
                        "rating": "",
                        "review_count": "",
                        "is_sponsored": ("AdHolder" in cls_tokens) or ("sp-sponsored" in cls.lower()),
                        "text_parts": [],
                    }
            return

        if tag == "div":
            self._card_depth += 1

        if self._strike_depth > 0:
            self._strike_depth += 1
        elif "a-text-price" in cls_tokens or amap.get("data-a-strike") == "true":
            self._strike_depth = 1

        href = amap.get("href", "")
        if "/sspa/click" in href or "sp_atk=" in href:
            self._cur["is_sponsored"] = True

        aria = amap.get("aria-label", "")
        if aria:
            alow = aria.lower()
            if "out of 5 stars" in alow and not self._cur["rating"]:
                self._cur["rating"] = aria
            elif (
                ("rating" in alow or re.fullmatch(r"[\d,\.]+[kKmM]?\+?", aria.strip()))
                and not self._cur["review_count"]
                and "out of 5" not in alow
                and any(ch.isdigit() for ch in aria)
            ):
                self._cur["review_count"] = aria
            if "sponsored" in alow:
                self._cur["is_sponsored"] = True

        if tag == "h2":
            self._in_h2 = True
            self._h2_buf = []
        elif tag == "span" and self._strike_depth == 0 and "a-price-whole" in cls_tokens and not self._cur["price_whole"]:
            self._in_price_whole = True
            self._price_whole_buf = []
        elif tag == "span" and self._strike_depth == 0 and "a-price-fraction" in cls_tokens and not self._cur["price_frac"]:
            self._in_price_frac = True
            self._price_frac_buf = []
        elif tag == "span" and "a-icon-alt" in cls_tokens and not self._cur["rating"]:
            self._in_rating_alt = True
            self._rating_buf = []
        elif tag == "span" and (
            "s-underline-text" in cls_tokens or "puis-normal-weight-text" in cls_tokens
        ) and not self._cur["review_count"]:
            self._in_rev_span = True
            self._rev_buf = []
        elif tag == "span" and ("puis-label-popover-default" in cls_tokens or "s-label-popover-default" in cls_tokens):
            self._in_sponsor_tag = True
            self._sponsor_buf = []

    def handle_data(self, data: str) -> None:
        if not self._in_card:
            return
        text = data.strip()
        if not text:
            return
        self._cur["text_parts"].append(text)
        low = text.lower()
        if low == "sponsored" or low.startswith("sponsored "):
            self._cur["is_sponsored"] = True
        if self._in_h2:
            self._h2_buf.append(text)
        if self._in_price_whole:
            self._price_whole_buf.append(text)
        if self._in_price_frac:
            self._price_frac_buf.append(text)
        if self._in_rating_alt:
            self._rating_buf.append(text)
        if self._in_rev_span:
            self._rev_buf.append(text)
        if self._in_sponsor_tag:
            self._sponsor_buf.append(text)

    def handle_endtag(self, tag: str) -> None:
        if not self._in_card:
            return
        if self._strike_depth > 0:
            self._strike_depth -= 1

        if tag == "h2" and self._in_h2:
            part = " ".join(" ".join(self._h2_buf).split())
            if part and part not in self._cur["h2_parts"]:
                self._cur["h2_parts"].append(part)
            self._in_h2 = False
            self._h2_buf = []
        elif tag == "span" and self._in_price_whole:
            self._cur["price_whole"] = "".join(self._price_whole_buf).strip(" .")
            self._in_price_whole = False
            self._price_whole_buf = []
        elif tag == "span" and self._in_price_frac:
            self._cur["price_frac"] = "".join(self._price_frac_buf).strip()
            self._in_price_frac = False
            self._price_frac_buf = []
        elif tag == "span" and self._in_rating_alt:
            val = " ".join(self._rating_buf).strip()
            if "out of 5" in val.lower():
                self._cur["rating"] = val
            self._in_rating_alt = False
            self._rating_buf = []
        elif tag == "span" and self._in_rev_span:
            val = " ".join(self._rev_buf).strip(" ()")
            if (
                val
                and any(ch.isdigit() for ch in val)
                and RUPEE not in val
                and "out of 5" not in val.lower()
                and not val.lower().startswith(("rs", "inr", "bought"))
            ):
                self._cur["review_count"] = val
            self._in_rev_span = False
            self._rev_buf = []
        elif tag == "span" and self._in_sponsor_tag:
            if "sponsored" in " ".join(self._sponsor_buf).lower():
                self._cur["is_sponsored"] = True
            self._in_sponsor_tag = False
            self._sponsor_buf = []

        if tag == "div":
            self._card_depth -= 1
            if self._card_depth <= 0:
                price_str = self._cur["price_whole"]
                if price_str and self._cur["price_frac"]:
                    price_str = f"{price_str}.{self._cur['price_frac']}"
                price_val = parse_price_value(price_str)
                full_card_text = " ".join(self._cur["text_parts"])
                deliv_snippet = _extract_delivery_snippet(full_card_text)
                self.cards.append(
                    {
                        "asin": self._cur["asin"],
                        "title": " - ".join(self._cur["h2_parts"]),
                        "price_inr": price_str,
                        "rating": self._cur["rating"],
                        "review_count": self._cur["review_count"],
                        "is_sponsored": bool(self._cur["is_sponsored"]),
                        "delivery_text": deliv_snippet,
                        "delivery_inr": parse_delivery_inr(deliv_snippet, item_price_inr=price_val) if deliv_snippet else None,
                        "url": build_checked_product_url(self._cur["asin"]),
                    }
                )
                self._in_card = False
                self._card_depth = 0
                self._cur = {}


def parse_amazon_search_html(
    html: str,
    *,
    max_cards: int | None = None,
    include_sponsored: bool = False,
) -> list[dict[str, Any]]:
    """Parse a saved Amazon.in search HTML page into deduplicated raw dicts."""
    parser = _AmazonSearchHTMLParser()
    parser.feed(str(html or ""))
    parser.close()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    organic_count = 0
    for card in parser.cards:
        asin = normalize_asin_strict(card.get("asin"))
        if not asin:
            continue
        card["asin"] = asin
        card["url"] = build_checked_product_url(asin)
        if card.get("is_sponsored"):
            if include_sponsored:
                out.append(card)
            continue
        if asin in seen:
            continue
        seen.add(asin)
        out.append(card)
        organic_count += 1
        if max_cards is not None and organic_count >= max_cards:
            break
    return out


def parse_amazon_product_html(
    html: str,
    asin: str,
    *,
    item_price_inr: float | None = None,
) -> dict[str, Any]:
    """Extract seller, Fulfilled-by-Amazon flag, and delivery charge from a saved Amazon.in product page."""
    clean_asin = normalize_asin_strict(asin)
    if not clean_asin:
        raise ValueError(f"Invalid Amazon ASIN: {asin!r}")
    src = str(html or "")

    deliv_block = ""
    m_deliv_div = re.search(
        r'id=["\'](?:mir-layout-DELIVERY_BLOCK|deliveryBlockMessage)[^"\']*["\'][^>]*>(.{0,1800})',
        src,
        re.I | re.S,
    )
    if m_deliv_div:
        deliv_block = _clean_text(m_deliv_div.group(1), 400)
    else:
        deliv_block = _extract_delivery_snippet(_clean_text(src[:30000], 4000))

    delivery_inr = parse_delivery_inr(deliv_block, item_price_inr=item_price_inr) if deliv_block else None

    seller = ""
    for pat in (
        r'id=["\']sellerProfileTriggerId["\'][^>]*>([^<]+)<',
        r"Sold\s+by\s*(?:<[^>]+>\s*)*([A-Za-z0-9][A-Za-z0-9 &.,'/\-]{1,70})",
    ):
        m_s = re.search(pat, src, re.I)
        if m_s:
            seller = _clean_text(m_s.group(1), 80)
            break

    fulfilled = bool(re.search(r"Fulfilled\s+by\s+Amazon|Amazon\s+Delivered", src, re.I))

    return {
        "asin": clean_asin,
        "url": build_checked_product_url(clean_asin),
        "delivery_text": deliv_block,
        "delivery_inr": delivery_inr,
        "seller": seller,
        "fulfilled_by_amazon": fulfilled,
    }


# ---------------------------------------------------------------------------
# Candidate Conversion, Shortlisting & Ranking Engine
# ---------------------------------------------------------------------------

def _build_smart_product(
    raw: dict[str, Any],
    *,
    prefs: ShopPrefs,
    detail: dict[str, Any] | None = None,
) -> SmartProduct | None:
    if bool(raw.get("is_sponsored")):
        return None
    asin = normalize_asin_strict(raw.get("asin") or raw.get("url"))
    if not asin:
        return None
    price = parse_price_value(raw.get("price_inr") if raw.get("price_inr") is not None else raw.get("price"))
    if price is None:
        return None
    title = _clean_text(raw.get("title") or "", max_len=180)
    if not title:
        return None

    rating = parse_rating_value(raw.get("rating"))
    reviews = parse_review_count(raw.get("review_count"))
    brand = _clean_text(raw.get("brand") or "", max_len=60)
    merged = detail or {}
    seller = _clean_text(merged.get("seller") if merged.get("seller") is not None else raw.get("seller", ""), 80)
    fulfilled = bool(merged.get("fulfilled_by_amazon", raw.get("fulfilled_by_amazon", False)))

    # Evaluate delivery against actual item price (prefer product-page detail over search snippet)
    deliv_src_text = merged.get("delivery_text") or raw.get("delivery_text") or ""
    if "delivery_inr" in merged and merged.get("delivery_inr") is not None:
        delivery_inr = parse_delivery_inr(merged.get("delivery_inr"), item_price_inr=price)
    elif merged.get("delivery_text"):
        delivery_inr = parse_delivery_inr(merged.get("delivery_text"), item_price_inr=price)
    elif raw.get("delivery_inr") is not None:
        delivery_inr = parse_delivery_inr(raw.get("delivery_inr"), item_price_inr=price)
    elif raw.get("delivery_text"):
        delivery_inr = parse_delivery_inr(raw.get("delivery_text"), item_price_inr=price)
    else:
        delivery_inr = None
    delivery_free_over_inr = (
        parse_delivery_free_threshold(deliv_src_text) if (delivery_inr is None and deliv_src_text) else None
    )

    unit_qty, unit_type = parse_pack_unit(title)
    b_score = bayesian_rating(rating, reviews)
    pref_match = _matches_brand(prefs.liked_brands, title, brand) is not None

    return SmartProduct(
        asin=asin,
        title=title,
        url=build_checked_product_url(asin),
        price_inr=price,
        delivery_inr=delivery_inr,
        rating=rating,
        review_count=reviews,
        seller=seller,
        fulfilled_by_amazon=fulfilled,
        is_sponsored=False,
        brand=brand,
        unit_qty=unit_qty,
        unit_type=unit_type,
        bayesian_score=b_score,
        low_data=False,
        badges=(),
        is_preferred_brand=pref_match,
        delivery_free_over_inr=delivery_free_over_inr,
    )


def _comparison_cost(
    item: SmartProduct,
    *,
    compare_unit_type: str | None,
    requested_qty: int | None,
) -> float:
    total = item.known_landed_total_inr if item.known_landed_total_inr is not None else item.price_inr
    if requested_qty is not None and requested_qty >= 1:
        if item.unit_type == "count" and item.unit_qty and item.unit_qty > 0:
            packs_needed = math.ceil(requested_qty / item.unit_qty)
            return packs_needed * total
        return total * requested_qty

    if compare_unit_type and item.unit_type == compare_unit_type and item.unit_qty and item.unit_qty > 0:
        return total / item.unit_qty
    return total


def _determine_unit_comparison_mode(pool: list[SmartProduct], requested_qty: int | None) -> tuple[str | None, str]:
    """Compare unit price ONLY within the same unit type; else compare total price for all."""
    if requested_qty is not None:
        return None, f"total cost for qty {requested_qty}"

    if not pool:
        return None, "total price"

    known = [it for it in pool if it.unit_type != "unknown" and it.unit_qty and it.unit_qty > 0]
    if len(known) < 2 or len(known) < math.ceil(len(pool) * 0.5):
        return None, "total price (units mostly unclear)"

    counts: dict[str, int] = {}
    for it in known:
        counts[it.unit_type] = counts.get(it.unit_type, 0) + 1
    top_type, top_cnt = max(counts.items(), key=lambda kv: kv[1])
    if top_cnt < 2 or top_cnt < math.ceil(len(pool) * 0.5):
        return None, "total price (mixed unit types)"
    return top_type, f"unit price ({top_type})"


def _filter_and_tier_pool(
    raw_items: list[dict[str, Any]],
    query: str,
    *,
    prefs: ShopPrefs,
    product_details: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[SmartProduct], list[SmartProduct], dict[str, int]]:
    details = {k.upper(): v for k, v in (product_details or {}).items()}
    stats = {
        "scanned": len(raw_items),
        "ads_removed": 0,
        "wrong_category_removed": 0,
        "blocked_removed": 0,
        "low_quality_removed": 0,
    }

    all_clean: list[SmartProduct] = []
    seen: set[str] = set()
    for raw in raw_items:
        if bool(raw.get("is_sponsored")):
            stats["ads_removed"] += 1
            continue
        asin = normalize_asin_strict(raw.get("asin") or raw.get("url"))
        if not asin or asin in seen:
            continue
        seen.add(asin)
        item = _build_smart_product(raw, prefs=prefs, detail=details.get(asin))
        if item is None:
            continue
        if is_wrong_category_item(query, item.title):
            stats["wrong_category_removed"] += 1
            continue
        if _matches_brand(prefs.blocked_brands, item.title, item.brand) is not None:
            stats["blocked_removed"] += 1
            continue
        if _matches_seller(prefs.blocked_sellers, item.seller):
            stats["blocked_removed"] += 1
            continue
        all_clean.append(item)

    primary = [it for it in all_clean if (it.rating or 0.0) >= 4.0 and it.review_count >= 50]
    if len(primary) >= 3:
        good_pool = primary
    else:
        primary_asins = {it.asin for it in primary}
        fallback = [
            SmartProduct(**{**asdict(it), "low_data": True})
            for it in all_clean
            if it.asin not in primary_asins and (it.rating or 0.0) >= 3.8 and it.review_count >= 20
        ]
        good_pool = primary + fallback

    stats["low_quality_removed"] = max(0, len(all_clean) - len(good_pool))
    return good_pool, all_clean, stats


def select_inspection_candidates(
    raw_items: list[dict[str, Any]],
    query: str,
    *,
    prefs: ShopPrefs | None = None,
    requested_qty: int | None = None,
    max_inspect: int = 6,
) -> list[SmartProduct]:
    """Select product pages to inspect so likely winners of all 3 badges + liked brand are covered."""
    active_prefs = prefs or ShopPrefs()
    req_qty = requested_qty if requested_qty is not None else parse_requested_quantity(query)
    good_pool, all_clean, _ = _filter_and_tier_pool(raw_items, query, prefs=active_prefs)
    if not good_pool:
        return []

    unit_mode, _ = _determine_unit_comparison_mode(good_pool, req_qty)
    by_cheap = sorted(
        good_pool,
        key=lambda it: (
            _comparison_cost(it, compare_unit_type=unit_mode, requested_qty=req_qty),
            it.price_inr,
            -it.bayesian_score,
        ),
    )
    by_rated = sorted(good_pool, key=lambda it: (-it.bayesian_score, -it.review_count, it.price_inr))
    by_reviews = sorted(good_pool, key=lambda it: (-it.review_count, -it.bayesian_score, it.price_inr))
    by_brand = [it for it in sorted(all_clean, key=lambda it: (-it.bayesian_score, it.price_inr)) if it.is_preferred_brand]

    chosen: list[SmartProduct] = []
    seen: set[str] = set()

    def _add(it: SmartProduct) -> None:
        if len(chosen) < max_inspect and it.asin not in seen:
            seen.add(it.asin)
            chosen.append(it)

    for bucket in (by_cheap[:2], by_rated[:2], by_reviews[:2], by_brand[:1]):
        for it in bucket:
            _add(it)
    return chosen


def rank_smart_products(
    raw_items: list[dict[str, Any]],
    query: str,
    *,
    prefs: ShopPrefs | None = None,
    requested_qty: int | None = None,
    product_details: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Filter and rank up to 3 distinct picks (Cheapest Good, Best Rated, Most Reviewed) + optional Your Brand."""
    active_prefs = prefs or ShopPrefs()
    req_qty = requested_qty if requested_qty is not None else parse_requested_quantity(query)
    good_pool, all_clean, stats = _filter_and_tier_pool(
        raw_items,
        query,
        prefs=active_prefs,
        product_details=product_details,
    )

    unit_mode, compare_label = _determine_unit_comparison_mode(good_pool, req_qty)

    # Only items with >= 20 reviews are eligible for any badge
    badge_eligible = [it for it in good_pool if it.review_count >= 20]

    # For Cheapest Good: avoid huge bulk packs winning over normal packs
    cheap_pool = list(badge_eligible)
    if req_qty is not None and cheap_pool:
        max_reasonable = max(req_qty * 4, req_qty + 10)
        non_bulk = [
            it for it in cheap_pool
            if not (it.unit_type == "count" and it.unit_qty and it.unit_qty > max_reasonable)
        ]
        if non_bulk:
            cheap_pool = non_bulk
    elif unit_mode == "count" and len(cheap_pool) >= 2:
        non_bulk = [it for it in cheap_pool if not (it.unit_qty and it.unit_qty >= 50)]
        if non_bulk:
            cheap_pool = non_bulk

    # Unknown delivery is NOT zero: it CANNOT win Cheapest Good if any eligible item has known delivery
    known_deliv_pool = [it for it in cheap_pool if it.delivery_inr is not None]
    cheap_candidates = known_deliv_pool if known_deliv_pool else cheap_pool

    by_cheap = sorted(
        cheap_candidates,
        key=lambda it: (
            _comparison_cost(it, compare_unit_type=unit_mode, requested_qty=req_qty),
            it.known_landed_total_inr if it.known_landed_total_inr is not None else it.price_inr,
            -it.bayesian_score,
        ),
    )
    by_rated = sorted(
        badge_eligible,
        key=lambda it: (-it.bayesian_score, -it.review_count, it.price_inr),
    )
    by_reviews = sorted(
        badge_eligible,
        key=lambda it: (-it.review_count, -it.bayesian_score, it.price_inr),
    )

    badge_map: dict[str, list[str]] = {}
    ordered_asins: list[str] = []

    def _award(label: str, candidates: list[SmartProduct]) -> None:
        if not candidates:
            return
        winner = candidates[0]
        badge_map.setdefault(winner.asin, []).append(label)
        if winner.asin not in ordered_asins:
            ordered_asins.append(winner.asin)

    _award("CHEAPEST GOOD", by_cheap)
    _award("BEST RATED", by_rated)
    _award("MOST REVIEWED", by_reviews)

    # If one item won multiple badges and more unique good items exist, fill up to 3 total picks
    if len(ordered_asins) < 3:
        for it in by_rated:
            if it.asin not in ordered_asins:
                ordered_asins.append(it.asin)
                if len(ordered_asins) >= 3:
                    break

    by_asin = {it.asin: it for it in badge_eligible}
    picks: list[SmartProduct] = []
    for asin in ordered_asins[:3]:
        base = by_asin[asin]
        badges = list(badge_map.get(asin, []))
        if base.is_preferred_brand:
            badges.append("YOUR BRAND")
        if base.low_data:
            badges.append("LOW DATA")
        picks.append(SmartProduct(**{**asdict(base), "badges": tuple(badges)}))

    # Liked brand: badge only; if not already picked, add ONE "Your brand" line from remaining clean items
    picked_asins = {it.asin for it in picks}
    your_brand_pick: SmartProduct | None = None
    if active_prefs.liked_brands and not any(it.is_preferred_brand for it in picks):
        brand_candidates = [
            it for it in all_clean
            if it.is_preferred_brand and it.asin not in picked_asins
        ]
        if brand_candidates:
            best_brand = sorted(
                brand_candidates,
                key=lambda it: (
                    1 if it.review_count >= 20 else 0,
                    it.bayesian_score,
                    it.review_count,
                    -it.price_inr,
                ),
                reverse=True,
            )[0]
            b_tags = ("YOUR BRAND",) if best_brand.review_count >= 20 else ()
            your_brand_pick = SmartProduct(**{**asdict(best_brand), "badges": b_tags})

    return {
        "query": _clean_text(query, 120),
        "requested_qty": req_qty,
        "compare_mode": compare_label,
        "unit_mode": unit_mode,
        "picks": picks,
        "your_brand_pick": your_brand_pick,
        "stats": stats,
    }


def _format_one_pick(idx: int | None, item: SmartProduct, *, unit_mode: str | None) -> str:
    badge_str = f" [{' | '.join(item.badges)}]" if item.badges else ""
    if item.delivery_inr is None:
        if item.delivery_free_over_inr is not None:
            total_str = f"INR {item.price_inr:.0f} (delivery: unknown, free over Rs {item.delivery_free_over_inr:.0f})"
        else:
            total_str = f"INR {item.price_inr:.0f} (delivery: unknown)"
    elif item.delivery_inr == 0.0:
        total_str = f"INR {item.price_inr:.0f} total (FREE delivery)"
    else:
        total_str = f"INR {item.known_landed_total_inr:.0f} total (INR {item.price_inr:.0f} + INR {item.delivery_inr:.0f} delivery)"

    unit_str = ""
    if unit_mode and item.unit_type == unit_mode and item.unit_qty and item.unit_qty > 0:
        unit_label = {"count": "pc", "weight_g": "g", "volume_ml": "ml", "sheets": "sheet"}.get(unit_mode, "unit")
        if item.known_landed_total_inr is not None:
            per_unit = item.known_landed_total_inr / item.unit_qty
            unit_str = f" | INR {per_unit:.2f}/{unit_label}"
        else:
            per_unit = item.price_inr / item.unit_qty
            unit_str = f" | INR {per_unit:.2f}/{unit_label} (excl. unknown delivery)"

    rating_str = f"{item.rating:.1f}* ({item.review_count} reviews)" if item.rating is not None else f"no rating ({item.review_count} reviews)"
    seller_str = f" | Seller: {item.seller}" if item.seller else ""
    if item.fulfilled_by_amazon:
        seller_str += " (FBA)"
    prefix = f"{idx}." if idx is not None else "Your brand:"
    return (
        f"{prefix}{badge_str} {item.title}\n"
        f"   Price: {total_str}{unit_str} | Rating: {rating_str}{seller_str}\n"
        f"   Link: {item.url}"
    )


def format_smart_results(ranked: dict[str, Any]) -> str:
    picks: list[SmartProduct] = list(ranked.get("picks") or [])
    your_brand: SmartProduct | None = ranked.get("your_brand_pick")
    stats = ranked.get("stats") or {}
    unit_mode = ranked.get("unit_mode")
    compare_mode = ranked.get("compare_mode", "total price")

    lines = [
        f"=== AMAZON.IN SMART PICKS: {ranked.get('query', '')} ===",
        f"Compared by: {compare_mode} | Scanned: {stats.get('scanned', 0)} | "
        f"Ads removed: {stats.get('ads_removed', 0)} | Wrong-item removed: {stats.get('wrong_category_removed', 0)}",
    ]
    if not picks:
        lines.append("No products met the minimum quality bar (3.8*+ and 20+ reviews).")
    else:
        for idx, item in enumerate(picks, 1):
            lines.append(_format_one_pick(idx, item, unit_mode=unit_mode))
    if your_brand is not None:
        lines.append(_format_one_pick(None, your_brand, unit_mode=unit_mode))
    return "\n".join(lines)
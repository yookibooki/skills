#!/usr/bin/env python3
"""lexuz.py - read Uzbek legislation from lex.uz (search, fetch, articles).

Commands:
  search   full-text, title or act-number search over lex.uz
  get      fetch a document by ID/URL; print metadata + clean text
  article  extract clean text of one or more specific articles
  toc      list the document outline (parts, chapters, articles)

No API key needed. Responses are cached under ~/.cache/lexuz (24 h by default).
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

try:
    import requests
    from bs4 import BeautifulSoup, NavigableString
except ImportError as e:  # pragma: no cover
    sys.exit(f"Missing dependency: {e}. Run: pip install requests beautifulsoup4 lxml pymupdf")

BASE = "https://lex.uz"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
CACHE_DIR = Path(os.environ.get("LEXUZ_CACHE_DIR", str(Path.home() / ".cache" / "lexuz")))
CACHE_TTL = float(os.environ.get("LEXUZ_CACHE_TTL", str(24 * 3600)))  # seconds
CACHE_MAX_BYTES = int(float(os.environ.get("LEXUZ_CACHE_MAX_MB", "300")) * 1024 * 1024)
TIMEOUT = (20, 240)

# ------------------------------------------------------------------ language
# Language codes used everywhere in the CLI: ru, en, uz (Cyrillic), oz (Latin).
LANG_CODES = {"ru": 1, "en": 2, "uz": 3, "oz": 4}  # search "language of act" filter
LANG_NAMES = {"ru": "Russian", "en": "English", "uz": "Uzbek (Cyrillic)", "oz": "Uzbek (Latin)"}
LANG_ALIASES = {
    "ru": "ru", "russian": "ru", "rus": "ru", "ру": "ru",
    "en": "en", "english": "en", "eng": "en",
    "uz": "uz", "uzbek": "uz", "cyrillic": "uz", "uz-cyr": "uz", "uzbek-cyrillic": "uz",
    "oz": "oz", "latin": "oz", "uz-lat": "oz", "uz-latn": "oz", "uzbek-latin": "oz",
    "o'z": "oz", "oʻz": "oz",
}
# Titles of the language-switcher links on a lex.uz document page.
SWITCHER_TITLES = {"на русском": "ru", "in english": "en", "ўзбекча": "uz", "o'zbekcha": "oz"}

# ------------------------------------------------------------------ search filters
STATUS_FILTER = {
    "in-force": "Y", "inforce": "Y", "in force": "Y", "y": "Y", "действующий": "Y",
    "repealed": "R", "r": "R", "утративший силу": "R",
    "not-applicable": "N", "not applicable": "N", "n": "N", "не действующий": "N",
}
STATUS_MAP = {"y": "in force", "r": "repealed", "n": "not applicable"}
NATURE_FILTER = {
    "normative": "1", "1": "1", "нпа": "1", "нормативный": "1",
    "operative": "2", "2": "2", "оперативный": "2",
    "amendments": "3", "amendment": "3", "3": "3", "изменения": "3",
}
# Search sections on lex.uz ("oliy" is the site's "all acts" section).
SCOPES = {"nat": "nat", "oliy": "oliy", "all": "oliy", "loc": "loc",
          "int": "int", "tech": "tech", "court": "court"}

# Values of the "form of act" filter on the lex.uz search form.
FORM_IDS = {
    # English names
    "constitution": "4131", "code": "3964", "law": "3968", "decree": "3973",
    "resolution": "3972", "ordinance": "588", "instruction": "489",
    "regulation": "487", "rules": "488", "order": "486", "charter": "578",
    "statute": "578", "decision": "491", "concept": "4176", "doctrine": "4184",
    "declaration": "4191", "program": "4193", "protocol": "4387",
    "amendment": "5045", "amendments": "5045", "convention": "8994",
    "agreement": "8995", "memorandum": "9075", "treaty": "9077", "act": "9076",
    # Russian names
    "конституция": "4131", "кодекс": "3964", "закон": "3968", "указ": "3973",
    "постановление": "3972", "распоряжение": "588", "инструкция": "489",
    "положение": "487", "правила": "488", "приказ": "486", "устав": "578",
    "решение": "491", "концепция": "4176", "доктрина": "4184",
    "декларация": "4191", "программа": "4193", "протокол": "4387",
    "изменения": "5045", "дополнения": "5045", "конвенция": "8994",
    "соглашение": "8995", "меморандум": "9075", "договор": "9077", "акт": "9076",
    "порядок": "573", "регламент": "575", "указание": "490", "указания": "490",
    "стандарт": "581",
}
# Act-number prefix equivalents between the Russian and Uzbek badge labels.
PREFIX_ALIASES = {
    "ЗРУ": ["ЗРУ", "ЎРҚ", "O'RQ", "ORQ"],
    "ЎРҚ": ["ЗРУ", "ЎРҚ", "O'RQ", "ORQ"],
    "O'RQ": ["ЗРУ", "ЎРҚ", "O'RQ", "ORQ"],
    "ПП": ["ПП", "ПҚ", "PQ"],
    "ПҚ": ["ПП", "ПҚ", "PQ"],
    "PQ": ["ПП", "ПҚ", "PQ"],
    "ПФ": ["ПФ", "PF"],
    "PF": ["ПФ", "PF"],
    "ПКМ": ["ПКМ", "ВМҚ", "VMQ"],
    "ВМҚ": ["ПКМ", "ВМҚ", "VMQ"],
}

# ------------------------------------------------------------------ article headings
SUP_DIGITS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
_SUP_TO_ASCII = str.maketrans(SUP_DIGITS, "0123456789")
_ASCII_TO_SUP = str.maketrans("0123456789", SUP_DIGITS)
_N = r"[0-9" + SUP_DIGITS + r"]"
_NUM_CORE = _N + r"+(?:\s*[-–—.]\s*" + _N + r"+|\s+" + _N + r"+)*"
# "Статья 8¹. ...", "Модда 5. ...", "Article 3. ...", "Art. 7. ..."
ARTICLE_WORD_RE = re.compile(
    r"^\s*(?P<word>Статья|Статьи|Модда|Моддаси|Modda|Moddasi|Article|Art\.)(?=\s)\s+"
    r"(?P<num>" + _NUM_CORE + r")\s*(?P<punct>[.»\"”\)\]]?)\s*(?P<title>.*)$",
    re.IGNORECASE | re.DOTALL,
)
# "1-модда. ...", "8-1-модда. ...", "1-modda. ..." (Uzbek variants put the number first)
ARTICLE_NUM_RE = re.compile(
    r"^\s*(?P<num>" + _NUM_CORE + r")\s*(?:[-–—]\s*|\s+)"
    r"(?P<word>модда|моддаси|modda|moddasi|статья|статьи|article)\b"
    r"(?P<dot>\.?)\s*(?P<title>.*)$",
    re.IGNORECASE | re.DOTALL,
)
STATUTE_WORDS = {"статья", "статьи", "модда", "моддаси", "modda", "moddasi", "article", "art."}
# Elements that never belong to an article body (closing/signature/annex blocks).
_ARTICLE_STOP_PREFIXES = ("TEXT_HEADER", "SIGNATURE", "ACT_ESSENTIAL_ELEMENTS",
                          "GRIF_", "APPL_", "ACT_TITLE_APPL")


# --------------------------------------------------------------------------- http

class Client:
    def __init__(self, refresh: bool = False):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept-Language": "ru,uz;q=0.8,en;q=0.5"})
        self.refresh = refresh
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    def _cache_path(self, key: str) -> Path:
        return CACHE_DIR / (hashlib.sha1(key.encode("utf-8")).hexdigest() + ".bin")

    def _cache_get(self, key: str):
        p = self._cache_path(key)
        if self.refresh or not p.exists():
            return None
        if time.time() - p.stat().st_mtime > CACHE_TTL:
            return None
        try:
            meta, _, body = p.read_bytes().partition(b"\n")
            return json.loads(meta.decode("utf-8")), body
        except Exception:
            return None

    def _cache_put(self, key: str, body: bytes, meta: dict):
        p = self._cache_path(key)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(json.dumps(meta, ensure_ascii=False).encode("utf-8") + b"\n" + body)
        tmp.replace(p)
        prune_cache()

    def get(self, url: str, params=None, cache=True, stream_to=None, timeout=TIMEOUT) -> requests.Response:
        key = url + ("?" + "&".join(f"{k}={v}" for k, v in sorted((params or {}).items())) if params else "")
        if cache and stream_to is None:
            hit = self._cache_get(key)
            if hit:
                meta, body = hit
                r = requests.Response()
                r.status_code = meta.get("status", 200)
                r._content = body
                r.headers["Content-Type"] = meta.get("ctype", "text/html; charset=utf-8")
                r.url = url
                return r
        last = None
        for attempt in range(3):
            try:
                r = self.s.get(url, params=params, timeout=timeout, stream=stream_to is not None)
                if r.status_code == 404:
                    return r
                r.raise_for_status()
                if stream_to is not None:
                    with open(stream_to, "wb") as f:
                        for chunk in r.iter_content(131072):
                            if chunk:
                                f.write(chunk)
                    r._content = b""
                    return r
                if cache:
                    self._cache_put(key, r.content,
                                    {"status": r.status_code, "ctype": r.headers.get("Content-Type", "")})
                return r
            except Exception as e:  # network hiccup: retry
                last = e
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"lex.uz request failed ({url}): {last}")

    def post(self, url: str, data: dict, referer: str) -> requests.Response:
        last = None
        for attempt in range(3):
            try:
                r = self.s.post(url, data=data, timeout=TIMEOUT, headers={"Referer": referer})
                r.raise_for_status()
                return r
            except Exception as e:
                last = e
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"lex.uz POST failed ({url}): {last}")


def prune_cache(max_bytes: int | None = None):
    """Keep the cache directory under CACHE_MAX_BYTES by deleting oldest files."""
    try:
        limit = CACHE_MAX_BYTES if max_bytes is None else max_bytes
        files = [p for p in CACHE_DIR.iterdir()
                 if p.is_file() and p.suffix in (".bin", ".pdf")]
        total = sum(p.stat().st_size for p in files)
        if total <= limit:
            return
        files.sort(key=lambda p: p.stat().st_mtime)
        for p in files:
            if total <= limit:
                break
            try:
                sz = p.stat().st_size
                p.unlink()
                total -= sz
            except OSError:
                pass
    except OSError:
        pass


# ---------------------------------------------------------------------- text utils

def _norm_space(s: str) -> str:
    s = s.replace("\xa0", " ").replace("\u200b", "").replace("\u2009", " ").replace("\u202f", " ")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    return s


def _clean_line(s: str) -> str:
    s = re.sub(r"[ \t\f\v]+", " ", s)
    return s.strip()


def _clean_text(s: str) -> str:
    s = _norm_space(s)
    lines = [_clean_line(l) for l in s.split("\n")]
    out, blank = [], False
    for l in lines:
        if l:
            out.append(l)
            blank = False
        elif out and not blank:
            out.append("")
            blank = True
    return "\n".join(out).strip()


BLOCK_TAGS = {"p", "div", "li", "ul", "ol", "tr", "table", "h1", "h2", "h3", "h4", "h5", "h6",
              "blockquote", "pre", "section", "article", "dd", "dt", "dl"}


def _table_text(tbl) -> str:
    """Render an HTML table as one line per row, cells separated by ' | '."""
    lines = []
    for tr in tbl.find_all("tr"):
        # skip rows that belong to a nested table (they are rendered inside their cell)
        if tr.find_parent("table") is not tbl:
            continue
        cells = tr.find_all(["td", "th"], recursive=False)
        if not cells:
            continue
        vals = []
        for c in cells:
            t = node_text(c)
            vals.append(re.sub(r"\s*\n\s*", " ", t).strip())
        while vals and not vals[-1]:
            vals.pop()
        if any(vals):
            lines.append(" | ".join(vals))
    return "\n".join(lines)


def node_text(node) -> str:
    """Extract text preserving paragraph breaks but not breaking on inline tags/links."""
    parts: list[str] = []

    def walk(n):
        if isinstance(n, NavigableString):
            parts.append(str(n))
            return
        name = getattr(n, "name", None)
        if name in ("script", "style", "noscript"):
            return
        if name == "br":
            parts.append("\n")
            return
        if name == "sup":
            txt = n.get_text("", strip=True) if hasattr(n, "get_text") else str(n)
            if txt and all(ch in "0123456789" for ch in txt):
                # keep superscripts faithful ("39¹", "Статья 8¹"); article parsing understands them
                parts.append(txt.translate(_ASCII_TO_SUP))
            else:
                parts.append(txt)
            return
        attrs = getattr(n, "attrs", None) or {}
        style = (attrs.get("style") or "").replace(" ", "").lower()
        if "display:none" in style:
            return
        cls = " ".join(attrs.get("class") or [])
        if "lx_elem3" in cls:  # lex.uz per-element toolbar (comments/audio/link buttons)
            return
        if name == "table":
            t = _table_text(n)
            if t:
                parts.append("\n" + t + "\n")
            return
        if name in ("td", "th"):
            for c in n.children:
                walk(c)
            parts.append(" ")
            return
        if name in BLOCK_TAGS:
            parts.append("\n")
            for c in n.children:
                walk(c)
            parts.append("\n")
            return
        for c in n.children:
            walk(c)

    walk(node)
    return _clean_text("".join(parts))


def canon_num(raw: str) -> str:
    raw = (raw or "").strip()
    # "8¹" -> "8-1"
    raw = re.sub(r"(?<=\d)([" + SUP_DIGITS + r"]+)",
                 lambda m: "-" + m.group(1).translate(_SUP_TO_ASCII), raw)
    raw = raw.replace("–", "-").replace("—", "-")
    raw = re.sub(r"\.", "-", raw)
    raw = re.sub(r"\s+", "-", raw)
    raw = re.sub(r"-+", "-", raw)
    return raw.strip("-")


def match_article_heading(text: str):
    """Return (canonical_article_number, title) if `text` is an article heading."""
    t = (text or "").lstrip()
    if not t or t[0] in "«\"“'‘([":
        return None  # quoted text (e.g. an article quoted inside an amendment), not a heading
    for rx, number_first in ((ARTICLE_WORD_RE, False), (ARTICLE_NUM_RE, True)):
        m = rx.match(t)
        if not m:
            continue
        word = m.group("word").lower()
        if word not in STATUTE_WORDS:
            continue
        title = (m.group("title") or "").strip()
        marked = bool(m.group("dot") if number_first else m.group("punct"))
        if marked:
            return canon_num(m.group("num")), title
        # without punctuation after the number, require a heading-like start
        if title and (title[0].isupper() or title[0].isdigit() or title[0] in "«\"“"):
            return canon_num(m.group("num")), title
        return None
    return None


def article_heading(el: dict):
    if el["type"].startswith("TEXT_HEADER"):
        return None
    return match_article_heading(el["text"])


# ------------------------------------------------------------------- document refs

def parse_ref(ref: str):
    """Accept a lex.uz URL or numeric document ID -> (doc_id, ondate_from_url)."""
    ref = (ref or "").strip()
    ondate = None
    if "?" in ref:
        try:
            q = parse_qs(urlparse(ref).query)
            if q.get("ONDATE"):
                ondate = q["ONDATE"][0]
        except Exception:
            pass
    m = re.search(r"/(?:docs|doc-passport|pdfs|pdffile)/([^/?#]+)", ref)
    if m:
        return m.group(1).strip(), ondate
    m = re.match(r"^[\[\(]?-?\d+[\]\)]?$", ref)
    if m:
        return re.sub(r"[\[\]\(\)]", "", ref), ondate
    raise ValueError(f"Not a lex.uz document URL or ID: {ref!r}")


def _norm_lang(lang):
    if lang is None:
        return None
    s = str(lang).strip().lower()
    if not s or s in ("auto", "any", "all"):
        return None
    return LANG_ALIASES.get(s, s)


def _norm_ondate(s):
    if not s:
        return None
    s = _clean_line(str(s))
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        s = f"{m.group(3)}.{m.group(2)}.{m.group(1)}"
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?:\s+(\d{1,2})(?::\d{2})?)?", s)
    if not m or not (1 <= int(m.group(1)) <= 31 and 1 <= int(m.group(2)) <= 12):
        raise SystemExit(
            f"Invalid --ondate {s!r}: expected DD.MM.YYYY (optionally with a time suffix, "
            f"e.g. '15.10.2026 01') or YYYY-MM-DD.")
    out = f"{int(m.group(1)):02d}.{int(m.group(2)):02d}.{m.group(3)}"
    if m.group(4) is not None:
        out += f" {int(m.group(4)):02d}"
    return out


def _date_key(s: str):
    m = re.match(r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?:\s+(\d{1,2}))?", s or "")
    if not m:
        return (0, 0, 0, 0)
    return (int(m.group(3)), int(m.group(2)), int(m.group(1)), int(m.group(4) or 0))


def _sort_dates_desc(dates):
    return sorted(dates, key=_date_key, reverse=True)


def _split_redactions(dates, today=None):
    """Return (current, future): newest date <= today, and dates later than today."""
    if not dates:
        return None, []
    today = today or datetime.date.today()
    tk = (today.year, today.month, today.day)
    past, future = [], []
    for d in dates:
        k = _date_key(d)[:3]
        (future if k > tk else past).append(d)
    return (past[0] if past else None), future


# ------------------------------------------------------------------ metadata (card1)

def _normalize_status(label: str) -> str:
    s = (label or "").strip().lower()
    if not s:
        return ""
    if s.startswith("не действ") or "not applicable" in s:
        return "not applicable"
    if "утратив" in s or "repealed" in s:
        return "repealed"
    if "действ" in s or "in force" in s:
        return "in force"
    return s


def _extract_act_number(header: str) -> str:
    h = header or ""
    m = re.search(r"№\s*([A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ0-9][A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ0-9'’ʻ-]*)", h)
    if m:
        return m.group(1).rstrip(".,")
    m = re.search(r"([A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ0-9]+-\d+)-(?:сон|son)", h, re.IGNORECASE)
    if m:
        return m.group(1)
    return ""


def _language_from_card(s: str) -> str:
    t = (s or "").lower()
    if "рус" in t or "russian" in t:
        return "ru"
    if "англ" in t or "english" in t:
        return "en"
    if "узбек" in t or "o'zbek" in t or "ўзбек" in t or "oʻzbek" in t:
        if "(л" in t or "lat" in t:
            return "oz"
        return "uz"
    return ""


def _parse_card1(soup) -> dict:
    """Parse the 'Основные реквизиты' iframe (/ru/actinfo/card1/<id>)."""
    pairs = {}
    for lbl in soup.select("td.lbl"):
        nxt = lbl.find_next_sibling("td")
        key = _clean_line(lbl.get_text(" ", strip=True))
        val = _clean_line(nxt.get_text(" ", strip=True)) if nxt else ""
        if key and key not in pairs:
            pairs[key] = val
    organ = {}
    tab = soup.select_one("#bodyTab")
    if tab:
        rows = tab.select("tr")
        if len(rows) >= 3:
            cells = [_clean_line(td.get_text(" ", strip=True)) for td in rows[-1].select("td, th")]
            if len(cells) >= 7:
                organ = {"body": cells[1], "position": cells[2], "signatory": cells[3],
                         "adoption_date": cells[4], "number": cells[5], "place": cells[6]}
    raw = {
        "name": pairs.get("Наименование акта", ""),
        "act_type": pairs.get("Вид акта", ""),
        "act_form": pairs.get("Форма акта", ""),
        "language_of_act": pairs.get("Язык акта", ""),
        "status_label": pairs.get("Статус акта", ""),
        "effective_date": pairs.get("Дата вступления в силу", ""),
        "termination_date": pairs.get("Дата прекращения действия", ""),
        "nature": pairs.get("Характер нормативности", ""),
        "official_source": pairs.get("Официальный источник", ""),
        "official_issue": pairs.get("№ издания официального источника", ""),
        "official_publication_date": pairs.get("Дата опубликования официального источника", ""),
        "adoption_date": organ.get("adoption_date", ""),
        "act_number_card": organ.get("number", ""),
        "adopting_body": organ.get("body", ""),
        "signatory": organ.get("signatory", ""),
        "signatory_position": organ.get("position", ""),
    }
    return {k: v for k, v in raw.items() if v}


# ------------------------------------------------------------------- document model

class Doc:
    def __init__(self, client: Client, ref: str, lang=None, ondate=None):
        self.client = client
        self.requested_lang = _norm_lang(lang)
        if self.requested_lang is not None and self.requested_lang not in LANG_CODES:
            raise SystemExit(f"Unknown language {lang!r}; use ru, uz (Cyrillic), oz (Latin) or en")
        self.warnings: list[str] = []
        doc_id, url_ondate = parse_ref(ref)
        self.ondate = _norm_ondate(ondate if ondate is not None else url_ondate)
        self.doc_id = doc_id
        self.url = f"{BASE}/ru/docs/{doc_id}"
        self.meta: dict = {"id": doc_id, "url": self.url}
        self.elements: list[dict] = []
        self.text: str = ""
        self.source = "html"
        self.scanned = False
        self.page_count = 0
        self.pdf_path: Path | None = None
        self.no_text = False
        self.article_count = 0
        self._topbar = ""
        self._load()

    # ---- fetching / parsing

    def _fetch(self, doc_id: str, ondate):
        url = f"{BASE}/ru/docs/{doc_id}"
        params = {"ONDATE": ondate} if ondate else None
        r = self.client.get(url, params=params, cache=True, timeout=TIMEOUT)
        if r.status_code == 404:
            full = url + (f"?ONDATE={quote(str(ondate))}" if ondate else "")
            raise RuntimeError(f"Document not found (404): {full}")
        ctype = r.headers.get("Content-Type", "")
        if "html" not in ctype and not r.content.lstrip().startswith(b"<"):
            # direct PDF response
            p = CACHE_DIR / (hashlib.sha1(("pdf:" + url).encode("utf-8")).hexdigest() + ".pdf")
            p.write_bytes(r.content)
            prune_cache()
            return {"id": doc_id, "url": url, "soup": None, "kind": "pdf", "pdf": p}
        html = r.content
        soup = BeautifulSoup(html, "lxml")
        body = soup.select_one("#divBody")
        html_text = html.decode("utf-8", "replace")
        pdf = re.findall(r'PDFObject\.embed\(\s*"([^"]+)"', html_text)
        if body is None and pdf:
            purl = pdf[0]
            if not purl.startswith("http"):
                purl = BASE + (purl if purl.startswith("/") else "/" + purl)
            return {"id": doc_id, "url": url, "soup": soup, "kind": "pdf_embed", "pdf_url": purl}
        if body is None:
            err = soup.select_one(".error, .notfound, title")
            msg = _clean_line(err.get_text(" ", strip=True))[:80] if err else "no #divBody"
            raise RuntimeError(f"Could not find document body at {url} ({msg})")
        return {"id": doc_id, "url": url, "soup": soup, "body": body, "kind": "html"}

    def _analyze(self, page: dict) -> dict:
        soup = page.get("soup")
        info = {
            "id": page["id"], "url": page["url"], "variants": {}, "active_lang": None,
            "is_stub": False, "stub_link": None, "header": "", "title": "",
            "effective_date": "", "redaction_dates": [], "topbar": "",
            "elements": [], "text": "",
        }
        if soup is None:
            return info
        # language switcher: Рус / Eng / Ўзб / O'zb
        for el in soup.select(".docContentHeader__item-link"):
            title = _clean_line(el.get("title") or "").lower().replace("’", "'").replace("‘", "'").replace("`", "'")
            code = SWITCHER_TITLES.get(title)
            if not code:
                continue
            m = re.search(r"/docs/([^'\"\)]+)", el.get("onclick") or "")
            if m:
                info["variants"][code] = m.group(1)
            if "active" in (el.get("class") or []):
                info["active_lang"] = code
        if info["active_lang"] and info["active_lang"] not in info["variants"]:
            info["variants"][info["active_lang"]] = info["id"]
        # header + effective date
        hdr_el = (soup.select_one(".docHeader__col__1 .docHeader__item-label")
                  or soup.select_one(".docHeader__item-label"))
        info["header"] = _clean_line(hdr_el.get_text(" ", strip=True)) if hdr_el else ""
        for item in soup.select(".docHeader__item"):
            lbl = item.select_one(".docHeader__item-label")
            val = item.select_one(".docHeader__item-value")
            if not lbl:
                continue
            l = _clean_line(lbl.get_text(" ", strip=True)).lower()
            v = _clean_line(val.get_text(" ", strip=True)) if val else ""
            if ("вступления в силу" in l or "kuchga kirish" in l) and v:
                info["effective_date"] = v
        top = soup.select_one("#lx_lact_num_top")
        info["topbar"] = _clean_line(top.get_text(" ", strip=True)) if top else ""
        # redaction history (dropdown with ?ONDATE links)
        dates = []
        for el in soup.select(".lx_date_link"):
            t = _clean_line(el.get_text(" ", strip=True))
            if not t or t.lower().startswith(("текущая", "joriy")):
                continue
            m = re.search(r"\d{2}\.\d{2}\.\d{4}(?:\s+\d{1,2})?", t)
            if m and m.group(0) not in dates:
                dates.append(m.group(0))
        info["redaction_dates"] = _sort_dates_desc(dates)

        if page["kind"] == "html":
            body = page["body"]
            # stub pages: metadata-only translations that point to the original text
            note = soup.select_one(".COMMENT_FOR_WARNING")
            note_txt = _clean_line(note.get_text(" ", strip=True)).lower() if note else ""
            is_stub = bool(note_txt and (
                "текст акта приводится на" in note_txt
                or "the text of the act is given" in note_txt
                or "text of the act is given" in note_txt))
            elements = []
            for e in body.select(".lx_elem"):
                classes = [c for c in e.get("class", []) if c != "lx_elem"]
                etype = classes[0] if classes else ""
                content = e.find("div", id=re.compile(r"^-?\d+$"))
                if content is None:
                    content = e
                txt = node_text(content)
                if txt:
                    elements.append({"type": etype, "id": content.get("id", ""), "text": txt})
            substantive = any(e["type"].startswith(("ACT_TEXT", "CLAUSE_DEFAULT", "TABLE"))
                              for e in elements)
            if is_stub or (note and not substantive):
                is_stub = True
            info["is_stub"] = is_stub
            if note:
                a = note.select_one("a[href*='/docs/']")
                if a:
                    m = re.search(r"/docs/(-?\d+)", a.get("href"))
                    if m:
                        info["stub_link"] = m.group(1)
            info["elements"] = elements
            info["text"] = _clean_text("\n".join(e["text"] for e in elements))
            tblock = body.select_one(".ACT_TITLE")
            tcontent = tblock.find("div", id=re.compile(r"^-?\d+$")) if tblock else None
            if tcontent is not None:
                info["title"] = node_text(tcontent)
            elif tblock:
                info["title"] = node_text(tblock)

        if not info["title"]:
            t = _clean_line(soup.title.get_text(" ", strip=True)) if soup.title else ""
            # "<act>-сон 23.12.2026. <title>" -> "<title>"
            t = re.sub(r"^\S+\s+\d{2}\.\d{2}\.\d{4}\.\s*", "", t)
            info["title"] = t or info["header"]
        return info

    def _cache_pdf(self, url: str, refresh: bool = False) -> Path:
        p = CACHE_DIR / (hashlib.sha1(("pdf:" + url).encode("utf-8")).hexdigest() + ".pdf")
        if refresh or not p.exists() or p.stat().st_size < 1024:
            tmp = p.with_suffix(".tmp")
            try:
                r = self.client.get(url, stream_to=tmp, timeout=(30, 900))
                if r.status_code == 404 or not tmp.exists() or tmp.stat().st_size < 1024:
                    raise RuntimeError(f"PDF not available at {url} (HTTP {r.status_code})")
                tmp.replace(p)
            finally:
                if tmp.exists():
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
            prune_cache()
        return p

    def _parse_pdf(self, path: Path):
        try:
            import pymupdf  # PyMuPDF
        except ImportError:
            try:
                import fitz as pymupdf
            except ImportError:
                raise RuntimeError("Document is PDF-only and PyMuPDF is not installed. Run: pip install pymupdf")
        d = pymupdf.open(str(path))
        self.page_count = d.page_count
        pages = [p.get_text("text") for p in d]
        raw = _clean_text("\n".join(pages))
        non_ws = len(re.sub(r"\s+", "", raw))
        self.scanned = d.page_count > 0 and non_ws / max(d.page_count, 1) < 120
        self.source = "pdf"
        self.pdf_path = path
        if self.scanned:
            self.text = ""
            self.elements = []
            return
        self.text = raw
        self.elements = [{"type": "PDF_LINE", "id": "", "text": l.strip()}
                         for l in raw.split("\n") if l.strip()]

    # ---- main loading pipeline: language variant -> stub fallback -> ONDATE -> apply

    def _load(self):
        # start from the current version of the requested document
        saved_ondate = self.ondate
        self.ondate = None
        page = self._fetch(self.doc_id, None)
        info = self._analyze(page)

        # 1) explicit language variant (documents have one ID per language)
        req = self.requested_lang
        if req:
            if req == info["active_lang"]:
                pass  # already the requested language
            elif req in info["variants"]:
                vid = info["variants"][req]
                if vid != info["id"]:
                    page = self._fetch(vid, None)
                    info = self._analyze(page)
            elif info["variants"]:
                avail = ", ".join(LANG_NAMES.get(c, c) for c in sorted(info["variants"]))
                shown = info["active_lang"] or next(iter(info["variants"]))
                self.warnings.append(
                    f"Document {info['id']} has no {LANG_NAMES.get(req, req)} text version "
                    f"(available: {avail}); showing {LANG_NAMES.get(shown, shown)}.")
            else:
                if page.get("kind") == "html":
                    self.warnings.append(
                        f"Could not determine the language versions of document {info['id']}; "
                        f"showing the document as given.")

        # 2) metadata-only stub pages: use the Russian variant or the linked original text
        if info.get("is_stub"):
            stub_id = info["id"]
            tried = {stub_id}
            candidates = []
            ru_id = info["variants"].get("ru")
            if ru_id and ru_id not in tried:
                candidates.append(ru_id)
            if info.get("stub_link") and info["stub_link"] not in tried and info["stub_link"] not in candidates:
                candidates.append(info["stub_link"])
            resolved = None
            for cid in candidates:
                try:
                    p2 = self._fetch(cid, None)
                    i2 = self._analyze(p2)
                except Exception as e:
                    self.warnings.append(f"Could not load fallback document {cid}: {e}")
                    continue
                tried.add(cid)
                if not i2.get("is_stub"):
                    resolved = (p2, i2)
                    break
            if resolved:
                page, info = resolved
                actname = LANG_NAMES.get(info.get("active_lang") or "", "available")
                what = f"{LANG_NAMES.get(req, req)} text" if req else "readable text"
                self.warnings.append(
                    f"Document {stub_id} has no {what} (metadata-only stub page); "
                    f"showing {actname} text of document {info['id']}.")
            else:
                self.no_text = True
                self.warnings.append(
                    f"Document {stub_id} is a metadata-only stub with no linked full text; "
                    f"no readable text available.")

        # 3) validate / refine ONDATE against the full redaction list of the current page
        base_rd = info.get("redaction_dates") or []
        if saved_ondate and not info.get("is_stub"):
            self.ondate = saved_ondate
            req_date = saved_ondate.split()[0]
            matches = [d for d in base_rd if d.split()[0] == req_date]
            if base_rd and not matches:
                avail = ", ".join(base_rd[:15]) + (" ..." if len(base_rd) > 15 else "")
                raise SystemExit(
                    f"No redaction of document {info['id']} exists for ONDATE {saved_ondate}. "
                    f"Available redactions (newest first): {avail}. Current version: {base_rd[0]}.")
            if matches and saved_ondate not in matches:
                if len(matches) == 1:
                    self.ondate = matches[0]  # e.g. 15.10.2026 -> 15.10.2026 01
                else:
                    avail = ", ".join(matches)
                    raise SystemExit(
                        f"Multiple redactions of document {info['id']} exist on {req_date}: {avail}. "
                        f"Pass one of these exact values to --ondate.")
            try:
                page = self._fetch(info["id"], self.ondate)
            except Exception as e:
                avail = (", ".join(base_rd[:15]) + (" ..." if len(base_rd) > 15 else "")) if base_rd else "none listed"
                raise SystemExit(
                    f"Could not load redaction ONDATE {self.ondate} of document {info['id']}: {e}. "
                    f"Available redactions: {avail}.")
            info = self._analyze(page)
            info["redaction_dates"] = base_rd  # historical page omits the selected redaction from its list
        elif saved_ondate:
            self.ondate = saved_ondate

        self._apply(info, page)
        self._load_requisites()

    def _apply(self, info: dict, page: dict):
        self.doc_id = info["id"]
        self.url = f"{BASE}/ru/docs/{self.doc_id}"
        if self.ondate:
            self.url += "?ONDATE=" + quote(self.ondate, safe=".")
        self.elements = info.get("elements") or []
        self.text = info.get("text") or ""
        self._topbar = info.get("topbar") or ""
        m = self.meta
        m.update({
            "title": info.get("title") or "",
            "header": info.get("header") or "",
            "effective_date": info.get("effective_date") or "",
            "id": self.doc_id,
            "url": self.url,
        })
        lang = info.get("active_lang")
        if lang:
            m["language"] = lang
        rd = info.get("redaction_dates") or []
        if rd:
            m["redaction_dates"] = rd
            cur_rd, future_rd = _split_redactions(rd)
            if cur_rd:
                m["current_redaction"] = cur_rd
            if future_rd:
                m["future_redactions"] = future_rd
        if self.ondate:
            m["ondate"] = self.ondate

        kind = page.get("kind")
        if kind == "pdf_embed":
            pdf_path = self._cache_pdf(page["pdf_url"], refresh=self.client.refresh)
            self._parse_pdf(pdf_path)
            m["source"] = "pdf"
            m["pages"] = self.page_count
            m["scanned"] = self.scanned
            m["pdf_url"] = page["pdf_url"]
            m["article_count"] = 0 if self.scanned else sum(1 for e in self.elements if article_heading(e))
        elif kind == "pdf":
            self._parse_pdf(page["pdf"])
            m["source"] = "pdf"
            m["pages"] = self.page_count
            m["scanned"] = self.scanned
            m["article_count"] = 0 if self.scanned else sum(1 for e in self.elements if article_heading(e))
        else:
            m["source"] = "html"
            self.article_count = sum(1 for e in self.elements if article_heading(e))
            m["article_count"] = self.article_count
            if not self.elements and not self.no_text:
                self.no_text = True
                self.warnings.append(f"Document {self.doc_id} has no readable text content on lex.uz.")
        if self.no_text or self.scanned:
            self.text = ""

    def _load_requisites(self):
        """Merge the legal requisites card (status, form, adoption date, official source...)."""
        try:
            r = self.client.get(f"{BASE}/ru/actinfo/card1/{self.doc_id}", cache=True, timeout=(20, 60))
            if r.status_code != 200 or not r.content.strip():
                return
            req = _parse_card1(BeautifulSoup(r.content, "lxml"))
        except Exception:
            return
        m = self.meta
        for k in ("act_type", "act_form", "language_of_act", "nature", "official_source",
                  "official_issue", "official_publication_date", "adopting_body",
                  "signatory", "termination_date", "adoption_date"):
            if req.get(k) and not m.get(k):
                m[k] = req[k]
        if req.get("status_label"):
            m.setdefault("status_label", req["status_label"])
            if not m.get("status"):
                m["status"] = _normalize_status(req["status_label"])
        if req.get("effective_date") and not m.get("effective_date"):
            m["effective_date"] = req["effective_date"]
        if not m.get("act_number"):
            m["act_number"] = _extract_act_number(m.get("header", "")) or req.get("act_number_card", "")
        if not m.get("language") and req.get("language_of_act"):
            m["language"] = _language_from_card(req["language_of_act"])
        if not m.get("status") and self._topbar:
            tb = self._topbar.lower()
            if "утратил силу" in tb:
                m["status"] = "repealed"
                m["status_label"] = _clean_line(re.split(r"\s+от\s+", self._topbar, maxsplit=1)[0])

    # ---- rendering scanned PDF pages (vision/OCR fallback)

    def render_pages(self, pages: str, out_dir: Path, zoom: float = 2.0) -> list[str]:
        if self.source != "pdf" or not self.pdf_path or not Path(self.pdf_path).exists():
            raise RuntimeError("--render-pages only applies to PDF documents (a cached PDF is required)")
        try:
            import pymupdf
        except ImportError:
            import fitz as pymupdf
        d = pymupdf.open(str(self.pdf_path))
        nums = _parse_page_spec(pages)
        out_dir.mkdir(parents=True, exist_ok=True)
        outs = []
        for n in nums:
            if 1 <= n <= d.page_count:
                pix = d[n - 1].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
                p = out_dir / f"{self.doc_id}-p{n:02d}.png"
                pix.save(str(p))
                outs.append(str(p))
            else:
                print(f"Warning: page {n} is out of range (document has {d.page_count} pages)",
                      file=sys.stderr)
        return outs


def _parse_page_spec(spec: str) -> list[int]:
    nums: list[int] = []
    for tok in re.split(r"[,\s]+", (spec or "").strip()):
        if not tok:
            continue
        m = re.fullmatch(r"(\d+)\s*[-–—]\s*(\d+)", tok)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a <= b <= a + 2000:
                nums.extend(range(a, b + 1))
                continue
        if tok.isdigit():
            nums.append(int(tok))
    return nums


def get_articles(doc) -> list[dict]:
    """Split doc.elements into article records: {num, heading, id, text}."""
    arts: list[dict] = []
    cur = None
    for el in doc.elements:
        m = article_heading(el)
        if m:
            if cur:
                arts.append(cur)
            cur = {
                "num": m[0],
                "heading": _clean_line(el["text"].split("\n")[0]),
                "id": el["id"],
                "parts": [el["text"]],
            }
            continue
        if cur is not None:
            if el["type"].startswith(_ARTICLE_STOP_PREFIXES):
                # chapter/part heading, signature block or annex: close the article
                arts.append(cur)
                cur = None
                continue
            cur["parts"].append(el["text"])
    if cur:
        arts.append(cur)
    for a in arts:
        a["text"] = _clean_text("\n".join(a.pop("parts")))
    return arts


def parse_article_spec(spec: str) -> list[str]:
    spec = (spec or "").strip().lower()
    spec = re.sub(r"^(статья|статьи|ст\.?|модда|моддаси|modda|moddasi|article|art\.?)\s*", "", spec)
    spec = re.sub(r"\s*[-–—]?\s*(?:модда|моддаси|modda|moddasi)\s*$", "", spec)
    spec = spec.replace("–", "-").replace("—", "-").replace(" ", "")
    out = []
    for part in re.split(r"[,;]+", spec):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d+(?:[.\-]\d+)?)-(\d+(?:[.\-]\d+)?)", part)
        if m and m.group(1).isdigit() and m.group(2).isdigit():
            a, b = int(m.group(1)), int(m.group(2))
            if a <= b <= a + 500:
                out.extend(str(x) for x in range(a, b + 1))
                continue
        out.append(canon_num(part))
    return out


# --------------------------------------------------------------------------- search

def parse_search_rows(soup, langp: str = "ru") -> list[dict]:
    rows = []
    for tr in soup.select("tr.dd-table__main-item"):
        a = tr.select_one("a.lx_link[href*='/docs/']") or tr.select_one("a.lx_link")
        if not a:
            continue
        href = a.get("href", "")
        m = re.search(r"/docs/(-?\d+)", href)
        if not m:
            continue
        did = m.group(1)
        status_i = tr.select_one(".lx_act_state i[class*=status_code_]")
        status_cls = ""
        if status_i:
            mm = re.search(r"status_code_(\w)", " ".join(status_i.get("class", [])))
            status_cls = mm.group(1).lower() if mm else ""
        badge = tr.select_one(".badge")
        rows.append({
            "rank": (tr.select_one(".dd-table__main-item_number").get_text(strip=True)
                     if tr.select_one(".dd-table__main-item_number") else ""),
            "id": did,
            "url": f"{BASE}/{langp}/docs/{did}",
            "title": _clean_line(a.get_text(" ", strip=True)),
            "details": _clean_line(badge.get_text(" ", strip=True)) if badge else "",
            "status": STATUS_MAP.get(status_cls, status_cls or ""),
        })
    return rows


def parse_total(soup):
    t = soup.get_text(" ", strip=True)
    m = re.search(r"найдено\s+([\d\s\u00a0]+?)\s*документ", t)
    if not m:
        m = re.search(r"([\d\s\u00a0]+?)\s*hujjat\s+topildi", t)
    if not m:
        return 0 if not soup.select("tr.dd-table__main-item") else None
    return int(re.sub(r"\D", "", m.group(1)) or 0)


def _postback_target(soup, link_selector: str):
    a = soup.select_one(link_selector)
    if not a:
        return None
    href = a.get("href", "")
    if "__doPostBack" not in href:
        return None
    href = href.replace("&#39;", "'").replace("&amp;", "&")
    m = re.search(r"__doPostBack\('([^']*)','([^']*)'\)", href)
    return (m.group(1), m.group(2)) if m else None


def _postback_form(soup, target, arg="") -> dict:
    data = {}
    for i in soup.select("input[name]"):
        n = i.get("name")
        if not n:
            continue
        if i.get("type") in ("checkbox", "radio") and not i.has_attr("checked"):
            continue
        data[n] = i.get("value", "")
    data["__EVENTTARGET"] = target or ""
    data["__EVENTARGUMENT"] = arg or ""
    return data


def _next_search_page(client: Client, soup, cur_url: str):
    tgt = _postback_target(soup, "a#ucFoundActsControl_LinkButton1")
    if not tgt:
        return None
    data = _postback_form(soup, *tgt)
    rr = client.post(cur_url, data, referer=cur_url)
    return BeautifulSoup(rr.content, "lxml")


def _norm_token(s: str) -> str:
    s = (s or "").upper()
    for ch in ("ʻ", "ʼ", "’", "‘", "`"):
        s = s.replace(ch, "'")
    return s


def _split_actnum(s: str):
    s = re.sub(r"^[№#]\s*", "", (s or "").strip())
    m = re.match(r"^([A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ'’ʻʼ`]+)\s*[-–—.\s]*\s*(\d[\d\s/-]*)$", s)
    if m:
        return _norm_token(m.group(1)), re.sub(r"\D", "", m.group(2))
    digits = re.sub(r"\D", "", s)
    return None, digits or s


def _make_actnum_filter(actnum):
    """If the user gave a prefixed act number (e.g. ЗРУ-798), filter site rows by that prefix."""
    if not actnum:
        return None
    prefix, digits = _split_actnum(actnum)
    if not digits:
        return None
    if not prefix or not re.search(r"[A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ]", prefix):
        return None
    variants = {prefix} | {_norm_token(x) for x in PREFIX_ALIASES.get(prefix, [])}
    pats = [re.compile(r"(?<![A-Z0-9А-ЯЁЎҚҒҲ])" + re.escape(v) + r"[\s\-–—]*"
                       + re.escape(digits) + r"(?![0-9])") for v in variants]

    def match(details: str) -> bool:
        d = _norm_token(details)
        return any(p.search(d) for p in pats)

    return {"prefix": prefix, "digits": digits, "match": match}


def _resolve_form(value: str):
    v = (value or "").strip()
    if not v:
        return None
    if re.fullmatch(r"\d+", v):
        return v
    key = v.lower()
    if key in FORM_IDS:
        return FORM_IDS[key]
    raise SystemExit(
        f"Unknown --type {value!r}. Use an English or Russian form name "
        f"({', '.join(sorted(k for k in FORM_IDS if k.isascii())[:12])}, ...) or a numeric form_id.")


def cmd_search(args):
    # All languages are searched by default: laws that exist in only one language must stay findable.
    lang = "" if (args.lang or "").strip().lower() in ("any", "all", "") else _norm_lang(args.lang)
    if lang and lang not in LANG_CODES:
        raise SystemExit(f"Unknown language {args.lang!r}; use ru, uz, oz, en or 'any'")
    scope = (args.scope or "nat").strip().lower()
    if scope not in SCOPES:
        raise SystemExit(f"Unknown --scope {args.scope!r}; use one of: {', '.join(sorted(set(SCOPES)))}")
    path_scope = SCOPES[scope]

    params = {}
    if args.query:
        params["query"] = args.query
    if args.title:
        params["searchtitle"] = args.title
    if args.actnum:
        params["actnum"] = re.sub(r"\D", "", args.actnum) or args.actnum
    if args.type:
        params["form_id"] = _resolve_form(args.type)
    if args.status:
        sv = STATUS_FILTER.get(args.status.strip().lower())
        if not sv:
            raise SystemExit(f"Unknown --status {args.status!r}; use in-force, repealed or not-applicable")
        params["status"] = sv
    if args.nature:
        nv = NATURE_FILTER.get(args.nature.strip().lower())
        if not nv:
            raise SystemExit(f"Unknown --nature {args.nature!r}; use normative, operative or amendments")
        params["nature"] = nv
    if args.from_date:
        params["from"] = args.from_date
    if args.to_date:
        params["to"] = args.to_date
    if args.effective_from:
        params["from_eff"] = args.effective_from
    if args.effective_to:
        params["to_eff"] = args.effective_to
    if args.terminated_from:
        params["from_obs"] = args.terminated_from
    if args.terminated_to:
        params["to_obs"] = args.terminated_to
    if lang:
        params["lang"] = str(LANG_CODES[lang])
    if args.exact:
        if args.query:
            params["exact"] = "1"
        if args.title:
            params["exact2"] = "1"

    has_criteria = any([args.query, args.title, args.actnum, args.from_date, args.to_date,
                        args.effective_from, args.effective_to, args.terminated_from, args.terminated_to])
    if not has_criteria:
        raise SystemExit("search needs at least one of: query, --title, --actnum, or a date filter")

    client = Client(refresh=args.refresh)
    url = f"{BASE}/ru/search/{path_scope}"
    r = client.get(url, params=params, cache=False)
    if r.status_code == 404:
        raise SystemExit(f"Search page not found (404): {url}")
    soup = BeautifulSoup(r.content, "lxml")
    total = parse_total(soup)
    cur_url = r.url

    # skip forward to the requested page
    page_no = 1
    want_page = args.page or 1
    while page_no < want_page:
        nxt = _next_search_page(client, soup, cur_url)
        if nxt is None:
            raise SystemExit(f"Requested page {want_page} is beyond the last available page ({page_no}).")
        soup = nxt
        page_no += 1

    act_filter = _make_actnum_filter(args.actnum)
    limit = args.limit
    want_pages = args.pages or (None if act_filter else 1)
    cap_pages = want_pages if want_pages else 10
    results_all, seen = [], set()
    fetched = 0
    truncated = False
    while True:
        for row in parse_search_rows(soup, "ru"):
            if row["id"] in seen:
                continue
            if act_filter and not act_filter["match"](row["details"]):
                continue
            seen.add(row["id"])
            results_all.append(row)

        # stop conditions
        if want_pages is not None:
            if fetched + 1 >= want_pages:
                break
        else:
            if limit and len(results_all) >= limit:
                break
            if fetched + 1 >= cap_pages:
                truncated = True
                break
        nxt = _next_search_page(client, soup, cur_url)
        if nxt is None:
            break
        soup = nxt
        fetched += 1

    results = results_all[:limit] if limit else results_all

    out = {
        "query": args.query or args.title or args.actnum,
        "scope": scope,
        "lang": lang or "any",
        "total": total,
        "page": want_page,
        "results": results,
    }
    if act_filter:
        out["matched"] = len(results_all)
        out["truncated"] = truncated
        out["actnum_filter"] = {"prefix": act_filter["prefix"], "digits": act_filter["digits"]}

    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        if act_filter:
            head = (f"Found {len(results_all)} match(es) for {args.actnum!r} among "
                    f"{total if total is not None else '?'} document(s) returned for number "
                    f"{act_filter['digits']}")
            if truncated:
                head += f" (stopped after {cap_pages} pages; more results may exist)"
        else:
            head = f"Found {total if total is not None else '?'} documents"
            if total is not None and args.pages and args.pages > 1:
                head += f" (showing up to {args.pages} pages)"
        print(head)
        for i, x in enumerate(results, 1):
            print(f"\n{i}. [{x['id']}] {x['title']}")
            bits = [b for b in (x["details"], x["status"]) if b]
            if bits:
                print("   " + " | ".join(bits))
            print("   " + x["url"])
        if not results:
            print("No results. Try fewer words, --title instead of full-text, or --scope all.")


# --------------------------------------------------------------------------- docs

META_PRINT = [
    ("url", "Url"), ("title", "Title"), ("header", "Header"),
    ("status", "Status"), ("language", "Language"),
    ("effective_date", "Effective Date"),
    ("current_redaction", "Current Redaction"), ("ondate", "Showing Redaction"),
]
META_EXTRA = [
    ("act_type", "Act Type"), ("act_form", "Act Form"), ("adopting_body", "Adopting Body"),
    ("adoption_date", "Adoption Date"), ("act_number", "Act Number"),
    ("termination_date", "Termination Date"), ("language_of_act", "Language of Act"),
    ("official_source", "Official Source"), ("official_issue", "Official Issue"),
    ("official_publication_date", "Published"), ("nature", "Nature"),
    ("pdf_url", "PDF Url"),
]


def _meta_lines(meta: dict, all_fields: bool = False) -> list[str]:
    lines = []

    def add(key, label, fmt=None):
        v = meta.get(key)
        if v in (None, "", [], {}):
            return
        if fmt:
            v = fmt(v)
        lines.append(f"{label}: {v}")

    def status_fmt(st):
        raw = meta.get("status_label") or ""
        return f"{st} ({raw})" if raw and raw.lower() != str(st).lower() else st

    def lang_fmt(v):
        return f"{v} ({LANG_NAMES[v]})" if v in LANG_NAMES else v

    add("url", "Url")
    add("title", "Title")
    add("header", "Header")
    add("status", "Status", status_fmt)
    add("language", "Language", lang_fmt)
    add("effective_date", "Effective Date")
    fr = meta.get("future_redactions")

    def rd_fmt(v):
        if fr and not all_fields:
            return f"{v} (newer scheduled: {', '.join(fr)})"
        return v

    add("current_redaction", "Current Redaction", rd_fmt)
    add("ondate", "Showing Redaction")
    if meta.get("source") == "pdf":
        lines.append(f"Source: PDF ({meta.get('pages', '?')} pages)"
                     + (" [scanned/image-only]" if meta.get("scanned") else ""))
    if meta.get("article_count") is not None and not (meta.get("source") == "pdf" and meta.get("scanned")):
        lines.append(f"Articles: {meta['article_count']}")
    if all_fields:
        for key, label in META_EXTRA:
            add(key, label)
        rd = meta.get("redaction_dates")
        if rd:
            lines.append("Redaction History: " + ", ".join(rd[:12]) + (" ..." if len(rd) > 12 else ""))
        fr = meta.get("future_redactions")
        if fr:
            lines.append("Future Redactions (not yet in force): " + ", ".join(fr))
        if meta.get("signatory"):
            sg = meta.get("signatory", "")
            if meta.get("signatory_position"):
                sg = f"{meta['signatory_position']} {sg}"
            lines.append(f"Signed: {sg}")
    return lines


def _emit(args, doc: Doc, text: str):
    payload = dict(doc.meta)
    if doc.warnings:
        payload["warnings"] = list(doc.warnings)
    if args.json:
        if not getattr(args, "meta", False):
            payload["text"] = text
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for line in _meta_lines(payload, all_fields=getattr(args, "meta", False)):
            print(line)
        if not getattr(args, "meta", False) and text:
            print("\n" + text)


def _print_warnings(doc: Doc):
    for w in doc.warnings:
        print(f"[lex.uz] NOTE: {w}", file=sys.stderr)


def cmd_get(args):
    client = Client(refresh=args.refresh)
    doc = Doc(client, args.ref, lang=args.lang, ondate=args.ondate)
    _print_warnings(doc)

    if doc.scanned:
        msg = (f"[lex.uz] Document {doc.doc_id} is a scanned/image-only PDF ({doc.page_count} pages), "
               f"so no machine-readable text is available.")
        if args.render_pages:
            try:
                files = doc.render_pages(args.render_pages, Path(args.render_dir), zoom=args.zoom)
                msg += " Rendered pages for visual reading:\n" + "\n".join(files)
            except Exception as e:
                msg += f" (rendering failed: {e})"
        elif not args.json:
            msg += " Re-run with --render-pages 1-3 --render-dir DIR to get PNGs readable with vision."
        if args.out:
            msg += " (--out was not written because there is no text)"
        print(msg, file=sys.stderr)
        _emit(args, doc, "")
        sys.exit(3)

    if doc.no_text:
        msg = (f"[lex.uz] Document {doc.doc_id} contains no readable text "
               f"(metadata-only page and no linked full text was found).")
        if args.out:
            msg += " (--out was not written)"
        print(msg, file=sys.stderr)
        _emit(args, doc, "")
        sys.exit(3)

    if args.out:
        Path(args.out).write_text(doc.text, encoding="utf-8")
    if args.render_pages:
        files = doc.render_pages(args.render_pages, Path(args.render_dir), zoom=args.zoom)
        print("\n".join(files))
    _emit(args, doc, doc.text)


def cmd_article(args):
    client = Client(refresh=args.refresh)
    doc = Doc(client, args.ref, lang=args.lang, ondate=args.ondate)
    _print_warnings(doc)
    if doc.scanned:
        msg = (f"[lex.uz] Document {doc.doc_id} is a scanned/image-only PDF ({doc.page_count} pages); "
               f"article text cannot be extracted automatically.")
        if args.render_pages:
            try:
                files = doc.render_pages(args.render_pages, Path(args.render_dir), zoom=args.zoom)
                msg += " Rendered pages: " + ", ".join(files)
            except Exception as e:
                msg += f" (rendering failed: {e})"
        print(msg, file=sys.stderr)
        sys.exit(3)
    if doc.no_text:
        print(f"[lex.uz] Document {doc.doc_id} contains no readable text; cannot extract articles.",
              file=sys.stderr)
        sys.exit(3)
    arts = get_articles(doc)
    if not arts:
        raise SystemExit("No numbered articles found in this document (it may be a resolution/decree "
                         "with numbered clauses). Use 'get' for the full text.")

    wanted: list[str] = []
    for spec in args.articles:
        if not re.search(r"\d", spec):
            kw = spec.strip().lower()
            for a in arts:
                if kw in a["heading"].lower() or kw in a["text"].lower():
                    wanted.append(a["num"])
            continue
        found_any = False
        for tok in parse_article_spec(spec):
            if tok.isdigit() or re.fullmatch(r"\d+-\d+", tok):
                wanted.append(tok)
                found_any = True
        if not found_any:
            kw = spec.lower().strip()
            for a in arts:
                if kw in a["heading"].lower() or kw in a["text"].lower():
                    wanted.append(a["num"])
    if not wanted:
        raise SystemExit("No article numbers understood. Examples: 5 | 5-1 | 5¹ | 10-12 | 5,7 | 5 7 9")

    by_num = {a["num"]: a for a in arts}
    selected, missing = [], []
    for w in dict.fromkeys(wanted):
        if w in by_num:
            selected.append(by_num[w])
        else:
            w2 = str(int(w)) if w.isdigit() else w
            if w2 in by_num:
                selected.append(by_num[w2])
            else:
                missing.append(w)
    if not selected and missing:
        maxn = max((int(a["num"].split("-")[0]) for a in arts if a["num"].split("-")[0].isdigit()), default=0)
        raise SystemExit(f"Article(s) not found: {', '.join(missing)}. This document has {len(arts)} articles "
                         f"(max {maxn}). Use 'toc' to list article numbers/headings.")
    if missing:
        print(f"Warning: not found: {', '.join(missing)}", file=sys.stderr)

    if args.json:
        payload = {
            "id": doc.doc_id,
            "url": doc.url,
            "title": doc.meta.get("title", ""),
            "status": doc.meta.get("status"),
            "language": doc.meta.get("language"),
            "articles": [{"num": a["num"], "heading": a["heading"], "id": a["id"], "text": a["text"]}
                         for a in selected],
            "missing": missing,
        }
        if doc.ondate:
            payload["ondate"] = doc.ondate
        if doc.warnings:
            payload["warnings"] = list(doc.warnings)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{doc.meta.get('title', '')}\n{doc.url}")
        if doc.meta.get("status"):
            raw = doc.meta.get("status_label") or ""
            print(f"Status: {doc.meta['status']}" + (f" ({raw})" if raw and raw.lower() != doc.meta["status"] else ""))
        print()
        for a in selected:
            print("=" * 72)
            print(a["text"])
            print()


def cmd_toc(args):
    client = Client(refresh=args.refresh)
    doc = Doc(client, args.ref, lang=args.lang, ondate=args.ondate)
    _print_warnings(doc)
    if doc.scanned:
        print(f"[lex.uz] Document {doc.doc_id} is a scanned/image-only PDF; no table of contents available.",
              file=sys.stderr)
        sys.exit(3)
    if doc.no_text:
        print(f"[lex.uz] Document {doc.doc_id} contains no readable text; no table of contents available.",
              file=sys.stderr)
        sys.exit(3)
    arts = get_articles(doc)
    if args.json:
        print(json.dumps([{"num": a["num"], "heading": a["heading"], "id": a["id"]} for a in arts],
                         ensure_ascii=False, indent=2))
        return
    print(f"{doc.meta.get('title', '')}\n{doc.url}")
    if doc.meta.get("status"):
        raw = doc.meta.get("status_label") or ""
        print(f"Status: {doc.meta['status']}" + (f" ({raw})" if raw and raw.lower() != doc.meta["status"] else ""))
    print()
    for el in doc.elements:
        if el["type"].startswith("TEXT_HEADER"):
            first = el["text"].split("\n")[0]
            if len(first) > 120:
                first = first[:117] + "..."
            print(first)
    print("\n" + "-" * 72)
    for a in arts:
        print(f"[{a['num']}] {a['heading']}")
    print(f"\n({len(arts)} articles)")


# --------------------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(prog="lexuz.py", description="Search and read Uzbek legislation on lex.uz")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add_common(p, lang_default=None):
        p.add_argument("--lang", default=lang_default,
                       help="document text language: ru, uz (Cyrillic), oz (Latin), en. "
                            "Default: the language of the given document ID (for search: all languages are "
                            "searched; pass --lang to restrict results to one language)")
        p.add_argument("--refresh", action="store_true", help="ignore the cache and re-download")
        p.add_argument("--json", action="store_true", help="machine-readable JSON output")

    def add_ondate(p):
        p.add_argument("--ondate", metavar="DD.MM.YYYY",
                       help="pin a historical redaction (from the document's redaction history); "
                            "accepts DD.MM.YYYY, optionally with a time suffix like '15.10.2026 01'")

    p = sub.add_parser("search", help="search lex.uz")
    p.add_argument("query", nargs="?", help="words or phrase to find in document text")
    p.add_argument("--title", help="match words in the document title instead of full text")
    p.add_argument("--actnum", help="act number, e.g. ЗРУ-798, ПП-397 (a supplied prefix filters the results)")
    p.add_argument("--type", help="act form name (code, law, decree, resolution, ...) or numeric form_id")
    p.add_argument("--status", help="in-force, repealed or not-applicable")
    p.add_argument("--nature", help="normative, operative or amendments (amendments/additional changes)")
    p.add_argument("--from-date", help="adoption date from (DD.MM.YYYY)")
    p.add_argument("--to-date", help="adoption date to (DD.MM.YYYY)")
    p.add_argument("--effective-from", help="date of entry into force from (DD.MM.YYYY)")
    p.add_argument("--effective-to", help="date of entry into force to (DD.MM.YYYY)")
    p.add_argument("--terminated-from", help="date the act ceased to be in force from (DD.MM.YYYY)")
    p.add_argument("--terminated-to", help="date the act ceased to be in force to (DD.MM.YYYY)")
    p.add_argument("--scope", default="nat",
                   help="search section: nat (national, default), all/oliy (all acts), loc (local), "
                        "int (international), tech (technical), court (court practice)")
    p.add_argument("--page", type=int, default=1, help="page number to start from (default 1)")
    p.add_argument("--pages", type=int, default=None,
                   help="number of result pages to fetch (20 results per page; default 1, or auto with an act-number prefix)")
    p.add_argument("--limit", type=int, help="max results to print")
    p.add_argument("--exact", action="store_true", help="exact phrase match for the query/title")
    add_common(p, lang_default="any")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("get", help="fetch a document by URL or ID and print metadata + clean text")
    p.add_argument("ref", help="lex.uz URL or numeric document ID (e.g. 6257291)")
    p.add_argument("--meta", action="store_true", help="print metadata/requisites only, not the full text")
    p.add_argument("--out", help="save the document text to this file")
    p.add_argument("--render-pages", help="PDF only: render these pages to PNG, e.g. 1-3 or 1,4")
    p.add_argument("--render-dir", default="lexuz-pages", help="directory for rendered PNGs")
    p.add_argument("--zoom", type=float, default=2.0, help="render zoom factor (default 2)")
    add_ondate(p)
    add_common(p)
    p.set_defaults(func=cmd_get)

    p = sub.add_parser("article", help="extract clean text of specific article(s)")
    p.add_argument("ref", help="lex.uz URL or numeric document ID")
    p.add_argument("articles", nargs="+",
                   help="article number(s): 5 | 5-1 | 5¹ | 10-12 | 5,7,9 (or a heading/text keyword)")
    p.add_argument("--render-pages", help="PDF only: render these pages to PNG for scanned documents")
    p.add_argument("--render-dir", default="lexuz-pages")
    p.add_argument("--zoom", type=float, default=2.0)
    add_ondate(p)
    add_common(p)
    p.set_defaults(func=cmd_article)

    p = sub.add_parser("toc", help="list parts/chapters and article headings of a document")
    p.add_argument("ref", help="lex.uz URL or numeric document ID")
    add_ondate(p)
    add_common(p)
    p.set_defaults(func=cmd_toc)

    args = ap.parse_args(argv)
    try:
        args.func(args)
    except SystemExit:
        raise
    except BrokenPipeError:
        sys.exit(0)
    except OSError as e:
        if getattr(e, "errno", None) in (22, 32):  # closed pipe (e.g. piped to head)
            sys.exit(0)
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()

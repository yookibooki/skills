---
name: lex-uz
description: "Searching and reading Uzbek legislation on lex.uz"
disable-model-invocation: true
---

# lex.uz

Always use `scripts/lexuz.py` for lex.uz. Do **not** browse or hand-scrape the site: the HTML is large and its navigation is ASP.NET postback-based.

Run from this skill directory (or adjust the path):

```bash
python scripts/lexuz.py <command> ...
```

Requires Python 3.9+ with `requests`, `beautifulsoup4`, `lxml`, `pymupdf` (`pip install requests beautifulsoup4 lxml pymupdf`). Responses are cached under `~/.cache/lexuz` (24 h; override with `LEXUZ_CACHE_DIR`, `LEXUZ_CACHE_TTL`, `LEXUZ_CACHE_MAX_MB`); `--refresh` ignores the cache.

## Language model on lex.uz (important)

A document's language versions are **separate document IDs** linked from the page's language switcher (Рус / Eng / Ўзб / O'zb); they are not selected by the URL path. Some variants are metadata-only stubs (e.g. an untranslated Russian/English page) that link to the original text.

- `get`/`article`/`toc`: `--lang ru|uz|oz|en` loads that text version by following the switcher. **Default: keep the language of the document ID you passed** (so an Uzbek ID returns Uzbek). If the requested version is missing or a stub, the tool falls back (Russian text or the linked original), prints a `[lex.uz] NOTE:` on stderr and records it under `warnings` in JSON. Always check which document ID/language was actually returned (`Url`, `Language`).
- `search`: **all languages are searched by default**, so laws that exist only in one language remain findable. `--lang ru|uz|oz|en` optionally restricts results to one act language (`uz` = Uzbek Cyrillic, `oz` = Uzbek Latin); the UI is always Russian. Results may list several language versions of the same act (they are separate document IDs); the same act may also appear as a readable original plus a metadata-only stub in another language.

## Commands

### search — find documents

```bash
python scripts/lexuz.py search "срок исковой давности" --type code
python scripts/lexuz.py search --title "Трудовой кодекс" --type code --exact
python scripts/lexuz.py search --actnum "ЗРУ-798" --type law
python scripts/lexuz.py search --actnum "ПФ-274" --lang oz
python scripts/lexuz.py search --title "Трудовой кодекс" --nature amendments --from-date 01.01.2026
python scripts/lexuz.py search "налог" --pages 2 --limit 30 --json
```

- `--title` matches title words; positional `query` is full-text; `--actnum` searches the numeric part and, if you include a prefix (e.g. `ЗРУ-798`, `ПП-397`, `ПФ-274`), filters results to that prefix (cross-language aliases such as ЗРУ↔ЎРҚ↔O'RQ are understood). With a prefix and no `--pages`, up to 10 pages are scanned automatically (`truncated` in JSON tells you if the cap was hit; pass `--pages N` to scan more).
- `--type`: English or Russian form name — `constitution`, `code`, `law`, `decree` (указ), `resolution` (постановление), `ordinance` (распоряжение), `order` (приказ), `regulation` (положение), `rules` (правила), `charter` (устав), `instruction`, `decision`, `program`, `convention`, `agreement`, `treaty`, ... — or a numeric form_id.
- `--status`: `in-force`, `repealed`, `not-applicable`. `--nature`: `normative`, `operative`, `amendments` (amending laws).
- Dates (`DD.MM.YYYY`): `--from-date`/`--to-date` = adoption date; `--effective-from`/`--effective-to` = entry into force; `--terminated-from`/`--terminated-to` = date the act ceased to be in force.
- `--scope`: `nat` (national, default), `all`/`oliy` (all acts), `loc` (local), `int` (international), `tech` (technical), `court` (court practice).
- `--exact` = exact phrase for query or title. 20 results per page; `--page N` starts at page N, `--pages N` fetches N pages; asking for a page beyond the last one is an error. `--limit N` caps printed results.
- Output includes `id`, `title`, `details` (act type, adoption date, act number), normalized `status`, `url`. JSON adds `lang` (`any` when unfiltered), `total`, and for prefix filters `matched`, `truncated`, `actnum_filter`. Language versions of the same act are distinct results; pass `--lang` to narrow them, or fetch any of them with `get` (it will find readable text).

### get — fetch a document by ID or URL

```bash
python scripts/lexuz.py get 6257291
python scripts/lexuz.py get "https://lex.uz/ru/docs/-6257288"
python scripts/lexuz.py get 6257291 --lang uz          # switch to the Uzbek Cyrillic version
python scripts/lexuz.py get 6257291 --meta             # metadata + legal requisites only
python scripts/lexuz.py get 6257291 --ondate 01.01.2026   # pin a historical redaction
python scripts/lexuz.py get 6257291 --out labor-code.txt
python scripts/lexuz.py get 6257291 --meta --json
```

Prints: `Url`, `Title`, `Header`, `Status` (in force / repealed / not applicable + original label), `Language`, `Effective Date`, `Current Redaction` (with scheduled future redactions noted), `Articles`, then clean full text (including annexes; tables are rendered one row per line with ` | ` between cells).

`--meta` additionally prints the legal requisites merged from the document's requisites card: act type/form, adopting body, adoption date, act number, language of act, termination date, official source/issue/publication date, normativity, redaction history and signatory. These fields are always present in `--json` (JSON keys: `id`, `url`, `title`, `header`, `status`, `status_label`, `effective_date`, `language`, `language_of_act`, `act_type`, `act_form`, `adopting_body`, `adoption_date`, `act_number`, `current_redaction`, `future_redactions`, `redaction_dates`, `ondate`, `official_source`, `official_issue`, `official_publication_date`, `nature`, `source`, `pages`, `scanned`, `article_count`, `warnings`, and `text` unless `--meta`).

- **Redactions**: `current_redaction` is the newest redaction dated on or before today (this is what the un-pinned page shows); `future_redactions` lists adopted versions that enter into force later; `redaction_dates` is the full history (newest first). `--ondate DD.MM.YYYY` (or `YYYY-MM-DD`) pins a listed redaction; the tool validates against the history, auto-completes a unique date that needs a time suffix (e.g. `15.10.2026` → `15.10.2026 01`), and errors with the available list if the date does not exist. `?ONDATE=...` in a pasted URL is honoured.
- A metadata-only stub page (e.g. untranslated Russian page) is detected and the linked original or Russian variant is loaded instead, with a NOTE/warning.
- `--out FILE` writes only the text (never metadata). It is not written when there is no readable text.
- **Scanned/image-only PDFs**: metadata, title, status and requisites are still printed, the notice is sent to stderr, JSON has `source: "pdf"`, `scanned: true`, `text: ""`, and the command **exits with code 3** (same for `article`). Use `get ID --render-pages 1-3 --render-dir pages` to render pages as PNGs for vision/OCR, or agent-browser.

### article — extract specific articles

```bash
python scripts/lexuz.py article 6257291 8-1
python scripts/lexuz.py article 6257291 8¹          # superscript form is understood
python scripts/lexuz.py article 6257291 10-12
python scripts/lexuz.py article 6257291 5,7,9 --json
python scripts/lexuz.py article 6257291 "сексуального домогательства"
python scripts/lexuz.py article -6257288 8-1        # Uzbek Latin: "8¹-modda. ..."
python scripts/lexuz.py article 6257288 8-1 --lang uz   # Uzbek Cyrillic: "8¹-модда. ..."
python scripts/lexuz.py article 6257291 8-1 --ondate 01.01.2026   # article did not exist then -> clear error
```

Supports all lex.uz heading styles: `Статья 8¹.`, `Статья 8-1.`, `1-модда.`, `1-modda.`, `Модда 5.`, `Modda 5.`, `Article 3.`, `Art. 3.`. Accepts `5`, `5-1`, `5¹`, `8-1-modda`, ranges `10-12`, lists `5,7,9`, multiple arguments, or a heading/text keyword. Returns clean heading + body only (signature blocks, chapter headings, annexes and per-element toolbars are excluded; superscripts in body text are preserved faithfully). Missing articles produce a `Warning:` if some were found, or an error listing the article count and maximum number. JSON: `id`, `url`, `title`, `status`, `language`, `articles` (`num`, `heading`, `id`, `text`), `missing`, `warnings` (plus `ondate` if pinned). The per-article `id` can be appended as `#<id>` to the document URL for a direct citation link.

### toc — outline

```bash
python scripts/lexuz.py toc 6257291
python scripts/lexuz.py toc -6257288 --json
python scripts/lexuz.py toc 6257288 --lang uz
```

Lists parts, sections, chapters then all articles with their numbers and headings, in any supported language. `--json` returns `[{"num", "heading", "id"}]`. Works on pinned redactions (`--ondate`).

## Notes and pitfalls

- **Verify before relying on legal advice**: check `Status` (a repealed code like the old Labour Code 145261 shows `repealed`), the current redaction date, and `future_redactions`. The requisites card is the authoritative source of status/adoption date/official publication.
- Documents without numbered articles (resolutions, decrees, some laws) yield no articles: `article` exits 1 with guidance to use `get`.
- Language variants can differ in completeness (e.g. the Uzbek text may be more current than the Russian translation, and may have its own redaction dates). A `[lex.uz] NOTE:` or `warnings` entry tells you when a fallback or substitution happened.
- `--actnum` on the site matches only the numeric part; the tool's prefix filter narrows results afterwards, so `total` (site count for the number) can exceed `matched`.
- If a page seems missing/stale, try `--refresh`. For huge codes the first fetch downloads several MB of HTML (cached for 24 h).
- Exit codes: 0 success; 1 error (bad arguments, not found, page out of range, article missing, nonexistent redaction); 3 no machine-readable text (scanned PDF or unresolved stub).

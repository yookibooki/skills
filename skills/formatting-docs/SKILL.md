---
name: formatting-docs
description: "Formatting of formal Uzbek legal and office documents into PDF or DOCX."
disable-model-invocation: true
---

# Formal Document Formatting (Uzbekistan)

## Hard rules

- Write to a new file; never overwrite or modify the source.
- Change layout only: no rewording, no altering names, numbers, dates.
- Preserve the source orthography (legacy oʻ/gʻ/sh/ch vs reformed ö/ğ/ş/ç); convert only on explicit request.
- Never sign on someone's behalf: signature lines stay blank; the printed name is identification, not a signature.
- Missing data (ID, passport, date, amount): insert `______` and tell the user; never invent.

## Workflow

1. Classify: fill-in (claim/application/complaint), letter, or agreement; ask if unclear.
2. Detect source orthography; keep it.
3. Extract structure: recipient block, parties, title, body, demands, attachments, signatures.
4. Typeset per defaults and the matching template below.
5. Verify visually; fix and re-render until all checks pass.
6. Deliver new file; source untouched.

## Defaults

A4; margins left 3 / right 1.5 / top 2 / bottom 2 cm; Times New Roman 12 pt; line height 18 pt (`leading=18`; docx exact 18 pt); justified; first-line indent 1.25 cm. DOCX: use the docx skill with these defaults.

```python
from reportlab.lib.units import cm
from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

for name, file in [("TNR", "times.ttf"), ("TNR-Bold", "timesbd.ttf"),
                   ("TNR-Italic", "timesi.ttf"), ("TNR-BoldItalic", "timesbi.ttf")]:
    pdfmetrics.registerFont(TTFont(name, f"C:/Windows/Fonts/{file}"))
pdfmetrics.registerFontFamily("TNR", normal="TNR", bold="TNR-Bold",
                              italic="TNR-Italic", boldItalic="TNR-BoldItalic")
body = ParagraphStyle("body", fontName="TNR", fontSize=12, leading=18,
                      alignment=TA_JUSTIFY, firstLineIndent=1.25 * cm)
# margins: leftMargin=3*cm, rightMargin=1.5*cm, topMargin=2*cm, bottomMargin=2*cm
```

Without `registerFontFamily`, `<b>`/`<i>` fall back to Helvetica, which lacks ʻ ʼ № Ğ Ş (boxes). Non-Windows: locate installed Times TTFs or ask the user; keep all four faces.

## Conventions

- Dates `dd.mm.yyyy`; word-numeral (`2026-yil 26-dekabr`) only if the source uses it.
- Page 1 unnumbered; numbering starts at 2.
- Amounts in figures and words, source orthography: `12 500 000 (oʻn ikki million besh yuz ming) soʻm` / reformed `ön ikki million beş yuz ming söm`.
- Attachments: label `Ilova:`; counts `N varaqda, M nusxada`; numbered items end `;`, last `.` — `1. <hujjat nomi> 3 varaqda, 2 nusxada;`
- Addressee: organization/department nominative; position + surname dative (`«Alfa» MChJ direktori A. Karimovga`); individuals: postal address first, then initials + surname dative. Max 4 addressees; more → distribution list, one per copy.
- Signature: position, blank line, initials (name, patronymic) + surname; never `/` before position: `Direktor ______________ A. Karimov`

## Fill-in documents (claims, applications, complaints)

Right-side block ≈9.5 cm wide, left-aligned inside, order: recipient organization; each party (full name, birth date, JShShIR, passport, addresses); amount or subject. Text width is 16.5 cm → indent block ≈7 cm (`leftIndent=7*cm`).

Then: centered bold title, subtitle; body; bold demands with numbered items; attachment list; date left / signature line right (same row); signer name 10 pt beneath the line.

Legal checks: applications/complaints need sender F.I.Sh. + address, exact addressee, substance, signature (O'RQ-445, 6-modda); unsigned = anonymous, not considered — leave blank and warn. Claims: FPK 149–150 (economic: IPK 149); verify current text before filing. Representative signs → attach ishonchnoma.

## Letters

Order: organization/reference data top; addressee top right; date and number; subject; body; signature; executor note bottom left of last page (surname + work phone, e.g. `Karimov 71-200-00-00`).

## Agreements

Preamble with full party details; numbered clauses; copies clause default two, one per party; both parties sign; seal placement after signatures only if seals are used.

## Orthography and glyphs

O'RQ-1184 (21.10.2026): 28 letters + tutuq belgisi; Ö Ğ Ş Ç replace Oʻ Gʻ Sh Ch; in force ≈22.04.2027 (6 months after publication); earlier documents in old forms stay valid. Render the source's own orthography.

| Glyph | Codepoint(s) | Note |
| --- | --- | --- |
| Ö ö | U+00D6 / U+00F6 | reformed |
| Ğ ğ | U+011E / U+011F | reformed |
| Ş ş | U+015E / U+015F | reformed |
| Ç ç | U+00C7 / U+00E7 | reformed |
| ʻ | U+02BB | legacy oʻ/gʻ sign |
| ʼ | U+02BC | tutuq belgisi, both eras |
| № | U+2116 | |
| — | U+2014 | em dash |

Fix look-alikes (`'` U+0027, `’` U+2019) to the sign the source requires: U+02BB in legacy oʻ/gʻ, U+02BC for tutuq (maʼno, eʼlon). Never swap ʻ/ʼ or change letters. Every glyph must exist in every registered face; missing → box.

## Verification

`extract_text()` can return correct codepoints while the page shows boxes — always check rendered images: `pdftoppm -png -r 150 output.pdf check`, inspect all `check-*.png`, fix and re-render until:

- [ ] No boxes (ʻ ʼ № — Ö Ğ Ş Ç, uppercase, bold/italic)
- [ ] Orthography matches source; ʻ/ʼ not interchanged
- [ ] A4, margins 3/1.5/2/2, TNR 12, leading 18, justified, indent 1.25 cm
- [ ] Page 1 unnumbered; numbers from 2
- [ ] Block ≈9.5 cm, correct order (fill-in)
- [ ] `Ilova:` counts; `;` items, `.` last
- [ ] Date left / signature right; name 10 pt; no `/`; lines blank
- [ ] Source unchanged

DOCX: convert (`soffice --headless --convert-to pdf output.docx`) and run the same check.

## Basis

VM 140-son 29.03.1999, 2-ilova (lex.uz/docs/863120); O'RQ-445 11.09.2017 (lex.uz/docs/-3336169); FPK 149–150 (lex.uz/docs/-3517337); O'RQ-1184 21.10.2026 (lex.uz/docs/8548754).


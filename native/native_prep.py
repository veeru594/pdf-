"""
native_prep.py — native-only text cleanup applied AFTER read_pdf, BEFORE the
Claude call. Production's app/pdf_reader.py is left untouched.

  FIX 1 — Footer deduplication: a line repeated on >=4 pages is a footer
          (company name / address / CIN / GST / website). Keep the first
          occurrence, drop the repeats so it doesn't appear 7x and cause false
          address attribution or waste tokens.
  FIX 2 — Placeholder-scan exclusions: signature/acknowledgement lines, bare
          underscores, masked IDs (XXXX8274) etc. are NOT unfilled template
          fields. Re-scan with exclusions and drop the false-positive warning.
"""
import re
import fitz
from collections import Counter

from app.models import RawPDFData
from app.pdf_reader import _PLACEHOLDER_PATTERNS

PLACEHOLDER_EXCLUSIONS = [re.compile(p, re.IGNORECASE) for p in [
    r'signature of candidate',
    r'sign here',
    r'acknowledgement',
    r'dated[\s:]*$',
    r'^_{3,}$',
    r'i,\s*_{2,}',
    r'xxxx\d{4}',
    r'place[\s:]*$',
    r'^(signature|date|name|place)\b[^_]{0,20}_{3,}$',   # acceptance blanks: "Signature: ____"
]]


def _page_texts(file_bytes: bytes) -> list[str]:
    try:
        doc = fitz.open(stream=file_bytes, filetype="pdf")
        pages = [doc[i].get_text() for i in range(len(doc))]
        doc.close()
        return pages
    except Exception:
        return []


def deduplicate_footers(full_text: str, min_repeats: int = 4) -> tuple[str, list[str]]:
    """FIX 1 — a line repeated >= min_repeats times (≈ once per page on a 4+ page
    letter) is a footer; keep the first occurrence, drop the rest. Operates on the
    existing pdfplumber text so we don't swap extraction engines. Returns
    (cleaned_text, removed_lines)."""
    lines = full_text.splitlines()
    counts = Counter(l.strip() for l in lines if l.strip())
    footer = {ln for ln, c in counts.items() if c >= min_repeats}

    seen, out, removed = set(), [], []
    for line in lines:
        s = line.strip()
        if s in footer:
            if s in seen:
                removed.append(s)
                continue
            seen.add(s)
        out.append(line)
    return "\n".join(out), removed


def _is_excluded(line: str) -> bool:
    return any(rx.search(line.strip()) for rx in PLACEHOLDER_EXCLUSIONS)


def _rescan_placeholders(pages_text_list: list[str]) -> list[dict]:
    """FIX 2 — re-run the placeholder patterns but skip matches whose line is an
    excluded (signature/ack/masked-id/blank) line."""
    findings = []
    for i, text in enumerate(pages_text_list):
        lines = text.splitlines()
        page_hits: dict[str, list[str]] = {}
        for pattern, label in _PLACEHOLDER_PATTERNS:
            for line in lines:
                if _is_excluded(line):
                    continue
                for m in pattern.findall(line):
                    page_hits.setdefault(label, [])
                    if len(page_hits[label]) < 3:
                        page_hits[label].append(m if isinstance(m, str) else str(m))
        if page_hits:
            findings.append({"page": i + 1,
                             "patterns": [{"type": k, "examples": v} for k, v in page_hits.items()]})
    return findings


def prepare_native(file_bytes: bytes, raw: RawPDFData) -> RawPDFData:
    """Mutate `raw` in place: deduped full_text + scrubbed placeholder scan.
    Returns the same object for convenience."""
    # FIX 1 — dedup footers in the existing pdfplumber text (same engine).
    raw.full_text, _removed = deduplicate_footers(raw.full_text)
    # FIX 2 — re-scan placeholders per page (fitz) with exclusions.
    pages = _page_texts(file_bytes)
    if pages:
        raw.placeholder_scan = _rescan_placeholders(pages)

    # drop the old (pre-exclusion) placeholder warning; re-add an honest one
    raw.extraction_warnings = [w for w in (raw.extraction_warnings or [])
                               if not w.startswith("Placeholder scan:")]
    if raw.placeholder_scan:
        total = sum(len(f["patterns"]) for f in raw.placeholder_scan)
        raw.extraction_warnings.append(
            f"Placeholder scan: {total} pattern type(s) across {len(raw.placeholder_scan)} page(s) (post-exclusion)"
        )
    return raw

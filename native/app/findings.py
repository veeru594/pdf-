"""
Findings framework (Stage A) — active only when settings.findings_v2 is True.

Every reason a letter is not plain LEGITIMATE is a FINDING with a code from ONE closed
table below. Severity lives only in the table:
  red    = hard evidence of fraud (code-detected only; LLM codes cap at yellow)
  yellow = a human must check before acting
  info   = shown as a note; never affects the verdict
The label + action come from findings alone (derive_verdict); the summary is written
last from the final findings (narrative). Each code is reported at most once.
"""
import re
from datetime import datetime
from typing import Optional

from app.config import settings
from app.models import AnalysisFlag

# code: (severity, default title, source)   source: code | llm | both
CODES = {
    # ── hard evidence (code only) ──
    "COMPOSITE_FORGERY":          ("red",    "Composite forgery detected", "code"),
    "EDIT_LAUNDERING":            ("red",    "Edit-laundering detected", "code"),
    "FRAUD_PHRASE":               ("red",    "Fraud language in letter", "code"),
    "UNFILLED_TEMPLATE":          ("red",    "Unfilled template placeholders", "code"),
    "DATE_IMPOSSIBLE":            ("red",    "Joining date before offer date", "code"),
    "OFFER_FUTURE":               ("red",    "Offer dated in the future", "code"),
    # ── needs a human (code) ──
    "OFFER_STALE":                ("yellow", "Offer age over 6 months", "code"),
    "CONTRACT_ENDED":             ("yellow", "Fixed-term contract has ended", "code"),
    "PDF_CREATED_AFTER_JOINING":  ("yellow", "PDF created after joining date", "code"),
    "SCAN_LOW_CONFIDENCE":        ("yellow", "Scanned copy - lower confidence", "code"),
    "VISUAL_UNVERIFIED":          ("yellow", "Visual analysis incomplete", "code"),
    "NO_ONLINE_PRESENCE":         ("yellow", "No verifiable online presence", "code"),
    "DESIGN_TOOL_METADATA":       ("yellow", "Made with a design/editing tool", "code"),
    "META_FUTURE_CREATION":       ("yellow", "PDF creation date in the future", "code"),
    "REPRINTED_COPY":             ("yellow", "Re-printed copy, not the original", "code"),
    "EDIT_ARTIFACT":              ("yellow", "Possible edit artifact", "code"),
    "ONLINE_EDITOR":              ("yellow", "Processed with an online PDF editor", "code"),
    "SAL_MATH_MISMATCH":          ("yellow", "Salary figures do not add up", "code"),
    "LOW_COMPLETENESS":           ("yellow", "Key fields missing", "code"),
    "DOMAIN_NO_DNS":              ("yellow", "Company domain does not resolve", "code"),
    "PROCESSING_ERROR":           ("yellow", "Document processing issue", "code"),
    "AI_FAILED":                  ("yellow", "AI scoring failed", "code"),
    "SCORE_BELOW_80":             ("yellow", "Score below 80", "code"),
    "SCORE_BELOW_51":             ("yellow", "Score below 51", "code"),
    # ── needs a human (LLM may report; capped at yellow) ──
    "NAME_MISMATCH":              ("yellow", "Name mismatch", "both"),
    "SALARY_IMPLAUSIBLE":         ("yellow", "Salary figure implausible", "llm"),
    "TEXT_EDIT_SIGNS":            ("yellow", "Signs of edited text", "llm"),
    "PASTED_SIGNATURE_OR_STAMP":  ("yellow", "Signature or stamp looks pasted", "llm"),
    "ISSUER_MISMATCH":            ("yellow", "Issuing company inconsistent", "llm"),
    "CONTACT_SUSPICIOUS":         ("yellow", "Suspicious contact details", "llm"),
    "DATES_INCONSISTENT":         ("yellow", "Dates contradict each other", "llm"),
    "PAYMENT_REQUESTED":          ("yellow", "Candidate asked to pay or share bank details", "llm"),  # red if quoted
    # ── salary reconciliation (Stage B, app/salary.py) ──
    "ESIGN_DIGEST_MISMATCH":      ("red",    "Signed content altered after signing", "code"),
    "ESIGN_CHANGED_AFTER_SIGNING": ("yellow", "PDF changed after it was signed", "code"),
    "ESIGN_INTACT":               ("info",   "Embedded digital signature intact", "code"),
    "ESIGN_IMAGE_ONLY":           ("info",   "E-sign shown as image only - not verifiable", "code"),
    "ESIGN_SHOWN":                ("info",   "E-sign box visible", "llm"),
    "DOMAIN_NOT_OFFICIAL":        ("yellow", "Letter's domain is not the company's official domain", "code"),
    "CONTACT_NOT_ON_SITE":        ("yellow", "Letter's contact details not on the official site", "code"),
    "CONTACT_MATCHES_SITE":       ("info",   "Letter's contact details match the official site", "code"),
    "SITE_UNREACHABLE":           ("info",   "Official site could not be fetched", "code"),
    "EMPLOYMENT_TYPE_CONFLICT":   ("yellow", "Employment type contradicts the letter's terms", "code"),
    "SAL_PERIOD_MISMATCH":        ("yellow", "Annual pay is not 12 x monthly", "code"),
    "SAL_GROSS_MISMATCH":         ("yellow", "Earnings do not add up to gross", "code"),
    "SAL_DEDUCTION_MISMATCH":     ("yellow", "Deductions do not add up to their total", "code"),
    "SAL_NET_MISMATCH":           ("yellow", "Gross minus deductions is not the net pay", "code"),
    "SAL_CTC_MISMATCH":           ("yellow", "Salary components do not add up to CTC", "code"),
    "SAL_CTC_INCONSISTENT":       ("yellow", "CTC in the letter differs from the salary table", "code"),
    "SAL_VERIFY_IMAGE":           ("yellow", "Amount read from handwriting/photo - verify against the image", "code"),
    "SAL_UNPARSED":               ("info",   "Salary amount could not be read", "code"),
    "SAL_MISCOPIED":              ("info",   "Transcribed amount not found in PDF text", "code"),
    # ── notes ──
    "META_MODIFIED_AFTER_CREATION": ("info", "PDF modified after creation", "code"),
    "META_STRIPPED":              ("info",   "PDF metadata stripped", "code"),
    "SHORT_JOIN_GAP":             ("info",   "Very short joining gap", "code"),
    "NO_MX":                      ("info",   "No mail server on domain", "code"),
    "SCORE_CAPPED":               ("info",   "Score capped to match label", "code"),
    "OTHER":                      ("info",   "Note", "llm"),
}
LLM_CODES = {c for c, (_, _, src) in CODES.items() if src in ("llm", "both")}
_RANK = {"red": 0, "yellow": 1, "info": 2}

_DESIGN_TOOLS = ("Canva", "Photoshop", "GIMP", "Illustrator", "CorelDraw", "Paint.NET", "Inkscape",
                 "Affinity", "Foxit PhantomPDF", "Foxit PDF Editor", "WPS Office", "WPS PDF")
_SCAN_APPS = ("camscanner", "adobe scan", "scanner", "scan", "genius scan", "office lens", "image")


def _f(code, detail="", title=None, source="code", severity=None) -> AnalysisFlag:
    sev, default_title, _ = CODES[code]
    return AnalysisFlag(code=code, severity=severity or sev, title=title or default_title,
                        detail=detail, source=source)


EMPLOYMENT_TYPES = ("Permanent", "Fixed-Term", "Trainee", "Intern", "Part-Time", "Consultant", "Not stated")
_EMP_MAP = [(r"fixed|contract|temporar|tenure|term\b", "Fixed-Term"), (r"intern", "Intern"),
            (r"trainee|apprentic|\bget\b|\bmt\b", "Trainee"), (r"part", "Part-Time"),
            (r"consult|retainer|freelanc", "Consultant"), (r"permanent|regular", "Permanent")]


def normalize_employment(fields, text: str) -> Optional[str]:
    """Stage C: map to the enum and require the model's evidence phrase to be in the letter
    text; no evidence (an inference) -> 'Not stated'. Mutates fields.employment_type.
    Returns a note string when the model's answer was overridden."""
    raw_type = (fields.employment_type or "").strip()
    enum = next((e for pat, e in _EMP_MAP if re.search(pat, raw_type, re.I)), "Not stated")
    # Compare letters+digits only (text layers merge words: "endautomatically"), and let the
    # model join passages with "..." — every fragment must still be in the letter.
    squash = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())
    frags = [squash(f) for f in re.split(r"\.{3}|…", fields.employment_type_evidence or "") if len(squash(f)) >= 6]
    found = bool(frags) and all(f in squash(text) for f in frags)
    note = None
    if enum != "Not stated" and not found:
        note = f"Model said '{raw_type}' but its evidence is not in the letter text - treated as Not stated."
        enum = "Not stated"
    fields.employment_type = enum
    return note


def scan_source(raw) -> tuple[bool, bool]:
    """(ocr_used, phone_photo). A phone photo = scanner-app watermark text layer or app
    name in metadata; a copier scan (no text layer at all) is OCR but not a photo."""
    warn = raw.extraction_warnings or []
    ocr = any(w.startswith(("No text layer found", "Text layer is only")) for w in warn)
    cw = (raw.metadata.created_with or "").lower()
    photo = ocr and (any(w.startswith("Text layer is only") for w in warn)
                     or "camscanner" in cw or "camscanner" in (raw.full_text or "").lower())
    return ocr, photo


def _date(s) -> Optional[datetime]:
    try:
        return datetime.strptime(str(s)[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        return None


# ── NAME_MISMATCH: every person name the letter gives the candidate ──────────
_NAME = r"((?:[A-Z][A-Za-z.]+[ \t]?){1,4})"
_NAME_SOURCES = {
    "salutation": re.compile(rf"\bDear[ \t]+(?:(?:Mr|Ms|Mrs|Miss|Shri|Smt)\.?[ \t]+)?{_NAME}"),
    "declaration": re.compile(rf"\bI,?[ \t]+(?:(?:Mr|Ms|Mrs|Miss|Shri|Smt)\.?[ \t]+)?{_NAME},?[ \t]+"
                              r"(?:hereby|have\b|accept|agree|s/o|d/o|w/o|son\b|daughter\b)"),
    "name_field": re.compile(rf"\b(?:Employee|Candidate)[ \t]+Name[ \t]*[:\-][ \t]*{_NAME}"),
    "esign": re.compile(rf"\b(?:Digitally[ \t]+signed[ \t]+by|e-?Signed[ \t]+by|Signed[ \t]+by|Signer)[ \t]*:?[ \t]*{_NAME}"),
}
_NOT_NAME = {"mr", "ms", "mrs", "miss", "shri", "smt", "sir", "madam", "candidate", "employee", "applicant",
             "team", "all", "the", "and", "hereby", "name", "date", "letter", "offer", "appointment",
             "confidential", "private", "limited", "ltd", "pvt", "india", "subject", "ref", "reference",
             "dear", "welcome", "congratulations", "human", "resources", "resource", "manager", "hr"}


def _tokens(s: str, exclude: set) -> frozenset:
    return frozenset(w.lower() for w in re.findall(r"[A-Za-z]{3,}", s or "")
                     if w.lower() not in _NOT_NAME and w.lower() not in exclude)


def _addressee(text: str) -> Optional[str]:
    """Addressee block: the line after 'To', else a name-only line in the first 15 lines
    that is followed by an address-like line (digits or a comma)."""
    lines = [l.strip() for l in (text or "").splitlines()]
    for i, l in enumerate(lines[:20]):
        if re.fullmatch(r"To[,:]?", l) and i + 1 < len(lines):
            return lines[i + 1]
    for i, l in enumerate(lines[:15]):
        core = l.strip(" <>,.:;-()[]")
        if (re.fullmatch(r"(?:(?:Mr|Ms|Mrs|Miss|Shri|Smt)\.?\s+)?[A-Za-z.]+(?: [A-Za-z.]+){0,3}", core)
                and i + 1 < len(lines) and re.search(r"\d|,", lines[i + 1])):
            return core
    return None


def name_groups(text: str, exclude: set, raw_names: dict = None) -> dict:
    groups = {}
    a = _addressee(text)
    if a and _tokens(a, exclude):
        groups["addressee"] = _tokens(a, exclude)
        if raw_names is not None:
            raw_names["addressee"] = a.strip()
    for src, rx in _NAME_SOURCES.items():
        for m in rx.finditer(text or ""):
            t = _tokens(m.group(1), exclude)
            if t:
                groups.setdefault(src, set()).update(t)
                if raw_names is not None:
                    raw_names.setdefault(src, m.group(1).strip())
    return {k: frozenset(v) for k, v in groups.items()}


_PLACE = {"addressee": "the address block", "salutation": "the greeting (Dear ...)", "declaration": "the declaration",
          "name_field": "the employee-name field", "esign": "the e-signature"}


def name_mismatch(text: str, exclude: set) -> Optional[str]:
    """Detail string (with the actual names) if two places name the candidate with NO word in common."""
    raw = {}
    g = name_groups(text, exclude, raw)
    keys = sorted(g)
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            if not (g[a] & g[b]):
                return (f'{_PLACE[a].capitalize()} names "{raw.get(a, "?")}", but {_PLACE[b]} '
                        f'names "{raw.get(b, "?")}" - no name in common.')
    return None


# ── collect ──────────────────────────────────────────────────────────────────
def collect_findings(*, fields, raw, analysis, dns, company_online, date_logic, salary_math,
                     completeness, template_found, has_conservative, online_unverifiable,
                     total_raw, as_of: Optional[datetime] = None) -> list:
    now = as_of or datetime.now()
    meta = raw.metadata
    warn = raw.extraction_warnings or []
    ocr_used, _photo = scan_source(raw)
    out = []

    # hard evidence
    if raw.composite_artifacts:
        out.append(_f("COMPOSITE_FORGERY", raw.composite_artifacts[0]))
    if raw.tamper_artifacts and meta.online_edit_detected:
        out.append(_f("EDIT_LAUNDERING", f"{meta.online_edit_tool} footprint together with {raw.tamper_artifacts[0]}"))
    if raw.red_phrases_found:
        out.append(_f("FRAUD_PHRASE", ", ".join(raw.red_phrases_found[:4])))
    if template_found:
        out.append(_f("UNFILLED_TEMPLATE", ", ".join(template_found[:4])))
    if date_logic.get("gap_impossible"):
        out.append(_f("DATE_IMPOSSIBLE", date_logic.get("gap_note", "")))

    # offer age — from the offer date, else the joining/effective date
    offer, join = _date(fields.offer_date), _date(fields.joining_date)
    ref, basis = (offer, "offer date") if offer else (join, "joining date (no offer date printed)")
    if ref:
        days = (now - ref).days
        if offer and days < 0:
            out.append(_f("OFFER_FUTURE", f"Offer dated {-days} days after {now:%Y-%m-%d}"))
        elif days > 180:
            out.append(_f("OFFER_STALE", f"Offer age: {days} days, counted from the {basis} {ref:%Y-%m-%d}.",
                          title=f"Offer age: {days} days"))

    end = _date(getattr(fields, "contract_end_date", None))
    if settings.stage_c and fields.employment_type == "Permanent" and end:
        out.append(_f("EMPLOYMENT_TYPE_CONFLICT", f"Read as Permanent, but a contract end date {end:%Y-%m-%d} is stated."))
    if end and end < now:
        out.append(_f("CONTRACT_ENDED", f"Contract end date {end:%Y-%m-%d} is before {now:%Y-%m-%d} - the term has ended."))

    # PDF made after joining — editor-made files only (never scans/photos/re-prints)
    created = _date(meta.created_date)
    cw = (meta.created_with or "").lower()
    editor_made = (not ocr_used and not getattr(meta, "virtual_printer", None)
                   and not any(s in cw for s in _SCAN_APPS))
    if created and join and editor_made and created > join:
        out.append(_f("PDF_CREATED_AFTER_JOINING",
                      f"PDF created {created:%Y-%m-%d}, {(created - join).days} days after the joining date {join:%Y-%m-%d}. Ask HR why."))

    sigs = getattr(raw, "esign", None) or []
    if settings.stage_c and sigs:
        if any(s["digest_ok"] is False for s in sigs):
            out.append(_f("ESIGN_DIGEST_MISMATCH", "A hash of the signed bytes is not in the signature - content changed after signing."))
        elif not any(s["covers_file"] for s in sigs):
            out.append(_f("ESIGN_CHANGED_AFTER_SIGNING", "Bytes were added after the last signature (incremental edit)."))
        else:
            s = next(s for s in sigs if s["covers_file"])
            who = s["signer"] or "unknown signer"
            how = "self-issued certificate: proves the file is unchanged, not who signed" if s["self_issued"] \
                else "certificate issued by a third party (identity not verified here)"
            ok = "content unchanged since signing" if s["digest_ok"] else "digest could not be read"
            out.append(_f("ESIGN_INTACT", f"Signed by '{who}'; covers the whole file; {ok}; {how}."))

    if ocr_used:
        out.append(_f("SCAN_LOW_CONFIDENCE",
                      ("Phone-photo scan (scanner app)" if _photo else "Scanned image, no text layer")
                      + " - text was read by OCR; fonts and edits cannot be checked."))

    if has_conservative:
        out.append(_f("VISUAL_UNVERIFIED", "Could not run: " + (", ".join(
            k.replace("_", " ") for k in ("image_tampering", "signature_tampering")
            if getattr(analysis, f"{k}_score", None) is None) or "some checks") + " - conservative scores applied."))
    if (company_online.checked and not company_online.found and not dns.dns_valid
            and not dns.lookup_error):
        out.append(_f("NO_ONLINE_PRESENCE", f"{company_online.note or 'Company domain and web search both failed.'}"))
    if dns.domain and not dns.dns_valid:
        out.append(_f("DOMAIN_NO_DNS", f"{dns.domain} - {dns.note or 'could not verify domain'}"))
    if dns.domain and dns.dns_valid and not dns.mx_records_exist:
        out.append(_f("NO_MX", f"{dns.domain} has no MX records"))

    ct = getattr(company_online, "contact", None) or {}
    if settings.stage_c and ct.get("official_domain"):
        od = f"{ct['official_domain']} (from {ct.get('source')})"
        if ct.get("domain_match") is False:
            out.append(_f("DOMAIN_NOT_OFFICIAL", f"Letter uses {dns.domain or fields.company_domain}; official site is {od}."))
        if not ct.get("site_fetched"):
            out.append(_f("SITE_UNREACHABLE", f"{od} - contacts not compared (not treated as a negative)."))
        else:
            miss = [k for k in ("phone", "pin") if ct.get(f"{k}_on_site") is False]
            hit = [k for k in ("phone", "pin") if ct.get(f"{k}_on_site") is True]
            if miss:
                out.append(_f("CONTACT_NOT_ON_SITE", f"Not found on {od}: " + ", ".join(
                    {"phone": "phone number", "pin": "address PIN code"}[k] for k in miss) + "."))
            elif hit:
                out.append(_f("CONTACT_MATCHES_SITE", f"Found on {od}: " + ", ".join(
                    {"phone": "phone number", "pin": "address PIN code"}[k] for k in hit) + "."))

    tool = next((t for t in _DESIGN_TOOLS if t.lower() in cw), None)
    if tool:
        out.append(_f("DESIGN_TOOL_METADATA", f"Created/edited with '{tool}' - not a corporate HR tool"))
    if created and (created - now).days > 1:
        out.append(_f("META_FUTURE_CREATION", f"PDF creation date {created:%Y-%m-%d} is in the future"))
    if (meta.modification_gap_days or 0) > 1:
        out.append(_f("META_MODIFIED_AFTER_CREATION",
                      f"Modified {meta.modification_gap_days} days after creation (e.g. a reused template)."))
    if not meta.author and not meta.created_date and not meta.created_with:
        out.append(_f("META_STRIPPED", "No author, date or software in the PDF metadata"))
    if getattr(meta, "virtual_printer", None):
        out.append(_f("REPRINTED_COPY", f"Produced by '{meta.virtual_printer}' - request the original file"))
    if raw.tamper_artifacts:
        out.append(_f("EDIT_ARTIFACT", "; ".join(raw.tamper_artifacts[:3])))
    if meta.online_edit_detected:
        out.append(_f("ONLINE_EDITOR", f"PDF processed with {meta.online_edit_tool}"))
    if salary_math.get("math_consistent") is False:
        out.append(_f("SAL_MATH_MISMATCH", salary_math.get("discrepancy_note", "")))
    if completeness < settings.completeness_threshold:
        missing = [k for k, v in (("company name", fields.company_name), ("candidate name", fields.candidate_name),
                                  ("job title", fields.job_title), ("joining date", fields.joining_date),
                                  ("salary", fields.salary.ctc_annual or fields.salary.gross_monthly),
                                  ("HR signatory", fields.hr_name or fields.hr_designation)) if not v]
        out.append(_f("LOW_COMPLETENESS", f"Document only {int(completeness * 100)}% complete"
                      + (f" - missing: {', '.join(missing)}." if missing else ".")))
    gap = date_logic.get("gap_days")
    if gap is not None and 0 <= gap < 3 and not date_logic.get("gap_impossible"):
        out.append(_f("SHORT_JOIN_GAP", date_logic.get("gap_note", "")))

    _ok = ("Rendered ", "Signature close-up rendered", "Composite-forgery scan:", "Tamper scan:",
           "Claude Vision OCR: extracted", "No text layer found", "Text layer is only")
    errs = [w for w in warn if not w.startswith(_ok)]
    if errs:
        out.append(_f("PROCESSING_ERROR", "; ".join(errs[:3])))
    if getattr(analysis, "analysis_failed", False):
        out.append(_f("AI_FAILED", (analysis.summary or "The AI reply could not be read")
                      + " Pillar scores are fallbacks."))

    score = int(round(total_raw))
    if score < settings.verdict_manual_review:
        out.append(_f("SCORE_BELOW_51", f"Pillar total {score}/100"))
    elif score < settings.verdict_legitimate:
        out.append(_f("SCORE_BELOW_80", f"Pillar total {score}/100"))

    # code name check (deterministic) — HR/manager/company names are not the candidate
    excl = {t for s in (fields.hr_name, fields.reporting_to, fields.company_name) for t in _tokens(s, set())}
    nm = name_mismatch(raw.full_text, excl)
    if nm:
        out.append(_f("NAME_MISMATCH", nm))

    # LLM findings: closed list, capped at yellow, never override a code finding
    owned = {f.code for f in out}
    text_norm = " ".join((raw.full_text or "").lower().split())
    for lf in analysis.flags:
        if lf.code in CODES and lf.code not in LLM_CODES:
            continue                       # a code the system owns: the code check is the authority
        if lf.code == "ESIGN_SHOWN":
            if not sigs and "ESIGN_IMAGE_ONLY" not in owned:
                out.append(_f("ESIGN_IMAGE_ONLY", f"{lf.detail} No signature is embedded in the PDF, so it cannot be verified.",
                              source="llm"))
                owned.add("ESIGN_IMAGE_ONLY")
            continue
        code = lf.code if lf.code in LLM_CODES else "OTHER"
        if code == "OTHER" and _OWNED_TOPIC.search(f"{lf.title} {lf.detail}"):
            continue                       # metadata / age / dates: the system already reports these
        if code in owned and code != "OTHER":
            continue
        sev = None
        if code == "PAYMENT_REQUESTED" and _quotes_letter(lf.detail, text_norm):
            sev = "red"
        if code == "NAME_MISMATCH":
            sev = "info"    # the code check (runs on text layer or OCR text) owns the yellow
        out.append(_f(code, lf.detail, title=lf.title if (code == "OTHER" and not lf.code) else None,
                      source="llm", severity=sev))
        owned.add(code)
    return out


def _quotes_letter(detail: str, text_norm: str) -> bool:
    """True if the detail quotes a sentence (>= 20 chars) that is really in the letter."""
    for q in re.findall(r"[\"“'‘]([^\"”'’]{20,})[\"”'’]", detail or ""):
        if " ".join(q.lower().split()) in text_norm:
            return True
    return False


# ── verdict + narrative ──────────────────────────────────────────────────────
LABELS = {"red": ("SUSPICIOUS", "red", "REJECT"),
          "yellow": ("MANUAL REVIEW", "yellow", "REVIEW"),
          None: ("LEGITIMATE", "green", "APPROVE")}


def derive_verdict(findings: list) -> tuple[str, str, str]:
    """(label, colour, action) — the ONLY place a label is decided under findings_v2."""
    sevs = {f.severity for f in findings}
    worst = "red" if "red" in sevs else "yellow" if "yellow" in sevs else None
    return LABELS[worst]


def clamp_score(score: int, label: str) -> int:
    if label == "SUSPICIOUS":
        return min(score, settings.verdict_manual_review - 1)
    if label == "MANUAL REVIEW":
        return min(score, settings.verdict_legitimate - 1)
    return score


def narrative(findings: list, label: str) -> str:
    issues = sorted((f for f in findings if f.severity in ("red", "yellow")), key=lambda f: _RANK[f.severity])
    if not issues:
        return f"{label} - all checks passed."
    word = "of concern" if label == "SUSPICIOUS" else "to check"
    return f"{label} - {len(issues)} item(s) {word}: " + "; ".join(f.title for f in issues) + "."


def split(findings: list) -> tuple[list, list]:
    """(flags = red+yellow sorted, notes = info)"""
    flags = sorted((f for f in findings if f.severity != "info"), key=lambda f: _RANK[f.severity])
    return flags, [f for f in findings if f.severity == "info"]


# ── Report (Part 2): what's wrong, why it matters, what to do ─────────────────
_OWNED_TOPIC = re.compile(r"metadata|creat(?:ed|ion) date|modif|producer|\bauthor\b|pdf title|days old|"
                          r"\bage\b|stale|offer date|joining date|effective date", re.I)

# code: (why it matters, what to ask / do)
GUIDANCE = {
    "COMPOSITE_FORGERY": ("The letter was assembled by pasting text and a signature onto a blank letterhead - genuine letters are not built this way.",
                          "Treat as fake unless the company's HR confirms it through their official contact."),
    "EDIT_LAUNDERING": ("An online editor changed the content and re-saved it, which also wipes the original metadata.",
                        "Ask HR to re-send the original file directly from their mailbox."),
    "FRAUD_PHRASE": ("Scam letters use these phrases (fees, deposits, bank details).",
                     "Never pay or share bank/OTP details; confirm the offer with the company directly."),
    "UNFILLED_TEMPLATE": ("Template placeholders were never filled in - typical of mass-produced fake letters.",
                          "Ask HR for the completed letter."),
    "DATE_IMPOSSIBLE": ("The joining date is before the offer date, which cannot happen.", "Ask HR to confirm both dates."),
    "OFFER_FUTURE": ("The letter is dated after today.", "Ask HR to confirm the issue date."),
    "OFFER_STALE": ("Old letters are sometimes reused or altered for a new application.",
                    "Ask HR whether this offer is still valid and who it was issued to."),
    "CONTRACT_ENDED": ("The fixed term in the letter is already over, so the job it describes has ended.",
                       "Ask whether the contract was extended; ask for the extension letter."),
    "PDF_CREATED_AFTER_JOINING": ("The file was made after the joining date - it may be a re-issued or re-typed copy.",
                                  "Ask HR why the letter was (re)issued after joining and for the original."),
    "SCAN_LOW_CONFIDENCE": ("A scan or photo hides fonts and editing traces, so tampering checks are weaker.",
                            "Ask for the original digital PDF from HR."),
    "VISUAL_UNVERIFIED": ("Some visual checks could not run.", "Check the logo, stamp and signature by eye."),
    "NO_ONLINE_PRESENCE": ("No website or listing could be found for this company.",
                           "Look the company up on MCA21 (CIN) or GST before trusting it."),
    "DESIGN_TOOL_METADATA": ("Corporate HR systems do not make letters in design tools like Canva or Photoshop.",
                             "Ask HR for the letter from their HR system."),
    "META_FUTURE_CREATION": ("The file claims a creation date in the future - the computer clock or file was altered.",
                             "Ask HR for the original file."),
    "REPRINTED_COPY": ("A re-printed PDF is a copy, not the file HR sent, so its details prove little.",
                       "Ask HR to re-send the original."),
    "EDIT_ARTIFACT": ("A date sits outside the normal text flow, a common trace of an edited date.",
                      "Compare the dates with HR's copy."),
    "ONLINE_EDITOR": ("The file went through an online PDF editor.", "Ask HR for the original file."),
    "SAL_MATH_MISMATCH": ("The salary components do not add up.", "Ask HR for the salary annexure."),
    "LOW_COMPLETENESS": ("Key details are missing from the letter.", "Ask HR for a complete letter."),
    "DOMAIN_NO_DNS": ("The email/website domain in the letter does not exist on the internet.",
                      "Do not use contacts from the letter; find the company's real website."),
    "PROCESSING_ERROR": ("Part of the file could not be processed.", "Re-upload a clean copy."),
    "AI_FAILED": ("The AI reply could not be read, so scores are fallbacks.", "Re-run the check."),
    "SCORE_BELOW_80": ("The overall quality score is below the auto-approve line.", "Review the items above."),
    "SCORE_BELOW_51": ("The overall quality score is low.", "Review the items above carefully."),
    "NAME_MISMATCH": ("Two parts of the letter name different people - a copy-paste error or an edited letter.",
                      "Ask HR which name is correct and for a corrected letter."),
    "SALARY_IMPLAUSIBLE": ("A pay figure does not make sense for its period (e.g. a monthly-sized annual CTC).",
                           "Ask HR to confirm the exact monthly and annual pay."),
    "TEXT_EDIT_SIGNS": ("Filled-in values look different from the template text.", "Compare the values with HR's copy."),
    "PASTED_SIGNATURE_OR_STAMP": ("The signature or stamp looks pasted in.", "Ask HR to confirm who signed."),
    "ISSUER_MISMATCH": ("The letterhead, stamp and sign-off name different companies.", "Ask which company is the employer."),
    "CONTACT_SUSPICIOUS": ("HR contact uses free mail or a look-alike domain.", "Contact HR only via the official website."),
    "DATES_INCONSISTENT": ("Dates in the letter contradict each other.", "Ask HR to confirm the dates."),
    "PAYMENT_REQUESTED": ("Genuine employers never ask candidates to pay or share bank/OTP details.",
                          "Do not pay. Report it; confirm with the company directly."),
    "SAL_PERIOD_MISMATCH": ("Annual pay is not 12x the monthly figure.", "Ask HR for the correct figures."),
    "SAL_GROSS_MISMATCH": ("Earnings do not add up to the stated gross.", "Ask HR for a corrected annexure."),
    "SAL_DEDUCTION_MISMATCH": ("Deductions do not add up to their total.", "Ask HR for a corrected annexure."),
    "SAL_NET_MISMATCH": ("Gross minus deductions is not the stated take-home.", "Ask HR for a corrected annexure."),
    "SAL_CTC_MISMATCH": ("Components do not add up to the stated CTC.", "Ask HR to confirm the CTC breakdown."),
    "SAL_CTC_INCONSISTENT": ("The CTC in the letter text differs from the salary table.", "Ask HR which CTC is correct."),
    "SAL_VERIFY_IMAGE": ("Handwritten or photographed amounts are easy to misread, so they were not treated as verified.",
                         "Read the amount on the original yourself and confirm it with HR."),
    "ESIGN_DIGEST_MISMATCH": ("The content was changed after it was digitally signed.", "Treat as altered; get the original from HR."),
    "ESIGN_CHANGED_AFTER_SIGNING": ("Something was added to the file after it was signed.", "Ask HR for the signed original."),
    "DOMAIN_NOT_OFFICIAL": ("The letter's domain is not the company's official one (look-alike domains are a common scam).",
                            "Contact the company only via its official website."),
    "CONTACT_NOT_ON_SITE": ("The phone/address in the letter is not on the company's official site.",
                            "Use the official site's contact details, not the letter's."),
    "EMPLOYMENT_TYPE_CONFLICT": ("The letter's terms contradict the stated employment type.", "Ask HR to confirm the type."),
}
_CANT_VERIFY = {
    "SCAN_LOW_CONFIDENCE": "Scanned/photographed copy - fonts and editing traces cannot be checked.",
    "SAL_VERIFY_IMAGE": "Handwritten or photographed amounts - read them on the original.",
    "ESIGN_IMAGE_ONLY": "The e-signature is only a picture - nothing embedded to verify.",
    "SITE_UNREACHABLE": "The company's official website could not be fetched.",
    "VISUAL_UNVERIFIED": "Some visual checks could not run.",
}


def build_report(findings: list, *, fields, raw, dns, company_online, salary_check: dict, date_logic: dict, label: str) -> dict:
    flags = [f for f in findings if f.severity in ("red", "yellow")]
    codes = {f.code for f in findings}
    reds = [f for f in flags if f.severity == "red"]
    if reds:
        reason = f"Evidence of fraud: {reds[0].title.lower()}" + (f" (+{len(reds) - 1} more)" if len(reds) > 1 else "") + "."
    elif flags:
        reason = f"{len(flags)} item(s) need checking before you act."
    else:
        reason = "All automated checks passed."

    checks = [{"severity": f.severity, "title": f.title, "evidence": f.detail,
               "why": GUIDANCE.get(f.code, ("", ""))[0], "ask": GUIDANCE.get(f.code, ("", ""))[1]}
              for f in sorted(flags, key=lambda f: _RANK[f.severity])]

    verified = []
    sc = (salary_check or {}).get("checks") or {}
    ran = {c: v["status"] for c, v in sc.items() if v["status"] != "skip"}
    if any(c != "C1" for c in ran):          # at least one real arithmetic check (C2-C7), not just "readable"
        ok = sum(s == "pass" for s in ran.values())
        verified.append(f"Salary checks: {ok} of {len(ran)} passed"
                        + ("" if ok == len(ran) else " - see the salary items above") + ".")
    if dns.domain and dns.dns_valid:
        verified.append(f"Company domain {dns.domain} exists.")
    ct = getattr(company_online, "contact", None) or {}
    if "CONTACT_MATCHES_SITE" in codes:
        verified.append(next(f.detail for f in findings if f.code == "CONTACT_MATCHES_SITE"))
    elif company_online.found:
        verified.append(f"Company found online ({company_online.note}).")
    if "ESIGN_INTACT" in codes:
        verified.append(next(f.detail for f in findings if f.code == "ESIGN_INTACT"))
    if not raw.composite_artifacts and not raw.tamper_artifacts and "SCAN_LOW_CONFIDENCE" not in codes:
        verified.append("No pasted-in text, signature or date edits found in the file structure.")
    if not raw.red_phrases_found:
        verified.append("No scam phrases (fees, deposits, bank details).")
    if date_logic.get("gap_valid"):
        verified.append(f"Offer and joining dates are consistent ({date_logic.get('gap_days')} days apart).")
    if fields.employment_type and fields.employment_type != "Not stated":
        verified.append(f"Employment type stated in the letter: {fields.employment_type}.")

    unverified = [msg for c, msg in _CANT_VERIFY.items() if c in codes]
    if not getattr(raw, "esign", None) and "ESIGN_IMAGE_ONLY" not in codes:
        unverified.append("No embedded digital signature - the signature can only be checked by eye.")
    if not ct.get("official_domain"):
        unverified.append("No official company website found independently - contacts in the letter were not cross-checked.")
    if fields.employment_type == "Not stated":
        unverified.append("Employment type is not stated in the letter.")

    company = fields.company_name or "the company"
    if ct.get("official_domain"):
        nxt = (f"Contact {company} through the contact page of {ct['official_domain']} (found independently) - "
               "never through the phone or email printed in this letter.")
    else:
        reg = fields.company_cin or ""
        is_gst = bool(re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]{3}", reg.strip()))
        nxt = (f"Find {company}'s official website yourself (search the name"
               + ((f", or check GST number {reg} on the GST portal" if is_gst else f", or check CIN {reg} on MCA21")
                  if reg else "")
               + ") and contact HR from there - never through the phone or email printed in this letter.")
    if not flags:
        nxt = "No issues found. As a standard precaution: " + nxt[0].lower() + nxt[1:]
    return {"headline": f"{label} - {reason}", "checks": checks, "verified": verified,
            "unverified": unverified, "next_step": nxt}

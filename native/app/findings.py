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
from textwrap import shorten
from typing import Optional

from app.config import settings
from app.models import AnalysisFlag

# code: (severity, default title, source)   source: code | llm | both
CODES = {
    # ── hard evidence (code only) ──
    "COMPOSITE_FORGERY":          ("red",    "Page built from pasted layers", "code"),
    "EDIT_LAUNDERING":            ("red",    "Signs of editing, then re-saved online", "code"),
    "FRAUD_PHRASE":               ("red",    "Wording common in job scams", "code"),
    "UNFILLED_TEMPLATE":          ("red",    "Blanks never filled in", "code"),
    "DATE_IMPOSSIBLE":            ("red",    "Joining date is before the letter date", "code"),
    "OFFER_FUTURE":               ("red",    "Letter is dated in the future", "code"),
    # ── needs a human (code) ──
    "OFFER_STALE":                ("yellow", "Letter is over 6 months old", "code"),
    "CONTRACT_ENDED":             ("yellow", "The contract has already ended", "code"),
    "PDF_CREATED_AFTER_JOINING":  ("info",   "File made after the joining date", "code"),
    "SCAN_LOW_CONFIDENCE":        ("yellow", "Scanned copy, so fewer checks", "code"),
    "VISUAL_UNVERIFIED":          ("yellow", "Some visual checks didn't run", "code"),
    "NO_ONLINE_PRESENCE":         ("yellow", "Company not found online", "code"),
    "DESIGN_TOOL_METADATA":       ("yellow", "Made with design software", "code"),
    "META_FUTURE_CREATION":       ("yellow", "File date is in the future", "code"),
    "META_SPECIMEN_MARKER":       ("yellow", "File says it is a sample", "code"),
    "REPRINTED_COPY":             ("yellow", "Re-printed copy, not the original", "code"),
    "EDIT_ARTIFACT":              ("yellow", "A date may have been edited", "code"),
    "ONLINE_EDITOR":              ("yellow", "Went through an online PDF editor", "code"),
    "SAL_MATH_MISMATCH":          ("yellow", "Salary doesn't add up", "code"),
    "LOW_COMPLETENESS":           ("yellow", "Important details missing", "code"),
    "NO_SIGNATORY":               ("yellow", "No company signatory found", "code"),
    "DOMAIN_NO_DNS":              ("yellow", "Web address not found", "code"),
    "DOMAIN_FAKE":                ("red",    "Email address doesn't exist", "code"),
    "PROCESSING_ERROR":           ("yellow", "Part of the file couldn't be read", "code"),
    "AI_FAILED":                  ("yellow", "The check didn't finish", "code"),
    "SCORE_BELOW_80":             ("yellow", "Score below 80", "code"),
    "SCORE_BELOW_51":             ("yellow", "Score below 51", "code"),
    # ── needs a human (LLM may report; capped at yellow) ──
    "NAME_MISMATCH":              ("yellow", "Two different names", "both"),
    "SALARY_IMPLAUSIBLE":         ("yellow", "Salary looks wrong", "llm"),
    "TEXT_EDIT_SIGNS":            ("yellow", "Text may have been edited", "llm"),
    "PASTED_SIGNATURE_OR_STAMP":  ("yellow", "Signature or stamp looks pasted", "llm"),
    "ISSUER_MISMATCH":            ("yellow", "More than one company named", "llm"),
    "CONTACT_SUSPICIOUS":         ("yellow", "Contact details look suspicious", "llm"),
    "DATES_INCONSISTENT":         ("yellow", "Dates don't match", "llm"),
    "PAYMENT_REQUESTED":          ("yellow", "Asks for money or bank details", "llm"),  # red if quoted
    # ── salary reconciliation (Stage B, app/salary.py) ──
    "ESIGN_DIGEST_MISMATCH":      ("red",    "Changed after it was digitally signed", "code"),
    "ESIGN_CHANGED_AFTER_SIGNING": ("yellow", "Added to after it was digitally signed", "code"),
    "ESIGN_INTACT":               ("info",   "Digital signature is intact", "code"),
    "ESIGN_IMAGE_ONLY":           ("info",   "E-sign shown as image only - not verifiable", "code"),
    "ESIGN_SHOWN":                ("info",   "E-sign box visible", "llm"),
    "DOMAIN_NOT_OFFICIAL":        ("yellow", "Not the company's official web address", "code"),
    "CONTACT_NOT_ON_SITE":        ("yellow", "Contact details not on the company's site", "code"),
    "CONTACT_MATCHES_SITE":       ("info",   "Letter's contact details match the official site", "code"),
    "SITE_UNREACHABLE":           ("info",   "Official site could not be fetched", "code"),
    "EMPLOYMENT_TYPE_CONFLICT":   ("yellow", "Job type doesn't match the terms", "code"),
    "SAL_PERIOD_MISMATCH":        ("yellow", "Yearly pay isn't 12 times the monthly pay", "code"),
    "SAL_GROSS_MISMATCH":         ("yellow", "Earnings don't add up to the gross pay", "code"),
    "SAL_DEDUCTION_MISMATCH":     ("yellow", "Deductions don't add up", "code"),
    "SAL_NET_MISMATCH":           ("yellow", "Take-home pay doesn't add up", "code"),
    "SAL_CTC_MISMATCH":           ("yellow", "Salary parts don't add up to the CTC", "code"),
    "SAL_CTC_INCONSISTENT":       ("yellow", "Two different CTC amounts", "code"),
    "SAL_VERIFY_IMAGE":           ("yellow", "Amount is hard to read, so compare it yourself", "code"),
    "SAL_UNPARSED":               ("info",   "Salary amount could not be read", "code"),
    "SAL_CHECKS":                 ("info",   "Salary checks", "code"),
    "SAL_MISCOPIED":              ("info",   "Transcribed amount not found in PDF text", "code"),
    # ── notes ──
    "META_MODIFIED_AFTER_CREATION": ("info", "File changed after it was made", "code"),
    "PDF_OLDER_THAN_OFFER":       ("info",   "PDF is older than the offer date", "code"),
    "META_STRIPPED":              ("info",   "File details are missing", "code"),
    "META_NO_DATE":               ("info",   "File has no date", "code"),
    "SHORT_JOIN_GAP":             ("info",   "Joining very soon after the offer", "code"),
    "NO_MX":                      ("info",   "No mail server on domain", "code"),
    "SCORE_CAPPED":               ("info",   "Score capped to match label", "code"),
    "SMALL_ISSUE":                ("info",   "Small issue", "llm"),   # marked on the letter; never affects the verdict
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
             "dear", "mam", "maam", "signature", "events", "details", "welcome", "congratulations", "human", "resources", "resource", "manager", "hr"}


def _tokens(s: str, exclude: set) -> frozenset:
    return frozenset(w.lower() for w in re.findall(r"[A-Za-z]{3,}", s or "")
                     if w.lower() not in _NOT_NAME and w.lower() not in exclude)


_NOT_PERSON = re.compile(r"\b(ltd|limited|pvt|llp|services?|solutions?|corporat\w*|company|contractor|letter|offer|intent|"
                         r"appointment|employment|office|tower|road|street|nagar|foundation|bank|group|india)\b", re.I)
_PIN_LINE = re.compile(r"(?<!\d)[1-9]\d{2}\s?\d{3}(?!\d)")


def _addressee(text: str, loose: bool = False) -> Optional[str]:
    """Who the letter is addressed to: the name after "To" or a line starting with a title (Mr/Ms/...).
    loose = also a bare name just above a postal address (PIN code) that is followed by "Dear"; use it
    only when the AI reports a mismatch too, because company names and headings look the same
    (bare lines alone wrongly flagged about 80 of 310 letters)."""
    lines = [l.strip() for l in (text or "").splitlines()[:25]]
    for i, line in enumerate(lines):
        after = re.fullmatch(r"To\s*[,:.]?(?:\s*[:,]\s*(.+))?", line)
        who = (after[1] or (lines[i + 1] if i + 1 < len(lines) else "")) if after else line
        ok = after or re.match(r"(?:Mr|Ms|Mrs|Miss|Shri|Smt)\b\.?\s*[A-Z]", line)
        if loose and not ok and not _NOT_PERSON.search(line):
            dear = next((k for k in range(i + 1, min(i + 9, len(lines))) if re.match(r"Dear\b", lines[k])), None)
            ok = dear and any(_PIN_LINE.search(l) for l in lines[i + 1:dear])
        core = who.strip(" <>,.:;-()[]")
        if ok and re.fullmatch(r"[A-Za-z.]+(?: [A-Za-z.]+){0,4}", core):
            return core
    return None


def name_groups(text: str, exclude: set, raw_names: dict = None, loose: bool = False) -> dict:
    groups = {}
    a = _addressee(text, loose)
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


def name_mismatch(text: str, exclude: set, loose: bool = False) -> Optional[str]:
    """Detail string (with the actual names) if two places name the candidate with NO word in common."""
    raw = {}
    g = name_groups(text, exclude, raw, loose)
    keys = sorted(g)
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            # "SI TA" / "SITA", "MsSita" / "Sita": text layers split and merge words
            one, two = ("".join(re.findall(r"[a-z]", raw.get(k, "").lower())) for k in (a, b))
            if not (g[a] & g[b]) and not any(t in two for t in g[a]) and not any(t in one for t in g[b])                     and one not in two and two not in one:
                return (f'{_PLACE[a].capitalize()} names "{raw.get(a, "?")}", but {_PLACE[b]} '
                        f'names "{raw.get(b, "?")}" - no name in common.')
    return None


# ── collect ──────────────────────────────────────────────────────────────────
_DOMAIN_RX = re.compile(r"(?<![\w@.-])(?:[a-z0-9-]+\.)+[a-z]{2,}(?![\w-])")


def claimed_domain_is_fake(domain: str, text: str, fields) -> bool:
    """RED only when the letter's own email uses the non-resolving domain AND the letter
    does not also contain a near-identical spelling (a typo like 'comapnies' next to
    the correct 'companies' - seen in 4/418 genuine corpus letters - stays yellow).
    Caller has already ruled out DNS lookup errors."""
    from difflib import SequenceMatcher
    domain = domain.lower()
    text = (text or "").lower()
    emails = re.findall(r"[\w.+-]+@([a-z0-9-]+(?:\.[a-z0-9-]+)+)", " ".join(
        [text, (getattr(fields, "hr_email", None) or "").lower(), (getattr(fields, "company_email", None) or "").lower()]))
    if not any(e == domain or e.endswith("." + domain) for e in emails):
        return False   # only a website / letterhead mention: could be a typo -> yellow
    others = {d for d in _DOMAIN_RX.findall(text) + emails if d != domain and not d.endswith("." + domain)}
    return not any(SequenceMatcher(None, domain, d).ratio() >= 0.85 for d in others)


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
        # HR often issues the appointment letter after the person has joined: only a long gap is red
        late = -(date_logic.get("gap_days") or 0)
        out.append(_f("DATE_IMPOSSIBLE", f"Joining date is {late} day(s) before the letter's date.",
                      severity="yellow" if late <= settings.max_joining_gap_days else "red"))

    # offer age — from the offer date, else the joining/effective date
    offer, join = _date(fields.offer_date), _date(fields.joining_date)
    ref, basis = (offer, "offer date") if offer else (join, "joining date (no offer date printed)")
    if ref:
        days = (now - ref).days
        if offer and days < 0:
            out.append(_f("OFFER_FUTURE", f"Offer dated {-days} days after {now:%Y-%m-%d}"))
        elif days > 180:
            out.append(_f("OFFER_STALE", f"Offer age: {days} days, counted from the {basis} {ref:%Y-%m-%d}.",
                          title=f"Letter is {days} days old"))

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
                      f"PDF created {created:%Y-%m-%d}, {(created - join).days} days after the joining date {join:%Y-%m-%d}. Common when a letter is downloaded again."))

    # info only: in the corpus this is mostly HR software filling an old template (Aspose, iText)
    if created and offer and (offer - created).days > 30:
        out.append(_f("PDF_OLDER_THAN_OFFER", f"PDF dated {created:%Y-%m-%d}, {(offer - created).days} days before the "
                      f"offer date {offer:%Y-%m-%d}. Usually HR software reusing a template."))

    sigs = getattr(raw, "esign", None) or []
    if not (fields.hr_name or fields.hr_designation or sigs or getattr(analysis, "analysis_failed", False)):
        out.append(_f("NO_SIGNATORY", "The letter names nobody who signed it for the company, and has no digital signature."))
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
    if company_online.checked and not company_online.found and not dns.lookup_error:   # a live domain alone isn't a company
        site = company_online.possible_site
        out.append(_f("NO_ONLINE_PRESENCE", f"{site} shows the same name. The letter doesn't print a website, so check "
                      "that it is the same company.", title="Possible company website found") if site else
                   _f("NO_ONLINE_PRESENCE", f"{company_online.note or 'Company domain and web search both failed.'}"))
    if dns.domain and not dns.dns_valid and not dns.lookup_error:   # a DNS timeout is not "does not exist"
        if claimed_domain_is_fake(dns.domain, raw.full_text, fields):
            out.append(_f("DOMAIN_FAKE", f"The letter's own email address uses {dns.domain}, and that domain "
                          f"does not exist ({dns.note}). A real company's email domain always exists."))
        else:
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
    elif not meta.created_date and not meta.modified_date:
        # info only: 50/418 corpus letters (scanner apps, Oracle/HTML-to-PDF HR systems) have no dates
        out.append(_f("META_NO_DATE", "The PDF has no creation or modification date"
                      + (f" (made with '{meta.created_with}')" if meta.created_with else "")
                      + ", so its age and edit history cannot be checked."))
    if getattr(meta, "marker", None):
        out.append(_f("META_SPECIMEN_MARKER", f"The PDF's own title/subject/keywords contain "
                      f"'{meta.marker}' - ask for the original issued letter."))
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
    nm = name_mismatch(raw.full_text, excl, loose=any(f.code == "NAME_MISMATCH" for f in analysis.flags))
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
        if lf.code == "SMALL_ISSUE":           # “youcan” - two words run together
            m = re.match(r"\s*[“\"](.+?)[”\"]\s*[-–—:]*\s*(.+)", lf.detail, re.S)
            out.append(_f("SMALL_ISSUE", f"“{m[1]}”" if m else lf.detail, source="llm",
                          title=shorten((m[2][:1].upper() + m[2][1:]).rstrip(" ."), 90, placeholder="...") if m else None))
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
        return f"{label} - no red or yellow flags."
    word = "of concern" if label == "SUSPICIOUS" else "to check"
    return f"{label} - {len(issues)} item(s) {word}: " + "; ".join(f.title for f in issues) + "."


def split(findings: list) -> tuple[list, list]:
    """(flags = red+yellow sorted, notes = info)"""
    flags = sorted((f for f in findings if f.severity != "info"), key=lambda f: _RANK[f.severity])
    return flags, [f for f in findings if f.severity == "info"]


# ── Report (Part 2): what's wrong, why it matters, what to do ─────────────────
_OWNED_TOPIC = re.compile(r"metadata|creat(?:ed|ion) date|modif|producer|\bauthor\b|pdf title|days old|"
                          r"\bage\b|stale|offer date|joining date|effective date", re.I)

def salary_summary(salary_check: dict):
    """INFO row: 'Salary checks: N of M passed' (only when a real arithmetic check C2-C7 ran)."""
    sc = (salary_check or {}).get("checks") or {}
    ran = {c: v["status"] for c, v in sc.items() if v["status"] != "skip"}
    if not any(c != "C1" for c in ran):
        return None
    ok = sum(s == "pass" for s in ran.values())
    bad = sum(s == "fail" for s in ran.values())
    unc = sum(s == "unconfirmed" for s in ran.values())
    parts = ([f"{bad} failed (see the salary flags)"] if bad else []) + \
        ([f"{unc} not confirmed (handwriting/photo or amount not in the PDF text)"] if unc else [])
    return _f("SAL_CHECKS", (", ".join(parts) + ".") if parts else "",   # detail only for failures
              title=f"Salary checks: {ok} of {len(ran)} passed")

"""Free regression check for native's core logic — no Claude calls, no network.
Run: ../.venv/Scripts/python.exe test_core.py   (from native/)"""
import json
from pathlib import Path

from app.models import RawPDFData, AIImageResult, CompanyOnlineResult, DnsResult
from app.pdf_reader import _extract_metadata, _scan_composite_forgery
from app.rules import compute_final_score
from native_scorer import _parse
from app.config import settings as _s; _s.findings_v2 = False   # sections 1-5 test the live (switch OFF) path

# 1. Parser: gmail is not a company domain; findings become flags; bad severities dropped.
reply = {"extracted": {"company_name": "X", "company_domain": "www.Gmail.com", "salary": {}},
         "pillars": {k: {"score": 14, "reasoning": ""} for k in (
             "image_tampering", "signature_tampering", "text_tampering", "date_tampering",
             "salary_details", "grammar_errors", "hr_signature_details", "company_details")},
         "findings": [{"severity": "red", "title": "Mixed date formats", "detail": "12.04.2026 vs 4/15/2026"},
                      {"severity": "green", "title": "ignored", "detail": ""}],
         "recommended_action": "APPROVE"}
fields, analysis, _ = _parse(json.dumps(reply), {})
assert fields.company_domain is None and analysis.company_domain_found is None
assert [f.title for f in analysis.flags] == ["Mixed date formats"]

# 2. Rules: 14/11 is clamped; composite gate is titled + red; cap and re-print are shown.
raw = RawPDFData(full_text="offer letter")
raw.composite_artifacts = ["page 1: composited document"]
raw.metadata.virtual_printer, raw.metadata.title = "Microsoft: Print To PDF", "Dr.R.pdf"
r = compute_final_score(
    fields=fields, raw=raw, analysis=analysis, images=AIImageResult(),
    company_online=CompanyOnlineResult(found=True, score=7), dns=DnsResult(domain="x.com", dns_valid=True),
    date_logic={}, salary_math={}, completeness=1.0, file_name="t.pdf", file_size_kb=1, processing_time_ms=0)
assert max(getattr(r.score_breakdown, n).score - getattr(r.score_breakdown, n).max
           for n in type(r.score_breakdown).model_fields) <= 0, "pillar above its max"
titles = {f.title: f.severity for f in r.flags}
assert r.verdict == "SUSPICIOUS" and r.overall_score <= 50 and r.recommended_action != "APPROVE"
assert titles["Composite Forgery Detected"] == "red" and "Visual Analysis Incomplete" not in titles
assert "Score Capped" in titles and "Re-printed Copy, Not the Original" in titles
assert "Mixed date formats" in titles

# 3. Ajay (known fake): still caught by the composite scan, AND now also by re-print + title.
ajay = Path(__file__).parent.parent / "production" / "Ajay Offer Letter (1).pdf"
if ajay.exists():
    b, tmp = ajay.read_bytes(), RawPDFData()
    m = _extract_metadata(b, tmp)
    assert m.virtual_printer == "Microsoft: Print To PDF" and m.title == "Dr.R.pdf"
    assert _scan_composite_forgery(b, tmp)

# 4. as_of pins offer age: same letter, same answer on any real date.
from datetime import datetime
from app.rules import check_offer_age
assert check_offer_age("2026-01-01", datetime(2026, 3, 1))["days_old"] == 59
assert check_offer_age("2026-01-01", datetime(2025, 12, 1))["severity"] == "red"   # future offer

# 5. Dump redaction + fixture grading (run_native / run_fixtures).
from app.models import ExtractedFields
from run_native import redact
from run_fixtures import grade
pf = ExtractedFields(candidate_name="Ravi Kumar", hr_name="Sita Rao", company_phone="040-2345 6789",
                     company_address="12 MG Road, Hyderabad", candidate_email="ravi.k@gmail.com")
s = redact('{"a": "Dear Ravi, call 040-2345 6789 or +91 98765 43210; ravi.k@gmail.com; '
           'Sita Rao, 12 MG Road, Hyderabad", "sha": "ab9000011111cd", "ctc": 600000}', pf)
for leak in ("Ravi", "Sita", "2345", "43210", "ravi.k", "MG Road"):
    assert leak not in s, (leak, s)
assert "@gmail.com" in s and "ab9000011111cd" in s and "600000" in s   # domain, hashes, money kept
dump = {"label": "MANUAL REVIEW", "extracted": {"salary": {"ctc_annual": 600000.0}},
        "flags": [{"title": "Offer age: stale"}]}
assert grade({"expect": {"label": ["LEGITIMATE", "MANUAL REVIEW"], "extracted.salary.ctc_annual": 600000}}, dump) == []
assert len(grade({"expect": {"label": "LEGITIMATE"}, "must_not_flag": ["offer age"]}, dump)) == 2

# 6. Findings framework (Stage A, findings_v2).
from app import findings as F
from app.config import settings
from app.models import AnalysisFlag
from app.pdf_reader import _watermark_only
assert all(sev != "red" for c, (sev, _, src) in F.CODES.items() if src != "code"), "LLM codes must cap at yellow"
assert F.derive_verdict([]) == ("LEGITIMATE", "green", "APPROVE")
assert F.derive_verdict([F._f("OFFER_STALE")])[0::2] == ("MANUAL REVIEW", "REVIEW")
assert F.derive_verdict([F._f("OFFER_STALE"), F._f("FRAUD_PHRASE")])[0::2] == ("SUSPICIOUS", "REJECT")
assert F.clamp_score(85, "MANUAL REVIEW") == 79 and F.clamp_score(85, "SUSPICIOUS") == 50
assert _watermark_only("CamScanner\n") and _watermark_only("Scanned with CamScanner") and not _watermark_only("x" * 50)
letter = "Ref HR/01\nRavi Kumar\n12, MG Road\nDear Sita Rao,\nWe are pleased"
assert F.name_mismatch(letter, set()) and not F.name_mismatch(letter.replace("Sita Rao", "Ravi"), set())
assert not F.name_mismatch("Dear Ravi,\nDigitally signed by Priya Shah", {"priya", "shah"})   # HR e-sign ≠ candidate

settings.findings_v2 = True
try:
    lf = [AnalysisFlag(severity="yellow", code="NAME_MISMATCH", title="x", detail="salutation vs PDF title", source="llm"),
          AnalysisFlag(severity="yellow", code="ISSUER_MISMATCH", title="x", detail="stamp says OtherCo", source="llm"),
          AnalysisFlag(severity="yellow", code="OFFER_STALE", title="x", detail="llm tries a code-owned code", source="llm"),
          AnalysisFlag(severity="yellow", code="MADE_UP", title="HR wording", detail="", source="llm"),
          AnalysisFlag(severity="yellow", code="PAYMENT_REQUESTED", title="x", source="llm",
                       detail="Letter says 'please deposit Rs 5000 as security fee today'")]
    a2 = analysis.model_copy(update={"flags": lf})
    f2 = ExtractedFields(company_name="X", offer_date="2026-01-01", joining_date="2026-01-15")
    raw2 = RawPDFData(full_text="please deposit Rs 5000 as security fee today")
    r2 = compute_final_score(
        fields=f2, raw=raw2, analysis=a2, images=AIImageResult(),
        company_online=CompanyOnlineResult(found=True, checked=True, score=7), dns=DnsResult(domain="x.com", dns_valid=True, mx_records_exist=True),
        date_logic={}, salary_math={}, completeness=1.0, file_name="t.pdf", file_size_kb=1, processing_time_ms=0,
        as_of=datetime(2026, 11, 23))
    codes = [f.code for f in r2.flags]
    assert codes.count("OFFER_STALE") == 1 and "MADE_UP" not in codes, codes          # once; unknown -> note
    assert [n.code for n in r2.notes].count("OTHER") == 1, [(n.code, n.title) for n in r2.notes]
    assert next(f for f in r2.flags if f.code == "PAYMENT_REQUESTED").severity == "red"  # quoted -> red
    assert next(f for f in r2.flags if f.code == "ISSUER_MISMATCH").severity == "yellow"
    assert "NAME_MISMATCH" not in codes and "NAME_MISMATCH" in [n.code for n in r2.notes]   # model-only -> note
    assert r2.verdict == "SUSPICIOUS" and r2.recommended_action == "REJECT" and r2.overall_score <= 50
    assert r2.summary.startswith("SUSPICIOUS")
finally:
    settings.findings_v2 = False

print("OK - all core checks passed")

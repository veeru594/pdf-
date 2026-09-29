"""Free regression check for native's core logic — no Claude calls, no network.
Run: ../.venv/Scripts/python.exe test_core.py   (from native/)"""
import json
from pathlib import Path

from app.models import RawPDFData, AIImageResult, CompanyOnlineResult, DnsResult
from app.pdf_reader import _extract_metadata, _scan_composite_forgery
from app.rules import compute_final_score
from native_scorer import _parse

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

print("OK - all core checks passed")

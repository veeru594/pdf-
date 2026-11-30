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
from pdf_report import build_pdf as _bp
assert _bp(r, "t.pdf")[:4] == b"%PDF"      # switch OFF: old report path unchanged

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
    from pdf_report import build_pdf
    from app.report_writer import _build_html
    assert r2.hard_gate_triggered and "asked to pay" in r2.hard_gate_reason.lower()      # red only, named
    assert build_pdf(r2, "t.pdf")[:4] == b"%PDF" and "Next step" not in _build_html(r2, "t.pdf")
    _ok = F.salary_summary({"checks": {c: {"status": "pass"} for c in ("C1", "C2", "C3")}})
    assert _ok.title == "Salary checks: 3 of 3 passed" and _ok.detail == ""            # no repeated detail line
    _bad = F.salary_summary({"checks": {"C1": {"status": "pass"}, "C3": {"status": "fail"}}})
    assert _bad.detail.startswith("1 failed") and "passed" not in _bad.detail
    assert F.CODES["NO_ONLINE_PRESENCE"][0] == "info" and F.CODES["SCORE_BELOW_80"][0] == "info"
    from app.checker import domain_from_text
    assert domain_from_text("see https://www.compass-group.com/en/cobc", "Compass India Food Services") == "compass-group.com"
    assert domain_from_text("hr@gmail.com www.other.com", "Acme Ltd") is None
finally:
    settings.findings_v2 = False

# 7. Salary reconciliation (Stage B): the model transcribes, code does the arithmetic.
from app.salary import parse_amount, reconcile, findings as sal_findings
assert parse_amount("17,139") == (17139.0, 17139.0) and parse_amount("₹ 2.05 L")[0] == 205000.0
assert parse_amount("Rs. 5,01,758/-")[0] == 501758.0 and parse_amount("Nil") == (0.0, None)
assert parse_amount("71.06 per hour")[0] == 71.06 and parse_amount("as per Act") == (None, None)

# F1's reviewed salary table (truth block), monthly + annual: must reconcile on every check.
T = [("Basic", "earning", 17139, 205668), ("HRA", "earning", 6856, 82272), ("LTA", "earning", 0, 0),
     ("Flexi", "earning", 10282, 123384), ("Sub Total (A)", "gross_total", 34277, 411324),
     ("PF Employee", "deduction", 2057, 24684), ("ESIC", "deduction", 0, 0), ("PT", "deduction", 200, 2400),
     ("Care Fund", "deduction", 20, 240), ("Income Tax", "deduction", 0, 0), ("Sub Total (B)", "deduction_total", 2277, 27324),
     ("Insurance", "benefit", 1678, 20136), ("Sub Total (C)", "subtotal", 1678, 20136),
     ("PF Employer", "employer_contribution", 2057, 24684), ("Gratuity", "employer_contribution", 0, 0),
     ("Sub Total (D)", "subtotal", 2057, 24684), ("Net (A-B)", "net", 32000, 384000),
     ("CTC Fixed (A+C+D)", "ctc", 38012, 456144)]
rows = [[l, "Annexure", c, "monthly", f"{m:,}", False] for l, c, m, _ in T] + \
       [[l, "Annexure", c, "annual", f"{a:,}", False] for l, c, _, a in T] + \
       [["Variable Pay", "Annexure", "variable", "annual", "45,614", False],
        ["CTC incl. variable", "Annexure", "ctc", "annual", "5,01,758", False]]
f1_text = " ".join(f"{m:,} {a:,}" for _, _, m, a in T) + " 45,614 5,01,758"
res = reconcile(rows, text=f1_text, text_layer=True)
assert {c: v["status"] for c, v in res["checks"].items()} == \
    {"C1": "pass", "C2": "pass", "C3": "pass", "C4": "pass", "C5": "pass", "C6": "pass", "C7": "skip"}, res["checks"]
# Real F1 transcription quirks: "Sub Total (A)" labelled subtotal; variable printed 0 monthly
# (annual-only); "CTC incl. variable" monthly printed "NA" (blank, not zero).
_SEC = {"earning": "A", "gross_total": "A", "deduction": "B", "deduction_total": "B", "benefit": "C",
        "employer_contribution": "D"}
_SUB = {"Sub Total (A)": "A", "Sub Total (B)": "B", "Sub Total (C)": "C", "Sub Total (D)": "D"}
quirk = [[l, _SUB.get(l) or _SEC.get(c, "Summary"), "subtotal" if l == "Sub Total (A)" else c, p, v, h]
         for l, s, c, p, v, h in rows] + \
        [["Variable Pay", "Annexure", "variable", "monthly", "0", False],
         ["CTC incl. variable", "Annexure", "ctc", "monthly", "NA", False]]
qres = reconcile(quirk, text=f1_text + " 0", text_layer=True)
assert all(qres["checks"][c]["status"] == "pass" for c in ("C1", "C2", "C3", "C4", "C5", "C6")), qres["checks"]
frm = reconcile([["EPF", "B", "deduction", "monthly", "12% of Applicable PF Wage", False],
                 ["P. Tax", "B", "deduction", "monthly", "As Applicable", False]], text="", text_layer=True)
assert frm["checks"]["C1"]["status"] != "fail" and {r["status"] for r in frm["rows"]} == {"formula"}
bad = [r[:] for r in rows]; bad[16][4] = "33,000"                       # monthly net altered
assert reconcile(bad, text=f1_text + " 33,000")["checks"]["C5"]["status"] == "fail"
miss = reconcile(bad, text=f1_text)                                    # 33,000 not in the PDF text
assert miss["checks"]["C5"]["status"] == "unconfirmed" and miss["miscopied"] == ["Net (A-B)"]
hand = reconcile([["CTC", "Annexure", "ctc", "annual", "14,000", True],
                  ["Gross", "Annexure", "gross_total", "annual", "12,000", False]], photo=True, text_layer=False)
assert hand["verify_image"] and hand["checks"]["C6"]["status"] == "unconfirmed"
assert [f.code for f in sal_findings(hand, shadow=True)] == ["SAL_VERIFY_IMAGE"]
assert sal_findings(hand, shadow=True)[0].severity == "info"            # shadow never touches the verdict
assert sal_findings(hand, shadow=False)[0].severity == "yellow"

# 8. Stage C: employment-type enum + evidence guard, page labels, embedded e-sign.
import os
import native_scorer as NS
from app.esign import check as esign_check
ef = ExtractedFields(employment_type="Contract/Fixed-term", employment_type_evidence="appoint you for a fixed term")
assert F.normalize_employment(ef, "We appoint you for a   fixed term of 11 months") is None and ef.employment_type == "Fixed-Term"
ef = ExtractedFields(employment_type="Permanent", employment_type_evidence=None)      # inferred, no evidence
assert F.normalize_employment(ef, "PF and gratuity as per Act") and ef.employment_type == "Not stated"
ef = ExtractedFields(employment_type="Permanent", employment_type_evidence="on probation for six months ... confirmation of your services")
assert F.normalize_employment(ef, "You will be on probation for Six Months. Extension of probation / confirmation of your services") is None
assert ef.employment_type == "Permanent"                                              # "..." joins two passages
ef = ExtractedFields(employment_type="Fixed-Term", employment_type_evidence="shall come to an end automatically on 31-12-2026")
assert F.normalize_employment(ef, "shall come to an endautomatically on 31-12-2026") is None   # merged words
ef = ExtractedFields(employment_type="Permanent", employment_type_evidence="permanent employee of the company")
assert F.normalize_employment(ef, "PF and gratuity as per Act") and ef.employment_type == "Not stated"  # made-up quote
rp = RawPDFData(page_count=5, rendered_page_numbers=[1, 2, 5], rendered_pages=["a", "b", "c"])
settings.findings_v2, settings.stage_c = True, True
try:
    assert NS._page_labels(rp) == ["[Page 1 of 5]", "[Page 2 of 5]", "[Page 5 of 5]"]
    assert "has 5 page(s)" in NS._page_note(rp) and "employment_type_evidence" in NS._system()
finally:
    settings.findings_v2, settings.stage_c = False, False
assert NS._page_labels(rp) == [] and NS._page_note(rp) == ""                         # switch off: unchanged
assert esign_check(b"%PDF-1.4 no signature here") == []
_f2 = None
if os.getenv("FIXTURE_DIR"):          # the real signed fixture (F2), when the local folder is set
    try:
        import run_native
        _f2 = open(run_native.find_pdf("8bf7053c95ac7edabe866a0e91f85d56ac31188585c968266329ec421e9b5b70"), "rb").read()
    except FileNotFoundError:
        pass
if _f2:
    s = esign_check(_f2)[0]
    assert s["covers_file"] and s["digest_ok"] and s["self_issued"] and s["signer"]
    t = bytearray(_f2); t[len(_f2) // 4] ^= 1
    assert esign_check(bytes(t))[0]["digest_ok"] is False                              # altered -> red
    assert esign_check(_f2 + b"\n%x\n")[0]["covers_file"] is False                     # appended -> yellow

# 9. Stage C online check: official site found independently; contacts compared locally.
import app.checker as CK
_saved = (CK._official_domain, CK._site_text, CK._try_dns_guess, CK._try_wikipedia, CK._try_duckduckgo)
CK._official_domain = lambda name: ("acme-group.com", "wikidata")
CK._site_text = lambda d: "Head office: 4th Floor, Andheri East, Mumbai 400 069. Tel +91 22 4000 1234"
try:
    c = CK.verify_contacts("Acme Group India Pvt Ltd", "acme-group.co.in", "022-40001234", "Andheri East, Mumbai 400069")
    assert c["domain_match"] and c["phone_on_site"] and c["pin_on_site"]           # .co.in subsidiary = same brand
    c = CK.verify_contacts("Acme Group India Pvt Ltd", "acme-careers.in", "98480 12345", "Pune 411001")
    assert c["domain_match"] is False and c["phone_on_site"] is False and c["pin_on_site"] is False
    settings.findings_v2, settings.stage_c = True, True
    CK._try_dns_guess = lambda n: CompanyOnlineResult(found=True, score=4, note="DNS-guess hit: acme.com resolves")
    CK._try_wikipedia = CK._try_duckduckgo = lambda n, e: None
    assert CK._presence("Acme Widgets", None).found is False                         # guess is never "found"
    co = CompanyOnlineResult(found=True, checked=True, contact=c)
    fs = F.collect_findings(fields=ExtractedFields(company_name="Acme", company_domain="acme-careers.in"),
                            raw=RawPDFData(full_text="x"), analysis=analysis.model_copy(update={"flags": []}),
                            dns=DnsResult(domain="acme-careers.in", dns_valid=True, mx_records_exist=True),
                            company_online=co, date_logic={}, salary_math={}, completeness=1.0, template_found=[],
                            has_conservative=False, online_unverifiable=False, total_raw=90, as_of=datetime(2026, 11, 23))
    codes = {f.code: f.severity for f in fs}
    assert codes.get("DOMAIN_NOT_OFFICIAL") == "yellow" and codes.get("CONTACT_NOT_ON_SITE") == "yellow"
finally:
    CK._official_domain, CK._site_text, CK._try_dns_guess, CK._try_wikipedia, CK._try_duckduckgo = _saved
    settings.findings_v2, settings.stage_c = False, False
assert CK._presence.__name__ == "_presence"

# 10. Sonnet 5.5 request shape (fake client, no API call): thinking OFF, no fallback, 16k ceiling,
#     text blocks only, refusal / truncation surfaced, the answering model recorded.
from types import SimpleNamespace as _NS
import app.ai_client as AC
from app.ai_client import no_thinking
assert no_thinking("claude-sonnet-5-5") == {"thinking": {"type": "between_tools"}, "output_config": {"effort": "high"}}
assert no_thinking("claude-sonnet-4-6") == {}                                   # rollback model: nothing extra
_sent = {}


def _fake(stop, content):
    class _C:
        class messages:
            @staticmethod
            def create(**kw):
                _sent.clear(); _sent.update(kw)
                return _NS(model=kw["model"], stop_reason=stop, stop_details=_NS(category="cyber") if stop == "refusal" else None,
                           content=content, usage=_NS(input_tokens=10, output_tokens=5,
                                                      cache_creation_input_tokens=0, cache_read_input_tokens=0))
    return _C()


_saved_client, _saved_model = AC._client, NS.NATIVE_MODEL
NS.NATIVE_MODEL = "claude-sonnet-5-5"
try:
    AC._client = _fake("end_turn", [_NS(type="thinking", thinking=""), _NS(type="text", text=json.dumps(reply))])
    f5, a5, u5 = NS.score_native(RawPDFData(full_text="offer letter"))
    assert _sent["thinking"] == {"type": "between_tools"} and _sent["max_tokens"] == 16000
    assert "fallbacks" not in _sent and "betas" not in _sent and "extra_body" not in _sent
    assert u5["model"] == "claude-sonnet-5-5" and f5.company_name == "X" and not a5.analysis_failed
    AC._client = _fake("refusal", [])
    _, a6, _ = NS.score_native(RawPDFData(full_text="offer letter"))
    assert a6.analysis_failed and "declined" in a6.summary and "cyber" in a6.summary
    AC._client = _fake("max_tokens", [_NS(type="text", text='{"extracted": {')])
    _, a7, _ = NS.score_native(RawPDFData(full_text="offer letter"))
    assert a7.analysis_failed and "cut off" in a7.summary
finally:
    AC._client, NS.NATIVE_MODEL = _saved_client, _saved_model

# 11. Endpoint smoke test: POST /analyze end to end (fake Claude, no Supabase, all switches on).
#     Catches wiring bugs the unit tests can't see (e.g. a route shadowing an imported name).
import fitz as _fitz
from fastapi.testclient import TestClient
_doc = _fitz.open(); _doc.new_page().insert_text((72, 72), "Offer Letter. Dear Ravi Kumar, we offer you the role.")
_pdf = _doc.tobytes()
os.environ.update(SUPABASE_URL="", SUPABASE_SERVICE_ROLE_KEY="")
import db as _db
_db.SUPABASE_URL = _db.SUPABASE_KEY = ""
settings.findings_v2, settings.salary_v2, settings.stage_c = True, "on", True
AC._client = _fake("end_turn", [_NS(type="text", text=json.dumps(reply))])
try:
    import main_native
    _r = TestClient(main_native.app).post("/analyze", files={"file": ("t.pdf", _pdf, "application/pdf")})
    assert _r.status_code == 200 and _r.headers["content-type"].startswith("application/json"), _r.text[:300]
    _j = _r.json()
    assert _j["model"] and "next_step" not in _j and "report" not in _j
finally:
    AC._client = _saved_client
    settings.findings_v2, settings.salary_v2, settings.stage_c = False, "off", False

print("OK - all core checks passed")

# ── metadata marker + no-date note + acceptance-blank exclusion (2026-11-30) ──
import native_prep as _NP
import fitz
_d = fitz.open(); _d.new_page().insert_text((50, 80), "Signature: ________\nDate: ______")
_d.set_metadata({"author": "HR", "subject": "SPECIMEN - not a real offer"}); _mb = _d.tobytes()
_mm = _extract_metadata(_mb, RawPDFData())
assert _mm.marker and _mm.marker.lower() == "specimen" and not _mm.created_date, _mm
assert _NP._rescan_placeholders(_NP._page_texts(_mb)) == [], "acceptance blanks must not count as placeholders"
assert _NP._rescan_placeholders(["Dear {{candidate_name}},"]), "real placeholders must still be caught"
print("OK - metadata marker / acceptance-blank checks passed")

# ── claimed company domain that does not exist -> RED (DOMAIN_FAKE), typo guard, timeout (2026-11-30) ──
# No network: DnsResult is built by hand.
from app import findings as _F
from app.models import ExtractedFields as _EF, CompanyOnlineResult as _COR, DnsResult as _DNS
from datetime import datetime as _dt
def _codes(text, dom, valid=False, err=False, hr=None):
    settings.findings_v2 = True
    try:
        fs = _F.collect_findings(fields=_EF(company_name="X Pvt Ltd", company_domain=dom, hr_email=hr),
            raw=RawPDFData(full_text=text), analysis=analysis.model_copy(update={"flags": []}),
            dns=_DNS(domain=dom, dns_valid=valid, mx_records_exist=valid, lookup_error=err,
                     note="domain does not exist (NXDOMAIN)" if not (valid or err) else "timeout"),
            company_online=_COR(checked=True), date_logic={}, salary_math={}, completeness=1.0,
            template_found=[], has_conservative=False, online_unverifiable=err, total_raw=78,
            as_of=_dt(2026, 11, 30))
    finally:
        settings.findings_v2 = False
    return {f.code: f.severity for f in fs}
_rv = "www.ravenstoneanalytics.in | hr@ravenstoneanalytics.in"
_c = _codes(_rv, "ravenstoneanalytics.in")
assert _c.get("DOMAIN_FAKE") == "red" and "DOMAIN_NO_DNS" not in _c, _c            # 1. Ravenstone -> red
assert _F.derive_verdict([_F._f("DOMAIN_FAKE", "x")])[0] == "SUSPICIOUS"
_c = _codes("hr@vertexgroupofcomapnies.com  www.vertexgroupofcompanies.com", "vertexgroupofcomapnies.com")
assert _c.get("DOMAIN_NO_DNS") == "yellow" and "DOMAIN_FAKE" not in _c, _c         # 2. typo -> yellow
_c = _codes("Contact: acme.hr@gmail.com", None)
assert "DOMAIN_FAKE" not in _c and "DOMAIN_NO_DNS" not in _c, _c                    # 3. Gmail only -> no domain flag
_c = _codes(_rv, "ravenstoneanalytics.in", err=True)
assert "DOMAIN_FAKE" not in _c and "DOMAIN_NO_DNS" not in _c, _c                    # 4. DNS timeout -> no domain flag
_c = _codes("Visit www.ravenstoneanalytics.in  hr: acme.hr@gmail.com", "ravenstoneanalytics.in")
assert _c.get("DOMAIN_NO_DNS") == "yellow" and "DOMAIN_FAKE" not in _c, _c         # website only -> yellow
print("OK - fake-domain checks passed")

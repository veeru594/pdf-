"""Free check of the rules that went wrong before. Run from native/: python test_basics.py
Makes no API calls and needs no internet."""
import os
from datetime import datetime
from types import SimpleNamespace as N

os.environ.update(FINDINGS_V2="1", STAGE_C="1", SALARY_V2="on")
import fitz
from fastapi.testclient import TestClient
import main_native
from app import ai_client, checker, findings as F
from app.models import AIAnalysisResult, ExtractedFields, RawPDFData
from app.rules import compute_date_logic
from native_scorer import _json


def _no_api(*a, **k):
    raise AssertionError("test tried to make a paid call")


ai_client.get_client = main_native.score_native = _no_api


def verdict(score, offer="2026-11-13", join="2026-11-20", hr="A B"):
    f = ExtractedFields(company_name="X", offer_date=offer, joining_date=join, hr_name=hr)
    raw = RawPDFData(full_text="Dear A,")
    raw.metadata.author, raw.metadata.created_date = "x", "2026-11-25"
    fs = F.collect_findings(
        fields=f, raw=raw, analysis=AIAnalysisResult(), completeness=.9, template_found=[],
        dns=N(domain="x.com", dns_valid=True, lookup_error=False, mx_records_exist=True, note=""),
        company_online=N(checked=True, found=True, note="", contact={}), date_logic=compute_date_logic(f),
        salary_math={}, has_conservative=False, online_unverifiable=False, total_raw=score, as_of=datetime(2026, 12, 3))
    return F.derive_verdict(fs)[0]


# verdicts
assert verdict(85) == "LEGITIMATE"
assert verdict(73) == "MANUAL REVIEW"                                   # LEGITIMATE means 80+
assert verdict(85, hr=None) == "MANUAL REVIEW"                          # nobody signed it
assert verdict(85, offer="2026-11-22") == "MANUAL REVIEW"               # issued 2 days after joining: not a reject
assert verdict(85, offer="2026-11-22", join="2025-11-20") == "SUSPICIOUS"

# two names in one letter: only real people count
block = "MEERA\nLake Road, Mysuru 570001\nSub: Appointment\nDear ARJUN RAO"
assert not F.name_mismatch("WELCOME TO WIPRO\nPune, 411001\nDear Sita", set())
assert F.name_mismatch("To: Rohan Mehta\nDear Priya,", set())
assert not F.name_mismatch(block, set()) and F.name_mismatch(block, set(), loose=True)

# company names and addresses
assert checker._domain_is_short_name("infinx.com", "Infinx Technology Solutions Pvt. Ltd.")
assert checker._domain_is_short_name("quesscorp.com", "QUESS Corp Limited")
assert not checker._domain_is_short_name("compass-group.com", "Compass India Food Services Pvt Ltd")
assert not checker._public_host("169.254.169.254") and not checker._public_host("localhost")

# AI reply parsing
assert _json('{"a": [1, 2,],}') == {"a": [1, 2]}
assert _json('ok {"a": 1} note {x}') == {"a": 1}
assert _json('{"a": "line\nbreak"}') and _json("no json") is None

# unreadable files
web = TestClient(main_native.app)
assert web.get("/").status_code == 200
doc = fitz.open(); doc.new_page()
locked = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="1", owner_pw="2")
up = lambda data: web.post("/analyze", files={"file": ("a.pdf", data, "application/pdf")})
assert "password" in up(locked).json()["detail"]
assert "not a readable PDF" in up(b"hello").json()["detail"]
print("ALL OK")

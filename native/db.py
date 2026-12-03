"""
db.py — Supabase persistence for the native pipeline. Native-only; app/ stays
untouched/identical to production's copy.

Stores the AnalysisResult + generated report files so they survive a redeploy
(Render's filesystem is ephemeral). NOT the original uploaded PDF — reports-only
retention, decided deliberately to minimise candidate PII kept in the cloud.

If SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY aren't set (e.g. local dev without
a Supabase project), every function here is a no-op so the pipeline still runs
against local disk only.
"""
import os
import uuid
import logging
from pathlib import Path
from typing import Optional

import requests
from dotenv import load_dotenv

from app.models import AnalysisResult

logger = logging.getLogger(__name__)

# Explicit path (not ambient os.environ) — app/config.py's Settings resolves
# ".env" relative to CWD, which is wrong when this process is launched from
# the repo root instead of native/. Load native/.env by absolute path so
# these vars are found regardless of how/where the process was started.
load_dotenv(Path(__file__).resolve().parent / ".env")

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
BUCKET = "reports"

_client = None


def _get_client():
    global _client
    if not SUPABASE_URL or not SUPABASE_KEY:
        return None
    if _client is None:
        from supabase import create_client
        _client = create_client(SUPABASE_URL, SUPABASE_KEY)
    return _client


def _upload_raw(path: str, data: bytes, content_type: str) -> str:
    """Direct REST upload, bypassing storage3's upload() — that client (as of
    2.31.0) doesn't reliably pass content-type through for bytes payloads,
    so every file lands as text/plain regardless of what's requested (verified
    directly against the API). The request's own Content-Type header IS
    honoured by Supabase's Storage API for a raw-body upload, so this works.
    Returns the public URL."""
    url = f"{SUPABASE_URL}/storage/v1/object/{BUCKET}/{path}"
    resp = requests.post(
        url, data=data,
        headers={
            "Authorization": f"Bearer {SUPABASE_KEY}",
            "apikey": SUPABASE_KEY,
            "Content-Type": content_type,
            "x-upsert": "true",
        },
        timeout=30,
    )
    resp.raise_for_status()
    return f"{SUPABASE_URL}/storage/v1/object/public/{BUCKET}/{path}"


def save_analysis(result: AnalysisResult, file_name: str, html: str, pdf_bytes: bytes,
                   usage: Optional[dict] = None) -> dict:
    """Upload the HTML+PDF report to Storage and insert one analyses row.
    Returns {"report_url": ..., "report_pdf_url": ...} (empty strings if
    Supabase isn't configured or the save fails — never raises, scoring must
    not fail because persistence did)."""
    client = _get_client()
    if client is None:
        return {"report_url": "", "report_pdf_url": ""}

    row_id = str(uuid.uuid4())
    html_path = f"{row_id}.html"
    pdf_path = f"{row_id}.pdf"
    try:
        _upload_raw(html_path, html.encode("utf-8"), "text/html; charset=utf-8")
        _upload_raw(pdf_path, pdf_bytes, "application/pdf")
        report_pdf_url = f"/report/{row_id}.pdf"
        # HTML is served through native's own /report/{id}.html, not Supabase's
        # public URL directly — Supabase forces Content-Type: text/plain on any
        # object it detects as HTML (anti-XSS: a public bucket must not be usable
        # to host attacker HTML that executes under Supabase's own domain). The
        # bytes stored are correct; only the served header is overridden, on
        # every endpoint, authenticated or not (verified directly against the
        # API). Our own backend built + HTML-escaped this content, so it can
        # legitimately re-serve it with the real content-type.
        report_url = f"/report/{row_id}.html"

        client.table("analyses").insert({
            "id": row_id,
            "file_name": file_name,
            "verdict": result.verdict,
            "verdict_color": result.verdict_color,
            "overall_score": result.overall_score,
            "recommended_action": result.recommended_action,
            "summary": result.summary,
            "score_breakdown": result.score_breakdown.model_dump(),
            "flags": [f.model_dump() for f in result.flags],
            "letter_summary": result.letter_summary,
            "penalties": result.penalties,
            "image_details": result.image_details,
            "hard_gate_triggered": result.hard_gate_triggered,
            "hard_gate_reason": result.hard_gate_reason,
            "processing_time_ms": result.processing_time_ms,
            "file_size_kb": result.file_size_kb,
            "usage": usage or {},
            "report_html_path": report_url,
            "report_pdf_path": report_pdf_url,
        }).execute()

        return {"report_url": report_url, "report_pdf_url": report_pdf_url}
    except Exception:
        logger.exception("[SUPABASE] save_analysis failed — report still returned inline")
        return {"report_url": "", "report_pdf_url": ""}


def fetch_report(name: str) -> Optional[bytes]:
    """Fetch a stored report's raw bytes ("<id>.html" or "<id>.pdf") for /report/ to
    re-serve with the correct Content-Type. Works with a private bucket. None if not
    found/configured/failed."""
    if not SUPABASE_URL or not SUPABASE_KEY:
        return None
    try:
        resp = requests.get(
            f"{SUPABASE_URL}/storage/v1/object/{BUCKET}/{name}",
            headers={"Authorization": f"Bearer {SUPABASE_KEY}", "apikey": SUPABASE_KEY},
            timeout=30,
        )
        return resp.content if resp.status_code == 200 else None
    except Exception:
        logger.exception("[SUPABASE] fetch_report failed")
        return None


def list_analyses(limit: int = 50, offset: int = 0) -> list[dict]:
    """Most recent analyses first, for the history view. Empty list if
    Supabase isn't configured or the query fails."""
    client = _get_client()
    if client is None:
        return []
    try:
        resp = (client.table("analyses")
                .select("id,created_at,file_name,verdict,verdict_color,overall_score,"
                        "recommended_action,report_html_path,report_pdf_path")
                .order("created_at", desc=True)
                .range(offset, offset + limit - 1)
                .execute())
        rows = resp.data or []
        for r in rows:   # older rows stored a public storage link
            if r.get("report_pdf_path"):
                r["report_pdf_path"] = f"/report/{r['id']}.pdf"
        return rows
    except Exception:
        logger.exception("[SUPABASE] list_analyses failed")
        return []

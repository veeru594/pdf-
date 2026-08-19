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
        client.storage.from_(BUCKET).upload(
            html_path, html.encode("utf-8"), {"content-type": "text/html"})
        client.storage.from_(BUCKET).upload(
            pdf_path, pdf_bytes, {"content-type": "application/pdf"})
        report_url = client.storage.from_(BUCKET).get_public_url(html_path)
        report_pdf_url = client.storage.from_(BUCKET).get_public_url(pdf_path)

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
        return resp.data or []
    except Exception:
        logger.exception("[SUPABASE] list_analyses failed")
        return []

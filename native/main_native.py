"""
main_native.py — NATIVE (regex-free) OfferVerify server. Self-contained.

A simple "drop a letter → process → save report" window. ONE Claude call
extracts the fields AND scores the 8 pillars (native_scorer.score_native); the
shared forensics / DNS-web / gates / score-clamp / report rendering are reused
from app/ so the parameters & rules are IDENTICAL to production.

Shared with production: ONLY the .env (API key + model) and the scoring rules.
Separate from production: its own frontend, its own saved_reports/, its own port.
No inbox, no batch, no cron — just upload + analyze + save.

Run:  ./.venv/Scripts/python.exe native/main_native.py   ->  http://localhost:8004
"""
import sys, time, asyncio, logging, traceback
from pathlib import Path

HERE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE_DIR))

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, Response

from app.config import settings
from app.models import AnalysisResult
from app.pdf_reader import read_pdf
from app.ai_client import analyze_images
from app.checker import check_domain, check_company_online
from app.rules import (
    compute_date_logic, compute_salary_math, compute_completeness, compute_final_score,
)
from app.report_writer import _build_html, _report_filename
from native_scorer import score_native, NATIVE_MODEL, cost_usd
import hashlib, json as _json
from native_prep import prepare_native
from pdf_report import build_pdf, sections_html, report_html as build_report_html   # the route below is also named report_html
import db as supabase_db

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)

PORT = 8004
HERE = Path(__file__).resolve().parent
STATIC_DIR = HERE / "static"
REPORTS_DIR = HERE / "saved_reports"
REPORTS_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title=f"{settings.app_name} — NATIVE (regex-free)", version=settings.app_version)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["POST", "GET"], allow_headers=["*"])

# native-only static + reports (separate from production)
app.mount("/saved-reports", StaticFiles(directory=str(REPORTS_DIR)), name="saved-reports")


@app.get("/")
def home():
    f = STATIC_DIR / "index.html"
    return FileResponse(str(f)) if f.exists() else {"message": "native UI missing"}


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(status_code=204)


@app.get("/health")
def health():
    return {"status": "ok", "service": "OfferVerify NATIVE (regex-free)",
            "port": PORT, "model": NATIVE_MODEL, "findings_v2": settings.findings_v2,
            "salary_v2": settings.salary_v2, "stage_c": settings.stage_c}


async def _run_native(file_bytes: bytes, file_name: str, file_size_kb: int, start: float) -> tuple[AnalysisResult, dict]:
    t = {}
    t0 = time.time()
    raw = read_pdf(file_bytes)
    t["read_pdf_incl_ocr"] = time.time() - t0
    if not raw.full_text.strip():
        raise HTTPException(422, "Could not extract text from PDF — may be a scanned image.")
    prepare_native(file_bytes, raw)  # FIX 1 footer dedup + FIX 2 placeholder exclusions

    # THE ONE CALL: extract + score 8 pillars (no regex)
    t0 = time.time()
    fields, analysis, usage = await asyncio.to_thread(score_native, raw)
    t["claude_scoring"] = time.time() - t0
    images = analyze_images(raw)
    t0 = time.time()

    dns, company_online, date_logic, salary_math, completeness = await asyncio.gather(
        asyncio.to_thread(check_domain,         fields.company_domain or ""),
        asyncio.to_thread(check_company_online, fields.company_name, fields.company_domain,
                          fields.company_phone, fields.company_address),
        asyncio.to_thread(compute_date_logic,   fields),
        asyncio.to_thread(compute_salary_math,  fields),
        asyncio.to_thread(compute_completeness, fields, raw),
    )
    t["checks_dns_web"] = time.time() - t0
    t0 = time.time()
    result = compute_final_score(
        fields=fields, raw=raw, company_online=company_online, dns=dns,
        analysis=analysis, images=images, date_logic=date_logic,
        salary_math=salary_math, completeness=completeness,
        file_name=file_name, file_size_kb=file_size_kb,
        processing_time_ms=int((time.time() - start) * 1000),
    )
    t["rules"] = time.time() - t0
    result.model = usage.get("model", "")
    usage = {k: v for k, v in usage.items() if k != "raw_reply"}
    usage["ocr"] = raw.ocr_usage
    usage["cost_usd"] = round(cost_usd(usage) + cost_usd(raw.ocr_usage), 4)
    usage["timings_s"] = {k: round(v, 1) for k, v in t.items()}
    logger.info(f"[NATIVE COST] {usage}")
    return result, usage


@app.post("/analyze")
async def analyze(file: UploadFile = File(...)):
    if file.content_type not in ["application/pdf", "application/octet-stream"]:
        raise HTTPException(400, f"Expected PDF, got {file.content_type}")
    data = await file.read()
    if not data:
        raise HTTPException(400, "Empty file received")
    if len(data) > settings.max_file_size_mb * 1024 * 1024:
        raise HTTPException(400, f"File too large — max {settings.max_file_size_mb} MB")

    key = _cache_key(data)
    hit = _cache_get(key)
    if hit:
        logger.info(f"[NATIVE CACHE HIT] {key[:16]} - same file already checked today, no API call")
        return JSONResponse({**hit, "cached": True})

    start = time.time()
    try:
        result, usage = await _run_native(data, file.filename or "unknown.pdf", len(data) // 1024, start)
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(500, f"Native pipeline error: {e}")

    src = file.filename or "unknown.pdf"
    html = build_report_html(result, src) if result.report else _build_html(result, src)
    pdf_bytes = build_pdf(result, src)

    # Supabase is the durable store (survives a redeploy). Local disk is only
    # a fallback for zero-setup local dev when SUPABASE_URL isn't configured —
    # it does NOT write when Supabase already has it, so saved_reports/ stays
    # empty on a real (Supabase-backed) deployment.
    remote = await asyncio.to_thread(
        supabase_db.save_analysis, result, src, html, pdf_bytes, usage)
    report_url, report_pdf_url = remote["report_url"], remote["report_pdf_url"]

    if not report_url:
        try:
            stem = _report_filename(src, result).rsplit(".", 1)[0]
            (REPORTS_DIR / f"{stem}.html").write_text(html, encoding="utf-8")
            (REPORTS_DIR / f"{stem}.pdf").write_bytes(pdf_bytes)
            report_url, report_pdf_url = f"/saved-reports/{stem}.html", f"/saved-reports/{stem}.pdf"
            logger.info(f"[NATIVE] Supabase not configured — report saved locally: {stem}.html + .pdf")
        except Exception:
            logger.exception("[NATIVE] could not save local report copy")

    payload = result.model_dump()
    payload["report_url"] = report_url
    payload["report_pdf_url"] = report_pdf_url
    payload["report_sections_html"] = sections_html(result)
    _cache_put(key, payload)
    return JSONResponse(payload)


# ── File-hash result cache ─────────────────────────────────────────────
# Key = file sha256 + today's date + model + switches, so a re-upload of the same file
# the same day returns the stored result (no Claude call), while a new day re-checks
# (offer age changes) and a config change never serves a stale result.
# ponytail: memory + local disk; on Render the disk is wiped on redeploy, which is fine.
CACHE_DIR = HERE / "reports" / "result_cache"     # git-ignored (reports/)
_MEM: dict = {}


def _cache_key(data: bytes) -> str:
    from datetime import date
    cfg = f"{NATIVE_MODEL}|{settings.findings_v2}|{settings.salary_v2}|{settings.stage_c}|{date.today()}"
    return hashlib.sha256(data).hexdigest() + "-" + hashlib.sha256(cfg.encode()).hexdigest()[:12]


def _cache_get(key: str):
    if key in _MEM:
        return _MEM[key]
    p = CACHE_DIR / f"{key}.json"
    try:
        return _json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except Exception:
        return None


def _cache_put(key: str, payload: dict) -> None:
    if len(_MEM) > 200:
        _MEM.clear()
    _MEM[key] = payload
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        (CACHE_DIR / f"{key}.json").write_text(_json.dumps(payload, default=str), encoding="utf-8")
    except Exception:
        logger.exception("[NATIVE] result cache write failed (non-fatal)")


@app.get("/history")
def history(limit: int = 50, offset: int = 0):
    """Past processed letters, most recent first. Backed by Supabase — empty
    list if it isn't configured (e.g. local dev)."""
    return {"items": supabase_db.list_analyses(limit=limit, offset=offset)}


@app.get("/report/{report_id}.html")
def report_html(report_id: str):
    """Re-serves a Supabase-stored HTML report with the real Content-Type —
    see db.fetch_report_html for why this proxy exists (Supabase forces
    text/plain on stored HTML at every endpoint, public or authenticated)."""
    body = supabase_db.fetch_report_html(report_id)
    if body is None:
        raise HTTPException(404, "Report not found")
    return Response(content=body, media_type="text/html; charset=utf-8")


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")

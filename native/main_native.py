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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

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
from native.native_scorer import score_native, NATIVE_MODEL
from native.native_prep import prepare_native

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
            "port": PORT, "model": NATIVE_MODEL}


async def _run_native(file_bytes: bytes, file_name: str, file_size_kb: int, start: float) -> AnalysisResult:
    raw = read_pdf(file_bytes)
    if not raw.full_text.strip():
        raise HTTPException(422, "Could not extract text from PDF — may be a scanned image.")
    prepare_native(file_bytes, raw)  # FIX 1 footer dedup + FIX 2 placeholder exclusions

    # THE ONE CALL: extract + score 8 pillars (no regex)
    fields, analysis, usage = await asyncio.to_thread(score_native, raw)
    logger.info(f"[NATIVE COST] {usage}")
    images = analyze_images(raw)

    dns, company_online, date_logic, salary_math, completeness = await asyncio.gather(
        asyncio.to_thread(check_domain,         fields.company_domain or ""),
        asyncio.to_thread(check_company_online, fields.company_name, fields.company_domain),
        asyncio.to_thread(compute_date_logic,   fields),
        asyncio.to_thread(compute_salary_math,  fields),
        asyncio.to_thread(compute_completeness, fields, raw),
    )
    return compute_final_score(
        fields=fields, raw=raw, company_online=company_online, dns=dns,
        analysis=analysis, images=images, date_logic=date_logic,
        salary_math=salary_math, completeness=completeness,
        file_name=file_name, file_size_kb=file_size_kb,
        processing_time_ms=int((time.time() - start) * 1000),
    )


@app.post("/analyze")
async def analyze(file: UploadFile = File(...)):
    if file.content_type not in ["application/pdf", "application/octet-stream"]:
        raise HTTPException(400, f"Expected PDF, got {file.content_type}")
    data = await file.read()
    if not data:
        raise HTTPException(400, "Empty file received")
    if len(data) > settings.max_file_size_mb * 1024 * 1024:
        raise HTTPException(400, f"File too large — max {settings.max_file_size_mb} MB")

    start = time.time()
    try:
        result = await _run_native(data, file.filename or "unknown.pdf", len(data) // 1024, start)
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(500, f"Native pipeline error: {e}")

    report_url = ""
    try:
        fname = _report_filename(file.filename or "unknown.pdf", result)
        (REPORTS_DIR / fname).write_text(_build_html(result, file.filename or "unknown.pdf"), encoding="utf-8")
        report_url = f"/saved-reports/{fname}"
        logger.info(f"[NATIVE] report saved: {fname}")
    except Exception:
        logger.exception("[NATIVE] could not save report (result still returned)")

    payload = result.model_dump()
    payload["report_url"] = report_url
    return JSONResponse(payload)


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")

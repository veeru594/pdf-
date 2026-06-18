"""
run_native.py — run the REGEX-FREE (Claude-as-decision-maker) pipeline on a PDF.

Pipeline (only the extraction layer differs from production):
  1. read_pdf            — shared: text, rendered pages, forensics (composite/tamper/metadata)
  2. score_native        — ONE Claude call: extracts fields + scores 8 pillars
  3. DNS + web check     — shared: on Claude's extracted domain
  4. date/salary/complete— shared: deterministic checks on Claude's extraction
  5. compute_final_score — shared: online pillar + gates + score-clamp

Usage:
  ./.venv/Scripts/python.exe native/run_native.py "Some Offer.pdf" ["Another.pdf" ...]
Env:
  NATIVE_MODEL=claude-opus-4-8   # frontier (default = .env claude_model, Sonnet 4.6)
"""
import sys, time, json, logging
from pathlib import Path

# allow `python native/run_native.py` from the project root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.pdf_reader import read_pdf
from app.ai_client import analyze_images
from app.checker import check_domain, check_company_online
from app.rules import (
    compute_date_logic, compute_salary_math, compute_completeness, compute_final_score,
)
from native.native_scorer import score_native, NATIVE_MODEL

logging.basicConfig(level=logging.INFO, format="%(message)s")

# Sonnet 4.6 vs Opus 4.8 per-MTok (USD). cache_write 1.25x in, cache_read 0.1x in.
PRICES = {
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-opus-4-8":   (5.0, 25.0),
}
USD_INR = 86.0


def cost_inr(u: dict) -> float:
    pin, pout = PRICES.get(u["model"], (3.0, 15.0))
    usd = (u["cache_write"] * pin * 1.25 + u["cache_read"] * pin * 0.1
           + u["input"] * pin + u["output"] * pout) / 1_000_000
    return usd * USD_INR


def run_one(path: str) -> dict:
    data = Path(path).read_bytes()
    t0 = time.time()

    raw = read_pdf(data)
    if not raw.full_text.strip():
        raise ValueError("No text layer — scanned image PDF (out of scope for this A/B).")
    from native.native_prep import prepare_native
    prepare_native(data, raw)  # FIX 1 footer dedup + FIX 2 placeholder exclusions

    # ── THE ONE CALL: extraction + 8-pillar scoring ──
    fields, analysis, usage = score_native(raw)
    images = analyze_images(raw)

    # ── shared deterministic layers, on Claude's extraction ──
    dns = check_domain(fields.company_domain or "")
    company_online = check_company_online(fields.company_name, fields.company_domain)
    date_logic = compute_date_logic(fields)
    salary_math = compute_salary_math(fields)
    completeness = compute_completeness(fields, raw)

    result = compute_final_score(
        fields=fields, raw=raw, company_online=company_online, dns=dns,
        analysis=analysis, images=images, date_logic=date_logic,
        salary_math=salary_math, completeness=completeness,
        file_name=Path(path).name, file_size_kb=len(data) // 1024,
        processing_time_ms=int((time.time() - t0) * 1000),
    )
    return {"result": result, "usage": usage, "fields": fields}


def main():
    if len(sys.argv) < 2:
        print(__doc__); sys.exit(1)

    print(f"\nMODEL: {NATIVE_MODEL}  (regex-free / Claude-as-decision-maker)\n" + "=" * 70)
    grand = 0.0
    for path in sys.argv[1:]:
        try:
            out = run_one(path)
        except Exception as e:
            print(f"\n[FAILED] {path}: {e}"); continue
        r, u, f = out["result"], out["usage"], out["fields"]
        inr = cost_inr(u); grand += inr
        print(f"\n■ {Path(path).name}")
        print(f"  VERDICT : {r.verdict}   SCORE: {r.overall_score}/100   ACTION: {r.recommended_action}")
        if r.hard_gate_triggered:
            print(f"  GATE    : {r.hard_gate_reason}")
        print(f"  EXTRACTED: company={f.company_name!r} type={f.employment_type!r} "
              f"phone={f.company_phone!r}")
        print(f"            cand={f.candidate_name!r} offer={f.offer_date} join={f.joining_date} "
              f"ctc={f.salary.ctc_annual}")
        print(f"  PILLARS : " + " ".join(
            f"{k.split('_')[0]}={getattr(r.score_breakdown, k).score:g}"
            for k in ["image_tampering","signature_tampering","text_tampering","date_tampering",
                      "salary_details","grammar_errors","hr_signature_details","company_details","company_online"]))
        print(f"  COST    : in={u['input']} out={u['output']} "
              f"cache_w={u['cache_write']} cache_r={u['cache_read']}  ~Rs {inr:.2f}")
    print("\n" + "=" * 70)
    print(f"TOTAL native cost this run: ~Rs {grand:.2f}")


if __name__ == "__main__":
    main()

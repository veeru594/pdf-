"""
run_native.py — run the REGEX-FREE (Claude-as-decision-maker) pipeline on a PDF.

Pipeline (only the extraction layer differs from production):
  1. read_pdf            — shared: text, rendered pages, forensics (composite/tamper/metadata)
  2. score_native        — ONE Claude call: extracts fields + scores 8 pillars
  3. DNS + web check     — shared: on Claude's extracted domain
  4. date/salary/complete— shared: deterministic checks on Claude's extraction
  5. compute_final_score — shared: online pillar + gates + score-clamp

Every run writes one redacted JSON dump to native/reports/runs/ (git-ignored).

Usage:
  ./.venv/Scripts/python.exe native/run_native.py "Some Offer.pdf" ["Another.pdf" ...]     # PAID
  ./.venv/Scripts/python.exe native/run_native.py --replay <dump.json> [letter.pdf]       # FREE
    replay = re-score the dump's saved LLM reply + saved DNS/online results through the
    current Python layers. No Claude call, no network. PDF found by hash in FIXTURE_DIR if
    not given.
Env:
  NATIVE_MODEL=claude-opus-4-8   # frontier (default = .env claude_model, Sonnet 4.6)
  AS_OF=2026-11-23               # pin "today" for offer-age + future-creation checks
  FIXTURE_DIR=C:/path/outside/repo   # where --replay looks for the PDF
"""
import sys, os, re, json, time, hashlib, logging
import fitz
from datetime import datetime, timezone
from pathlib import Path

# self-contained: native/ carries its own app/ copy, no root dependency
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.pdf_reader import read_pdf
from app.ai_client import analyze_images
from app.checker import check_domain, check_company_online
from app.models import DnsResult, CompanyOnlineResult
from app.rules import (
    compute_date_logic, compute_salary_math, compute_completeness, compute_final_score,
)
from native_scorer import score_native, _parse, NATIVE_MODEL

logging.basicConfig(level=logging.INFO, format="%(message)s")

DUMP_DIR = Path(__file__).resolve().parent / "reports" / "runs"   # git-ignored via reports/
# Vision-OCR text of scanned letters, keyed by file sha256. Contains the letter's own
# text (PII) — local only, git-ignored via reports/. Lets scans replay faithfully and
# saves re-paying for OCR on repeat runs of the same file.
OCR_CACHE = Path(__file__).resolve().parent / "reports" / "ocr_cache"

import app.pdf_reader as _pr
_real_ocr = _pr._ocr_pdf


def _cached_ocr(file_bytes, result):
    p = OCR_CACHE / f"{hashlib.sha256(file_bytes).hexdigest()}.json"
    if p.exists():
        c = json.loads(p.read_text(encoding="utf-8"))
        result.extraction_warnings += c["warnings"]   # same warnings as the live OCR run
        return c["text"]
    n = len(result.extraction_warnings)
    text = _real_ocr(file_bytes, result)
    if text.strip():
        OCR_CACHE.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"text": text, "warnings": result.extraction_warnings[n:]},
                                ensure_ascii=False), encoding="utf-8")
    return text


_pr._ocr_pdf = _cached_ocr   # _extract_text looks it up at call time; service is untouched
PILLARS = ["image_tampering", "signature_tampering", "text_tampering", "date_tampering",
           "salary_details", "grammar_errors", "hr_signature_details", "company_details", "company_online"]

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


def _as_of(s):
    return datetime.strptime(s, "%Y-%m-%d") if s else None


def run_one(path: str, as_of=None, replay: dict = None) -> dict:
    data = Path(path).read_bytes()
    t0 = time.time()

    raw = read_pdf(data, as_of)
    if not raw.full_text.strip() and not replay:
        raise ValueError("No text layer — scanned image PDF (out of scope for this A/B).")
    from native_prep import prepare_native
    prepare_native(data, raw)  # FIX 1 footer dedup + FIX 2 placeholder exclusions

    if replay:
        # FREE: the saved reply + saved network results, through today's Python layers.
        zero = {"model": replay["model"], "cache_write": 0, "cache_read": 0, "input": 0, "output": 0,
                "raw_reply": replay["raw_reply"]}
        fields, analysis, usage = _parse(replay["raw_reply"], zero)
        dns = DnsResult(**replay["dns"])
        company_online = CompanyOnlineResult(**replay["company_online"])
    else:
        # ── THE ONE CALL: extraction + 8-pillar scoring ──
        fields, analysis, usage = score_native(raw)
        dns = check_domain(fields.company_domain or "")
        company_online = check_company_online(fields.company_name, fields.company_domain,
                                              fields.company_phone, fields.company_address)
    images = analyze_images(raw)

    # ── shared deterministic layers, on Claude's extraction ──
    date_logic = compute_date_logic(fields)
    salary_math = compute_salary_math(fields)
    completeness = compute_completeness(fields, raw)

    result = compute_final_score(
        fields=fields, raw=raw, company_online=company_online, dns=dns,
        analysis=analysis, images=images, date_logic=date_logic,
        salary_math=salary_math, completeness=completeness,
        file_name=Path(path).name, file_size_kb=len(data) // 1024,
        processing_time_ms=int((time.time() - t0) * 1000), as_of=as_of,
    )
    return {"result": result, "usage": usage, "fields": fields, "analysis": analysis,
            "dns": dns, "company_online": company_online, "date_logic": date_logic,
            "salary_math": salary_math, "sha256": hashlib.sha256(data).hexdigest(), "raw": raw,
            "page_count": len(fitz.open(stream=data, filetype="pdf"))}


# ── Redaction: names, phones, emails, addresses never reach disk ──────────────
_PII = {"candidate_name": "CANDIDATE_NAME", "hr_name": "HR_NAME", "reporting_to": "REPORTING_TO",
        "company_address": "ADDRESS", "company_phone": "PHONE"}   # emails: _EMAIL below
_NAME_FIELDS = ("candidate_name", "hr_name", "reporting_to")
_EMAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")                    # keep the domain: scoring uses it
_PHONE = re.compile(r"(?<![\w.])(?:\+?91[\s-]?)?(?:[6-9]\d{4}[\s-]?\d{5}|0\d{2,4}[\s-]?\d{6,8})(?![\w.])")


_HONORIFIC = re.compile(r"\b(?:Mr|Ms|Mrs|Miss|Dr|Shri|Smt|Sri|Kum|Kumari)\.?\s+((?:[A-Z][A-Za-z.]+\s?){1,4})")
_DEAR = re.compile(r"\bDear\s+((?:[A-Z][A-Za-z.]+\s?){1,4})")
_TO_LINE = re.compile(r"^\s*To[,:]?\s*\n\s*(?:(?:Mr|Ms|Mrs|Miss|Shri|Smt)\.?\s+)?([A-Za-z][A-Za-z. ]{2,40})$", re.M)
from app.findings import _NOT_NAME as _LETTER_WORDS   # "Offer", "Letter", "Appointment", …
_NOT_NAMES = _LETTER_WORDS | {"dr", "sri", "age", "salary", "joining", "scanned", "camscanner"}


def harvest_names(text: str, keep: str = "") -> set:
    """Person-name words found in the letter itself (addressee, salutation, honorifics,
    a bare 1-4 word line near the top) — catches names the model quoted but didn't
    extract (e.g. a second addressee). Words in `keep` (company name) are never taken."""
    found = []
    for rx in (_HONORIFIC, _DEAR, _TO_LINE):
        found += [m.group(1) for m in rx.finditer(text or "")]
    for line in (text or "").splitlines()[:12]:          # addressee block: a name alone on a line
        core = line.strip(" <>,.:;-()[]")
        if re.fullmatch(r"[A-Za-z.]+(?: [A-Za-z.]+){0,3}", core):
            found.append(core)
    kept = {w.lower() for w in re.findall(r"[A-Za-z]{3,}", keep or "")}
    return {w for s in found for w in re.findall(r"[A-Za-z]{3,}", s)
            if w.lower() not in _NOT_NAMES and w.lower() not in kept}


def redact(text: str, fields, meta=None, letter_text: str = "") -> str:
    # ponytail: regex heuristics, not NER — a name outside an honorific/"Dear"/"To" line
    # that the model also didn't extract can still survive. Add NER if that ever leaks.
    subs = [(w, "«NAME»") for w in harvest_names(letter_text, getattr(fields, "company_name", ""))]
    for k, tag in _PII.items():
        v = (getattr(fields, k, None) or "").strip()
        if len(v) >= 3:
            subs.append((v, f"«{tag}»"))
        if k in _NAME_FIELDS:   # "Dear Ravi" — also each name word on its own
            subs += [(w, f"«{tag}»") for w in re.findall(r"[A-Za-z]{3,}", v) if w[0].isupper() and w.lower() not in _NOT_NAMES]
    for k in ("author", "title"):          # PDF metadata often carries a person's name
        v = (getattr(meta, k, None) or "").strip()
        if len(v) >= 3:
            subs.append((v, f"«PDF_{k.upper()}»"))
    for v, tag in sorted(subs, key=lambda s: -len(s[0])):
        esc = json.dumps(v, ensure_ascii=False)[1:-1]        # match the JSON-escaped form
        text = re.sub(rf"(?<!\w){re.escape(esc)}(?!\w)", tag, text, flags=re.I)
    text = _EMAIL.sub(r"«EMAIL»@\1", text)
    return _PHONE.sub("«PHONE»", text)


def _flag(f, llm: set) -> dict:
    return {"code": f.code, "title": f.title, "text": f.detail, "severity": f.severity,
            "source": f.source or ("llm" if f.title in llm else "code")}


def write_dump(out: dict, as_of=None, replay_of: str = None) -> Path:
    r, u, a = out["result"], out["usage"], out["analysis"]
    llm = {f.title for f in a.flags}
    rec = {
        "file_sha256": out["sha256"],            # no file name: names often carry the candidate
        "model": u["model"], "stop_reason": u.get("stop_reason"),
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "as_of": as_of.strftime("%Y-%m-%d") if as_of else None,
        "replay_of": replay_of,
        "raw_reply": u.get("raw_reply"),
        "extracted": out["fields"].model_dump(),
        "page_count": out["page_count"],
        "pillars": {k: getattr(r.score_breakdown, k).score for k in PILLARS},
        "total": r.overall_score, "label": r.verdict, "action": r.recommended_action,
        "flags": [_flag(f, llm) for f in r.flags],
        "notes": [_flag(f, llm) for f in r.notes],   # findings_v2 info level
        "summary": r.summary,
        "gates": {"hard_gate": r.hard_gate_reason if r.hard_gate_triggered else None,
                  "penalties": r.penalties},
        "salary_math": out["salary_math"], "date_logic": out["date_logic"],
        "salary_check": r.salary_check,   # salary_v2: C1-C7 + per-row status
        "dns": out["dns"].model_dump(), "company_online": out["company_online"].model_dump(),
        "tokens": {k: u[k] for k in ("input", "output", "cache_write", "cache_read")},
        "cost_inr": round(cost_inr(u), 2) if not replay_of else 0.0,
    }
    DUMP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")[:-3]
    tag = "replay" if replay_of else rec["model"]
    p = DUMP_DIR / f"{out['sha256'][:12]}_{tag}_{stamp}.json"
    p.write_text(redact(json.dumps(rec, indent=2, ensure_ascii=False, default=str), out["fields"],
                        out["raw"].metadata, out["raw"].full_text),
                 encoding="utf-8")
    return p


def find_pdf(sha: str) -> str:
    d = os.getenv("FIXTURE_DIR")
    for p in (Path(d).rglob("*.pdf") if d else []):
        if hashlib.sha256(p.read_bytes()).hexdigest() == sha:
            return str(p)
    raise FileNotFoundError(f"no PDF with sha256 {sha[:12]}… in FIXTURE_DIR={d!r}")


class _NoAPI:
    """Stands in for the Anthropic client during replay: any use raises, so replay can
    never spend credits (incl. read_pdf's Vision-OCR fallback on image-only PDFs)."""
    def __getattr__(self, name):
        raise RuntimeError("replay mode: Claude API call blocked")


def replay(dump_path: str, pdf: str = None) -> tuple[dict, Path]:
    import app.ai_client
    app.ai_client._client = _NoAPI()      # get_client() returns this; both call sites use it
    d = json.loads(Path(dump_path).read_text(encoding="utf-8"))
    pdf = pdf or find_pdf(d["file_sha256"])
    as_of = _as_of(os.getenv("AS_OF") or d.get("as_of"))   # default: the original run's date
    out = run_one(pdf, as_of, replay=d)
    if out["sha256"] != d["file_sha256"]:
        raise ValueError("PDF does not match the dump's file_sha256")
    return out, write_dump(out, as_of, replay_of=Path(dump_path).name)


def _print(name, out, dump):
    r, u, f = out["result"], out["usage"], out["fields"]
    print(f"\n■ {name}")
    print(f"  VERDICT : {r.verdict}   SCORE: {r.overall_score}/100   ACTION: {r.recommended_action}")
    if r.hard_gate_triggered:
        print(f"  GATE    : {r.hard_gate_reason}")
    print(f"  EXTRACTED: company={f.company_name!r} type={f.employment_type!r} "
          f"phone={f.company_phone!r}")
    print(f"            cand={f.candidate_name!r} offer={f.offer_date} join={f.joining_date} "
          f"ctc={f.salary.ctc_annual}")
    print(f"  PILLARS : " + " ".join(
        f"{k.split('_')[0]}={getattr(r.score_breakdown, k).score:g}" for k in PILLARS))
    print(f"  COST    : in={u['input']} out={u['output']} "
          f"cache_w={u['cache_write']} cache_r={u['cache_read']}  ~Rs {cost_inr(u):.2f}")
    print(f"  DUMP    : {dump}")


def main():
    if len(sys.argv) < 2:
        print(__doc__); sys.exit(1)

    if sys.argv[1] == "--replay":
        out, dump = replay(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
        _print(f"REPLAY of {Path(sys.argv[2]).name} (no API call)", out, dump)
        return

    as_of = _as_of(os.getenv("AS_OF"))
    print(f"\nMODEL: {NATIVE_MODEL}  (regex-free / Claude-as-decision-maker)\n" + "=" * 70)
    grand = 0.0
    for path in sys.argv[1:]:
        try:
            out = run_one(path, as_of)
        except Exception as e:
            print(f"\n[FAILED] {path}: {e}"); continue
        grand += cost_inr(out["usage"])
        _print(Path(path).name, out, write_dump(out, as_of))
    print("\n" + "=" * 70)
    print(f"TOTAL native cost this run: ~Rs {grand:.2f}")


if __name__ == "__main__":
    main()

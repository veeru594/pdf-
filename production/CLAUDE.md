# OfferVerify — PRODUCTION pipeline (backup)

> This is the original, regex-first pipeline. As of 2026-08-19 it is kept as the
> **validated backup** — `native/` (see [../native/CLAUDE.md](../native/CLAUDE.md)) is
> now the primary pipeline. This folder is fully self-contained: its own `app/`,
> `requirements.txt`, `Dockerfile`, `.env` copy, docs, and runtime data
> (`inbox/`, `processed/`, `reports/`, `saved_reports/`). Nothing outside this folder
> (except the root `.gitignore` and the cross-pipeline `../ab_compare.py`) references it.
>
> See [../CLAUDE.md](../CLAUDE.md) for the repo-wide index and hard constraints.

## 1. What this pipeline is

Indian **offer-letter fraud detection**. A PDF runs through a pipeline that
extracts fields → runs free checks (DNS, web presence, dates, salary math) →
makes **one** paid Claude vision+text call → scores **9 pillars out of 100** →
applies verdict + gates → returns `AnalysisResult` (and saves an HTML report for
the inbox flow).

- **Stack:** FastAPI, served on **port 8003**. LLM = **Anthropic Claude**.
- **Model:** `.env` sets `claude_model = claude-sonnet-4-6` (this OVERRIDES the
  `config.py` default of `claude-3-5-sonnet-20241022`). The live model is **Sonnet 4.6**.
- **Entry points** (all converge on `_run_pipeline` in [main.py](main.py)):
  `POST /analyze` (ad-hoc), `POST /analyze-from-inbox` (saves report), `/batch/*` + cron.
- **Extraction is regex-first** ([app/field_extractor.py](app/field_extractor.py)),
  Claude fallback only when `is_low_confidence()` is true (cost saver).
- See [PIPELINE.md](PIPELINE.md) for the full stage-by-stage map (still accurate).

**Run:** `./.venv/Scripts/python.exe production/main.py` → http://localhost:8003

## 2. HARD CONSTRAINTS (do not violate)

- **DO NOT `git commit` or push until the user explicitly asks.**
- **DO NOT change output-parameter WEIGHTS or verdict thresholds.** The 11/11/12…
  pillar weights and the 80 / 51 cutoffs in [app/config.py](app/config.py) are fixed —
  they must stay byte-identical to `native/app/config.py` for a fair A/B.
- **DO NOT break working letters.** Every change is validated with the free corpus
  audits below before being trusted.
- **CREDITS ARE LOW.** Avoid Claude/API calls. ALL extraction/parsing/scoring audits
  are **free** (pdfplumber + regex + DNS/web scrape, no API). Only a real pipeline run
  costs credits. **Cap any paid test at ~4 letters.**
- **DO NOT re-run the full corpus or overwrite existing `processed/` reports.**
- **DO NOT delete any offer-letter PDFs or their HTML reports.**
- Work **one item at a time** (limit-conscious).

## 3. Present condition

**Input layer is clean** (315-letter free audit: 0 crashes, 0 dirty fields). The
AI prompt and the visual/forgery/scoring layer were hardened in the 2026-06-16 session
(see §4): prompt-injection fenced, Image & Signature rubrics rewritten, a
**composite-forgery detector** added (catches the Ajay blank-letterhead-overlay class),
**edit-laundering** caught (Gate 3b), and the **displayed score follows a fraud-gated
verdict** — a confirmed fake can no longer show a higher number than a clean letter.
Cost ≈ **₹7–11/letter** (Sonnet 4.6, $3 in/$15 out per 1M); Batch API (built, opt-in) →
**~₹3.5–5.5/letter**.

## 4. What changed — session 2026-06-16: vision, forgery & scoring

**Prompt-injection hardening** ([app/ai_client.py](app/ai_client.py))
- Raw PDF text fenced as UNTRUSTED in both the extraction and scoring prompts; an
  injection attempt is turned INTO a fraud signal (Text Tampering + CHECK 15).

**Composite / layered-forgery detection** — *the Ajay "blank-letterhead overlay" case*
- [app/pdf_reader.py](app/pdf_reader.py) `_scan_composite_forgery()` (fitz-only, free):
  flags a page with NO text layer + a big background image + ≥1 small pasted image
  (signature/stamp) + heavy vector overlay + 0 fonts. Validated **1/422, 0 false
  positives**.
- [app/models.py](app/models.py): `RawPDFData.composite_artifacts`.
- [app/rules.py](app/rules.py) **Gate 3c** → caps verdict to SUSPICIOUS.
- [app/ai_client.py](app/ai_client.py): Image Tampering **Q5** forces a composite to
  ≤2/11.

**Edit-laundering** — *iLovePDF date-edit that scored HIGHER than the original*
- [app/rules.py](app/rules.py) **Gate 3b**: an online-editor footprint AND an edit
  artifact (floating date) TOGETHER → caps to SUSPICIOUS. Both required (a plain
  re-save is ignored).

**Score-clamp** ([app/rules.py](app/rules.py))
- When a FRAUD gate (Gate 2/3/3b/3c) fires, the displayed score is pulled into the
  capped verdict's band (SUSPICIOUS→≤50, MANUAL REVIEW→≤79). **Gate 1 (visual
  incomplete) is EXCLUDED** — "couldn't verify" never lowers the number (fail-loud). No
  weights/thresholds changed.

**Vision — signature close-up (Option A)** — *moved/pasted sig was invisible at ~108 DPI*
- [app/pdf_reader.py](app/pdf_reader.py) `_render_signature_crop()`: high-res crop of
  the lower signature zone (~4× sharper), sent as the FINAL image to Claude.
  `RawPDFData.signature_crop`. +1 image (~½¢) per letter.

**AI rubric rewrites** ([app/ai_client.py](app/ai_client.py))
- **Image Tampering**: two disqualifiers (composite forgery / stitched non-document
  content), GPS checks removed entirely, composite forces ≤2/11.
- **Signature Tampering**: recalibrated — a pasted/scanned/digital signature is
  LEGITIMATE (normal Indian HR). Only ABSENCE, visible manipulation, or a composite
  forgery scores low.

**Bug fixes**
- `job_title` "graduation" was parsed as a `Post:` label. Fixed the dash separator +
  quoted-title capture + education-word reject list ([app/field_extractor.py](app/field_extractor.py)).
- "Document Processing Issue" flag ([app/rules.py](app/rules.py)): success/enhancement
  warnings no longer mislabeled as "partial data".

**Saved-report archive**
- `/analyze` writes a standalone HTML report to `saved_reports/`, mounted at
  `/saved-reports`. [app/report_writer.py](app/report_writer.py), [main.py](main.py).

**Prompt caching (cost)** ([app/ai_client.py](app/ai_client.py))
- `analyze_letter` prompt split into a byte-stable static instruction block (~5,128 tok)
  sent with `cache_control` + a per-letter data block. Modest saving (~₹1–1.5/letter at
  scale) — output tokens and images dominate and can't be cached.

## 4b. Earlier session — input-layer hardening (still in effect)

**Housekeeping**: removed unused `pytesseract`/`Pillow`/`python-dotenv`; dropped
tesseract from Dockerfile (OCR uses Claude Vision); added `.dockerignore`.

**Date extraction** ([app/field_extractor.py](app/field_extractor.py)) — 2-digit years,
ordinals, `-`/`.`/space/comma separators; `_plausible_joining()`; stale/before-offer
dates route to Claude.

**Salary parsing** ([app/field_extractor.py](app/field_extractor.py)) — fixed decimal
stripping bug (100× inflation); Lakh/Lac/LPA/Crore/Cr unit handling.

**Plausibility gate** ([app/field_extractor.py](app/field_extractor.py)) —
`_plausibility_problems()` wired into `is_low_confidence()`; silent-bad letters 11 → 0.

**Field cleanup** ([app/field_extractor.py](app/field_extractor.py)) — company/candidate
name, HR, job title, work location extraction hardened against headings/clauses/
placeholders. "Authorized Signatory" now goes to designation, not hr_name.

**Domain check** ([app/checker.py](app/checker.py)) — fixed `lstrip("www.")` char-class
bug that ate leading letters.

**Online presence** ([app/checker.py](app/checker.py)) — removed Bing (over-credited
fakes via generic consent-page echo). Direct-website + Wikipedia + DuckDuckGo remain.

**Scoring rules** ([app/rules.py](app/rules.py)) — future-dated offer now a Gate-3 fraud
marker.

**Deterministic fraud scans** ([app/config.py](app/config.py)) — removed bare `"____"`/
`"xxxx"` from `template_artifacts` (was matching signature lines / masked IDs, 54 legit
letters wrongly tripped — now 0). Bracketed placeholders still caught.

**Tamper / edit-artifact detection** — [app/models.py](app/models.py)
`RawPDFData.tamper_artifacts`; [app/pdf_reader.py](app/pdf_reader.py)
`_scan_floating_dates()`; [app/rules.py](app/rules.py) yellow "Possible Edit Artifact"
flag; fed into Claude's Text Tampering context.

## 5. Verification harnesses (ALL FREE — no API)

Run with `./.venv/Scripts/python.exe production/<script>`:
- **`audit_extraction.py`** — plausibility audit; reports silent-bad (implausible
  values reaching the verdict). Current: 0 silent-bad / 315 text letters.
- **`field_audit.py`** — per-field quality (company/candidate/job/hr/location/cin…).
  Current: 0 dirty fields.
- **`final_check.py`** — consolidated: crashes + implausible + dirty + a SPOTLIGHT dump
  of the previously-broken letters' full field sets.

Test fixtures (this folder root): `Job Offer - S Suresh_Shared by aspirant.pdf` (CLEAN)
and `343077 Suresh Offer Letter (3)_Uploaded on Portal.pdf` (TAMPERED via iLovePDF,
Feb→April). Copies also live in `../native/test_pdfs/` for native's own testing.

## 6. What's LEFT (prioritized)

0. **Batch API — BUILT (opt-in), pending one paid validation run.** −50% on everything
   → ~₹3.5–5.5/letter. `POST /batch/start {"use_batch_api": true}` →
   [app/batch_processor.py](app/batch_processor.py) `_process_batch_via_api()`. NOT yet
   run end-to-end.
2. **Semantic-fraud layer** — the composite detector catches a fabricated *structure*;
   a textually-fishy yet structurally-clean scam is NOT caught. Build as
   AI-WEIGHTED signals, NOT hard gates.
3. **Minor**: 15-flag handler only warns on ≠15; `job_title` "designated as X" coverage
   gap; `_scan_placeholders` broad matches; `job_title`/`work_location` missing-rate
   coverage.
4. **Pre-existing bugs**: `_scheduled_batch_trigger` sync/async mismatch under
   APScheduler's thread executor; `@app.on_event` deprecated.
5. **Production gate (not started)**: no auth; `/reports/*` and `/saved-reports/*` serve
   candidate PII openly. Write a deploy checklist before going live.

## 7. Architecture notes for continuity

- **9 pillars** (max): image 11, signature 11, text 11, date 11, salary 11, grammar 12,
  hr 11, company 11, online 11 = 100. Online pillar is **computed in Python** (DNS +4,
  web +7), NOT by Claude.
- **Verdicts:** ≥80 LEGITIMATE · 51–79 MANUAL REVIEW · <51 SUSPICIOUS.
- **Gates only cap DOWNWARD** — Gate 1 (visual incomplete), Gate 2 (no online
  presence), Gate 3 (deterministic fraud marker), Gate 3b (edit-laundering), Gate 3c
  (composited forgery). Full detail in [app/rules.py](app/rules.py).
- **Score-clamp**: when a FRAUD gate (2/3/3b/3c) fires, the displayed score is pulled
  into the capped verdict's band. Gate 1 is EXCLUDED (fail-loud).
- **Signature** pillar judges *credibility*, not "is it pasted".
- **Fail-loud principle**: "couldn't check" ≠ "it's fake".

This scoring core ([app/rules.py](app/rules.py) `compute_final_score`, plus the
forensics in [app/pdf_reader.py](app/pdf_reader.py)) is what `native/` also runs —
**identical rules, different extraction**. Any change here should be considered for the
native copy too if it's meant to apply to both pipelines.

## 8. FILE-BY-FILE MAP

- **[app/__init__.py](app/__init__.py)** — package marker.
- **[app/config.py](app/config.py)** — `Settings`: API key, `claude_model`, file-size
  cap, the 9 pillar WEIGHTS and verdict thresholds (FROZEN), fraud word-lists.
- **[app/models.py](app/models.py)** — all pydantic schemas: `RawPDFData`,
  `ExtractedFields`, `AIAnalysisResult`, `AnalysisResult`, etc.
- **[app/pdf_reader.py](app/pdf_reader.py)** — `read_pdf()`: text (+OCR fallback),
  image extraction, metadata, the forensic scanners (composite-forgery, floating-date,
  signature crop, placeholder scan).
- **[app/field_extractor.py](app/field_extractor.py)** — regex/heuristic field
  extraction (dates, salary, company/candidate/HR/job/location, CIN, plausibility gate).
- **[app/ai_client.py](app/ai_client.py)** — Anthropic client wrapper: `extract_fields`,
  `analyze_letter` (prompt-cached), `analyze_images`, OCR, Batch API helpers.
- **[app/checker.py](app/checker.py)** — DNS resolution + layered online presence
  (direct website → Wikipedia → DuckDuckGo → DNS guess).
- **[app/rules.py](app/rules.py)** — the deterministic core: date/salary/completeness
  checks, and **`compute_final_score`** — assembles pillars, applies gates, clamp,
  flags, verdict.
- **[app/inbox.py](app/inbox.py)** — file-state machine (inbox→processing→
  processed/verdict folders), crash-safe `.processing` revert on startup.
- **[app/report_writer.py](app/report_writer.py)** — standalone self-contained HTML
  report (XSS-safe).
- **[app/batch_processor.py](app/batch_processor.py)** — sequential inbox batch + opt-in
  Batch API path.
- **[main.py](main.py)** — FastAPI on :8003. `_run_pipeline`, endpoints, APScheduler
  cron, static UI.
- **`_ab_cli.py`** — NOT part of the service; a thin CLI wrapper so the root
  `../ab_compare.py` A/B tool can run production in its own subprocess (avoids the
  `app` package name colliding with `native/app` in one process).
- **[audit_extraction.py](audit_extraction.py)**, **[field_audit.py](field_audit.py)**,
  **[final_check.py](final_check.py)** — free verification harnesses (§5).
- **[README.md](README.md)**, **[QUICKSTART.md](QUICKSTART.md)**, **[DEMO.md](DEMO.md)**,
  **[PIPELINE.md](PIPELINE.md)** — docs.
- **[requirements.txt](requirements.txt)**, **[Dockerfile](Dockerfile)**,
  **[.dockerignore](.dockerignore)**, **.env** (own copy — see root `.gitignore`).

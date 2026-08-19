# OfferVerify — NATIVE pipeline (primary)

> Regex-free, Claude-as-decision-maker pipeline. As of 2026-08-19 this is the
> **primary** pipeline; [../production/](../production/CLAUDE.md) is kept as the
> validated backup. This folder is fully self-contained: its own `app/` (a full copy of
> production's, duplicated on 2026-08-19), `requirements.txt`, `Dockerfile`, `.env`
> copy, `saved_reports/`. It does not import anything from `production/`.
>
> See [../CLAUDE.md](../CLAUDE.md) for the repo-wide index and hard constraints.

## 0. What this pipeline is and why it exists

Drops the regex extraction layer and lets Claude read the PDF directly, judged against
the **SAME** scoring rules/gates as production. Shares nothing at runtime with
production — `app/` here is an independent copy, kept byte-identical in the parts that
must not drift (weights/thresholds/gates) but free to diverge in extraction logic.

- **Why:** the regex layer kept mis-extracting fields (employment_type, phone, salary)
  which (a) showed wrong in the report and (b) poisoned Claude's scoring context.
  Letting Claude extract fixes both. **The forensics + gates were the real value all
  along — those are KEPT.**
- **Architecture (the synthesis that won):** Claude does extraction + the **8
  model-judged pillars** in ONE call; **Python keeps** the forensics (composite /
  edit-artifact from [app/pdf_reader.py](app/pdf_reader.py)), DNS/web, the online pillar,
  and the **deterministic gates + score-clamp** ([app/rules.py](app/rules.py)
  `compute_final_score`, unchanged from production). Structural forensics
  (composite_artifacts, tamper_artifacts) are **fed to Claude as ground-truth facts** —
  they're the one signal Claude can't see in a rendered image (a flattened composite
  looks like a normal letter). A "pure prompt" that drops them was rejected after
  proving it would let the Ajay composite walk through.
- **A/B validated (paid, 4 letters) — verdict parity 4/4 vs production:** Suresh clean
  (MANUAL REVIEW), Suresh tampered (SUSPICIOUS 50, Gate 3b fires), Ajay composite
  (SUSPICIOUS 50, Gate 3c, Claude image pillar=2), Shiva (LEGITIMATE) — while fixing the
  phone + employment_type extraction errors, at equal cost (~₹5.5/letter, still one paid
  call). **This is a small sample** — treat as promising, not proven; run more letters
  through before fully retiring reliance on production's judgment.

**Files** — full detail in §1:
- `native_scorer.py` — the one Claude call (extract + score 8 pillars). `_SYSTEM` prompt
  carries the full pillar rubrics + India statutory norms (PF ₹1,800 cap, ESI, HRA,
  gratuity, typed sign-off OK, Employee-ID = positive, phone-attribution rule,
  employment-type classification) + "composite → trust the forensic signal, force image
  ≤2". The static `_SYSTEM` block is sent with `cache_control` (prompt caching); the
  per-letter data block (metadata + forensic signals + 18k chars of text + page images +
  signature crop) follows. **Latest rubric additions:** PDF **Author vs issuer
  mismatch** rule, **HR/company email-domain vs website mismatch** (impersonation) +
  free-email weighting, an **"account for EVERY forensic signal"** discipline block
  (Producer/Author/Created-vs-Modified/suspicious_metadata/composite/tamper/red_phrases
  — none may be silently ignored), and a **brevity cap** (each pillar reasoning ≤2
  sentences) to hold output cost down. `_MAX_TOKENS` = **3000**. Extracts `company_gst`
  too, and the report's CIN slot **falls back to GST** when no CIN is printed.
- `native_prep.py` — native-only text cleanup applied after `read_pdf`, before the
  Claude call: footer dedup (line repeated ≥4× → keep first) + placeholder-scan
  exclusions (signature lines / `____` / masked IDs are not unfilled fields). Mutates
  `raw` in place.
- `main_native.py` — FastAPI on **:8004**, endpoints `/`, `/analyze`, `/health` (+
  favicon). No inbox/batch/cron. `/analyze` saves **BOTH** an HTML report (shared
  `_build_html`) **and** a downloadable PDF (`pdf_report.build_pdf`) into
  `saved_reports/`, and returns `report_url` + `report_pdf_url`.
- `pdf_report.py` — renders the `AnalysisResult` to a real **PDF** via `fitz.Story`
  (PyMuPDF, no new deps): score + verdict, 9-pillar table, flags, extracted summary.
  Every field HTML-escaped.
- `static/index.html` — own light, non-technical UI (Inter/Space-Grotesk, light theme):
  animated "OfferVerify" wordmark, a CSS robot loader, wide report view (3-col pillar
  grid, flags + extracted side by side, Download-PDF button).
- `run_native.py` (CLI, prints verdict/pillars/extraction + per-letter ₹ cost),
  `ab_compare.py` — **moved to repo root** (see [../CLAUDE.md](../CLAUDE.md)) since it
  inherently needs both pipelines.
- `saved_reports/` = local fallback only (gitignored) — written ONLY when Supabase isn't
  configured (see "Persistence" below). Empty on a real deployment.
- `db.py` — Supabase persistence (added 2026-08-19): uploads the HTML+PDF report to the
  `reports` Storage bucket and inserts one row per analysis into the `analyses` table.
  Never raises — falls back to `{"report_url": "", ...}` if Supabase isn't configured or
  a call fails, so scoring is never blocked by persistence. `list_analyses()` backs
  `GET /history`.
- `supabase_schema.sql` — one-time setup script (table + public Storage bucket); run once
  in the Supabase SQL Editor, kept here for reference/re-provisioning.
- `app/` — independent copy of production's shared library (see
  [../production/CLAUDE.md](../production/CLAUDE.md) §8 for what each file does), **minus
  `inbox.py`/`batch_processor.py`** (deleted 2026-08-19 — native never had an inbox/batch
  flow, they were dead weight from the wholesale copy). `report_writer.py` was trimmed to
  only `_build_html`/`_report_filename` for the same reason.

## Persistence

`POST /analyze` tries Supabase first (`db.save_analysis`) and only falls back to writing
a local copy in `saved_reports/` if that didn't produce a `report_url` (i.e. Supabase
isn't configured, e.g. local dev without `.env` Supabase keys, or a transient failure).
On a real Supabase-backed run, `saved_reports/` stays empty — don't expect report files
to accumulate on disk; check the `analyses` table / `reports` bucket in Supabase instead.
`GET /history` reads exclusively from Supabase (returns `{"items": []}` if unconfigured).

**Run:** `./.venv/Scripts/python.exe native/main_native.py` → http://localhost:8004
(production is still `./.venv/Scripts/python.exe production/main.py` → 8003; both can
run at once, no shared state).

## Commit state

`1a10904` native base · `33d7176` employment_type fix (both from before the folder
split). **Uncommitted** (per [../CLAUDE.md](../CLAUDE.md)'s no-commit rule — verify with
`git status`): the native_scorer rubric expansion + GST + `_MAX_TOKENS` 3000, the
HTML+PDF dual-save in `main_native.py`, `pdf_report.py`, the redesigned `index.html`,
small cleanups in `run_native.py`, and the entire 2026-08-19 folder restructure (new
`app/` copy, import path fixes, moved `ab_compare.py`). The user controls when to
commit — **do not commit until explicitly told.**

## What's LEFT for native specifically

1. **Extend the A/B beyond 4 letters** before treating native as fully validated —
   ideally reuse production's free `field_audit.py`/`audit_extraction.py` style checks
   against native's extraction, so this gets the same free-validation coverage that
   caught production's regex bugs, without spending API credits per letter.
2. Everything else shared with production (semantic-fraud layer, minor coverage gaps)
   applies here too once ported — see [../production/CLAUDE.md](../production/CLAUDE.md)
   §6. Changes to `app/rules.py`/`app/config.py` weights must be mirrored to
   `../production/app/` (or vice versa) since the two copies must stay in lockstep on
   anything that isn't extraction logic.
3. No inbox/batch/cron exists for native yet — out of scope until the pipeline is fully
   trusted as primary.

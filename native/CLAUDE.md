# OfferVerify — NATIVE pipeline (primary, DEPLOYED)

> Regex-free, Claude-as-decision-maker pipeline. **Live on Render**, persisted to
> Supabase. [../production/](../production/CLAUDE.md) is kept as the validated backup,
> not deployed. This folder is fully self-contained: its own `app/` (independent copy of
> production's), `requirements.txt`, `Dockerfile`, `.env` copy. Imports nothing from
> `production/`. See [../CLAUDE.md](../CLAUDE.md) for the repo-wide index/constraints.

## Current status (2026-08-19)

**Deployed and working.** Render service, Root Directory `native`, Docker environment.
Supabase persistence verified end-to-end multiple times (upload → DB insert → `/history`
→ report re-serve), including through the actual deployed site. One real bug found and
fixed post-deploy (§ Known issues fixed below) — **that fix is committed locally but NOT
yet pushed**; the live site still has the old broken HTML-report-link behavior until the
next push+redeploy.

## 0. What this pipeline is and why it exists

Drops the regex extraction layer and lets Claude read the PDF directly, judged against
the **SAME** scoring rules/gates as production. `app/` here is an independent copy of
production's, kept byte-identical in the parts that must not drift
(weights/thresholds/gates) but free to diverge in extraction logic.

- **Why:** the regex layer kept mis-extracting fields (employment_type, phone, salary)
  which (a) showed wrong in the report and (b) poisoned Claude's scoring context.
  Letting Claude extract fixes both. **The forensics + gates were the real value all
  along — those are KEPT.**
- **Architecture:** Claude does extraction + the **8 model-judged pillars** in ONE call;
  **Python keeps** the forensics (composite/edit-artifact from
  [app/pdf_reader.py](app/pdf_reader.py)), DNS/web, the online pillar, and the
  **deterministic gates + score-clamp** ([app/rules.py](app/rules.py)
  `compute_final_score`, unchanged from production). Structural forensics are **fed to
  Claude as ground-truth facts** — the one signal it can't see in a rendered image (a
  flattened composite looks like a normal letter).
- **A/B validated (paid, 4 letters) — verdict parity 4/4 vs production**, while fixing
  the phone + employment_type extraction errors, at equal cost (~₹5.5/letter). **Small
  sample** — treat as promising, not fully proven; extend before fully retiring reliance
  on production's judgment (see What's LEFT).

## File map

- `native_scorer.py` — the one Claude call (extract + score 8 pillars). `_SYSTEM` prompt
  carries the pillar rubrics + India statutory norms (PF ₹1,800 cap, ESI, HRA, gratuity,
  typed sign-off OK, Employee-ID = positive, phone-attribution rule, employment-type
  classification) + composite-forgery handling + Author/issuer mismatch + email-domain
  impersonation checks + a brevity cap. Static block sent with `cache_control` (prompt
  caching — confirmed working live, `cache_read` hits on repeat runs).
  `_MAX_TOKENS=3000`.
- `native_prep.py` — footer dedup + placeholder-scan exclusions, mutates `raw` in place
  before the Claude call.
- `main_native.py` — FastAPI app. Endpoints: `/`, `/analyze`, `/health`, `/history`,
  `/report/{id}.html` (see Persistence below).
- `pdf_report.py` — renders `AnalysisResult` to a real PDF via `fitz.Story` (PyMuPDF, no
  new deps).
- `db.py` — all Supabase I/O (see Persistence below).
- `static/index.html` — light non-technical UI: drop a PDF → animated loader → report
  view (9-pillar grid, flags, extracted fields, Download-PDF) → "View past checks" opens
  a history list backed by `/history`.
- `supabase_schema.sql` — one-time setup (table + public bucket), already run against the
  live project. Kept for reference/re-provisioning only.
- `run_native.py` — CLI runner, prints verdict/pillars + per-letter ₹ cost. Local testing
  only, not used by the deployed service.
- `app/` — independent copy of production's shared library (see
  [../production/CLAUDE.md](../production/CLAUDE.md) §8 for what each file does), minus
  `inbox.py`/`batch_processor.py` (deleted — native never had an inbox/batch flow).
  `report_writer.py` trimmed to only `_build_html`/`_report_filename`.

## Persistence (Supabase)

Project `pbqmymzlxpsvkqltlqpf`. Table `analyses` (one row per processed letter: verdict,
score, full pillar breakdown, flags, extracted fields, token usage — see
`supabase_schema.sql` for the full column list) + Storage bucket `reports` (public).
Deliberately **reports-only retention — the original uploaded PDF is never stored**, to
minimise candidate PII kept in the cloud.

`POST /analyze` uploads the HTML+PDF report to the bucket and inserts one `analyses` row
(`db.save_analysis`). Falls back to writing a local copy in `saved_reports/` ONLY if
Supabase isn't configured or the call fails — on the real deployment this local
fallback never fires, `saved_reports/` stays empty. `GET /history` reads exclusively from
Supabase (`{"items": []}` if unconfigured).

### Known issue fixed (2026-08-19, uncommitted → needs push)

**Symptom:** clicking "View" on a report opened raw HTML source instead of a rendered
page (screenshot from the live site showed this).

**Root cause:** Supabase Storage deliberately serves any object it detects as HTML with
`Content-Type: text/plain` — on every endpoint, public or authenticated — to stop a
public bucket being used to host attacker-controlled HTML that would execute under
Supabase's own domain. The bytes stored are correct; only the served header is
overridden. Verified directly against the API (curl, authenticated and public, both
forced text/plain regardless of the upload's declared content-type). PDF is unaffected
(`application/pdf` serves correctly — that link already worked).

**Fix:** `main_native.py` now has `GET /report/{id}.html`, which fetches the report bytes
server-side (`db.fetch_report_html`) and re-serves them with the real
`Content-Type: text/html` — legitimate here since native's own backend built and
HTML-escaped that content, unlike an arbitrary public upload. `db.save_analysis` now
stores this native-relative path as `report_html_path` instead of the raw Supabase URL.
Verified locally: real GET returns `content-type: text/html; charset=utf-8` and the
correct rendered body.

Also fixed along the way: `storage3` (the Python Supabase client, v2.31.0) doesn't
reliably pass a `content-type` option through for bytes uploads — verified this
independently of the text/plain issue above by checking stored object metadata
(`mimetype` was actually correct in Storage; only the *served* header was wrong,
confirming the text/plain forcing is server-side policy, not our SDK). Uploads now go
through a direct REST POST (`db._upload_raw`) instead of the SDK's `upload()`, which is
simpler and avoids that SDK quirk regardless.

**Status: fixed and tested locally, NOT yet pushed/deployed.** `git status` will show
`native/db.py` and `native/main_native.py` modified.

## Deployment

- Render, Docker environment, **Root Directory = `native`**.
- `native/Dockerfile` fixed post-restructure (was still production's: wrong module
  `main:app` → `main_native:app`, wrong port, hardcoded port instead of respecting
  Render's `$PORT`; also `libgl1-mesa-glx` doesn't exist on the current `python:3.11-slim`
  base (Debian trixie renamed it `libgl1`) — build was failing until fixed). Verified with
  a full local `docker build` + `docker run -e PORT=8080` round trip, including a real
  Supabase-backed `/analyze` call inside the container.
- Env vars are set directly in Render's dashboard (not in the repo): `ANTHROPIC_API_KEY`,
  `CLAUDE_MODEL`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`.
- **Run locally:** `./.venv/Scripts/python.exe native/main_native.py` → localhost:8004.

## Commit state

Base restructure + Supabase wiring + folder cleanup: **committed** (`6b1d318`, pushed —
this is what's live on Render right now). **Uncommitted on top of that:** the
Content-Type fix described above (`native/db.py`, `native/main_native.py`) — the user
controls when to commit/push, **do not push without being told**.

## What's LEFT for native specifically

1. **Push the Content-Type fix** so the live site's report links actually render (see
   above) — currently the deployed site still shows raw HTML source when viewing a
   report.
2. **Extend the A/B beyond 4 letters** before treating native as fully validated —
   ideally reuse production's free `field_audit.py`/`audit_extraction.py`-style checks
   against native's extraction for the same free-validation coverage, without spending
   API credits per letter.
3. Everything else shared with production (semantic-fraud layer, minor coverage gaps) —
   see [../production/CLAUDE.md](../production/CLAUDE.md) §6. Changes to
   `app/rules.py`/`app/config.py` weights must be mirrored to `../production/app/` (or
   vice versa) since the two copies must stay in lockstep on anything that isn't
   extraction logic.
4. No auth exists yet — `/report/*` and the Storage bucket are publicly reachable by
   anyone with the link (unguessable UUID paths, but not access-controlled). Same
   deliberately-deferred gap production already had; now matters more since native is
   the deployed, internet-facing one.
5. No inbox/batch/cron exists for native — out of scope until/unless needed.

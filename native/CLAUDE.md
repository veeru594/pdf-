# OfferVerify — NATIVE pipeline (primary, DEPLOYED)

> Regex-free, Claude-as-decision-maker pipeline. **Live on Render**, persisted to
> Supabase. [../production/](../production/CLAUDE.md) is kept as the validated backup,
> not deployed. This folder is fully self-contained: its own `app/` (independent copy of
> production's), `requirements.txt`, `Dockerfile`, `.env` copy. Imports nothing from
> `production/`. See [../CLAUDE.md](../CLAUDE.md) for the repo-wide index/constraints.

## Current status (2026-11-30)

**Deployed and working** on Render (Root Directory `native`, Docker, Supabase) since
2026-11-23 on **Sonnet 5.5** with all three switches ON (see table). Plain-language
guide for HR/new teammates: [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md).

| Render env | Live value | What it turns on |
|---|---|---|
| `CLAUDE_MODEL` / `NATIVE_MODEL` | `claude-sonnet-5-5` | model (rollback: `claude-sonnet-4-6`) |
| `FINDINGS_V2` | `1` | Stage A: [app/findings.py](app/findings.py) — one closed table of finding codes decides label/action/flags/summary; LLM codes cap at yellow; v2 prompt |
| `SALARY_V2` | `on` | Stage B: [app/salary.py](app/salary.py) — model only transcribes salary rows, code does all the arithmetic (checks C1–C7). `shadow` = notes only |
| `STAGE_C` | `1` | Stage C: page labels, employment-type enum + evidence, embedded e-sign check ([app/esign.py](app/esign.py)), stricter online check |

All three default OFF in `app/config.py`; B and C need A. **Rollback = set
`FINDINGS_V2=0` in Render** (back to the pre-Nov-23 gates/penalties path, which is kept
in the code for this reason). `/health` shows the live model + switches. Running
locally from `native/` reads `native/.env`; set the three switches there or in the shell.

**2026-11-23 → 11-30 history:** `47aaf9f` A, `b43b25e` B, `ab6c095` C, `ac8912d`
Sonnet 5.5 + speed/cost (parallel site check, same-day result cache, 1.0x page render,
`[NATIVE COST]` timing log), `1f4839b` /analyze 500 fix, `0d2357f` back to the old
report layout, `418e305` "Next step" line removed. 2026-11-30 cleanup: dev/test files
excluded from the Docker image, unused apt packages (libgl1/libglib) dropped (image
build + in-container test verified), dead model fields removed, stale
`PIPELINE_FACTS.md` deleted.

**2026-12-03:** SCORE_BELOW_80 is yellow again (LEGITIMATE = 80+); new NO_SIGNATORY (yellow) and
PDF_OLDER_THAN_OFFER (info: HR software reuses templates); `_real_site` accepts a short name that equals the domain;
text limit 18k -> 60k chars; better salary/signature page choice. Paid runs OK: 2 genuine letters, and the confirmed fake is still SUSPICIOUS.

Wikipedia presence check: Wikimedia 429s the fake-Chrome UA, so `_WIKI_HEADERS` identifies honestly; short names match
via Wikidata's official website; a blocked lookup is an error, not "not found". `_official_domain` still uses the old UA
(fixing it would switch on more yellow contact flags).

**No login (user's decision, 2026-12-03; confirmed 2026-12-04: internal tool, don't suggest a password again):** anyone with the link can see past checks and upload letters. PDF reports are
served via `/report/<id>.pdf`, so the Supabase `reports` bucket can be private. Site suspended by the user on 2026-12-03.
Also: joining up to 90 days before the letter date is yellow, not red; PDF_CREATED_AFTER_JOINING is info; server runs on
India time (Dockerfile TZ); all PyMuPDF work runs on one thread. Free regression test: `python test_basics.py`.

Name check: only names after "To", after Mr/Ms, or (if the AI also reports a mismatch) above a postal address. The old
"first short line" rule wrongly flagged about 80 of 310 saved letters.

Online check (2026-12-03): the letter's own site, Wikipedia, Wikidata (official website), DuckDuckGo (blocked). A site that
blocks robots or needs JavaScript counts only if the address is exactly the company's name, has a mail server and is not parked.

**2026-12-04:** salary check no longer adds a "Total" line on top of its parts; `_possible_site` shows (never scores) a website that
names the company when the letter prints none; NO_ONLINE_PRESENCE is yellow (user's decision), even if the domain exists; the page moves between screens with the View Transitions API (`melt`, `together`).

**Open:** Geeta letter 2026-11-30: model reply was unparseable JSON, cause unknown; F7 false DATES_INCONSISTENT (e-sign before effective date is normal);
end-to-end
time per letter on Sonnet 5.5 not measured yet (read `[NATIVE COST]` lines in Render logs).

**2026-09-29 — detection hardening (`982f450`, pushed WITHOUT a paid test run).** Goal:
catch fakes on several independent signals instead of relying on the single composite
gate. The Ajay letter is a **user-confirmed FAKE** — Gate 3c stays; an outside agent's
"false positive" claim was wrong.
- `app/rules.py`: Claude pillar scores clamped to 0..max; hard-gate flag titled by the
  gate that fired (red when SUSPICIOUS) instead of always "Visual Analysis Incomplete";
  "Score Capped" flag when the fraud clamp lowers the number; "Re-printed Copy" flag.
  (Was mirrored to production then; since Stage A it differs — only weights/thresholds
  in `config.py` must stay identical.)
- `app/pdf_reader.py` + `app/models.py`: PDF `title` + `virtual_printer` (Microsoft Print
  To PDF etc.). Fires on 24/422 corpus letters — yellow flag only, never changes verdict.
- `native_scorer.py`: free-mail `company_domain` dropped (gmail used to earn +4 DNS and
  bypass Gate 2); prompt adds internal-consistency checks (mixed date formats, field-only
  font changes, stamp vs letterhead company); Claude returns `findings` → report flags.
- `app/config.py`: `extra="ignore"` so `.env`'s SUPABASE_* keys don't crash startup.
- `test_core.py` (deleted 2026-12-02): was the free offline regression check.

**Watch on the live site:** an "AI Scoring Failed" flag = the new prompt output doesn't
parse (revert the prompt part of `982f450`); duplicate/noisy flags = findings list.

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
- `main_native.py` — FastAPI app. Endpoints: `/`, `/analyze`, `/health`, `/history`,
  `/report/{id}.html` (see Persistence below).
- `pdf_report.py` — renders `AnalysisResult` to a real PDF via `fitz.Story` (PyMuPDF, no
  new deps).
- `db.py` — all Supabase I/O (see Persistence below).
- `static/index.html` — the web page (rebuilt 2026-12-03): the letter lies on a cutting mat, is cut into its nine
  pieces while the checks run, then goes back together with every flaw marked on it. Past checks use `/history`.
  Problems with the file itself (metadata) are marked on a "File details" slip above page 1: the `FILE` table in the page
  maps each code to its line. `POST /marked` returns the letter with its problems drawn on it; nothing is stored.
- `app/letter_view.py` — page images, the nine pieces and where each flag is printed (`POST /preview`, and `marks` in
  the `/analyze` reply). Also the "why it matters / what to do" text per finding code: **add a row to `ADVICE` for
  every new yellow/red code.** No AI calls, nothing stored.
- `docs/HOW_IT_WORKS.md` — plain-language guide for HR / new teammates.
- **2026-12-02 cleanup: native holds only server code.** Deleted: `native_prep.py`
  (footer dedup + placeholder exclusions merged into `app/pdf_reader.py`), `test_core.py`,
  `run_native.py`, `run_fixtures.py` + `fixtures/`, `supabase_schema.sql`. All
  recoverable from git (`fc19d72`). `docs/` and `*.md` are excluded from the Docker image.
- `app/` — independent copy of production's shared library (see
  [../production/CLAUDE.md](../production/CLAUDE.md) §8 for what each file does), minus
  `inbox.py`/`batch_processor.py` (deleted — native never had an inbox/batch flow) and
  `field_extractor.py` (deleted 2026-09-29 — regex extraction, native never used it).
  `ai_client.py` trimmed to `get_client`/`analyze_images`; `report_writer.py` to
  `_build_html`/`_report_filename`. Keep `pdf_reader._scan_placeholders` — it catches
  RRRRR/{{var}}/<NAME> blanks that `rules.scan_template_artifacts` misses.

## Persistence (Supabase)

Project `pbqmymzlxpsvkqltlqpf`. Table `analyses` (one row per processed letter: verdict,
score, full pillar breakdown, flags, extracted fields, token usage — see
`db.py` for the columns written) + Storage bucket `reports` (public).
Deliberately **reports-only retention — the original uploaded PDF is never stored**, to
minimise candidate PII kept in the cloud.

`POST /analyze` uploads the HTML+PDF report to the bucket and inserts one `analyses` row
(`db.save_analysis`). Falls back to writing a local copy in `saved_reports/` ONLY if
Supabase isn't configured or the call fails — on the real deployment this local
fallback never fires, `saved_reports/` stays empty. `GET /history` reads exclusively from
Supabase (`{"items": []}` if unconfigured).

### Known issue fixed (2026-08-19, pushed in `1b68bf9`)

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

**Status: fixed and pushed (`1b68bf9`).**

## Deployment

- Render, Docker environment, **Root Directory = `native`**.
- `native/Dockerfile` fixed post-restructure (was still production's: wrong module
  `main:app` → `main_native:app`, wrong port, hardcoded port instead of respecting
  Render's `$PORT`; also `libgl1-mesa-glx` doesn't exist on the current `python:3.11-slim`
  base (Debian trixie renamed it `libgl1`) — build was failing until fixed). Verified with
  a full local `docker build` + `docker run -e PORT=8080` round trip, including a real
  Supabase-backed `/analyze` call inside the container.
- Env vars are set directly in Render's dashboard (not in the repo): `ANTHROPIC_API_KEY`,
  `CLAUDE_MODEL`, `NATIVE_MODEL`, `FINDINGS_V2`, `SALARY_V2`, `STAGE_C`, `SUPABASE_URL`,
  `SUPABASE_SERVICE_ROLE_KEY`. Pushing to `main` auto-deploys in ~60 s.
- No apt packages needed: PyMuPDF/pdfplumber wheels are self-contained (libgl1/libglib
  removed 2026-11-30, verified with a full build + in-container test run).
- **Run locally:** `cd native` then `..\.venv\Scripts\python.exe main_native.py` →
  localhost:8004 (reads `native/.env`). Free check before every push: start
  it and upload a letter (test_core.py was deleted 2026-12-02).

## Commit state

Latest on `main` = the 2026-12-03 UI rebuild (site suspended by the user, so not live yet). The user controls commit/push points —
**do not commit or push without being told**.

## What's LEFT for native specifically

1. See **Open** under Current status (F7 dates, Compass domain, timing). The list below
   predates the switches: with `STAGE_C` on, the DNS-guess/Wikipedia and inferred
   employment_type items are fixed; with `SALARY_V2=on`, salary math is checked in code.
2. **Known open weaknesses (pre-Nov-23 list) (deliberately deferred, fix only when a real letter hits them):**
   - Gates 3b/3c only fire when verdict isn't already SUSPICIOUS, and the composite scan
     warning is hidden → a low-scoring composite fake shows no composite flag.
   - A no-text-layer composite whose OCR returns empty gets a 422 instead of SUSPICIOUS
     (`main_native.py`).
   - Canva/Photoshop metadata, >1yr-old offer, salary-math and low-completeness penalties
     are flags only — never affect the verdict.
   - Online pillar gives the full +7 for a weak DNS-guess hit; Wikipedia substring match.
   - Only APPROVE is synced to the verdict; Claude's REJECT/REVIEW passes through.
   - Prompt infers employment_type (Permanent) and doesn't say monthly vs annual salary.
   - Red phrases like "provide bank details" may hit genuine letters (unmeasured —
     free corpus count possible).
3. **Extend the A/B beyond 4 letters** (and rebuild root `ab_compare.py`, which is
   missing — deleted in `6b1d318`, never re-added at root).
4. `app/rules.py`/`app/config.py` weights/gates must stay identical with `../production/app/`.
5. No auth — `/report/*` and the Storage bucket are public-by-link.
6. No inbox/batch/cron — out of scope until needed.

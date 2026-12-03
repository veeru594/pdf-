# OfferVerify — Repo Index

> Last updated: 2026-08-19 (structure split into two independent pipelines).

This repo holds **two fully independent, self-contained codebases** — each has its own
`app/` library, its own `requirements.txt`/`Dockerfile`/`.env` copy, its own docs. They
share **nothing at runtime**; a change in one cannot break the other.

- **[production/](production/CLAUDE.md)** — the original regex-first pipeline, port 8003.
  Kept as the validated **backup/fallback**. See `production/CLAUDE.md` for its full
  history and file map.
- **[native/](native/CLAUDE.md)** — the regex-free, Claude-as-decision-maker pipeline,
  port 8004. This is now the **primary** pipeline going forward. See `native/CLAUDE.md`.

Why the split: native was validated (4/4 verdict parity vs production on a small paid
A/B) to fix real extraction bugs (employment_type, phone, salary) that regex kept
getting wrong on format-diverse letters — see `native/CLAUDE.md` §0 for the reasoning.
Production is kept whole and untouched as a safety net, not as legacy to delete.

## Root-level shared files

- **`ab_compare.py`** — ⚠ **currently MISSING** (deleted from `native/` in `6b1d318`, never re-added at root; recover from `1a10904:native/ab_compare.py` and fix paths). The only cross-pipeline tool. Runs both pipelines on the same
  PDF(s) and prints verdict/score/extraction side by side. **PAID (2 Claude calls per
  letter)** — keep the letter count small. Because `production/app` and `native/app` are
  both packages named `app`, they can't be imported into the same Python process:
  production runs in a **subprocess** via `production/_ab_cli.py`; native is imported
  directly. Usage: `./.venv/Scripts/python.exe ab_compare.py "A.pdf" "B.pdf"`.
- **`.gitignore`** — covers both pipelines' runtime dirs (`inbox/`, `processed/`,
  `reports/`, `saved_reports/`, `*.pdf`, `.env`) via unanchored patterns, so it applies
  at any depth without duplication.

## HARD CONSTRAINTS (repo-wide, do not violate)

- **DO NOT `git commit` or push until the user explicitly asks.** They control commit
  points; leave finished work uncommitted and wait.
- **DO NOT change output-parameter WEIGHTS or verdict thresholds** in either pipeline's
  `app/config.py`. The 11/11/12… pillar weights and the 80/51 cutoffs are fixed in BOTH
  copies (they must stay identical between production and native for a fair A/B).
- **CREDITS ARE LOW.** Avoid Claude/API calls. Extraction/parsing/scoring audits should
  stay free (pdfplumber + regex + DNS/web scrape). Cap any paid test at ~4 letters.
- **DO NOT delete any offer-letter PDFs** (the source letters), in either pipeline's
  folder. Generated reports are disposable: native's local `saved_reports/` + `reports/`
  were cleared 2026-12-02 with the user's OK (live reports live in Supabase).
- Work **one item at a time** (limit-conscious).

## What moved (2026-08-19 restructure)

Previously `app/`, `main.py`, `static/`, `inbox/`, `processed/`, `reports/`,
`saved_reports/`, `requirements.txt`, `Dockerfile`, docs, and the audit scripts all lived
at repo root and were shared implicitly with `native/` via a `sys.path` hack into the
parent directory. They are now fully duplicated: **production/** owns the original
files (moved, not copied) and **native/** got its own independent copy of `app/` plus
its own config/deps. `native/main_native.py` now adds only
`native/` itself to `sys.path` (not the repo root), so `from app.X import Y` resolves to
`native/app/`, never `production/app/`. `native/ab_compare.py` moved to repo root (see
above) since it inherently needs both.

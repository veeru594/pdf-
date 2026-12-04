"""
Salary reconciliation (Stage B) — the model only TRANSCRIBES rows; this module parses
every amount and does all arithmetic. Active when settings.salary_v2 != "off" (needs
findings_v2). "shadow": results are dumped and shown as [shadow] notes; "on": failures
become findings and replace the old SAL_MATH_MISMATCH.

Row (from the model): [label, section, category, period, raw, handwritten]
  category: earning | deduction | employer_contribution | benefit | variable |
            gross_total | deduction_total | net | ctc | subtotal | other
  period:   monthly | annual | hourly | one_time
Each check returns pass | fail | skip | unconfirmed. An amount is UNCONFIRMED (never
counted as verified) when it is handwritten, comes from a phone photo, or — on a
text-layer PDF — does not appear in the PDF text (the model mis-copied it).
"""
import re
from typing import Optional

CATEGORIES = {"earning", "deduction", "employer_contribution", "benefit", "variable", "gross_total",
              "deduction_total", "net", "ctc", "subtotal", "other"}
PERIODS = {"monthly", "annual", "hourly", "one_time"}

_UNIT = {"l": 1e5, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "lpa": 1e5,
         "k": 1e3, "cr": 1e7, "crore": 1e7, "crores": 1e7}
_ZERO = {"nil", "zero"}
_BLANK = {"na", "n/a", "-", "--", "—", "–", "not applicable", ""}   # no value printed: NOT zero
_PERIOD_SUFFIX = re.compile(r"\s*(?:p\.?\s*[ma]\.?|per\s+(?:month|annum|year|hour)|/\s*(?:month|annum|year|hr|hour|-))$")
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_FORMULA = re.compile(r"%|\bas\s+(?:applicable|per)\b|\bif\s+applicable\b", re.I)   # "12% of PF wage", "As Applicable"


def parse_amount(raw) -> tuple[Optional[float], Optional[float]]:
    """(value, printed_number). '2.05 L' -> (205000.0, 2.05). Unparseable -> (None, None)."""
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw), float(raw)
    s = str(raw or "").strip().lower()
    if s in _ZERO:
        return 0.0, None
    s = re.sub(r"₹|\brs\.?|\binr\b", "", s).replace("/-", "").strip().strip("()").strip()
    s = _PERIOD_SUFFIX.sub("", s).strip()
    m = re.fullmatch(r"(\d[\d,]*(?:\.\d+)?)\s*([a-z]+)?\.?", s)
    if not m:
        return None, None
    printed = float(m.group(1).replace(",", ""))
    unit = m.group(2)
    if unit and unit not in _UNIT:
        return None, None
    return round(printed * (_UNIT[unit] if unit else 1), 2), printed


def _rows(raw_rows: list) -> list[dict]:
    out = []
    for r in raw_rows or []:
        if isinstance(r, dict):
            r = [r.get("label"), r.get("section"), r.get("category"), r.get("period"), r.get("raw"), r.get("handwritten")]
        if not isinstance(r, (list, tuple)) or len(r) < 5:
            continue
        label, section, cat, period, raw = (list(r) + [None])[:5]
        hand = bool(r[5]) if len(r) > 5 else False
        out.append({"label": str(label or ""), "section": section, "raw": raw, "handwritten": hand,
                    "category": cat if cat in CATEGORIES else "other",
                    "period": period if period in PERIODS else "monthly"})
    return out


def reconcile(raw_rows: list, *, text: str = "", text_layer: bool = True, photo: bool = False) -> dict:
    rows = _rows(raw_rows)
    in_text = {round(float(n.replace(",", "")), 2) for n in _NUM.findall(text or "")} if text_layer else set()
    for r in rows:
        r["value"], printed = parse_amount(r["raw"])
        if str(r["raw"] or "").strip().lower() in _BLANK:
            r["status"], r["why"] = "blank", "no amount printed (NA/-)"
        elif r["value"] is None and _FORMULA.search(str(r["raw"] or "")):
            r["status"], r["why"] = "formula", "a rule, not an amount (kept for C8 statutory checks)"
        elif r["value"] is None:
            r["status"], r["why"] = "unparsed", "amount could not be parsed"
        elif r["handwritten"] or photo:
            r["status"], r["why"] = "unconfirmed", "handwritten/photo - verify against the image"
        elif text_layer and printed is not None and round(printed, 2) not in in_text:
            r["status"], r["why"] = "unconfirmed", "amount not found in the PDF text (mis-copied?)"
        else:
            r["status"], r["why"] = "confirmed", ""

    checks = {"C1": _c1(rows), "C2": _c2(rows)}
    per = {c: [] for c in ("C3", "C4", "C5", "C6", "C7")}
    for p in ("monthly", "annual", "hourly"):
        g = [r for r in rows if r["period"] == p and r["value"] is not None]
        if g:
            for c, res in _period_checks(g, p).items():
                per[c].append(res)
    for c, results in per.items():
        checks[c] = _merge(results)
    return {
        "checks": checks,
        "rows": rows,
        "verify_image": any(r["status"] == "unconfirmed" and r["why"].startswith("handwritten") for r in rows),
        "miscopied": [r["label"] for r in rows if r["why"].startswith("amount not found")],
    }


def _res(status, detail=""):
    return {"status": status, "detail": detail}


def _merge(results: list) -> dict:
    for s in ("fail", "unconfirmed", "pass"):
        hit = [r for r in results if r["status"] == s]
        if hit:
            return _res(s, "; ".join(r["detail"] for r in hit if r["detail"]))
    return _res("skip")


def _tol(n_parts: int, target: float) -> float:
    return max(1.0 * max(n_parts, 1), 0.002 * abs(target))


def _sum_check(label: str, parts: list, target_rows: list) -> dict:
    """parts (rows) must sum to every target row (within tolerance)."""
    if not parts or not target_rows:
        return _res("skip")
    used = parts + target_rows
    total = sum(r["value"] for r in parts)
    bad = [t for t in target_rows if abs(total - t["value"]) > _tol(len(parts), t["value"])]
    if any(r["status"] != "confirmed" for r in used):
        return _res("unconfirmed", f"{label}: uses unconfirmed amounts")
    if bad:
        return _res("fail", f"{label}: parts sum to {total:,.2f}, printed {bad[0]['value']:,.2f}")
    return _res("pass", f"{label}: {total:,.2f}")


def _c1(rows):
    bad = [r["label"] for r in rows if r["status"] == "unparsed"]
    if not rows:
        return _res("skip")
    return _res("fail", "unparsed: " + ", ".join(bad[:5])) if bad else _res("pass", f"{len(rows)} amounts parsed")


def _key(r):
    return (re.sub(r"[^a-z]", "", r["label"].lower()), r["category"])


def _c2(rows):
    """annual = 12 x monthly for the same label."""
    m = {_key(r): r for r in rows if r["period"] == "monthly" and r["value"] is not None}
    results = []
    for a in (r for r in rows if r["period"] == "annual" and r["value"] is not None):
        mo = m.get(_key(a))
        if not mo or (mo["value"] == 0 and a["value"] != 0):
            continue        # no monthly figure, or an annual-only component shown as 0 monthly
        if a["status"] != "confirmed" or mo["status"] != "confirmed":
            results.append(_res("unconfirmed", f"{a['label']}: unconfirmed amount"))
        elif abs(a["value"] - 12 * mo["value"]) > max(12.0, 0.002 * a["value"]):
            results.append(_res("fail", f"{a['label']}: annual {a['value']:,.0f} != 12 x {mo['value']:,.0f}"))
        else:
            results.append(_res("pass"))
    out = _merge(results)
    if out["status"] == "pass":
        out["detail"] = f"{len(results)} label(s) annual = 12 x monthly"
    return out


def _period_checks(g: list, p: str) -> dict:
    cat = lambda c: [r for r in g if r["category"] == c]

    def parts(c):
        """Rows to add up, without "Total employer contributions 488": the model may give a total
        line the same category as its parts, and counting both is a false mismatch."""
        rows = cat(c)
        out = [r for r in rows if not (re.search(r"\btotal\b", str(r["label"]), re.I) and r["value"] is not None
                                       and abs(sum(o["value"] or 0 for o in rows if o is not r
                                                   and not re.search(r"\btotal\b", str(o["label"]), re.I)) - r["value"]) <= _tol(len(rows), r["value"]))]
        return out or rows

    earn, ded, emp, ben, var = (parts(c) for c in ("earning", "deduction", "employer_contribution", "benefit", "variable"))
    gross_t, ded_t, net, ctc = cat("gross_total"), cat("deduction_total"), cat("net"), cat("ctc")
    # The model may label "Sub Total (A)" as subtotal: a subtotal in the SAME section as the
    # earnings (deductions) is their total.
    def _own_subtotal(items):   # exactly one subtotal in their section(s), else don't guess
        c = [r for r in cat("subtotal") if items and r.get("section") in {i.get("section") for i in items}]
        return c if len(c) == 1 else []
    gross_t = gross_t or _own_subtotal(earn)
    ded_t = ded_t or _own_subtotal(ded)
    out = {"C3": _sum_check(f"{p} earnings vs gross", earn, gross_t),
           "C4": _sum_check(f"{p} deductions vs total deductions", ded, ded_t)}

    # C5: gross - deductions = net
    gross_rows = gross_t[:1] or earn
    ded_rows = ded_t[:1] or ded
    if net and gross_rows and ded_rows:
        val = sum(r["value"] for r in gross_rows) - sum(r["value"] for r in ded_rows)
        used = gross_rows + ded_rows + net
        if any(r["status"] != "confirmed" for r in used):
            out["C5"] = _res("unconfirmed", f"{p} net: uses unconfirmed amounts")
        else:
            bad = [n for n in net if abs(val - n["value"]) > _tol(len(gross_rows) + len(ded_rows), n["value"])]
            out["C5"] = (_res("fail", f"{p} gross - deductions = {val:,.2f}, printed net {bad[0]['value']:,.2f}")
                         if bad else _res("pass", f"{p} net {val:,.2f}"))
    else:
        out["C5"] = _res("skip")

    # C6: gross + employer contributions + benefits (+ variable) = CTC
    if ctc and gross_rows:
        fixed = sum(r["value"] for r in gross_rows + emp + ben)
        with_var = fixed + sum(r["value"] for r in var)
        used = gross_rows + emp + ben + var + ctc
        n = len(gross_rows + emp + ben + var)
        bad = [c for c in ctc if min(abs(fixed - c["value"]), abs(with_var - c["value"])) > _tol(n, c["value"])]
        if any(r["status"] != "confirmed" for r in used):
            out["C6"] = _res("unconfirmed", f"{p} CTC: uses unconfirmed amounts")
        elif bad:
            out["C6"] = _res("fail", f"The {p} parts add up to {fixed:,.0f}" + (f" ({with_var:,.0f} with variable pay)" if var else "")
                             + f", but the letter says the CTC is {bad[0]['value']:,.0f}")
        else:
            out["C6"] = _res("pass", f"{p} CTC reconciles")
    else:
        out["C6"] = _res("skip")

    # C7: CTC stated in the body = CTC in the table/annexure
    body = [c for c in ctc if str(c.get("section") or "").lower() == "body"]
    table = [c for c in ctc if c not in body]
    if body and table:
        if any(r["status"] != "confirmed" for r in body + table):
            out["C7"] = _res("unconfirmed", f"{p} CTC body vs table: unconfirmed amounts")
        else:
            miss = [b for b in body if not any(abs(b["value"] - t["value"]) <= _tol(1, t["value"]) for t in table)]
            out["C7"] = (_res("fail", f"{p} CTC in body {miss[0]['value']:,.0f} not in table") if miss
                         else _res("pass", f"{p} body CTC matches table"))
    else:
        out["C7"] = _res("skip")
    return out


# ── findings ─────────────────────────────────────────────────────────────────
_FAIL_CODE = {"C2": "SAL_PERIOD_MISMATCH", "C3": "SAL_GROSS_MISMATCH", "C4": "SAL_DEDUCTION_MISMATCH",
              "C5": "SAL_NET_MISMATCH", "C6": "SAL_CTC_MISMATCH", "C7": "SAL_CTC_INCONSISTENT"}


def findings(result: dict, shadow: bool) -> list:
    """Findings from a reconcile() result. shadow=True: same findings as [shadow] notes
    (info) so they show in the dump/report without touching the verdict."""
    from app.findings import _f
    out = []
    for c, code in _FAIL_CODE.items():
        if result["checks"].get(c, {}).get("status") == "fail":
            out.append(_f(code, result["checks"][c]["detail"]))
    if result["checks"].get("C1", {}).get("status") == "fail":
        out.append(_f("SAL_UNPARSED", result["checks"]["C1"]["detail"]))
    if result["verify_image"]:
        n = sum(r["why"].startswith("handwritten") for r in result["rows"])
        out.append(_f("SAL_VERIFY_IMAGE", f"{n} amount(s) read from handwriting or a phone photo - never treated as confirmed."))
    if result["miscopied"]:
        out.append(_f("SAL_MISCOPIED", "Not found in the PDF text: " + ", ".join(result["miscopied"][:5])))
    if shadow:
        for f in out:
            f.severity, f.title = "info", f"[shadow] {f.title}"
    return out

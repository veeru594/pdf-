"""
pdf_report.py — render an AnalysisResult to a clean, professional PDF using
PyMuPDF's Story engine (already a dependency — no new packages). The web UI is
dark/terminal; the downloadable report is a light, print-ready document.
"""
import io
import html as _html
from datetime import datetime

import fitz

from app.models import AnalysisResult

_PILLARS = [
    ("image_tampering", "Image Tampering"), ("signature_tampering", "Signature Tampering"),
    ("text_tampering", "Text Tampering"), ("date_tampering", "Date Tampering"),
    ("salary_details", "Salary Details"), ("grammar_errors", "Grammar & Terms"),
    ("hr_signature_details", "HR / Signature"), ("company_details", "Company Details"),
    ("company_online", "Online Presence"),
]
_VCOLOR = {"green": "#1a7f37", "yellow": "#9a6700", "red": "#cf222e"}


def _e(v) -> str:
    return _html.escape(str(v)) if v not in (None, "") else "—"


def build_pdf(result: AnalysisResult, source_name: str) -> bytes:
    r = result
    vcol = _VCOLOR.get(r.verdict_color, "#9a6700")
    ls = r.letter_summary or {}

    pillars_rows = ""
    for key, label in _PILLARS:
        p = getattr(r.score_breakdown, key)
        pct = int(round(p.score / p.max * 100)) if p.max else 0
        pillars_rows += (
            f"<tr><td>{label}</td>"
            f"<td align='right'><b>{p.score:g}</b> / {p.max}</td>"
            f"<td>{pct}%</td>"
            f"<td>{_e(p.reasoning)}</td></tr>"
        )

    flag_rows = ""
    for f in (r.flags or []) + (r.notes or []):   # notes = info findings (findings_v2)
        c = _VCOLOR.get(f.severity, "#57606a")
        flag_rows += (f"<tr><td valign='top' style='color:{c}'><b>{f.severity.upper()}</b></td>"
                      f"<td><b>{_e(f.title)}</b><br/>{_e(f.detail)}</td></tr>")
    if not flag_rows:
        flag_rows = "<tr><td colspan='2' style='color:#57606a'>No flags raised.</td></tr>"

    gate = (f"<p style='color:{vcol}'><b>Hard gate:</b> {_e(r.hard_gate_reason)}</p>"
            if r.hard_gate_triggered else "")

    html = f"""
<html><head><style>
  body {{ font-family: sans-serif; color:#1f2328; font-size:10pt; }}
  h1 {{ font-size:17pt; margin:0; }}
  .sub {{ color:#57606a; font-size:8.5pt; margin:2pt 0 10pt 0; }}
  .verdict {{ font-size:13pt; font-weight:bold; color:{vcol}; }}
  .score {{ font-size:30pt; font-weight:bold; }}
  .denom {{ color:#57606a; font-size:11pt; }}
  table {{ width:100%; border-collapse:collapse; font-size:8.5pt; }}
  th {{ text-align:left; color:#57606a; border-bottom:1px solid #d0d7de; padding:3pt; }}
  td {{ border-bottom:1px solid #eaeef2; padding:3pt; vertical-align:top; }}
  h3 {{ font-size:10.5pt; margin:14pt 0 4pt 0; border-bottom:2px solid #1f2328; padding-bottom:2pt; }}
  .meta td {{ border:none; padding:1pt 8pt 1pt 0; }} .k {{ color:#57606a; }}
  .foot {{ color:#8c959f; font-size:7.5pt; margin-top:14pt; border-top:1px solid #d0d7de; padding-top:5pt; }}
</style></head><body>
  <h1>OfferVerify — Report</h1>
  <div class="sub">{_e(source_name)} &nbsp;·&nbsp; generated {datetime.now():%Y-%m-%d %H:%M} &nbsp;·&nbsp; native engine (regex-free)</div>

  <table><tr>
    <td width="38%"><span class="score">{r.overall_score}</span><span class="denom">/100</span></td>
    <td><span class="verdict">{r.verdict}</span><br/>Recommended action: <b>{_e(r.recommended_action)}</b></td>
  </tr></table>
  <p>{_e(r.summary)}</p>
  {gate}

  <h3>Pillar Breakdown</h3>
  <table><tr><th>Pillar</th><th align="right">Score</th><th>%</th><th>Reasoning</th></tr>
  {pillars_rows}</table>

  <h3>Flags</h3>
  <table>{flag_rows}</table>

  <h3>Extracted Summary</h3>
  <table class="meta">
    <tr><td class="k">Company</td><td>{_e(ls.get('company_name'))}</td><td class="k">CIN / GST</td><td>{_e(ls.get('company_cin'))}</td></tr>
    <tr><td class="k">Domain</td><td>{_e(ls.get('company_domain'))}</td><td class="k">Candidate</td><td>{_e(ls.get('candidate_name'))}</td></tr>
    <tr><td class="k">Role</td><td>{_e(ls.get('job_title'))}</td><td class="k">Employment</td><td>{_e(ls.get('employment_type'))}</td></tr>
    <tr><td class="k">Offer date</td><td>{_e(ls.get('offer_date'))}</td><td class="k">Joining date</td><td>{_e(ls.get('joining_date'))}</td></tr>
    <tr><td class="k">CTC (annual)</td><td>{_e(ls.get('ctc_annual'))}</td><td class="k">HR</td><td>{_e(ls.get('hr_name'))} / {_e(ls.get('hr_designation'))}</td></tr>
  </table>

  <div class="foot">OfferVerify native pipeline · Claude vision+text scoring, deterministic forensic gates ·
  This is an automated risk assessment, not a hiring decision. Verify flagged items against the source before acting.</div>
</body></html>"""
    if r.report:                    # findings_v2: the new structure (same text as the web UI)
        html = report_html(r, source_name)

    buf = io.BytesIO()
    writer = fitz.DocumentWriter(buf)
    story = fitz.Story(html=html)
    mediabox = fitz.paper_rect("a4")
    content = mediabox + (36, 36, -36, -36)
    more = 1
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(content)
        story.draw(dev)
        writer.end_page()
    writer.close()
    return buf.getvalue()


# ── findings_v2 report: verdict -> what to check -> verified -> unverified -> next step -> pillars ──
_SEV = {"red": "MUST CHECK", "yellow": "CHECK"}


def sections_html(r: AnalysisResult) -> str:
    """The report body as an HTML fragment (escaped). Shared by the PDF, the saved HTML
    report and the web UI so all three say the same thing. Empty when findings_v2 is off."""
    rep = r.report or {}
    if not rep:
        return ""
    out = [f"<div class='headline v-{_e(r.verdict_color)}'>{_e(rep.get('headline'))}</div>"]

    checks = rep.get("checks") or []
    out.append("<h3>What needs checking</h3>")
    if checks:
        for c in checks:
            sev = c["severity"]
            out.append(
                f"<div class='card card-{sev}'>"
                f"<b class='sev-{sev}'>{_SEV.get(sev, 'NOTE')}: {_e(c['title'])}</b><br/>"
                f"<span>{_e(c['evidence'])}</span><br/>"
                + (f"<span class='muted'>Why it matters: {_e(c['why'])}</span><br/>" if c.get("why") else "")
                + (f"<span><b>Ask / do:</b> {_e(c['ask'])}</span>" if c.get("ask") else "")
                + "</div>")
    else:
        out.append("<p>Nothing needs checking.</p>")

    def _list(title, items):
        if items:
            out.append(f"<h3>{title}</h3><ul>" + "".join(f"<li>{_e(i)}</li>" for i in items) + "</ul>")

    _list("What we verified", rep.get("verified"))
    _list("What we could not verify", rep.get("unverified"))
    out.append(f"<h3>Next step</h3><p>{_e(rep.get('next_step'))}</p>")
    notes = [n for n in (r.notes or []) if not n.title.startswith("[shadow]")]
    if notes:
        _list("Notes (for information)", [f"{n.title}: {n.detail}" for n in notes])

    rows = ""
    for key, label in _PILLARS:
        p = getattr(r.score_breakdown, key)
        rows += (f"<tr><td>{label}</td><td align='right'>{p.score:g} / {p.max}</td>"
                 f"<td>{_e((p.reasoning or '')[:140])}</td></tr>")
    out.append("<h3>Pillar scores</h3><table><tr><th>Pillar</th><th align='right'>Score</th><th>Note</th></tr>"
               + rows + f"</table><p class='muted'>Total {r.overall_score}/100. The verdict comes from the "
               "findings above; the pillar scores are background.</p>")
    return "\n".join(out)


def report_html(r: AnalysisResult, source_name: str) -> str:
    """Full light-theme page (saved HTML report and the PDF)."""
    ls = r.letter_summary or {}
    return f"""<html><head><meta charset="utf-8"><title>OfferVerify report</title><style>
  body {{ font-family: sans-serif; color:#1f2328; font-size:10pt; max-width:820px; margin:auto; }}
  h1 {{ font-size:16pt; margin:0; }} h3 {{ font-size:10.5pt; margin:12pt 0 4pt 0; border-bottom:2px solid #1f2328; }}
  table {{ width:100%; border-collapse:collapse; font-size:8.5pt; }}
  th {{ text-align:left; color:#57606a; border-bottom:1px solid #d0d7de; padding:3pt; }}
  td {{ border-bottom:1px solid #eaeef2; padding:3pt; vertical-align:top; }} li {{ margin-bottom:2pt; }}
  .sub {{ color:#57606a; font-size:8.5pt; margin:2pt 0 8pt 0; }} .k, .muted {{ color:#57606a; }}
  .headline {{ font-size:13pt; font-weight:bold; margin:4pt 0; }} .v-red {{ color:#cf222e; }} .v-yellow {{ color:#9a6700; }} .v-green {{ color:#1a7f37; }}
  .card {{ border-left:3px solid #d0d7de; padding:2pt 0 2pt 7pt; margin:0 0 7pt 0; }} .card-red {{ border-left-color:#cf222e; }} .card-yellow {{ border-left-color:#9a6700; }}
  .sev-red {{ color:#cf222e; }} .sev-yellow {{ color:#9a6700; }}
</style></head><body>
  <h1>OfferVerify - Report</h1>
  <div class="sub">{_e(source_name)} · generated {datetime.now():%Y-%m-%d %H:%M} · score {r.overall_score}/100 · action {_e(r.recommended_action)} · model {_e(r.model)}</div>
  {sections_html(r)}
  <h3>Letter details (as read)</h3>
  <table>
    <tr><td class="k">Company</td><td>{_e(ls.get('company_name'))}</td><td class="k">CIN / GST</td><td>{_e(ls.get('company_cin'))}</td></tr>
    <tr><td class="k">Candidate</td><td>{_e(ls.get('candidate_name'))}</td><td class="k">Role</td><td>{_e(ls.get('job_title'))}</td></tr>
    <tr><td class="k">Offer date</td><td>{_e(ls.get('offer_date'))}</td><td class="k">Joining date</td><td>{_e(ls.get('joining_date'))}</td></tr>
    <tr><td class="k">Employment</td><td>{_e(ls.get('employment_type'))}</td><td class="k">CTC (annual)</td><td>{_e(ls.get('ctc_annual'))}</td></tr>
  </table>
  <p class="sub">Automated risk assessment, not a hiring decision. Verify flagged items with the company before acting.</p>
</body></html>"""

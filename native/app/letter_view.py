"""
letter_view.py - what the web page needs to show the letter itself: page images, the nine
pieces it is cut into, and where each flag sits on the page. No AI calls, and nothing is
stored: everything is worked out from the uploaded file each time.

Boxes are {page, x, y, w, h} as fractions of the page. "approx" = only the area is known
(scans have no text to search), and the page shows it as a dashed box.
"""
import base64
import html
import io
import re
from datetime import datetime

import fitz

from app.findings import _DOMAIN_RX
from app.pdf_reader import _SIGN_OFF, _detect_key_pages

MAX_PAGES = 20      # ponytail: later pages are not shown; 1 of 418 saved letters is longer

ASK = "Ask the company's HR to confirm it. Use contact details you found yourself, not the ones in the letter."
ORIGINAL = "Ask for the original file the company sent."
PAY = "Ask HR for the full salary breakdown."

# code: (piece it belongs to, why it matters, what to do). None = about the whole file.
ADVICE = {
    "COMPOSITE_FORGERY": ("image_tampering", "The page is built from layers placed on a picture, which is how forged letters are made.", ASK),
    "EDIT_LAUNDERING": ("text_tampering", "The file shows an edited date and was then re-saved with an online tool, which hides edits.", ASK),
    "FRAUD_PHRASE": ("grammar_errors", "Genuine employers rarely write this in an offer letter.", "Don't pay anything or share bank details until the company confirms the letter."),
    "PAYMENT_REQUESTED": ("grammar_errors", "Genuine employers don't charge people for a job.", "Don't pay anything or share bank details."),
    "UNFILLED_TEMPLATE": ("text_tampering", "Blanks from a template were never filled in.", ASK),
    "DATE_IMPOSSIBLE": ("date_tampering", "HR sometimes issues a letter after the person joins, but a changed date looks the same.", "Ask HR when the letter was issued."),
    "OFFER_FUTURE": ("date_tampering", "A letter can't be issued on a date that hasn't come yet.", "Ask HR when the letter was issued."),
    "OFFER_STALE": ("date_tampering", "An old letter may no longer be valid, or may have been reused.", "Ask HR whether the offer still stands."),
    "CONTRACT_ENDED": ("date_tampering", "The job described in this letter is already over.", "Ask for a current letter."),
    "DATES_INCONSISTENT": ("date_tampering", "Dates that disagree can mean one was changed.", ASK),
    "EMPLOYMENT_TYPE_CONFLICT": ("grammar_errors", "The letter says two different things about the type of job.", ASK),
    "SCAN_LOW_CONFIDENCE": (None, "A scan hides fonts and edits, so fewer checks were possible.", ORIGINAL),
    "VISUAL_UNVERIFIED": (None, "Some checks on the look of the letter could not run.", "Look at the logo, stamp and signature yourself."),
    "DESIGN_TOOL_METADATA": (None, "HR teams rarely use design software to make offer letters.", ORIGINAL),
    "ONLINE_EDITOR": (None, "Online PDF tools can change a letter and erase its history.", ORIGINAL),
    "REPRINTED_COPY": (None, "This is a re-printed copy, so its history is lost.", ORIGINAL),
    "META_FUTURE_CREATION": (None, "The file's date is wrong, which can happen when it has been altered.", ORIGINAL),
    "META_SPECIMEN_MARKER": (None, "The file describes itself as a sample.", ORIGINAL),
    "EDIT_ARTIFACT": ("date_tampering", "A date on its own line is a common trace of editing.", ASK),
    "TEXT_EDIT_SIGNS": ("text_tampering", "Text that doesn't match its surroundings may have been changed later.", ASK),
    "NAME_MISMATCH": ("text_tampering", "Someone may have reused another person's letter.", "Ask HR who this letter was issued to."),
    "LOW_COMPLETENESS": (None, "Genuine letters usually include these details.", ASK),
    "NO_SIGNATORY": ("hr_signature_details", "A genuine offer is issued by a named person or role.", "Ask HR who issued the letter."),
    "PASTED_SIGNATURE_OR_STAMP": ("signature_tampering", "It may have been copied from another document.", "Ask the person who signed it to confirm."),
    "ESIGN_DIGEST_MISMATCH": ("signature_tampering", "The letter was changed after it was digitally signed.", ASK),
    "ESIGN_CHANGED_AFTER_SIGNING": ("signature_tampering", "Something was added after the digital signature.", ORIGINAL),
    "ISSUER_MISMATCH": ("company_details", "The letter names more than one company.", ASK),
    "NO_ONLINE_PRESENCE": (None, "We couldn't confirm that this company exists. Small companies are often missing online.", ASK),
    "DOMAIN_FAKE": ("company_online", "A real company can receive email at its own address.", "Don't reply to this address. " + ASK),
    "DOMAIN_NO_DNS": ("company_online", "It may be a typing mistake, or a made-up address.", ASK),
    "DOMAIN_NOT_OFFICIAL": ("company_online", "Fake letters often use an address that looks like the real one.", ASK),
    "CONTACT_NOT_ON_SITE": ("company_online", "The company's own site doesn't show these contact details.", ASK),
    "CONTACT_SUSPICIOUS": ("company_online", "Companies normally write from their own email address.", ASK),
    "SALARY_IMPLAUSIBLE": ("salary_details", "The amount doesn't fit the period it is given for.", PAY),
    "SAL_VERIFY_IMAGE": ("salary_details", "Handwriting and photos are easy to misread.", "Compare the amount with the letter yourself."),
    "AI_FAILED": (None, "The letter was not fully checked, so the score means little.", "Check the letter again."),
    "PROCESSING_ERROR": (None, "Part of the file could not be read.", "Check the letter again, or ask for the original file."),
    "SCORE_BELOW_80": (None, "Only letters scoring 80 or more are marked legitimate.", "See which checks scored low below."),
    "SCORE_BELOW_51": (None, "Several checks scored low at once.", "See which checks scored low below."),
}
_SAL = ("salary_details", "Amounts that don't add up can mean one was changed.", PAY)

# Where a piece usually is, when the text can't tell us: (page: 0 first, -1 last), x, y, w, h
_USUAL = {
    "image_tampering": (0, .05, .02, .45, .11), "company_details": (0, .50, .02, .45, .11),
    "company_online": (0, .05, .90, .90, .08), "date_tampering": (0, .50, .13, .45, .08),
    "text_tampering": (0, .05, .18, .60, .14), "grammar_errors": (0, .05, .36, .90, .24),
    "salary_details": (-1, .05, .30, .90, .28), "signature_tampering": (-1, .05, .70, .45, .20),
    "hr_signature_details": (-1, .50, .70, .45, .20),
}
_AMOUNT = re.compile(r"\d{1,3}(?:,\d{2,3})+|\b\d{4,7}\b")
_DATE = re.compile(r"\b\d{1,2}\s*(?:st|nd|rd|th)?[\s./,-]+(?:\d{1,2}|[a-z]{3,9})[\s./,-]+20\d\d|[a-z]{3,9}\s+\d{1,2},?\s+20\d\d", re.I)


def _box(page, rect, pno: int) -> dict:
    """PDF rectangle -> fractions of the page as it is displayed (text coordinates ignore rotation)."""
    r = fitz.Rect(rect) * page.rotation_matrix
    W, H = page.rect.width or 1, page.rect.height or 1
    x, y = min(max(r.x0 / W, 0), 1), min(max(r.y0 / H, 0), 1)
    return {"page": pno, "x": x, "y": y, "w": min(r.width / W, 1 - x), "h": min(r.height / H, 1 - y)}


def _piece(b: dict) -> dict:
    """Pad a box and keep it a sensible size to look at."""
    w, h = min(max(b["w"] + .04, .42), 1), min(max(b["h"] + .025, .07), .28)
    x, y = min(max(b["x"] - .02, 0), 1 - w), min(max(b["y"] - .012, 0), 1 - h)
    return {"page": b["page"], **{k: round(v, 4) for k, v in (("x", x), ("y", y), ("w", w), ("h", h))}}


def _pieces(doc) -> dict:
    n = min(len(doc), MAX_PAGES)
    blocks = [[(_box(doc[p], b[:4], p), b[4]) for b in doc[p].get_text("blocks") if b[6] == 0 and b[4].strip()]
              for p in range(n)]
    salary, sign = _detect_key_pages(doc, n)
    last = sign[-1] if sign else n - 1

    def find(rx, pages, low=0.0):
        # the shortest match: "Manager, HR" rather than a long clause that mentions HR
        hits = [(len(t), n, b) for n, (b, t) in enumerate(x for p in pages for x in blocks[p])
                if b["y"] >= low and re.search(rx, t, re.I | re.M)]
        return min(hits, key=lambda h: h[:2])[2] if hits else None

    logo = next((_box(doc[0], i["bbox"], 0) for i in sorted(doc[0].get_image_info(), key=lambda i: i["bbox"][1])
                 if fitz.Rect(i["bbox"]).get_area() < .3 * doc[0].rect.get_area()), None)
    body = max((x for p in blocks for x in p), key=lambda x: len(x[1]), default=(None,))[0]
    pay = [b for b, t in blocks[salary[-1]] if _AMOUNT.search(t)] if salary else []
    top = max(pay, key=lambda b: sum(b["y"] <= o["y"] <= b["y"] + .26 for o in pay), default=None)
    off = find(_SIGN_OFF.pattern + r"|regards|signature", [last])
    found = {
        "image_tampering": logo if logo and logo["y"] < .3 else None,
        "company_details": find(r"\b(pvt|private|limited|ltd|llp)\b", [0]),
        "company_online": find(r"@\w|www\.|https?://", range(n)),
        "date_tampering": find(_DATE.pattern, range(n)),
        "text_tampering": find(r"^\s*(dear|to)\b", [0]),
        "grammar_errors": body,
        "salary_details": {**top, "x": .05, "w": .9, "h": max(b["y"] + b["h"] for b in pay) - top["y"]} if top else None,
        "signature_tampering": {**off, "h": off["h"] + .10} if off else None,
        "hr_signature_details": find(r"manager|human resource|\bhr\b|director|head\b|signatory", [last], .3),
    }
    out = {}
    for key, (p, x, y, w, h) in _USUAL.items():
        usual = {"page": n - 1 if p else 0, "x": x, "y": y, "w": w, "h": h}
        out[key] = _piece(found[key]) if found[key] else usual
    return out


def preview(data: bytes) -> dict:
    """Page images and the nine pieces, shown while the letter is being checked."""
    with fitz.open(stream=data, filetype="pdf") as doc:
        pages = []
        for page in list(doc)[:MAX_PAGES]:
            z = 1100 / max(page.rect.width, page.rect.height * .5, 1)    # fixed size, however big the page claims to be
            jpg = page.get_pixmap(matrix=fitz.Matrix(z, z)).tobytes("jpeg", jpg_quality=75)
            pages.append({"src": "data:image/jpeg;base64," + base64.b64encode(jpg).decode(),
                          "ratio": round(page.rect.width / page.rect.height, 4)})
        return {"pages": pages, "pieces": _pieces(doc), "total": len(doc)}


def _date_forms(iso: str) -> list:
    d = datetime.strptime(iso, "%Y-%m-%d")
    th = "th" if 10 < d.day < 14 else {1: "st", 2: "nd", 3: "rd"}.get(d.day % 10, "th")
    days, out = {f"{d.day}", f"{d.day:02d}", f"{d.day}{th}", f"{d.day:02d}{th}"}, [iso]
    for m in {f"{d:%B}", f"{d:%b}"}:
        out += [f"{x}{s}{m}{s2}{d.year}" for x in days for s, s2 in ((" ", " "), ("-", "-"), (" ", ", "))]
        out += [f"{m} {x}{c} {d.year}" for x in days for c in (",", "")]
    return out + [f"{d:%d}{s}{d:%m}{s}{d.year}" for s in "/-."]


def _places(doc, flag: dict, summary: dict) -> list:
    """Where the words, amounts and dates this flag talks about are printed."""
    code, detail = flag.get("code") or "", flag.get("detail") or ""
    dates = re.findall(r"\b20\d\d-\d\d-\d\d\b", detail)
    if code in ("DATE_IMPOSSIBLE", "OFFER_FUTURE", "OFFER_STALE"):
        dates += [summary.get("joining_date"), summary.get("offer_date")]
    text = re.sub(r"\b20\d\d-\d\d-\d\d\b", " ", detail)
    terms = re.findall(r"[\"“‘]([^\"”’]{4,90})[\"”’]|(?<!\w)'([^']{4,90})'(?!\w)", text)
    terms = [a or b for a, b in terms] + _DOMAIN_RX.findall(text.lower()) + re.findall(r"[\w.+-]+@[\w.-]+\w", text)
    if code in ("FRAUD_PHRASE", "UNFILLED_TEMPLATE"):
        terms = detail.split(", ")
    amounts = {re.sub(r"\D", "", a) for a in _AMOUNT.findall(text)} if code.startswith("SAL") else set()

    out = []
    for pno in range(min(len(doc), MAX_PAGES)):
        page = doc[pno]
        for t in dict.fromkeys(terms):
            out += [_box(page, r, pno) for r in page.search_for(t)[:2]]
        for iso in dict.fromkeys(d for d in dates if d):
            try:
                out += next(([_box(page, hit[0], pno)] for f in _date_forms(iso) if (hit := page.search_for(f))), [])
            except ValueError:
                pass
        # whole words only: "35,000" must not match inside "1,35,000"
        out += [_box(page, w[:4], pno) for w in (page.get_text("words") if amounts else [])
                if re.sub(r"\.00$|\D", "", w[4].rstrip("/-")) in amounts]
    uniq = {(b["page"], round(b["x"], 2), round(b["y"], 2)): b for b in out}
    return list(uniq.values())[:4]


def explain(data: bytes, flags: list, summary: dict) -> list:
    """One entry per flag: its piece, why it matters, what to do and where it is on the letter."""
    out = []
    with fitz.open(stream=data, filetype="pdf") as doc:
        pieces = _pieces(doc)
        for f in flags:
            code = f.get("code") or ""
            if f.get("severity") == "info":     # small issues and notes: marked only where the exact words are found
                boxes = _places(doc, f, {}) if code in ("SMALL_ISSUE", "OTHER") else []
                out.append({"piece": None, "why": "", "todo": "", "approx": False, "boxes": boxes})
                continue
            piece, why, todo = ADVICE.get(code) or (_SAL if code.startswith("SAL_") else (None, "", ASK))
            boxes = _places(doc, f, summary) if piece else []
            approx = bool(piece and not boxes)
            out.append({"piece": piece, "why": why, "todo": todo, "approx": approx,
                        "boxes": [pieces[piece]] if approx else boxes})
    return out


_INK = {"red": (.70, .15, .12), "yellow": (.75, .52, 0), "info": (.04, .36, .54)}


def marked_pdf(data: bytes, items: list) -> bytes:
    """The letter with its numbered problems drawn on it, then a page that lists them. Never stored."""
    esc = lambda v: html.escape(str(v or ""))
    pins = []
    with fitz.open(stream=data, filetype="pdf") as doc:
        for n, it in enumerate(items, 1):
            color, seen = _INK.get(it.get("severity"), _INK["info"]), set()
            for b in it.get("boxes") or []:
                pno = int(b["page"])
                if not 0 <= pno < len(doc):
                    continue
                page = doc[pno]
                if pno not in seen:
                    page.wrap_contents()
                W, H = page.rect.width, page.rect.height
                r = fitz.Rect(b["x"] * W, b["y"] * H, (b["x"] + b["w"]) * W, (b["y"] + b["h"]) * H)
                page.draw_rect(r * page.derotation_matrix, color=color, width=.8, fill=None if it.get("approx") else color,
                               fill_opacity=.18, dashes="[3] 0" if it.get("approx") else None)
                if pno not in seen:             # one number per page, in the left margin so it covers no words
                    seen.add(pno)
                    y = r.y0 + 8 if it.get("approx") else (r.y0 + r.y1) / 2
                    at = fitz.Point(14 + 15 * sum(p == pno and abs(y - v) < 13 for p, v in pins), y)
                    pins.append((pno, y))
                    page.draw_circle(at * page.derotation_matrix, 6.5, color=color, fill=color)
                    page.insert_text(fitz.Point(at.x - 2.4 * len(str(n)), at.y + 3) * page.derotation_matrix, str(n),
                                     fontsize=8.5, fontname="hebo", color=(1, 1, 1), rotate=page.rotation)
        rows = "".join(f"<p><b>{n}. {esc(it.get('title'))}</b><br/>{esc(it.get('detail'))}</p>" for n, it in enumerate(items, 1))
        buf = io.BytesIO()
        writer, story = fitz.DocumentWriter(buf), fitz.Story(
            html=f"<body style='font-family:sans-serif;font-size:10pt'><h2>What we marked on this letter</h2>{rows}</body>")
        more = 1
        while more:
            dev = writer.begin_page(fitz.paper_rect("a4"))
            more, _ = story.place(fitz.paper_rect("a4") + (48, 48, -48, -48))
            story.draw(dev)
            writer.end_page()
        writer.close()
        with fitz.open(stream=buf.getvalue(), filetype="pdf") as notes:
            doc.insert_pdf(notes)
        return doc.tobytes(garbage=3, deflate=True)

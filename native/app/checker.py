"""
checker.py — DNS resolution + company online presence verification.

Online presence uses a layered approach (highest → lowest confidence):
  1. Direct website fetch  — if the email domain exists, try https://{domain}.
     A live HTTPS site with real content is the strongest possible signal.
  2. Wikipedia REST API    — clean JSON, no bot-blocking. High-quality positive.
  3. DuckDuckGo HTML       — friendlier to bots than Google.
  4. Likely web addresses  — only when the letter prints none. A site that names the
                             company is shown for a person to check, never scored.
"""
import re
import requests
import dns.resolver
from typing import Optional
from app.models import DnsResult, CompanyOnlineResult
from app.config import settings


UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": UA,
    "Accept-Language": "en-US,en;q=0.9",
}

# Domains we treat as generic — finding the company website here proves nothing.
GENERIC_EMAIL_DOMAINS = {
    "gmail.com", "yahoo.com", "yahoo.co.in", "outlook.com", "hotmail.com",
    "live.com", "rediffmail.com", "protonmail.com", "icloud.com", "aol.com",
}


# ── DNS ──────────────────────────────────────────────────────────

def check_domain(domain: Optional[str]) -> DnsResult:
    """
    Check whether the company domain extracted from the letter is real.
    Two independent checks:
      dns_valid       = A record resolves (domain EXISTS)
      mx_records_exist = MX record found (domain has its OWN mail server)
    Many legitimate companies use Gmail/Office365 — no MX on own domain is normal.
    dns_valid is the primary fraud signal; mx_records_exist is informational.
    """
    if not domain or domain.strip() == "":
        return DnsResult(
            domain=None,
            dns_valid=False,
            mx_records_exist=False,
            note="No domain provided"
        )

    # Clean domain: remove www., http://, etc.
    domain = domain.strip().lower()
    domain = re.sub(r'^https?://', '', domain)
    domain = re.sub(r'^www\.', '', domain)
    domain = domain.rstrip('/')
    
    # Validate domain format
    if not re.match(r'^[a-z0-9][a-z0-9.\-]*\.[a-z]{2,}$', domain):
        return DnsResult(
            domain=domain,
            dns_valid=False,
            mx_records_exist=False,
            note=f"Invalid domain format: {domain}"
        )

    notes = []
    a_valid = False
    mx_valid = False
    a_lookup_error = False

    # ── CHECK 1: A record — does the domain exist at all? ───────────
    try:
        dns.resolver.resolve(domain, 'A')
        a_valid = True
        notes.append("domain resolves (A record OK)")
    except dns.resolver.NXDOMAIN:
        notes.append("domain does not exist (NXDOMAIN)")
    except dns.resolver.NoAnswer:
        a_valid = True
        notes.append("domain exists (no A record, but not NXDOMAIN)")
    except Exception as e:
        # Timeout / resolver failure / no nameservers — this is a SYSTEM error,
        # NOT evidence the domain is fake. Flag it so scoring won't treat the
        # unresolved result as a genuine "domain does not exist" negative.
        a_lookup_error = True
        notes.append(f"A record lookup failed (system error): {str(e)[:80]}")

    # ── CHECK 2: MX record — does domain host its own email? ────────
    try:
        records = list(dns.resolver.resolve(domain, 'MX'))
        mx_count = len(records)
        mx_valid = mx_count > 0
        if mx_valid:
            notes.append(f"{mx_count} MX record(s) found")
        else:
            notes.append("no MX records")
    except dns.resolver.NXDOMAIN:
        notes.append("domain does not exist (MX NXDOMAIN)")
    except dns.resolver.NoAnswer:
        notes.append("no MX records — company likely uses Gmail/Office365")
    except Exception:
        notes.append("MX lookup failed (may use Gmail/Office365)")

    return DnsResult(
        domain=domain,
        dns_valid=a_valid,
        mx_records_exist=mx_valid,
        note=" | ".join(notes),
        lookup_error=a_lookup_error,
    )


# ── ONLINE PRESENCE ──────────────────────────────────────────────

def check_company_online(
    company_name: Optional[str],
    domain: Optional[str] = None,
    phone: Optional[str] = None,
    address: Optional[str] = None,
) -> CompanyOnlineResult:
    """Presence check; under Stage C also compares the letter's contacts with the
    official site (phone/address are compared locally, never sent anywhere)."""
    res = _presence(company_name, domain)
    if settings.findings_v2 and settings.stage_c:
        try:
            res.contact = verify_contacts(company_name, domain, phone, address)
        except Exception as e:
            res.contact = {"error": str(e)[:120]}
    return res


def _presence(
    company_name: Optional[str],
    domain: Optional[str] = None,
) -> CompanyOnlineResult:
    """
    Layered online presence check.  Stops at the first method that confirms.
    Passing the email domain (when available) lets us go straight to the
    company's actual website — by far the strongest signal.
    """
    # Need at least one of name/domain to verify anything. A valid domain alone
    # is enough for Method 1 (direct website fetch) — don't short-circuit when
    # field extraction missed the name but we still have a letterhead domain.
    if not company_name and not domain:
        return CompanyOnlineResult(
            found=False, score=0, note="No company name or domain to check"
        )

    company_name = company_name.strip() if company_name else None
    attempted = []
    possible = ""
    errors = []          # real methods that hit a network/system error
    verify_attempts = 0  # count of REAL verification methods that ran (excludes DNS-guess)

    # ── METHOD 1: Direct website fetch (strongest signal) ──────────
    # Needs only the domain — runs even when company_name is missing.
    if domain and domain.strip().lower() not in GENERIC_EMAIL_DOMAINS:
        verify_attempts += 1
        result = _try_direct_website(domain.strip(), errors, company_name)
        if result:
            return result
        attempted.append(f"direct fetch of {domain}")

    # ── METHODS 2-5: name-based lookups (skipped when name is missing) ──
    if company_name:
        # ── METHOD 2: Wikipedia REST API ──────────────────────────
        verify_attempts += 1
        result = _try_wikipedia(company_name, errors)
        if result:
            return result
        attempted.append("Wikipedia")

        # ── METHOD 2b: Wikidata official website ──
        if settings.findings_v2 and settings.stage_c:
            verify_attempts += 1
            result = _try_wikidata(company_name, domain, errors)
            if result:
                return result
            attempted.append("Wikidata")

        # ── METHOD 3: DuckDuckGo HTML ─────────────────────────────
        verify_attempts += 1
        result = _try_duckduckgo(company_name, errors)
        if result:
            return result
        attempted.append("DuckDuckGo")

        # ── METHOD 4 (Bing) REMOVED ──────────────────────────────
        # Bing static scraping is unreliable: it returns a JS/consent page
        # (~76 KB, 0 organic result blocks) identical for real and fake names,
        # so _try_bing confirmed ANY company via the echoed query — a false
        # "online presence" that over-credited fakes and slipped past Gate 2.
        # Direct-website + Wikipedia + DuckDuckGo remain as reliable signals.

        # ── METHOD 5: DNS domain guessing (last resort, heuristic) ──
        # A guess miss tells us nothing about the real company, so it does NOT
        # count toward verify_attempts / the "did we genuinely check" decision.
        # Stage C: a guess is never "found"; a site that names the company is only shown for a person to check.
        if settings.findings_v2 and settings.stage_c:
            possible = "" if domain else _possible_site(company_name)
        else:
            result = _try_dns_guess(company_name)
            if result:
                return result
            attempted.append("DNS-guess")

    # ── Decide: did we genuinely check, or were we blocked by errors? ──
    # If every attempt raised a network/system error (zero attempts ran cleanly
    # to a negative), we could NOT actually verify presence. Mark checked=False
    # so scoring treats this as "unverified", NOT as a real "not found" signal.
    clean_runs = verify_attempts - len(errors)
    checked = clean_runs >= 1
    label = company_name or domain or "unknown"
    if not checked and attempted:
        note = (
            f"Online check could NOT complete for '{label}' — "
            f"all {len(attempted)} attempt(s) hit network/system errors: "
            f"{'; '.join(errors[:3])}"
        )
    else:
        note = f"No online presence for '{label}' — tried: {', '.join(attempted) or 'nothing'}"
    return CompanyOnlineResult(found=False, score=0, checked=checked, note=note, possible_site=possible)


# ── Method implementations ───────────────────────────────────────

def _domain_is_short_name(domain: str, company_name: str) -> bool:
    """infinx.com for 'Infinx Technology Solutions': the domain is the first word(s) of the name."""
    d = _brand(domain)
    # with and without legal words: quesscorp.com is "QUESS Corp", infinx.com is "Infinx Technology"
    return len(d) >= 4 and any(d == "".join(w[:k]) for w in (_words(company_name), _words(_LEGAL.sub(" ", company_name)))
                               for k in range(1, len(w) + 1))


def _words(s: str) -> list:
    return re.findall(r"[a-z0-9]+", (s or "").lower())


_FOR_SALE = re.compile(r"\.(?:com|in|net|org|co)\b.{0,30}\bfor sale|premium domain|buy this domain|domain is parked", re.I)
_PARKED = re.compile(r"parked|for sale|buy this domain|domain name|coming soon|under construction", re.I)


def _blocked_own_site(r, domain: str, company_name: Optional[str]) -> bool:
    """A live site we can't read (bot check or JavaScript-only). It counts only if the address is exactly
    the company's name, it stays on that address, it is not parked, and the domain receives email."""
    text = " ".join(re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>|<[^>]+>", " ", r.text).split())
    host = re.sub(r"^https?://", "", r.url).split("/")[0].split(":")[0]
    if (not company_name or r.status_code not in (200, 202, 307, 403, 429, 503) or len(text) > 400
            or _PARKED.search(text) or not host.endswith(domain) or not _domain_is_short_name(domain, company_name)):
        return False
    try:
        return bool(list(dns.resolver.resolve(domain, "MX")))
    except Exception:
        return False


def _real_site(html: str, company_name: Optional[str], domain: str = "") -> tuple[bool, str]:
    """Stage C: >= 2,000 characters of visible text AND the company's own name on the page
    (a 1 KB shell or a parent group's global site does not prove this company exists)."""
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>|<[^>]+>", " ", html or "")
    visible = " ".join(text.split())
    if len(visible) < 2000:
        return False, f"page too small ({len(visible)} characters of text)"
    if _FOR_SALE.search(visible[:800]):
        return False, "domain is for sale"
    if company_name:
        squash = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())
        name = squash(_LEGAL.sub(" ", company_name))
        page = squash(visible)
        first = (_words(_LEGAL.sub(" ", company_name)) or [""])[0]   # "futurz" on futurzhr.com
        short_ok = domain and ((_domain_is_short_name(domain, company_name) and _brand(domain) in page)
                               or (len(first) >= 5 and first not in _GENERIC_TAIL
                                   and _brand(domain).startswith(first) and first in page))
        if name and name not in page and not short_ok:
            return False, "site does not name this company (parent/group site?)"
    return True, ""


def _public_host(host: str) -> bool:
    """The domain comes from an uploaded letter: never let it point the server at an internal address.
    ponytail: redirects are not re-checked; nothing from the page is returned to the user."""
    import ipaddress, socket
    if not re.fullmatch(r"[a-z0-9][a-z0-9.\-]*\.[a-z]{2,}", host.lower()):
        return False
    try:
        return all(ipaddress.ip_address(a[4][0]).is_global for a in socket.getaddrinfo(host, 443))
    except OSError:
        return False


def _try_direct_website(domain: str, errors: list, company_name: Optional[str] = None) -> Optional[CompanyOnlineResult]:
    """Try https://{domain} and https://www.{domain}.  Live page = found."""
    bare = domain[4:] if domain.lower().startswith("www.") else domain
    candidates = [f"{s}{h}" for s, h in (("https://", bare), ("https://", f"www.{bare}"), ("http://", bare)) if _public_host(h)]
    reached = False   # did any candidate URL actually return an HTTP response?
    for url in candidates:
        try:
            r = requests.get(
                url, headers=HEADERS, timeout=8, allow_redirects=True, verify=True
            )
            reached = True
            if settings.findings_v2 and settings.stage_c and _blocked_own_site(r, bare, company_name):
                return CompanyOnlineResult(found=True, score=7, checked=True,
                                           note=f"Live website at {bare} (it blocks automated reading)")
            # 200 + at least 1.5 KB of content = a real site, not a parking page
            if r.status_code == 200 and len(r.text) > 1500:
                if settings.findings_v2 and settings.stage_c and not _real_site(r.text, company_name, bare)[0]:
                    continue          # reachable but a shell / parent site: not "found" (no +7)
                return CompanyOnlineResult(
                    found=True,
                    score=7,
                    checked=True,
                    note=f"Live website at {bare}"
                )
        except requests.exceptions.SSLError:
            reached = True   # server answered the TLS handshake — it exists
            continue          # try next URL (http://)
        except Exception:
            continue
    # If no candidate URL was reachable at all, this was a network failure —
    # not evidence the company has no site. Record it as a system error.
    if not reached:
        errors.append(f"{domain} unreachable")
    return None


# Wikimedia blocks clients that pretend to be a browser (HTTP 429), so identify honestly.
_WIKI_HEADERS = {"User-Agent": "company-lookup/1.0 python-requests"}
_GENERIC_TAIL = {"services", "service", "solutions", "solution", "technologies", "technology", "tech", "global",
                 "international", "systems", "software", "infotech", "enterprises", "consulting", "group"}


def _short_name_site(title: str, company_name: str) -> Optional[str]:
    """'VFS Global' for 'VFS Global Services Private Limited': the article title is the start of
    the name, only generic words follow, and its official website carries that same short name."""
    words = lambda t: re.findall(r"[a-z0-9]+", _LEGAL.sub(" ", t.lower()))
    t, full = words(title), words(company_name)
    if not t or full[:len(t)] != t or not set(full[len(t):]) <= _GENERIC_TAIL:
        return None
    r = requests.get("https://www.wikidata.org/w/api.php", headers=_WIKI_HEADERS, timeout=6, params={
        "action": "wbgetentities", "sites": "enwiki", "titles": title, "props": "claims", "format": "json"})
    r.raise_for_status()
    for e in r.json().get("entities", {}).values():
        for c in e.get("claims", {}).get("P856", []):
            url = c["mainsnak"].get("datavalue", {}).get("value") or ""
            if url and _brand(url.split("//")[-1].split("/")[0]) == "".join(t):
                return url.split("//")[-1].split("/")[0].removeprefix("www.")
    return None


def _try_wikipedia(company_name: str, errors: list) -> Optional[CompanyOnlineResult]:
    """Wikipedia REST API — fast, no bot-blocking, structured response."""
    try:
        # First try direct page lookup
        slug = re.sub(r"\s+", "_", company_name.strip())
        r = requests.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}",
            headers={**_WIKI_HEADERS, "Accept": "application/json"},
            timeout=6,
        )
        if r.status_code == 200:
            data = r.json()
            if data.get("type") == "standard":
                return CompanyOnlineResult(
                    found=True,
                    score=7,
                    note=f"Wikipedia entry: {data.get('title')}"
                )
        # Fallback: search API
        r = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query", "list": "search", "format": "json",
                "srsearch": company_name, "srlimit": 3,
            },
            headers=_WIKI_HEADERS, timeout=6,
        )
        if r.status_code == 200:
            hits = r.json().get("query", {}).get("search", [])
            for hit in hits:
                title = (hit.get("title") or "").lower()
                if settings.findings_v2 and settings.stage_c:
                    ok = _brand(title) == _brand(company_name)   # Stage C: exact name, not substring
                else:
                    ok = company_name.lower() in title or title in company_name.lower()
                if ok:
                    return CompanyOnlineResult(
                        found=True,
                        score=7,
                        note=f"Wikipedia search match: {hit.get('title')}"
                    )
            if settings.findings_v2 and settings.stage_c:
                for hit in hits:
                    site = _short_name_site(hit.get("title") or "", company_name)
                    if site:
                        return CompanyOnlineResult(
                            found=True, score=7,
                            note=f"Wikipedia: {hit['title']}, official website {site}")
        else:
            errors.append(f"Wikipedia refused the request (HTTP {r.status_code})")   # blocked is not "not found"
    except Exception:
        errors.append("Wikipedia request error")
    return None


def _try_wikidata(company_name: str, domain: Optional[str], errors: list) -> Optional[CompanyOnlineResult]:
    """A known company's official website that is the letter's own domain, or carries this company's name."""
    letter = re.sub(r"^www\.", "", (domain or "").strip().lower())
    api = lambda **p: requests.get("https://www.wikidata.org/w/api.php", headers=_WIKI_HEADERS, timeout=6,
                                   params={"format": "json", **p})
    first = (_words(company_name) or [""])[0]
    name = re.sub(r"\b(pvt|private|ltd|limited|llp)\b\.?", " ", company_name, flags=re.I)
    searches = [" ".join(name.split())]
    if letter and first and letter.startswith(first):           # compass-group.com -> "compass group"
        searches.append(letter.split(".")[0].replace("-", " "))
    try:
        for q in dict.fromkeys(searches):
            r = api(action="wbsearchentities", search=q, language="en", type="item", limit=5)
            r.raise_for_status()
            ids = [h["id"] for h in r.json().get("search", [])]
            if not ids:
                continue
            r = api(action="wbgetentities", ids="|".join(ids), props="claims|labels", languages="en")
            r.raise_for_status()
            for e in r.json().get("entities", {}).values():
                label = e.get("labels", {}).get("en", {}).get("value", q)
                for claim in e.get("claims", {}).get("P856", []):
                    url = claim["mainsnak"].get("datavalue", {}).get("value") or ""
                    site = url.split("//")[-1].split("/")[0].lower().removeprefix("www.")
                    own = letter and (letter == site or letter.endswith("." + site))
                    if site and (own or (_words(label)[:1] == [first] and _domain_is_short_name(site, company_name))):
                        return CompanyOnlineResult(found=True, score=7, checked=True,
                                                   note=f"Wikidata: {label}, official website {site}")
    except Exception:
        errors.append("Wikidata request error")
    return None


def _try_duckduckgo(company_name: str, errors: list) -> Optional[CompanyOnlineResult]:
    """DuckDuckGo HTML — bot-friendlier than Google.  Count organic results."""
    try:
        r = requests.post(
            "https://html.duckduckgo.com/html/",
            data={"q": f'"{company_name}"'},
            headers=HEADERS, timeout=8,
        )
        if r.status_code == 200 and len(r.text) > 3000:
            text_lc = r.text.lower()
            link_count = text_lc.count('class="result__a"') + text_lc.count('result__url')
            name_in_results = company_name.lower() in text_lc
            if name_in_results and link_count >= 2:
                return CompanyOnlineResult(
                    found=True,
                    score=7,
                    note=f"DuckDuckGo: {link_count} organic result(s)"
                )
        elif r.status_code != 200:   # HTTP 202 = bot-check page
            errors.append(f"DuckDuckGo refused the request (HTTP {r.status_code})")
    except Exception:
        errors.append("DuckDuckGo request error")
    return None


# NOTE: _try_bing was removed — Bing static scraping returns a JS/consent page
# with no organic results in the HTML, so it confirmed any name (real or fake)
# via the echoed query. Direct-website + Wikipedia + DuckDuckGo cover presence.


def _try_dns_guess(company_name: str) -> Optional[CompanyOnlineResult]:
    """Last-resort: guess likely domains and see if any resolve."""
    clean = company_name.lower()
    clean = re.sub(
        r'\b(pvt|ltd|private|limited|solutions|software|technologies|tech|'
        r'services|india|llp|inc|global|foundation|trust|corp|company|co)\b',
        '', clean,
    )
    clean = re.sub(r'[^a-z0-9]', '', clean).strip()
    if not clean:
        return None

    candidates = [
        f"{clean}.com", f"{clean}.in", f"{clean}.co.in",
        f"{clean}.org", f"{clean}.net",
    ]
    for d in candidates:
        try:
            dns.resolver.resolve(d, 'A')
            return CompanyOnlineResult(
                found=True,
                score=4,
                note=f"DNS-guess hit: {d} resolves"
            )
        except Exception:
            continue
    return None


def _names_company(html: str, company_name: str, domain: str) -> bool:
    """Does a guessed site carry this company's name? Its brand word is there by construction, so the page must
    say more: "Acmeworx Technologies" on acmeworx.com, or the name with Pvt/Private/Ltd/Limited/LLP."""
    from html import unescape
    text = " ".join(unescape(re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>|<[^>]+>", " ", html or "")).split())
    words = _words(_LEGAL.sub(" ", company_name))
    if not words or _FOR_SALE.search(text[:800]) or not (domain.endswith(".in") or re.search(r"\+91|\bIndia\b", text)):
        return False
    name = r"\b" + r"\W*".join(words)
    if "".join(words) == _brand(domain):
        name += r"\W*(?:india\W*)?(?:pvt|private|ltd|limited|llp)"
    return bool(re.search(name + r"\b", text, re.I))


def _possible_site(company_name: str) -> str:
    """The letter prints no website: try the likely addresses and return one that names the company, or ""."""
    from concurrent.futures import ThreadPoolExecutor
    words = _words(_LEGAL.sub(" ", company_name))
    core = list(words)
    while len(core) > 1 and core[-1] in _GENERIC_TAIL:
        core.pop()
    sites = [f"{b}.{tld}" for b in dict.fromkeys(("".join(core), "".join(words))) if len(b) >= 4
             for tld in ("com", "in", "co.in")]
    with ThreadPoolExecutor(6) as ex:
        hits = list(ex.map(lambda d: _public_host(d) and _names_company(_site_text(d) or "", company_name, d), sites))
    return next((d for d, ok in zip(sites, hits) if ok), "")


# ── Stage C: official site (found independently) vs the letter's contacts ──────
# The letter's phone/address are compared LOCALLY and never sent anywhere; only the
# company name goes to Wikidata / DuckDuckGo (as the presence check above already does).
_LEGAL = re.compile(r"\b(pvt|private|ltd|limited|llp|inc|corp|corporation|co|company|india|the)\b\.?", re.I)
_SUFFIXES = ("co.in", "org.in", "net.in", "gov.in", "ac.in", "co.uk", "com", "in", "org", "net", "co", "io",
             "ai", "biz", "info", "us", "uk")
_AGGREGATORS = ("linkedin.", "facebook.", "wikipedia.", "zaubacorp.", "tofler.", "indiamart.", "justdial.",
                "glassdoor.", "naukri.", "ambitionbox.", "instagram.", "twitter.", "x.com", "youtube.",
                "crunchbase.", "thecompanycheck.", "falconebiz.", "duckduckgo.", "google.", "bing.")
_PIN = re.compile(r"(?<!\d)([1-9]\d{2})\s?(\d{3})(?!\d)")


def _brand(s: str) -> str:
    """'Compass Group India Pvt. Ltd.' -> 'compassgroup'; domains: 'compass-group.co.in' -> 'compassgroup'."""
    s = (s or "").lower().strip()
    if "." in s and " " not in s:                       # a domain
        s = re.sub(r"^https?://", "", s).split("/")[0].removeprefix("www.")
        for suf in _SUFFIXES:
            if s.endswith("." + suf):
                s = s[: -len(suf) - 1]
                break
        s = s.split(".")[-1]
    return re.sub(r"[^a-z0-9]", "", _LEGAL.sub(" ", s))


def _official_domain(company_name: str) -> tuple[Optional[str], str]:
    """(domain, source). Wikidata 'official website' (P856) first, then the first
    non-aggregator DuckDuckGo result. Never the letter's own domain."""
    brand = _brand(company_name)
    try:
        r = requests.get("https://www.wikidata.org/w/api.php", headers=HEADERS, timeout=8, params={
            "action": "wbsearchentities", "search": company_name, "language": "en", "type": "item",
            "limit": 5, "format": "json"})
        for hit in r.json().get("search", []):
            label = _brand(hit.get("label") or "")
            if not label or not (label == brand or brand.startswith(label)):   # parent brand allowed
                continue
            e = requests.get("https://www.wikidata.org/w/api.php", headers=HEADERS, timeout=8, params={
                "action": "wbgetentities", "ids": hit["id"], "props": "claims", "format": "json"}).json()
            for c in e["entities"][hit["id"]].get("claims", {}).get("P856", []):
                url = c["mainsnak"].get("datavalue", {}).get("value")
                if url:
                    return re.sub(r"^https?://", "", url).split("/")[0].removeprefix("www."), "wikidata"
    except Exception:
        pass
    try:
        r = requests.post("https://html.duckduckgo.com/html/", data={"q": f"{company_name} official website"},
                          headers=HEADERS, timeout=8)
        for href in re.findall(r'class="result__url"[^>]*>\s*([^<\s]+)', r.text):
            d = href.strip().lower().removeprefix("www.").split("/")[0]
            if d and not any(a in d for a in _AGGREGATORS) and _brand(d) and _brand(d) in brand:
                return d, "search"
    except Exception:
        pass
    return None, ""


def _site_text(domain: str) -> Optional[str]:
    from concurrent.futures import ThreadPoolExecutor

    def page(path):
        for scheme in ("https://", "https://www.", "http://"):
            try:
                r = requests.get(f"{scheme}{domain}{path}", headers=HEADERS, timeout=5, allow_redirects=True)
                if r.status_code == 200 and len(r.text) > 500:
                    return r.text
            except Exception:
                continue
        return ""

    with ThreadPoolExecutor(6) as ex:
        text = " ".join(ex.map(page, ("", "/contact", "/contact-us", "/contactus", "/about", "/about-us")))
    return text.strip() or None


def domain_from_text(text: str, company_name: Optional[str]) -> Optional[str]:
    """A non-free-mail domain printed in the letter (URL or email) whose name shares the
    company's first word - e.g. compass-group.com from a Code-of-Conduct link."""
    first = (re.findall(r"[a-z0-9]{3,}", (company_name or "").lower()) or [""])[0]
    if not first:
        return None
    for d in re.findall(r"(?:https?://|www\.|@)([a-z0-9-]+(?:\.[a-z0-9-]+)+)", text or "", re.I):
        d = d.lower().removeprefix("www.").rstrip(".")
        if d not in GENERIC_EMAIL_DOMAINS and first in _brand(d):
            return d
    return None


def verify_contacts(company_name: Optional[str], letter_domain: Optional[str],
                    letter_phone: Optional[str], letter_address: Optional[str]) -> dict:
    """Stage C. Compare the letter's domain / phone / PIN code with the official site.
    Returns a plain dict stored on CompanyOnlineResult.contact (replays stay deterministic)."""
    out = {"official_domain": None, "source": "", "domain_match": None, "site_fetched": False,
           "phone_on_site": None, "pin_on_site": None}
    if not company_name:
        return out
    official, out["source"] = _official_domain(company_name)
    out["official_domain"] = official
    if not official:
        return out
    if letter_domain and letter_domain.lower() not in GENERIC_EMAIL_DOMAINS:
        out["domain_match"] = _brand(letter_domain) == _brand(official)
    site = _site_text(official)
    out["site_fetched"] = bool(site)
    if not site:
        return out
    digits = re.sub(r"\D", "", site)
    phone = re.sub(r"\D", "", letter_phone or "")
    if len(phone) >= 8:
        out["phone_on_site"] = phone[-8:] in digits
    pins = {"".join(m) for m in _PIN.findall(letter_address or "")}
    if pins:
        site_pins = {"".join(m) for m in _PIN.findall(site)}
        out["pin_on_site"] = bool(pins & site_pins)
    return out

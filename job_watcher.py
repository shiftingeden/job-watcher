#!/usr/bin/env python3
"""
job_watcher.py
==============
Daily job-watcher for Fredy Soussou. Queries PUBLIC ATS APIs (Lever, Greenhouse,
Ashby) plus RemoteOK for a watch-list of companies, dedupes against a local state
file, categorizes by role type, and writes a clickable HTML report with posting
age — then opens the report in the default browser.

Why public ATS APIs (and not LinkedIn / Indeed)
-----------------------------------------------
LinkedIn, Indeed and Glassdoor aggressively block scrapers and don't offer free
public APIs. Lever, Greenhouse and Ashby (3 widely-used applicant-tracking
systems) DO expose a stable public job-board JSON API per company. That gives us
fast, reliable data for any company on those ATSes — which covers most modern
tech employers. Curate the company list in `companies.json`.

Output
------
  reports/jobs_YYYY-MM-DD.html   — clickable HTML report grouped by category
  seen.json                       — state file (job IDs we've already shown)
  job_watcher.log                 — written by launchd when scheduled

Usage
-----
  python3 job_watcher.py           # run now
  python3 job_watcher.py --quiet   # don't auto-open the browser
  python3 job_watcher.py --reset   # clear the seen-jobs state file

Schedule on macOS — see com.local.jobwatcher.plist in this folder.
"""

import json
import os
import re
import sys
import time
import urllib.request
import urllib.error
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

# -------------------------------------------------------------------- paths --
SCRIPT_DIR    = Path(__file__).resolve().parent
COMPANIES_CFG = SCRIPT_DIR / "companies.json"
STATE_FILE    = SCRIPT_DIR / "seen.json"
REPORT_DIR    = SCRIPT_DIR / "reports"

# ------------------------------------------------------------- role buckets --
# Each category maps a friendly name to a list of regex patterns that get
# matched against the job title. Order matters: first match wins, so put the
# most specific categories at the top.
CATEGORIES = {
    "Manager / Lead, Data Engineering": [
        r"\b(manager|head|director|vp)\b.*\bdata\b.*\b(eng|platform|infra)",
        r"\bdata\b.*\b(eng|platform|infra).*\b(manager|head|director|lead)\b",
        r"\bengineering\s+manager\b.*\bdata\b",
        r"\bdata\s+(team\s+)?lead\b",
    ],
    "Senior Data Engineer / Data Platform": [
        r"\b(senior|sr\.?|staff|principal|lead)\b.*\bdata\s+(engineer|developer)\b",
        r"\b(senior|sr\.?|staff|principal|lead)\b.*\bdata\s+platform\b",
        r"\b(senior|sr\.?|staff|principal|lead)\b.*\banalytics\s+engineer\b",
        r"\bdata\s+architect\b",
    ],
    "Senior DBA (SQL Server / Oracle / PostgreSQL)": [
        r"\bdatabase\s+administrator\b",
        r"\b(senior|sr\.?|lead|principal)\b.*\bdba\b",
        r"\bdba\b.*\b(sql\s+server|oracle|postgres)",
        r"\b(sql\s+server|oracle|postgres)\b.*\bdba\b",
    ],
    "Junior / Early-Career Cloud (AWS / Azure)": [
        r"\b(junior|jr\.?|associate|entry[\s\-]?level|graduate|new\s*grad|trainee|intern)\b.*\b(cloud|aws|azure)\b",
        r"\b(cloud|aws|azure)\b.*\b(intern|trainee|associate|i\b)",
        r"\bcloud\s+support\s+engineer\b",
    ],
}

# ----------------------------------------------------------- location filter --
# Three-tier evaluation:
#   1. LOC_KEEP        — explicit Canada / North America signal → always keep
#   2. LOC_DROP        — explicit non-Canada signal             → always drop
#   3. LOC_GENERIC     — generic "remote / anywhere / worldwide" → keep
# Empty location is kept (let the human decide). The Canada check is FIRST so
# "Remote Canada; Remote US" stays in (it offers a Canadian option).

LOC_KEEP = re.compile(
    r"\b(canada|montr[eé]al|qu[eé]bec|toronto|ottawa|vancouver|calgary|"
    r"edmonton|halifax|winnipeg|waterloo|"
    r"north\s*america|americas)\b",
    re.IGNORECASE,
)

LOC_GENERIC = re.compile(
    r"\b(remote|anywhere|worldwide|global)\b",
    re.IGNORECASE,
)

# Non-Canada country / region tokens used by the DROP rules below
_NON_CA = (
    r"(?:usa|us|united\s*states|mexico|india|brazil|argentina|colombia|"
    r"portugal|spain|germany|france|netherlands|romania|ireland|poland|"
    r"philippines|uk|united\s*kingdom|england|scotland|"
    r"europe|emea|apac|latam|japan|china|singapore|"
    r"australia|new\s*zealand|south\s*africa|"
    r"saudi\s*arabia|riyadh|costa\s*rica)"
)

LOC_DROP = re.compile(
    # Explicit "X only"
    r"\b(?:usa|us|united\s*states|eu|europe|emea|uk|india|latam|apac)\s*only\b"
    r"|"
    # "Remote - X" / "Remote, X" / "Remote: X" / "Remote (X)" / "Remote X"
    rf"\bremote\s*[\-:,(\s]\s*{_NON_CA}\b"
    r"|"
    # "Remote in X"
    rf"\bremote\s+in\s+{_NON_CA}\b"
    r"|"
    # "X - Remote" / "X, Remote"
    rf"\b{_NON_CA}\s*[\-:,(]\s*remote\b",
    re.IGNORECASE,
)

# ================================================================= fetchers ==

USER_AGENT = "fredy-job-watcher/1.0 (+personal use)"


def _http_get(url: str, timeout: int = 25):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))


def _parse_iso(s):
    """Parse an ISO-8601 timestamp string into a Unix epoch (float). None on fail."""
    if not s:
        return None
    try:
        s = str(s).replace("Z", "+00:00")
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        return None


def fetch_lever(company: str):
    """Lever public job-board API: api.lever.co/v0/postings/<company>?mode=json"""
    url = f"https://api.lever.co/v0/postings/{company}?mode=json"
    try:
        data = _http_get(url)
    except Exception as e:
        print(f"  [lever] {company}: {e}", file=sys.stderr)
        return []
    out = []
    for p in data or []:
        cats = p.get("categories", {}) or {}
        out.append({
            "source":    "lever",
            "company":   company,
            "title":     p.get("text", "") or "",
            "location":  cats.get("location", "") or "",
            "team":      cats.get("team", "") or "",
            "type":      cats.get("commitment", "") or "",
            "url":       p.get("hostedUrl", "") or "",
            "id":        f"lever:{company}:{p.get('id', '')}",
            "posted_ts": (p.get("createdAt") or 0) / 1000 if p.get("createdAt") else None,
        })
    return out


def fetch_greenhouse(company: str):
    """Greenhouse public job-board API: boards-api.greenhouse.io/v1/boards/<company>/jobs"""
    url = f"https://boards-api.greenhouse.io/v1/boards/{company}/jobs"
    try:
        data = _http_get(url)
    except Exception as e:
        print(f"  [greenhouse] {company}: {e}", file=sys.stderr)
        return []
    out = []
    for j in (data or {}).get("jobs", []):
        loc = (j.get("location") or {}).get("name", "") or ""
        out.append({
            "source":    "greenhouse",
            "company":   company,
            "title":     j.get("title", "") or "",
            "location":  loc,
            "team":      "",
            "type":      "",
            "url":       j.get("absolute_url", "") or "",
            "id":        f"gh:{company}:{j.get('id', '')}",
            "posted_ts": _parse_iso(j.get("updated_at") or j.get("first_published")),
        })
    return out


def fetch_ashby(company: str):
    """Ashby public job-board API: api.ashbyhq.com/posting-api/job-board/<company>"""
    url = f"https://api.ashbyhq.com/posting-api/job-board/{company}?includeCompensation=true"
    try:
        data = _http_get(url)
    except Exception as e:
        print(f"  [ashby] {company}: {e}", file=sys.stderr)
        return []
    out = []
    for j in (data or {}).get("jobs", []):
        out.append({
            "source":    "ashby",
            "company":   company,
            "title":     j.get("title", "") or "",
            "location":  j.get("locationName", "") or "",
            "team":      j.get("departmentName", "") or "",
            "type":      j.get("employmentType", "") or "",
            "url":       j.get("jobUrl", "") or "",
            "id":        f"ashby:{company}:{j.get('id', '')}",
            "posted_ts": _parse_iso(j.get("publishedAt")),
        })
    return out


def fetch_remoteok():
    """RemoteOK public API — broad remote-friendly listings."""
    try:
        data = _http_get("https://remoteok.com/api")
    except Exception as e:
        print(f"  [remoteok]: {e}", file=sys.stderr)
        return []
    out = []
    for j in (data or [])[1:]:  # first element is a legal/meta blob
        if not isinstance(j, dict):
            continue
        out.append({
            "source":    "remoteok",
            "company":   j.get("company", "") or "",
            "title":     j.get("position", "") or "",
            "location":  j.get("location", "") or "Remote",
            "team":      "",
            "type":      "",
            "url":       j.get("url") or j.get("apply_url", "") or "",
            "id":        f"remoteok:{j.get('id', '')}",
            "posted_ts": _parse_iso(j.get("date")),
        })
    return out


# ================================================================== filtering

def categorize(title: str):
    """Return the first matching category name, or None."""
    if not title:
        return None
    t = title.lower()
    for cat, patterns in CATEGORIES.items():
        for p in patterns:
            if re.search(p, t, re.IGNORECASE):
                return cat
    return None


def location_ok(loc: str) -> bool:
    """True if the location is acceptable for a Canada-based candidate."""
    if not loc:
        return True  # unknown — keep, let the human decide
    # 1. Explicit Canada / NA signal — keep even if other text mentions US/EU
    if LOC_KEEP.search(loc):
        return True
    # 2. Explicit non-Canada / "X only" signal — drop
    if LOC_DROP.search(loc):
        return False
    # 3. Generic remote / anywhere / worldwide — keep
    return bool(LOC_GENERIC.search(loc))


# ================================================================== state IO

def load_seen() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except Exception:
            return {}
    return {}


def save_seen(seen: dict):
    STATE_FILE.write_text(json.dumps(seen, indent=2, sort_keys=True))


# ====================================================================== view

def age_text(ts):
    if not ts:
        return ""
    delta = datetime.now(timezone.utc).timestamp() - float(ts)
    if delta < 0:
        return ""
    if delta < 3600:
        return f"{int(delta / 60)} min ago"
    if delta < 86400:
        return f"{int(delta / 3600)} h ago"
    if delta < 86400 * 14:
        return f"{int(delta / 86400)} d ago"
    return f"{int(delta / 86400 / 7)} w ago"


def html_escape(s):
    if s is None:
        return ""
    return (str(s)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;"))


def render_html(by_category: dict, out_path: Path):
    today = datetime.now().strftime("%A, %B %d, %Y")
    total = sum(len(v) for v in by_category.values())
    css = """
    body{font-family:-apple-system,BlinkMacSystemFont,'Helvetica Neue',Arial,sans-serif;
         max-width:920px;margin:30px auto;padding:0 24px;color:#1a1a1a;line-height:1.45}
    h1{color:#2F5496;margin-bottom:4px}
    .subtitle{color:#666;margin-bottom:24px}
    h2{color:#2F5496;border-bottom:2px solid #2F5496;padding-bottom:4px;margin-top:34px;font-size:1.15em}
    .count{color:#888;font-weight:400;font-size:0.85em;margin-left:6px}
    .job{border:1px solid #e3e6eb;border-radius:8px;padding:12px 16px;margin:10px 0;
         transition:box-shadow .15s}
    .job:hover{box-shadow:0 2px 8px rgba(47,84,150,.12);border-color:#bcd}
    .job a.title{color:#2F5496;text-decoration:none;font-weight:600;font-size:1.02em}
    .job a.title:hover{text-decoration:underline}
    .meta{color:#555;font-size:0.88em;margin-top:5px}
    .meta strong{color:#222}
    .badge{display:inline-block;padding:2px 8px;border-radius:11px;background:#eef3fb;
           color:#2F5496;font-size:0.78em;margin-right:6px;font-weight:500}
    .badge.fresh{background:#e6f4ea;color:#137333}
    .empty{color:#888;font-style:italic;padding:10px 0}
    .footer{margin-top:40px;color:#999;font-size:0.85em;border-top:1px solid #eee;padding-top:14px}
    """
    html = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
        f"<title>New jobs — {today}</title>",
        f"<style>{css}</style></head><body>",
        f"<h1>New job postings</h1>",
        f"<div class='subtitle'>{today} &middot; <strong>{total}</strong> new posting(s) since last run</div>",
    ]
    for cat in CATEGORIES.keys():  # preserve display order
        jobs = by_category.get(cat, [])
        html.append(f"<h2>{html_escape(cat)}<span class='count'>({len(jobs)})</span></h2>")
        if not jobs:
            html.append("<div class='empty'>No new postings in this category today.</div>")
            continue
        # sort newest-first; jobs with unknown date last
        jobs_sorted = sorted(jobs, key=lambda x: -(x.get("posted_ts") or 0))
        for j in jobs_sorted:
            age = age_text(j.get("posted_ts"))
            fresh_cls = " fresh" if (j.get("posted_ts") and
                                     (datetime.now(timezone.utc).timestamp() - j["posted_ts"]) < 86400 * 3
                                     ) else ""
            badges = []
            if j.get("location"):
                badges.append(f"<span class='badge'>{html_escape(j['location'])}</span>")
            if j.get("type"):
                badges.append(f"<span class='badge'>{html_escape(j['type'])}</span>")
            badges.append(f"<span class='badge'>{html_escape(j['source'])}</span>")
            if age:
                badges.append(f"<span class='badge{fresh_cls}'>posted {html_escape(age)}</span>")
            url = html_escape(j.get("url", "#")) or "#"
            html.append(
                "<div class='job'>"
                f"<a class='title' href='{url}' target='_blank' rel='noopener'>{html_escape(j['title'])}</a>"
                f"<div class='meta'><strong>{html_escape(j['company'])}</strong> "
                f"&nbsp; {' '.join(badges)}</div>"
                "</div>"
            )
    html.append(
        "<div class='footer'>Generated by job_watcher.py. "
        "Edit <code>companies.json</code> to change the watch list. "
        "Delete <code>seen.json</code> to reset the dedupe state.</div>"
    )
    html.append("</body></html>")
    out_path.write_text("".join(html))


# ====================================================================== main

def load_companies():
    if not COMPANIES_CFG.exists():
        print(f"ERROR: missing config: {COMPANIES_CFG}", file=sys.stderr)
        sys.exit(2)
    return json.loads(COMPANIES_CFG.read_text())


def main():
    args = set(sys.argv[1:])
    quiet = "--quiet" in args or "-q" in args
    if "--reset" in args:
        if STATE_FILE.exists():
            STATE_FILE.unlink()
            print("Reset: cleared seen.json")
        return

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    cfg = load_companies()
    seen = load_seen()
    now_iso = datetime.now().strftime("%Y-%m-%d")

    print(f"[{datetime.now().isoformat(timespec='seconds')}] starting fetch...")
    all_jobs = []

    for c in cfg.get("lever", []):
        all_jobs.extend(fetch_lever(c))
        time.sleep(0.3)
    for c in cfg.get("greenhouse", []):
        all_jobs.extend(fetch_greenhouse(c))
        time.sleep(0.3)
    for c in cfg.get("ashby", []):
        all_jobs.extend(fetch_ashby(c))
        time.sleep(0.3)
    if cfg.get("include_remoteok"):
        all_jobs.extend(fetch_remoteok())

    print(f"  fetched {len(all_jobs)} total postings")

    # filter + categorize + dedupe
    by_category = {cat: [] for cat in CATEGORIES}
    new_to_state = {}
    for j in all_jobs:
        cat = categorize(j.get("title", ""))
        if not cat:
            continue
        if not location_ok(j.get("location", "")):
            continue
        if j["id"] in seen:
            continue
        by_category[cat].append(j)
        new_to_state[j["id"]] = {
            "first_seen": now_iso,
            "title":      j["title"],
            "company":    j["company"],
            "url":        j["url"],
        }

    # persist state (after filtering, so we only mark roles we actually showed)
    seen.update(new_to_state)
    save_seen(seen)

    out_path = REPORT_DIR / f"jobs_{now_iso}.html"
    render_html(by_category, out_path)

    total_new = sum(len(v) for v in by_category.values())
    print(f"  {total_new} new matching postings written to {out_path}")
    for cat, jobs in by_category.items():
        print(f"    - {cat}: {len(jobs)}")

    if not quiet and total_new > 0:
        try:
            webbrowser.open(f"file://{out_path}")
        except Exception:
            pass


if __name__ == "__main__":
    main()

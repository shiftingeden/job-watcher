# job-watcher

A small, dependency-free Python script that checks public job-board APIs every
morning, dedupes against jobs you've already seen, and writes a clickable HTML
report grouped by role type — so your daily "what's new" check is one tab, not
ten.

It queries public Applicant Tracking System (ATS) APIs — **Lever**, **Greenhouse**,
**Ashby** — plus **RemoteOK**. It deliberately does **not** scrape LinkedIn,
Indeed, or Glassdoor: those sites block bots and break weekly. The ATS-API
approach is boring but stable.

## What you get

- **Daily HTML report** at `reports/jobs_YYYY-MM-DD.html` with clickable links,
  company, location, and posting age (fresh-within-3-days postings get a green
  badge).
- **Dedupe state** in `seen.json` — yesterday's roles don't reappear tomorrow.
- **Four role categories** out of the box (configurable in
  [`job_watcher.py`](job_watcher.py)):
  - Manager / Lead, Data Engineering
  - Senior Data Engineer / Data Platform
  - Senior DBA (SQL Server / Oracle / PostgreSQL)
  - Junior / Early-Career Cloud (AWS / Azure)
- **Location filter** keeps Canadian cities, "Canada", and remote/anywhere
  postings; drops "USA only", "EU only", etc.
- **Zero external Python dependencies** — uses only the standard library.

## Requirements

- macOS or Linux
- Python 3.8 or newer (`python3 --version` to check)

## Setup

Clone the repo (or just download the four source files) into any folder:

```bash
git clone https://github.com/<your-username>/job-watcher.git
cd job-watcher
```

Run it once to confirm everything works:

```bash
python3 job_watcher.py
```

On the first run with the default config, expect a handful of postings — the
seeded watch list is small on purpose so you can curate it.

## Configuration

Edit [`companies.json`](companies.json) to control which companies are watched.
Group each company by the ATS it uses:

```json
{
  "lever":      ["plusgrade", "mistplay", "contentsquare"],
  "greenhouse": ["dropbox", "mozilla", "1password"],
  "ashby":      ["spellbook"],
  "include_remoteok": true
}
```

**How to find a company's ATS slug.** Open their careers page and look at the URL:

| URL pattern                              | ATS         | Slug to add |
|------------------------------------------|-------------|-------------|
| `jobs.lever.co/PLUSGRADE`                | lever       | `plusgrade` |
| `boards.greenhouse.io/SHOPIFY`           | greenhouse  | `shopify`   |
| `job-boards.greenhouse.io/SHOPIFY`       | greenhouse  | `shopify`   |
| `jobs.ashbyhq.com/SUPABASE`              | ashby       | `supabase`  |

If the company uses a different ATS (Workday, Workable, SmartRecruiters, etc.),
the script won't see it — `include_remoteok: true` is a partial fallback for
remote-friendly roles.

### Changing role categories

Open [`job_watcher.py`](job_watcher.py) and edit the `CATEGORIES` dict near the
top. Each entry is a category name and a list of regex patterns matched against
the job title.

### Changing location filters

Edit `LOC_KEEP` and `LOC_DROP` in [`job_watcher.py`](job_watcher.py).

## Usage

```bash
python3 job_watcher.py             # run now; opens the report in your browser
python3 job_watcher.py --quiet     # don't auto-open the browser (used by the scheduler)
python3 job_watcher.py --reset     # wipe seen.json so every role looks new again
```

## Scheduling on macOS

The repo includes [`com.local.jobwatcher.plist`](com.local.jobwatcher.plist), a
LaunchAgent that runs the script every morning at 9:00 AM. **Before installing
it, edit the three `<string>` paths** inside the plist to point at where you
cloned this repo — search for `/ABSOLUTE/PATH/TO/` and replace with your real
path (spaces in paths are fine).

Then install it:

```bash
cp com.local.jobwatcher.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.local.jobwatcher.plist
```

Verify it's loaded:

```bash
launchctl list | grep jobwatcher
```

To stop it later:

```bash
launchctl unload ~/Library/LaunchAgents/com.local.jobwatcher.plist
```

The scheduled run is silent (no browser pop-up). It logs to `job_watcher.log` in
the script folder, so `tail -f job_watcher.log` shows what happened on the last
run. Open the latest `reports/jobs_YYYY-MM-DD.html` to see the day's matches.

## Scheduling on Linux

Add a cron entry — `crontab -e`, then:

```
0 9 * * * /usr/bin/python3 /path/to/job_watcher/job_watcher.py --quiet >> /path/to/job_watcher/job_watcher.log 2>&1
```

## How it decides what's new

Every job has a stable ID (e.g. `lever:plusgrade:abc123`) built from the ATS
source, company, and the ATS-assigned posting ID. After each run, every ID it
showed you is appended to `seen.json`. The next run filters out anything already
in `seen.json` before rendering the report. Delete `seen.json` (or run
`--reset`) to start fresh.

## Files

| File                              | Purpose                                          | In git? |
|-----------------------------------|--------------------------------------------------|---------|
| `job_watcher.py`                  | The script                                       | yes     |
| `companies.json`                  | Watch-list configuration                         | yes     |
| `com.local.jobwatcher.plist`      | macOS LaunchAgent schedule (edit before using)   | yes     |
| `.gitignore`                      | Excludes runtime artifacts                       | yes     |
| `seen.json`                       | Dedupe state (created on first run)              | no      |
| `reports/jobs_YYYY-MM-DD.html`    | Daily reports (created on first run)             | no      |
| `job_watcher.log`                 | LaunchAgent / cron output                        | no      |

## Troubleshooting

**"403 Forbidden" errors when fetching.** Either the company changed their ATS
or their ATS subdomain changed — verify the slug by opening
`https://jobs.lever.co/<slug>` (or the Greenhouse / Ashby equivalent) in a
browser.

**The 9 AM run didn't fire.** Check `launchctl list | grep jobwatcher`. If it's
not there, the plist isn't loaded — re-run `launchctl load`. If it's there with
a non-zero last exit code, look at `job_watcher.log` for the Python error.

**Too few results.** The default watch list is intentionally short. Add
companies to `companies.json` — the script gets useful in proportion to your
curation effort.

**Too many results.** Tighten the category regexes in `job_watcher.py` or add
more terms to `LOC_DROP`.

## License

MIT — do what you want with it.

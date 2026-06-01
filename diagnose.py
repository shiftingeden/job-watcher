"""Diagnostic: show what each watched company returns and why postings are
kept or dropped by the category / location filters."""

import job_watcher as jw

LEVER     = ["plusgrade", "mistplay", "contentsquare", "jobgether", "moonpay", "trueml"]
GREENHOUSE = ["dropbox", "mozilla", "openly"]
SAMPLE    = 10  # show this many job titles per company


def dump(source_name, fetcher, slugs):
    for slug in slugs:
        jobs = fetcher(slug)
        kept = sum(
            1 for j in jobs
            if jw.categorize(j["title"]) and jw.location_ok(j["location"])
        )
        print(f"\n--- [{source_name}] {slug}: {len(jobs)} total / {kept} would be kept ---")
        for j in jobs[:SAMPLE]:
            cat = jw.categorize(j["title"])
            loc_ok = jw.location_ok(j["location"])
            if cat and loc_ok:
                marker = "KEEP    "
            elif not cat:
                marker = "skip-cat"
            else:
                marker = "skip-loc"
            title = j["title"][:55]
            loc = (j["location"] or "")[:30]
            print(f"  [{marker}] cat={str(cat)[:42]:42s} loc_ok={loc_ok}  title={title!r}  loc={loc!r}")


def main():
    dump("lever", jw.fetch_lever, LEVER)
    dump("greenhouse", jw.fetch_greenhouse, GREENHOUSE)

    # RemoteOK sample
    print("\n--- [remoteok] sample of 20 ---")
    ro_jobs = jw.fetch_remoteok()
    ro_kept = sum(
        1 for j in ro_jobs
        if jw.categorize(j["title"]) and jw.location_ok(j["location"])
    )
    print(f"  total {len(ro_jobs)} / {ro_kept} would be kept")
    for j in ro_jobs[:20]:
        cat = jw.categorize(j["title"])
        loc_ok = jw.location_ok(j["location"])
        if cat and loc_ok:
            marker = "KEEP    "
        elif not cat:
            marker = "skip-cat"
        else:
            marker = "skip-loc"
        title = j["title"][:55]
        loc = (j["location"] or "")[:30]
        print(f"  [{marker}] cat={str(cat)[:42]:42s} loc_ok={loc_ok}  title={title!r}  loc={loc!r}")


if __name__ == "__main__":
    main()

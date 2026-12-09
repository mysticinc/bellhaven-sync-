# bellhaven-sync

Keeps the CRM's picture of **who owns which Bellhaven Senior Living community** in line with Bellhaven's public website.
Python 3.9+, standard library only (nothing to install).

```
scrape.py        1. Scraper: every community on the website (name, address, care offerings, administrator)
matcher.py       2. Matching + classification -> proposals with evidence (never writes)
store.py            SQLite queue of proposals + reviewer decisions (what makes reruns safe)
run_pipeline.py     Daily job: scrape -> read CRM -> match -> queue only NEW proposals
review_app.py    3. Local review app: approve = write to CRM via API, reject = nothing written
.github/workflows/daily.yml, crontab.txt   4. Daily schedule (GitHub Actions or cron)
```

## Run it

```bash
echo "CRM_TOKEN=<your token>" > .env      # .env is git-ignored
python3 run_pipeline.py                   # queue proposals (read-only against the CRM)
python3 review_app.py                     # open http://localhost:8000 and review
```

## How it works

**Scraping.** Walks the paginated directory until a page adds no new links (the site clamps out-of-range
pages instead of 404ing), then also collects community links from the homepage and About page.
That matters: *Bellhaven Meadows of Findlay* is only linked from the homepage "new this year" banner,
so a directory-only scraper finds 34 of the 35 communities.

**Matching** (website location -> CRM account), strongest signal first:
1. Normalized street + ZIP (`West Lake Road` == `W Lake Rd`, `Wilmington Pk` == `Wilmington Pike`).
2. Fallback: same city/state and a near-identical name (catches a PO Box address and a ZIP typo).
3. Evidence only: the CRM administrator contact matches the website's administrator.

Name alone is never a match: "Amberly Manor" in Colorado Springs is not Amberly Manor in Hudson, OH,
and "Bellhaven of New Carlisle" is not "Bellhaven of Carlisle" (PA). Near misses are shown as evidence.

**Classification -> proposal kinds**

| Kind | When | What gets written on approval |
|---|---|---|
| (confirmed) | match, nothing differs | nothing |
| `update` | match, but name / street / ZIP / care type is stale | patch fields + note |
| `reparent` | match under the wrong parent, and NOT (revenue > 0 AND AR > 0) | patch `parent_id` (+ fields) |
| `chow` | match under the wrong parent AND revenue > 0 AND AR > 0 (SOP) | old account untouched except `chow_current_account`; new account created under Bellhaven |
| `duplicate` | several CRM accounts at one address | loser: `duplicate_of_account` = survivor, `status` = Inactive |
| `create` | website location with no CRM account | new account under Bellhaven |
| `missing` | under Bellhaven in CRM, not on website, no evidence of new owner | `status` = Needs Review + note (no guessing a parent) |
| `chow` (sold) | under Bellhaven, not on website, another operator has an account at the same address, revenue and AR > 0 | old `chow_current_account` = new owner's existing account |

**Survivor choice for duplicates:** already under Bellhaven > has billing history > has contacts >
closest name to the website. E.g. for the two "Bellhaven of Owosso" records the survivor holds the
Administrator contact that matches the website.

**Safety**
- The pipeline only reads. Writes happen only in `review_app.apply()` after a click on Approve.
- Before writing, the app re-reads each account and refuses (status `stale`) if any field it is about
  to change no longer has the value the proposal was based on.
- Notes are appended, never overwritten.

**Reruns are safe.** Each proposal's key is a hash of (kind, target, exact operations). Keys already in
the store, pending, approved or rejected, are never inserted again. Approved changes also stop being
found because the CRM now matches the website; accounts already marked duplicate or CHOW are skipped.
A rejected item comes back only if the underlying data changes (so it is a different proposal).

## Known limitations / next steps
- Contacts on duplicate accounts are not moved to the survivor (e.g. one Owosso contact).
- No geocoding: address normalization is rule-based.
- Decision log is SQLite on one machine; in production it would be a shared database.
- Alliance and Coldwater are flagged for a human; a next step is checking state licensing data to see
  if they closed or were sold.

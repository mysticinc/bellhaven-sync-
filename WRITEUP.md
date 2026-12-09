DRAFT for the submission form. Edit it into your own words, and make the AI section accurate.

**Matching approach.** I scrape every community from the directory plus the homepage and About page (Findlay is
only linked from the homepage banner, so a directory-only scraper finds 34 of 35). Matching uses normalized
street + ZIP first, then same city/state plus a near-identical name as a fallback (that catches Ashtabula's PO Box
and Portsmouth's ZIP typo). A matching administrator contact counts as extra evidence. Name alone never counts
as a match: Amberly Manor in Colorado and Bellhaven of New Carlisle are both shown as near misses, not matches.
Each match is classified as confirmed (16), update (stale name or address), re-parent, CHOW, duplicate, create,
or not-on-website. Following the SOP, a wrong-parent account with revenue AND open AR (Tiffin, Marietta) is left
untouched: a new Bellhaven account is created and linked through chow_current_account. Lima and Findlay
have no AR, so they are re-parented directly. Sandusky dropped off the site and Millstone has an account
at the same address. Sandusky has AR, so its chow_current_account points to the existing Millstone account
rather than a new one. When several accounts share an address (Kettering x3, Monroe x3, Erie, Port Clinton,
Owosso), the survivor is the account that is already under Bellhaven, has billing history, has contacts, or
has the closest name, in that order. Each loser gets duplicate_of_account and Inactive. Alliance and Coldwater
are gone from the site with no evidence of a new owner, so I set them to Needs Review rather than guess a parent.

**Safety.** The pipeline is read-only, and only Approve in the review app writes. Before writing, the app
re-reads each account and refuses if the data has changed since the proposal was made. Notes are added to,
never overwritten. Each proposal has a stable hash key and the decision log stores every key, so a rerun never
re-proposes something already decided.

**How I used AI.** I used Claude Code to explore the site and API, draft the scraper, matcher and review app,
and enumerate the edge cases. I checked its output against the raw CRM dump and the website by hand, and I
reviewed and decided every proposal myself in the app.

**Next.** Move contacts from duplicates to the survivor, use state licensing or CMS ownership data to resolve
Needs Review accounts, and handle multi-location renames better (for example, a rebrand where the street
changes too).

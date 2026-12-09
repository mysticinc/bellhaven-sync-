"""Daily job: scrape -> read CRM -> match -> queue NEW proposals for review.

Read-only against the CRM. Safe to run any number of times.
"""
import json
import os

import crm
import matcher
import scrape
import store


def main():
    os.makedirs("data", exist_ok=True)
    locations = scrape.scrape()
    accounts = crm.list_accounts()
    contacts = crm.list_contacts()
    with open("data/website_locations.json", "w") as f:
        json.dump(locations, f, indent=2)

    proposals, confirmed = matcher.build(locations, accounts, contacts)
    added = store.add_new(proposals)

    print(f"Website locations: {len(locations)} | CRM accounts: {len(accounts)}")
    print(f"Confident matches (no change needed): {len(confirmed)}")
    print(f"Proposals found: {len(proposals)} | new this run: {added} | "
          f"already queued or decided: {len(proposals) - added}")
    for p in proposals:
        print(f"  [{p['kind']:<9}] {p['title']}")


if __name__ == "__main__":
    main()

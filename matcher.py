"""Step 2: match website locations to CRM accounts and turn findings into proposals.

A proposal = one reviewable change with evidence and a list of API operations.
Nothing here writes to the CRM; the review app executes ops only on approval.

Matching signals, strongest first:
  1. Normalized street address + ZIP (street abbreviations, punctuation, case ignored)
  2. Same city/state + very similar name (catches bad addresses such as a PO Box)
  3. Administrator contact in the CRM matches the website administrator (evidence only)
Name alone is never enough: "Amberly Manor" in Colorado is not Amberly Manor in Ohio.
"""
import difflib
import hashlib
import json
import re

from crm import BELLHAVEN_PARENT_ID

ABBREV = {
    "street": "st", "avenue": "ave", "road": "rd", "drive": "dr", "lane": "ln",
    "boulevard": "blvd", "court": "ct", "place": "pl", "pk": "pike", "pkwy": "parkway",
    "north": "n", "south": "s", "east": "e", "west": "w",
    "northwest": "nw", "northeast": "ne", "southwest": "sw", "southeast": "se",
}
CARE_MAP = {
    "Short-Term Rehabilitation & Nursing": "Skilled Nursing",
    "Assisted Living": "Assisted Living",
    "Memory Support": "Memory Care",
    "Independent Living": "Independent Living",
}
NAME_MATCH = 0.85   # same city, name this similar => same facility
NAME_NEARBY = 0.4  # same city, name this similar => mention as evidence only


def norm_street(s):
    words = re.sub(r"[^a-z0-9 ]", " ", (s or "").lower()).split()
    return " ".join(ABBREV.get(w, w) for w in words)


def norm_name(s):
    s = (s or "").lower().replace("&", " and ")
    s = re.sub(r"\b(the|healthcare|health care|centre|center)\b", " ", s)
    s = s.replace("rehabilitation", "rehab")
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", s).split())


def name_sim(a, b):
    return difflib.SequenceMatcher(None, norm_name(a), norm_name(b)).ratio()


def money(v):
    return f"${v:,.0f}"


def has_billing_history(acc):
    """SOP: revenue history AND outstanding AR > 0 => preserve old account (CHOW)."""
    return (acc.get("lifetime_revenue") or 0) > 0 and (acc.get("outstanding_ar") or 0) > 0


def website_fields(loc):
    offerings = [CARE_MAP.get(c, c) for c in loc["care_offerings"]]
    return {
        "name": loc["name"],
        "billing_street": loc["street"],
        "billing_city": loc["city"],
        "billing_state": loc["state"],
        "billing_zip": loc["zip"],
        "care_type": offerings[0] if offerings else "",
    }


def make_key(kind, target, ops):
    """Stable id: same finding on the same CRM state => same key on every run."""
    raw = json.dumps([kind, target, ops], sort_keys=True)
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def proposal(kind, title, target, evidence, ops, before):
    return {
        "key": make_key(kind, target, ops),
        "kind": kind,
        "title": title,
        "target": target,
        "evidence": evidence,
        "ops": ops,         # [{"op": "patch"|"create", "account_id"/"ref", "fields"}]
        "before": before,   # {account_id: {field: value}} used for a staleness check
    }


def build(locations, accounts, contacts):
    byid = {a["account_id"]: a for a in accounts}
    admins = {}
    for c in contacts:
        if "administrator" in (c.get("title") or "").lower():
            admins.setdefault(c["account_id"], []).append(c["name"])
    ncontacts = {}
    for c in contacts:
        ncontacts[c["account_id"]] = ncontacts.get(c["account_id"], 0) + 1

    def pname(pid):
        return byid[pid]["name"] if pid in byid else "(no parent)"

    # Facilities only: skip parent accounts and anything already resolved
    # as a duplicate or a change of ownership on an earlier run.
    facilities = [
        a for a in accounts
        if a["billing_street"] and not a["duplicate_of_account"] and not a["chow_current_account"]
    ]
    for a in facilities:
        a["_addr"] = (norm_street(a["billing_street"]), a["billing_zip"])

    proposals, confirmed, claimed = [], [], set()

    for loc in locations:
        addr = (norm_street(loc["street"]), loc["zip"])
        group = [a for a in facilities if a["_addr"] == addr]
        how = "same street address and ZIP"
        if not group:
            group = [
                a for a in facilities
                if a["billing_city"] == loc["city"] and a["billing_state"] == loc["state"]
                and name_sim(a["name"], loc["name"]) >= NAME_MATCH
            ]
            how = "same city and near-identical name (CRM address differs)"
        group = [a for a in group if a["account_id"] not in claimed]

        if not group:
            proposals.append(create_proposal(loc, facilities, accounts))
            continue

        # Survivor = best account to keep. Prefer: already under Bellhaven,
        # has billing history, has contacts, closest name.
        group.sort(key=lambda a: (
            a["parent_id"] == BELLHAVEN_PARENT_ID,
            (a["lifetime_revenue"] or 0) > 0,
            ncontacts.get(a["account_id"], 0),
            name_sim(a["name"], loc["name"]),
            a["status"] == "Active",
        ), reverse=True)
        keep = group[0]
        claimed.update(a["account_id"] for a in group)

        evidence = [
            f"Website: {loc['name']}, {loc['street']}, {loc['city']}, {loc['state']} {loc['zip']} "
            f"({', '.join(loc['care_offerings'])}) <{loc['url']}>",
            f"CRM: {keep['name']}, {keep['billing_street']}, {keep['billing_city']}, "
            f"{keep['billing_state']} {keep['billing_zip']} under {pname(keep['parent_id'])}",
            f"Matched on {how}; name similarity {name_sim(keep['name'], loc['name']):.2f}",
        ]
        if loc["administrator"] in admins.get(keep["account_id"], []):
            evidence.append(f"CRM administrator contact '{loc['administrator']}' matches the website's administrator")
        evidence.append(
            f"Billing: lifetime revenue {money(keep['lifetime_revenue'])}, outstanding AR {money(keep['outstanding_ar'])}"
        )

        p = survivor_proposal(loc, keep, evidence, pname)
        if p:
            proposals.append(p)
        else:
            confirmed.append((loc["name"], keep["account_id"]))

        for dup in group[1:]:
            proposals.append(duplicate_proposal(loc, keep, dup, pname))

    # CRM accounts under Bellhaven that the website no longer lists.
    for a in facilities:
        if a["parent_id"] != BELLHAVEN_PARENT_ID or a["account_id"] in claimed:
            continue
        p = missing_proposal(a, facilities, pname)
        if p:
            proposals.append(p)

    return proposals, confirmed


def survivor_proposal(loc, acc, evidence, pname):
    target = website_fields(loc)
    offerings = [CARE_MAP.get(c, c) for c in loc["care_offerings"]]
    diff = {}
    if acc["name"] != loc["name"]:
        diff["name"] = loc["name"]
    if norm_street(acc["billing_street"]) != norm_street(loc["street"]):
        diff["billing_street"] = loc["street"]
    for f, v in (("billing_city", loc["city"]), ("billing_state", loc["state"]), ("billing_zip", loc["zip"])):
        if acc[f] != v:
            diff[f] = v
    if offerings and acc["care_type"] not in offerings:
        diff["care_type"] = target["care_type"]
    if acc["status"] != "Active":
        diff["status"] = "Active"
    wrong_parent = acc["parent_id"] != BELLHAVEN_PARENT_ID

    if wrong_parent and has_billing_history(acc):
        # SOP: leave the old account exactly as is, create a new one under
        # Bellhaven, and point the old account's chow_current_account at it.
        new_fields = dict(target, parent_id=BELLHAVEN_PARENT_ID, status="Active",
                          note=f"Change of ownership: replaces {acc['account_id']} "
                               f"({acc['name']}, formerly under {pname(acc['parent_id'])}).")
        ops = [
            {"op": "create", "ref": "new", "fields": new_fields},
            {"op": "patch", "account_id": acc["account_id"], "fields": {"chow_current_account": "$new"}},
        ]
        evidence.append(
            f"Website lists it as Bellhaven but CRM parent is {pname(acc['parent_id'])}. "
            f"Revenue history AND outstanding AR > 0, so per SOP the old account is preserved (CHOW)."
        )
        return proposal("chow", f"CHOW: {acc['name']} -> new Bellhaven account", acc["account_id"],
                        evidence, ops, {acc["account_id"]: {"parent_id": acc["parent_id"], "chow_current_account": ""}})

    if wrong_parent:
        diff["parent_id"] = BELLHAVEN_PARENT_ID
        evidence.append(
            f"Website lists it as Bellhaven but CRM parent is {pname(acc['parent_id'])}. "
            f"No revenue history or no outstanding AR, so per SOP re-parent the existing account directly."
        )
    if not diff:
        return None
    changes = ", ".join(f"{k}: '{acc.get(k, '')}' -> '{v}'" for k, v in diff.items())
    diff["note"] = "bellhaven-sync: updated to match bellhaven website (" + ", ".join(k for k in diff) + ")."
    kind = "reparent" if wrong_parent else "update"
    title = f"{'Re-parent' if wrong_parent else 'Update'} {acc['name']}"
    evidence.append(f"Changes: {changes}")
    return proposal(kind, title, acc["account_id"], evidence,
                    [{"op": "patch", "account_id": acc["account_id"], "fields": diff, "append_note": True}],
                    {acc["account_id"]: {k: acc.get(k, "") for k in diff if k != "note"}})


def duplicate_proposal(loc, keep, dup, pname):
    evidence = [
        f"Same facility as {keep['name']} ({keep['account_id']}): both at "
        f"{loc['street']}, {loc['city']}, {loc['state']} {loc['zip']} (normalized address match)",
        f"Duplicate: {dup['name']}, {dup['billing_street']} under {pname(dup['parent_id'])}, status {dup['status']}",
        f"Survivor chosen because it is under Bellhaven / has billing history / contacts / closest name to '{loc['name']}'",
        f"Duplicate billing: revenue {money(dup['lifetime_revenue'])}, AR {money(dup['outstanding_ar'])}",
    ]
    if has_billing_history(dup):
        evidence.append("WARNING: duplicate has revenue and open AR; check with billing before approving")
    fields = {
        "duplicate_of_account": keep["account_id"],
        "status": "Inactive",
        "note": f"bellhaven-sync: duplicate of {keep['account_id']} ({loc['name']}).",
    }
    return proposal("duplicate", f"Duplicate: {dup['name']} -> {keep['name']}", dup["account_id"], evidence,
                    [{"op": "patch", "account_id": dup["account_id"], "fields": fields, "append_note": True}],
                    {dup["account_id"]: {"duplicate_of_account": "", "status": dup["status"]}})


def create_proposal(loc, facilities, accounts):
    evidence = [
        f"Website: {loc['name']}, {loc['street']}, {loc['city']}, {loc['state']} {loc['zip']} "
        f"({', '.join(loc['care_offerings'])}) <{loc['url']}>",
        "No CRM account at this address, and no same-city account with a matching name",
    ]
    for a in accounts:  # explain near misses so the reviewer can double-check
        same_city = a["billing_city"] == loc["city"] and a["billing_state"] == loc["state"]
        sim = name_sim(a["name"], loc["name"])
        if (same_city and sim >= NAME_NEARBY) or norm_name(a["name"]) == norm_name(loc["name"]):
            evidence.append(
                f"Near miss (not matched): {a['name']} at {a['billing_street']}, {a['billing_city']}, "
                f"{a['billing_state']} (name similarity {sim:.2f}, different address)"
            )
    fields = dict(website_fields(loc), parent_id=BELLHAVEN_PARENT_ID, status="Active",
                  note="bellhaven-sync: created from bellhaven website listing.")
    return proposal("create", f"Create {loc['name']}", loc["slug"], evidence,
                    [{"op": "create", "ref": "new", "fields": fields}], {})


def missing_proposal(acc, facilities, pname):
    others = [o for o in facilities
              if o["_addr"] == acc["_addr"] and o["account_id"] != acc["account_id"]
              and o["parent_id"] not in ("", BELLHAVEN_PARENT_ID)]
    base = [
        f"CRM: {acc['name']}, {acc['billing_street']}, {acc['billing_city']}, {acc['billing_state']} "
        f"under Bellhaven; not listed anywhere on the Bellhaven website",
        f"Billing: revenue {money(acc['lifetime_revenue'])}, AR {money(acc['outstanding_ar'])}",
    ]
    if others:
        new = others[0]
        base.append(f"Another operator now has an account at the same address: {new['name']} "
                    f"({new['account_id']}) under {pname(new['parent_id'])} -> facility changed ownership")
        if has_billing_history(acc):
            base.append("Revenue history AND outstanding AR > 0: per SOP keep the old account as is and "
                        "point chow_current_account at the new owner's existing account")
            return proposal("chow", f"CHOW: {acc['name']} -> {new['name']}", acc["account_id"], base,
                            [{"op": "patch", "account_id": acc["account_id"],
                              "fields": {"chow_current_account": new["account_id"]}}],
                            {acc["account_id"]: {"chow_current_account": ""}})
        base.append("No revenue history or no AR: per SOP re-parent the existing account to the new owner")
        return proposal("reparent", f"Re-parent {acc['name']} to {pname(new['parent_id'])}", acc["account_id"], base,
                        [{"op": "patch", "account_id": acc["account_id"], "append_note": True,
                          "fields": {"parent_id": new["parent_id"],
                                     "note": f"bellhaven-sync: sold; now under {pname(new['parent_id'])}."}}],
                        {acc["account_id"]: {"parent_id": acc["parent_id"]}})
    if acc["status"] == "Needs Review":
        return None
    base.append("No evidence of who owns it now (closed, sold, or website omission): flag for a human "
                "instead of guessing a new parent")
    return proposal("missing", f"Not on website: {acc['name']}", acc["account_id"], base,
                    [{"op": "patch", "account_id": acc["account_id"], "append_note": True,
                      "fields": {"status": "Needs Review",
                                 "note": "bellhaven-sync: no longer listed on bellhaven website; verify ownership."}}],
                    {acc["account_id"]: {"status": acc["status"]}})

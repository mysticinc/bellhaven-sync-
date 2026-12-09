"""Step 3: local review app.  Run:  python3 review_app.py   then open http://localhost:8000

Shows every proposal with its evidence and exact field changes.
Approve -> executes the proposal's ops against the CRM API.
Reject  -> recorded, nothing written.  Nothing writes without approval.
"""
import html
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

import crm
import run_pipeline
import store

CRM_BROWSER = "https://analyst-assessment-production.up.railway.app/crm/{token}/accounts"


def apply(p):
    """Execute an approved proposal. Re-checks the CRM first so we never
    overwrite something that changed since the proposal was made."""
    for acc_id, expected in p["before"].items():
        current = crm.get_account(acc_id)
        changed = {f: current.get(f) for f, v in expected.items() if (current.get(f) or "") != (v or "")}
        if changed:
            return "stale", f"Account {acc_id} changed since proposal: {changed}. Rerun the pipeline."
    log, refs = [], {}
    for op in p["ops"]:
        fields = {k: refs.get(v[1:], v) if isinstance(v, str) and v.startswith("$") else v
                  for k, v in op["fields"].items()}
        if op["op"] == "create":
            res = crm.create_account(fields)
            res = res.get("data", res) if isinstance(res, dict) else res
            new_id = res.get("account_id") or res.get("id")
            if not new_id:
                raise RuntimeError(f"Create returned no account id: {res}")
            refs[op["ref"]] = new_id
            log.append(f"Created {new_id} ({fields['name']})")
        else:
            if op.get("append_note") and "note" in fields:
                old = crm.get_account(op["account_id"]).get("note") or ""
                fields["note"] = (old + " | " if old else "") + fields["note"]
            crm.update_account(op["account_id"], fields)
            log.append(f"Updated {op['account_id']}: {', '.join(fields)}")
    return "approved", "; ".join(log)


def esc(x):
    return html.escape(str(x))


def render(msg=""):
    rows = store.all_rows()
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    link = CRM_BROWSER.format(token=crm._token())
    out = [f"""<!doctype html><meta charset=utf-8><title>Bellhaven review queue</title>
<style>
 body{{font-family:-apple-system,Segoe UI,sans-serif;max-width:1000px;margin:24px auto;padding:0 16px;color:#222}}
 .card{{border:1px solid #ddd;border-radius:6px;padding:14px 18px;margin:14px 0}}
 .pending{{border-left:5px solid #d9a400}} .approved{{border-left:5px solid #2e8b57;opacity:.75}}
 .rejected{{border-left:5px solid #999;opacity:.6}} .stale,.failed{{border-left:5px solid #c0392b}}
 .kind{{font:600 11px monospace;background:#eee;padding:2px 6px;border-radius:3px;text-transform:uppercase}}
 ul{{margin:6px 0}} li{{margin:3px 0}} table{{border-collapse:collapse;font-size:13px;margin:6px 0}}
 td,th{{border:1px solid #e3e3e3;padding:3px 8px;text-align:left;vertical-align:top}}
 button{{padding:6px 16px;margin-right:8px;border:0;border-radius:4px;cursor:pointer;font-size:14px}}
 .ok{{background:#2e8b57;color:#fff}} .no{{background:#c0392b;color:#fff}} .msg{{background:#eef6ff;padding:10px}}
</style>
<h1>Bellhaven CRM review queue</h1>
<p>{' · '.join(f'{k}: <b>{v}</b>' for k, v in sorted(counts.items()))}
 · <a href="{link}" target=_blank>Open CRM browser</a></p>
<form method=post action=/run><button>Run pipeline now</button></form>"""]
    if msg:
        out.append(f"<p class=msg>{esc(msg)}</p>")
    for r in rows:
        out.append(f"<div class='card {r['status']}'><span class=kind>{esc(r['kind'])}</span> "
                   f"<b>{esc(r['title'])}</b> <small>({esc(r['status'])})</small><ul>")
        out += [f"<li>{esc(e)}</li>" for e in r["evidence"]]
        out.append("</ul><table><tr><th>Operation</th><th>Account</th><th>Fields to write</th></tr>")
        for op in r["ops"]:
            target = op.get("account_id") or "(new account)"
            fields = "<br>".join(f"<b>{esc(k)}</b> = {esc(v)}" for k, v in op["fields"].items())
            out.append(f"<tr><td>{op['op']}</td><td>{esc(target)}</td><td>{fields}</td></tr>")
        out.append("</table>")
        if r["status"] == "pending":
            out.append(f"""<form method=post action=/decide>
<input type=hidden name=key value={r['key']}>
<button class=ok name=decision value=approve>Approve</button>
<button class=no name=decision value=reject>Reject</button></form>""")
        elif r["result"]:
            out.append(f"<small>{esc(r['decided_at'])}: {esc(r['result'])}</small>")
        out.append("</div>")
    return "".join(out)


class Handler(BaseHTTPRequestHandler):
    def send(self, body, code=200):
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        self.send(render())

    def do_POST(self):
        form = parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode())
        if self.path == "/run":
            run_pipeline.main()
            return self.send(render("Pipeline ran. New proposals (if any) are listed as pending."))
        key, decision = form["key"][0], form["decision"][0]
        p = store.get(key)
        if not p or p["status"] != "pending":
            return self.send(render("Already decided."))
        if decision == "reject":
            store.decide(key, "rejected", "Rejected by reviewer; nothing written.")
            return self.send(render(f"Rejected: {p['title']}"))
        try:
            status, result = apply(p)
        except Exception as e:  # keep the reviewer informed instead of crashing
            status, result = "failed", str(e)
        store.decide(key, status, result)
        self.send(render(f"{status.upper()}: {p['title']} - {result}"))


if __name__ == "__main__":
    print("Review app on http://localhost:8000")
    HTTPServer(("127.0.0.1", 8000), Handler).serve_forever()

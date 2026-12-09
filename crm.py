"""Thin client for the CRM sandbox API (standard library only)."""
import json
import os
import urllib.error
import urllib.request

API = "https://analyst-assessment-production.up.railway.app/api/v1"
BELLHAVEN_PARENT_ID = "0015QAPLGS3FVYEEEM"  # "Bellhaven Senior Living (Parent Account)"


def _token():
    tok = os.environ.get("CRM_TOKEN")
    if not tok and os.path.exists(".env"):
        for line in open(".env"):
            if line.startswith("CRM_TOKEN="):
                tok = line.split("=", 1)[1].strip()
    if not tok:
        raise SystemExit("Set CRM_TOKEN (environment variable or .env file)")
    return tok


def _call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        API + path,
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {_token()}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {path} -> {e.code}: {e.read().decode()}") from None


def _all(path):
    rows, page = [], 1
    while True:
        res = _call("GET", f"{path}?page={page}&page_size=200")
        rows.extend(res["data"])
        if len(rows) >= res["total"] or not res["data"]:
            return rows
        page += 1


def list_accounts():
    return _all("/accounts")


def list_contacts():
    return _all("/contacts")


def get_account(account_id):
    return _call("GET", f"/accounts/{account_id}")


def create_account(fields):
    return _call("POST", "/accounts", fields)


def update_account(account_id, fields):
    return _call("PATCH", f"/accounts/{account_id}", fields)

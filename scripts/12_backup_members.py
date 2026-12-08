"""Save a copy of all members' data from Supabase to this computer.

    python scripts\\12_backup_members.py

What it saves, into backups/members/<date>_<time>/ (never committed to GitHub):
  - every table members write to: profiles, moderators, blocked, reactions, saves,
    history, watches, watch_clock, posts, reports, lists, list_items, suggestions,
    suggestion_votes, removal_requests, and settings;
  - the whole videos table (launch videos plus member-added ones, with who added
    them, their points and the hidden flags);
  - the sign-in accounts (id, email, Google name, dates) from the Auth admin API.
  One JSON file per table, plus manifest.json with the row counts.

Safety:
  - Needs SUPABASE_SECRET_KEY in .env (Supabase dashboard: Project Settings >
    API Keys > Secret keys). It is never printed. It goes on the `apikey` header
    only, as Supabase's documentation asks for sb_secret_ keys.
  - Reads 1000 rows at a time, ordered by each table's key, and checks the total
    against the count Supabase reports. If anything is missing, refused or
    changes while reading, the run stops with an error and no backup folder is
    left: the copy is written to a "...-INCOMPLETE" folder first and renamed only
    when everything has been checked.
  - Running it again simply makes a new dated folder.

The database must let the secret key read the tables. Since 2026 Supabase no longer
grants new tables to the service role automatically, so the database needs once:
    grant select on all tables in schema public to service_role;
Without it this script stops with "permission denied" and says so.

How a restore would work (not automated, and not tested):
  The backup is a faithful copy, but putting it back is a manual job for Claude
  in the Supabase SQL editor, because:
  1. Every member table points at the sign-in account (auth.users). Accounts must
     exist again with the SAME ids before any member row can go back. On the same
     project, accounts that still exist are fine. On a new project they would
     have to be re-created with their old ids through the Auth admin API
     (Google sign-in would then need to link to them), which has not been tried.
  2. Several tables number their rows themselves (posts, lists, suggestions), so
     old numbers can only be kept with SQL ("overriding system value"), not
     through the website's API.
  3. Rules fire on insert (votes add videos, removal requests hide videos,
     blocking deletes votes), so rows must be loaded with those rules switched
     off (`set session_replication_role = replica`) and in order: settings,
     videos, profiles, moderators, blocked, lists, posts, suggestions, then the rest.
  Partial restores (e.g. one deleted member's notes) are the realistic case: pick
  the rows out of the JSON files and insert them with SQL.
"""

import argparse
import json
import os
import re
import sys
import shutil
from datetime import datetime
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
PAGE = 1000            # rows asked for per request; fewer are fine if the server caps lower
USERS_PAGE = 200       # sign-in accounts per request
TIMEOUT = 60

# Every table in database/schema.sql, with the columns that identify a row (for stable paging).
TABLES = {
    "settings": ["id"],
    "videos": ["id"],
    "profiles": ["id"],
    "moderators": ["user_id"],
    "blocked": ["user_id"],
    "reactions": ["user_id", "video_id"],
    "saves": ["user_id", "video_id", "kind"],
    "history": ["user_id", "video_id"],
    "watches": ["user_id", "video_id"],
    "watch_clock": ["user_id"],
    "posts": ["id"],
    "reports": ["post_id", "user_id"],
    "lists": ["id"],
    "list_items": ["list_id", "video_id"],
    "suggestions": ["id"],
    "suggestion_votes": ["suggestion_id", "user_id"],
    "removal_requests": ["video_id", "user_id"],
}
# Tables that hold no member data and are left out on purpose.
NOT_MEMBER_DATA = {"keep_awake"}


class BackupError(Exception):
    pass


def headers(key):
    h = {"apikey": key, "Accept": "application/json"}
    if key.startswith("eyJ"):          # old-style service_role key (a JWT) also goes on Authorization
        h["Authorization"] = f"Bearer {key}"
    return h


def explain(resp, what):
    try:
        body = resp.json()
    except ValueError:
        body = {"message": resp.text[:300]}
    code = body.get("code") if isinstance(body, dict) else None
    msg = body.get("message") or body.get("msg") or body.get("error") if isinstance(body, dict) else str(body)
    hint = ""
    if resp.status_code in (401, 403) and code != "42501":
        hint = " (is SUPABASE_SECRET_KEY the Secret key of this project, not the publishable one?)"
    if code == "42501":
        hint = (" (the database does not let the secret key read this table; run once in the SQL editor:"
                " grant select on all tables in schema public to service_role;)")
    if code in ("42P01", "PGRST205"):
        hint = " (table not found: is the database up to date with database/schema.sql?)"
    return BackupError(f"{what}: HTTP {resp.status_code} {code or ''} {msg}{hint}".strip())


def fetch_table(session, url, key, table, order):
    """All rows of one table, page by page; checked against the server's own count."""
    rows, offset, total = [], 0, None
    while True:
        resp = session.get(f"{url}/rest/v1/{table}",
                           params={"select": "*", "order": ",".join(f"{c}.asc" for c in order),
                                   "limit": PAGE, "offset": offset},
                           headers={**headers(key), "Prefer": "count=exact"}, timeout=TIMEOUT)
        if resp.status_code not in (200, 206):
            raise explain(resp, f"Reading {table}")
        m = re.match(r"^(?:\d+-\d+|\*)/(\d+)$", resp.headers.get("Content-Range", ""))
        if not m:
            raise BackupError(f"Reading {table}: no row count from Supabase (Content-Range "
                              f"{resp.headers.get('Content-Range')!r}), cannot prove the copy is complete")
        page_total = int(m.group(1))
        if total is None:
            total = page_total
        elif page_total != total:
            raise BackupError(f"{table} changed while being read ({total} -> {page_total} rows); run again")
        page = resp.json()
        if not isinstance(page, list):
            raise BackupError(f"Reading {table}: unexpected answer {str(page)[:200]}")
        rows.extend(page)
        offset += len(page)
        if offset >= total:
            break
        if not page:
            raise BackupError(f"Reading {table}: got {offset} of {total} rows, then nothing more")
    keys = {tuple(json.dumps(r.get(c)) for c in order) for r in rows}
    if len(rows) != total or len(keys) != total:
        raise BackupError(f"{table}: expected {total} rows, got {len(rows)} ({len(keys)} distinct); "
                          "it probably changed while being read, run again")
    return rows


def fetch_users(session, url, key):
    """All sign-in accounts from the Auth admin API, page by page until an empty page."""
    users, page, total = [], 1, None
    while True:
        resp = session.get(f"{url}/auth/v1/admin/users", params={"page": page, "per_page": USERS_PAGE},
                           headers=headers(key), timeout=TIMEOUT)
        if resp.status_code != 200:
            raise explain(resp, "Reading sign-in accounts")
        if resp.headers.get("X-Total-Count", "").isdigit():
            total = int(resp.headers["X-Total-Count"])
        batch = resp.json().get("users")
        if not isinstance(batch, list):
            raise BackupError("Reading sign-in accounts: answer has no 'users' list")
        if not batch:
            break
        users.extend(batch)
        page += 1
        if page > 10000:
            raise BackupError("Reading sign-in accounts: too many pages, stopping")
    ids = {u.get("id") for u in users}
    if len(ids) != len(users) or (total is not None and len(users) != total):
        raise BackupError(f"Sign-in accounts: got {len(users)} ({len(ids)} distinct), Supabase says {total}; run again")
    return users


def check_no_unknown_tables(session, url, key):
    """Stop if the database has a table this script does not know (so it would be left out)."""
    resp = session.get(f"{url}/rest/v1/", headers={**headers(key), "Accept": "application/openapi+json"},
                       timeout=TIMEOUT)
    if resp.status_code != 200:
        print(f"  note: could not list the database's tables (HTTP {resp.status_code}); "
              "backing up the known tables only")
        return
    try:
        spec = resp.json()
    except ValueError:
        print("  note: could not list the database's tables; backing up the known tables only")
        return
    found = {p.strip("/") for p in spec.get("paths", {}) if p.strip("/") and not p.startswith("/rpc/")}
    unknown = sorted(found - set(TABLES) - NOT_MEMBER_DATA)
    if unknown:
        raise BackupError(f"The database has tables this script does not back up: {', '.join(unknown)}. "
                          "Add them to TABLES in scripts/12_backup_members.py")


# ---------------------------------------------------------------- printing with personal details hidden
PERSONAL = {"full_name", "email", "phone", "body", "why", "name", "user_metadata", "raw_user_meta_data",
            "identities", "app_metadata"}
ID_COLS = {"id", "user_id", "owner", "added_by", "suggested_by"}
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def mask_value(col, v):
    if v is None:
        return None
    if col == "email" and isinstance(v, str) and "@" in v:
        user, domain = v.split("@", 1)
        return f"{user[:1]}***@{domain[:1]}***"
    if col in PERSONAL:
        return f"<hidden, {len(v) if isinstance(v, (str, list, dict)) else 1} long>" \
            if isinstance(v, (str, list, dict)) else "<hidden>"
    if col in ID_COLS and isinstance(v, str) and UUID.match(v):
        return v[:4] + "..."
    return v


def masked(row, cols=None):
    return {c: mask_value(c, row.get(c)) for c in (cols or row)}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--env-file", default=str(ROOT / ".env"))
    ap.add_argument("--out-dir", default=str(ROOT / "backups" / "members"))
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):   # odd characters in titles must not crash the Windows console
        stream.reconfigure(errors="replace")

    load_dotenv(args.env_file, encoding="utf-8-sig")
    url = os.environ.get("PUBLIC_SUPABASE_URL", "").strip().rstrip("/")
    key = os.environ.get("SUPABASE_SECRET_KEY", "").strip()
    if not url:
        sys.exit("PUBLIC_SUPABASE_URL is missing from .env")
    if not key:
        sys.exit("SUPABASE_SECRET_KEY is missing from .env (Supabase: Project Settings > API Keys > Secret keys)")
    if key.startswith("sb_publishable_"):
        sys.exit("SUPABASE_SECRET_KEY holds the publishable key; it must be the Secret key (sb_secret_...)")
    if not (key.startswith("sb_secret_") or key.startswith("eyJ")):
        sys.exit("SUPABASE_SECRET_KEY does not look like a Supabase secret key (it should start with sb_secret_)")

    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    out_root = Path(args.out_dir)
    final = out_root / stamp
    work = out_root / f"{stamp}-INCOMPLETE"
    if final.exists() or work.exists():
        sys.exit(f"{final} already exists; wait a second and run again")
    work.mkdir(parents=True)

    print(f"Backing up {url} ...")
    try:
        with requests.Session() as s:
            check_no_unknown_tables(s, url, key)
            data = {t: fetch_table(s, url, key, t, order) for t, order in TABLES.items()}
            data["auth_users"] = fetch_users(s, url, key)
        for name, rows in data.items():
            (work / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        manifest = {"made_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "project": url, "complete": True, "rows": {n: len(r) for n, r in data.items()}}
        (work / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        work.rename(final)
    except (BackupError, requests.RequestException, OSError, ValueError) as e:
        shutil.rmtree(work, ignore_errors=True)
        print(f"\nBACKUP FAILED, nothing was saved: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"\nSaved to {final}\n\nRows per table:")
    for name, n in manifest["rows"].items():
        print(f"  {name:18} {n:6}")
    print(f"  {'total':18} {sum(manifest['rows'].values()):6}")

    added = [v for v in data["videos"] if v.get("added_by")]
    hidden = [v for v in data["videos"] if v.get("hidden")]
    print(f"\nVideos: {len(data['videos'])} in all, {len(added)} added by members, {len(hidden)} hidden")

    print("\nSample rows (personal details hidden):")
    samples = [("auth_users", ["id", "email", "created_at", "last_sign_in_at"]),
               ("profiles", None), ("posts", None), ("reactions", None), ("watches", None)]
    for name, cols in samples:
        for row in data[name][:2]:
            print(f"  {name}: {masked(row, cols)}")
        if not data[name]:
            print(f"  {name}: (empty)")
    for v in (added + hidden)[:2]:
        print(f"  videos: {masked(v)}")


if __name__ == "__main__":
    main()

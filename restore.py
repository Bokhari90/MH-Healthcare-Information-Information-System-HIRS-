#!/usr/bin/env python3
"""Open or restore an encrypted OPD backup.
  python restore.py info   FILE            -> counts only
  python restore.py csv    FILE OUT.csv    -> all visits as an Excel-readable CSV
  python restore.py upload FILE --yes      -> write visits and facilities back to Supabase
Needs BACKUP_PASSPHRASE (and SUPABASE_URL + SUPABASE_SECRET_KEY for 'upload').
"""
import os, sys, json, gzip, csv
from backup import decrypt, api

def load(p):
    return json.loads(gzip.decompress(decrypt(open(p, "rb").read(), os.environ["BACKUP_PASSPHRASE"])))

def main():
    if len(sys.argv) < 3: raise SystemExit(__doc__)
    cmd, path = sys.argv[1], sys.argv[2]; d = load(path)
    if cmd == "info":
        print("Created:", d["created"], "| visits:", len(d["visits"]), "| facilities:", len(d["facilities"]), "| profiles:", len(d["profiles"]))
    elif cmd == "csv":
        cols = ["visit_date","facility_id","mr_no","patient_name","age","sex","diagnosis","dx_other","qty","void","created_at"]
        with open(sys.argv[3], "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f); w.writerow(cols)
            for v in sorted(d["visits"], key=lambda r: (r["visit_date"], r["facility_id"], r["mr_seq"])): w.writerow([v.get(c) for c in cols])
        print("Written", sys.argv[3])
    elif cmd == "upload":
        if "--yes" not in sys.argv: raise SystemExit("Add --yes to confirm writing %d visits." % len(d["visits"]))
        base, key = os.environ["SUPABASE_URL"].rstrip("/"), os.environ["SUPABASE_SECRET_KEY"]
        h = {"Prefer": "resolution=merge-duplicates,return=minimal"}
        api(base, key, "/rest/v1/opd_facilities?on_conflict=code", d["facilities"], h)
        for i in range(0, len(d["visits"]), 500):
            api(base, key, "/rest/v1/opd_visits?on_conflict=id", d["visits"][i:i+500], h); print("uploaded", min(i+500, len(d["visits"])), "/", len(d["visits"]))
        print("Done. Logins (auth users and opd_profiles) are recreated with 03_create_users.py.")
    else: raise SystemExit(__doc__)

if __name__ == "__main__":
    main()

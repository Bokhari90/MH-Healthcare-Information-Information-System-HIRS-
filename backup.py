#!/usr/bin/env python3
"""Muslim Hands OPD Registry - encrypted backup of all visits, facilities and profiles.
Run by GitHub Actions each night (see backup.yml). Needs:
  SUPABASE_URL, SUPABASE_SECRET_KEY (service/secret key), BACKUP_PASSPHRASE
Usage: python backup.py [output_folder]
The output is gzip-compressed and AES-256-GCM encrypted: unreadable without the passphrase.
"""
import os, sys, json, gzip, hashlib, datetime, time, urllib.request, urllib.parse
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"MHB1"

def key_from(pw, salt):
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(pw.encode())

def encrypt(data, pw):
    salt, nonce = os.urandom(16), os.urandom(12)
    return MAGIC + salt + nonce + AESGCM(key_from(pw, salt)).encrypt(nonce, data, MAGIC)

def decrypt(blob, pw):
    if blob[:4] != MAGIC:
        raise ValueError("Not a Muslim Hands backup file")
    salt, nonce = blob[4:20], blob[20:32]
    return AESGCM(key_from(pw, salt)).decrypt(nonce, blob[32:], MAGIC)

def api(base, key, path, body=None, extra=None):
    h = {"apikey": key, "Content-Type": "application/json"}
    if key.startswith("eyJ"):            # legacy JWT-style service key
        h["Authorization"] = "Bearer " + key
    h.update(extra or {})
    req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                 headers=h, method="POST" if body is not None else "GET")
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                txt = r.read().decode()
                return (json.loads(txt) if txt else None), r.headers
        except Exception as e:
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))

def fetch_all(base, key, table, pk):
    """Keyset paging on the primary key so no row can be skipped; checks the count against the server."""
    rows, last, total = [], None, None
    while True:
        q = f"/rest/v1/{table}?select=*&order={pk}.asc&limit=1000"
        if last is not None:
            q += f"&{pk}=gt." + urllib.parse.quote(str(last), safe="")
        page, hdr = api(base, key, q, extra={"Prefer": "count=exact"} if total is None else None)
        if total is None:
            cr = hdr.get("Content-Range", "")
            total = int(cr.split("/")[-1]) if "/" in cr and cr.split("/")[-1].isdigit() else None
        rows += page
        if len(page) < 1000:
            break
        last = page[-1][pk]
    if total is not None and total != len(rows):
        raise SystemExit(f"Count mismatch in {table}: server {total}, downloaded {len(rows)}. Backup NOT saved.")
    return rows

def main():
    base = os.environ["SUPABASE_URL"].rstrip("/")
    key, pw = os.environ["SUPABASE_SECRET_KEY"], os.environ["BACKUP_PASSPHRASE"]
    out = sys.argv[1] if len(sys.argv) > 1 else "out"
    os.makedirs(out, exist_ok=True)
    visits = fetch_all(base, key, "opd_visits", "id")
    if not visits:
        raise SystemExit("Server returned 0 visits - refusing to write an empty backup.")
    facilities = fetch_all(base, key, "opd_facilities", "code")
    profiles = fetch_all(base, key, "opd_profiles", "user_id")
    now = datetime.datetime.now(datetime.timezone.utc)
    payload = {"format": 2, "created": now.isoformat(), "visits": visits, "facilities": facilities, "profiles": profiles}
    blob = encrypt(gzip.compress(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(), 9), pw)
    assert json.loads(gzip.decompress(decrypt(blob, pw)))["visits"][0]["id"] == visits[0]["id"]  # self-test
    name = os.path.join(out, "mh_opd_backup_" + now.strftime("%Y-%m-%d") + ".bin")
    open(name, "wb").write(blob)
    per = {}
    for v in visits:
        per[v["facility_id"]] = per.get(v["facility_id"], 0) + 1
    print("Backup OK:", name, f"{len(blob)/1024:.0f} KB", "sha256", hashlib.sha256(blob).hexdigest()[:16])
    print("Visits:", len(visits), "| per facility:", json.dumps(per), "| facilities:", len(facilities), "| profiles:", len(profiles))

if __name__ == "__main__":
    main()

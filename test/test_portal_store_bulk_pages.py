#!/usr/bin/env python3
"""„Alle auf einmal“ im Store führt zum Plan, nicht zurück zum Store (0.1.541).

Von 0.1.526 bis 0.1.540 taten die drei Links nichts: Die Benutzerseite
vergab BULK_TITLE ein zweites Mal und überschrieb die Tabelle des Stores.
Deshalb zwei Prüfungen: die Seiten selbst, und dass im Portal kein Name
auf Modulebene zweimal neu vergeben wird (X = X.replace(…) ist erlaubt).
Läuft im Portal-Abbild.

Aufruf: python3 test/test_portal_store_bulk_pages.py
"""
import ast
import glob
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-store-bulk-test-")
os.environ.setdefault("INTERNAL_API_KEY", "x")
SERVICES = os.path.join(HERE, "..", "platform", "services")
sys.path.insert(0, SERVICES)
sys.path.insert(0, os.path.join(SERVICES, "portal"))
import app as portal  # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:900]}")


asked = []


def queue(_name, req, _wait):
    asked.append((req["op"], req["kind"]))
    if req["op"] == "start":
        return {"ok": True, "detail": {"job": f"20261223-120000-{req['kind']}"}}
    return {"ok": True, "detail": {"steps": [], "notes": ["nur eine Probe"]}}


portal.host_tenant_scope = lambda h: (None, True)
portal.require_store = lambda: None
portal._queue_and_wait = queue
portal.page = lambda body, title, *a, **k: f"{title}|{k.get('heading')}|{k.get('notes')}"
c = portal.app.test_client()
WHO = {"X-OAAP-User": "betreiber", "X-OAAP-Roles": "server_admin", "Host": "knoten.example"}
OWN = {"Origin": "https://knoten.example", "Sec-Fetch-Site": "same-origin"}
for kind, title in (("update", "Alle aktualisieren"),
                    ("promote", "Alle getesteten übernehmen"),
                    ("rebuild", "Alle neu bauen")):
    r = c.get(f"/store/alle/{kind}", headers=WHO)
    ok(f"{title}: der Plan erscheint", r.status_code == 200 and title in r.get_data(as_text=True)
       and ("plan", kind) in asked, (r.status_code, r.headers.get("Location")))
    r = c.post(f"/store/alle/{kind}", headers={**WHO, **OWN})
    ok(f"{title}: der Start führt zum Lauf",
       (r.headers.get("Location") or "").endswith(f"/store/lauf/20261223-120000-{kind}"),
       (r.status_code, r.headers.get("Location")))
r = c.get("/store/alle/unsinn", headers=WHO)
ok("eine unbekannte Art führt weiter zurück zum Store", r.status_code == 303, r.status_code)

for path in sorted(glob.glob(os.path.join(SERVICES, "portal", "*.py"))):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    seen, twice = set(), []
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
            names, uses = [n.name], set()
        elif isinstance(n, ast.Assign):
            names = [t.id for t in n.targets if isinstance(t, ast.Name)]
            uses = {x.id for x in ast.walk(n.value) if isinstance(x, ast.Name)}
        else:
            continue
        twice += [f"{x} (Zeile {n.lineno})" for x in names if x in seen and x not in uses]
        seen.update(names)
    ok(f"{os.path.basename(path)}: kein Name zweimal vergeben", not twice, twice)

print(f"\n{'ALLES GRÜN' if not fails else f'{fails} ROT'}")
sys.exit(1 if fails else 0)

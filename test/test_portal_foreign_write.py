#!/usr/bin/env python3
"""Eine Seite fremder Herkunft ändert im Portal nichts (0.1.540).

Geprüft wird JEDE schreibende Route der App, nicht eine Liste: Eine neue
Route, die an der Tür vorbeikäme, fiele hier auf. Läuft im Portal-Abbild.

Aufruf: python3 test/test_portal_foreign_write.py
"""
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-foreign-write-test-")
os.environ.setdefault("INTERNAL_API_KEY", "x")
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services"))
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services", "portal"))
import app as portal  # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:900]}")


# Kein Handler läuft: Nur die Tür davor wird gemessen. Wer durchkommt, antwortet 299.
portal.host_tenant_scope = lambda h: (None, True)
for name in list(portal.app.view_functions):
    portal.app.view_functions[name] = lambda **k: ("durch", 299)
c = portal.app.test_client()
HOST = "knoten.example"
WHO = {"X-OAAP-User": "betreiber", "X-OAAP-Roles": "server_admin", "Host": HOST}
SIBLING = {"Origin": "https://app.knoten.example", "Sec-Fetch-Site": "same-site"}
FOREIGN = {"Origin": "https://fremd.example", "Sec-Fetch-Site": "cross-site"}
OWN = {"Origin": "https://" + HOST, "Sec-Fetch-Site": "same-origin"}

writes = []
for rule in portal.app.url_map.iter_rules():
    path = re.sub(r"<int:[^>]+>", "1", rule.rule)
    path = re.sub(r"<[^>]+>", "x", path)
    writes += [(m, path, rule.endpoint) for m in rule.methods
               if m not in ("GET", "HEAD", "OPTIONS")]


def through(headers, skip=()):
    return [(m, p) for m, p, e in writes if e not in skip
            and c.open(p, method=m, headers={**WHO, **headers}).status_code == 299]


ok("es gibt schreibende Routen zu prüfen", len(writes) > 150, len(writes))
got = through(SIBLING, skip=("instance_wake",))
ok("eine andere Unteradresse desselben Knotens: keine einzige Route", not got, got)
got = through(FOREIGN, skip=("instance_wake",))
ok("eine ganz fremde Seite: keine einzige Route", not got, got)
got = through({"Origin": "null"}, skip=("instance_wake",))
ok("Origin null (Rahmen ohne eigene Herkunft): keine einzige Route", not got, got)
got = through({"Sec-Fetch-Site": "same-site"}, skip=("instance_wake",))
ok("ohne Origin, aber der Browser nennt eine andere Seite: keine", not got, got)
for label, h in (("die eigene Seite", OWN), ("ein Skript ohne beides", {})):
    n = len(through(h))
    ok(f"{label}: alle Routen", n == len(writes), (n, len(writes)))
own_port = {**WHO, "Host": "192.0.2.7:8080", "Origin": "http://192.0.2.7:8080"}
ok("eigene Seite im LAN mit Port, ohne Sec-Fetch-Site",
   c.post("/users/create", headers=own_port).status_code == 299)

print("--- die drei Ausnahmen")
ok("Bearer-Schlüssel: kein Formular kann ihn tragen", c.post(
    "/deploy/x", headers={**WHO, **FOREIGN, "Authorization": "Bearer k"}).status_code == 299)
ok("Basic zählt nicht (das schickt ein Browser von selbst)", c.post(
    "/deploy/x", headers={**WHO, **FOREIGN, "Authorization": "Basic eA=="}).status_code == 403)
ok("Weckseite unter der Adresse der App", c.post(
    "/wake/x", headers={**WHO, "Host": "portal:8000", **SIBLING}).status_code == 299)
home = {**WHO, **FOREIGN, portal.MOBILE_ORIGIN_HEADER: FOREIGN["Origin"]}
ok("Handy-App eines gekoppelten Knotens", c.post("/m/api/kurzlink", headers=home).status_code == 299)
ok("dieselbe Kopfzeile öffnet sonst nichts", c.post("/users/create", headers=home).status_code == 403)
home["Origin"] = "https://anders.example"
r = c.post("/m/api/kurzlink", headers=home)
ok("Handy-App von anderer Herkunft: nein, als JSON", r.status_code == 403 and r.is_json, r.data)

print("--- lesen bleibt frei")
ok("GET von einer fremden Seite (ein Link)", c.get("/", headers={**WHO, **FOREIGN}).status_code == 299)

print(f"\n{'ALLES GUT' if not fails else str(fails) + ' FEHLER'}")
sys.exit(1 if fails else 0)

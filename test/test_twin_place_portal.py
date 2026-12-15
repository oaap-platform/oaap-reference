#!/usr/bin/env python3
"""Die Zwilling-Seiten nehmen den Mandanten der Adresse (Vorprüfung 15.12., V1, V6).

Gemessen wird:

  * V1: Der Betreiber (`oaap-admin`, server_admin mit Mandantenrolle) am Ort
    eines Mandanten liest DESSEN Zwilling, nicht den seines Kontos -- wie die
    Seite Integration (dieselbe Regel, `_recipe_scope`). Am Knoten selbst
    bleibt es sein eigener Mandant.
  * Ein tenant_admin oder Mitglied am eigenen Ort und am Knoten: der eigene
    Mandant. Am Ort eines ANDEREN Mandanten: 403, und der Zwilling wird gar
    nicht erst gefragt -- keiner liest einen Mandanten durch eine fremde
    Adresse.
  * Die Ereignisse (gleiche Tür zum Zwilling) folgen derselben Regel.
  * V6: Die Objektseite zeigt die Kennung oben, kopierbar.

Braucht Flask; der Zwilling ist eine Attrappe.
Aufruf: python3 test/test_twin_place_portal.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services", "portal"))
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services"))

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:900]}")


import app as portal                                          # noqa: E402

TENANTS = {"t-kunde": {"label": "kunde"}, "t-pxx": {"label": "pxx"},
           "t-default": {"label": "default"}}
portal.load_tenants = lambda: TENANTS
WHO = {"role": "", "roles": {"user"}, "tenant": "t-kunde", "host": None}
portal.caller_roles = lambda: WHO["roles"]
portal.caller_scope = lambda: (WHO["role"], WHO["tenant"])
portal.host_tenant_scope = lambda host: (WHO["host"], True)

OBJ = {"id": "urn:oaap:obj:0f8a2c1e-1111-4222-8333-944455556666", "type": "firma",
       "title": "Muster GmbH", "groups": {}}
CALLS = []
ASSETS = [
    {"id": "a1", "kind": "container", "name": "gastdb-db-1", "instance": "gastdb",
     "values": {"state": "down", "service": "db"}, "rel": [], "affected": []},
    {"id": "a2", "kind": "container", "name": "gastdb-web-1", "instance": "gastdb",
     "values": {"state": "ok", "service": "web"}, "rel": [], "affected": []},
    {"id": "a3", "kind": "volume", "name": "gastdb_pg", "instance": "gastdb",
     "values": {"state": "present", "inBackup": True}, "rel": [], "affected": []},
    {"id": "a4", "kind": "volume", "name": "gastdb_tmp", "instance": "gastdb",
     "values": {"state": "present", "inBackup": False}, "rel": [], "affected": []}]


class Resp:
    def __init__(self, code, body):
        self.status_code, self._b = code, body
        self.text = json.dumps(body)
        self.headers = {"Content-Type": "application/json"}

    def json(self):
        return self._b


class FakeTwin:
    def request(self, method, url, headers=None, **kw):
        CALLS.append((method, url, dict(headers or {})))
        path = url.split("8000", 1)[-1]
        if path == "/internal/twin/types":
            return Resp(200, {"types": [{"key": "firma", "kind": "object_types",
                                         "title": "Firma", "definition": {}}]})
        if path.startswith("/internal/twin/objects/") and path.count("/") == 4:
            return Resp(200, OBJ)
        if path == "/internal/twin/objects":
            return Resp(200, {"objects": []})
        if path.startswith("/internal/twin/series"):
            return Resp(409, {})
        if path == "/internal/twin/assets":
            return Resp(200, {"twin": True, "apps": [], "items": ASSETS})
        if path.startswith("/internal/bus/"):
            return Resp(200, {})
        return Resp(404, {"error": "no such object"})

    def get(self, url, **kw):
        return self.request("GET", url, **kw)


portal.TWIN_INTERNAL = FakeTwin()
c = portal.app.test_client()
H = {"X-OAAP-User": "oaap-admin", "X-OAAP-Roles": "x"}


def as_(role, roles, tenant, host):
    WHO.update(role=role, roles=set(roles), tenant=tenant, host=host)


def tenants_asked(path):
    CALLS.clear()
    r = c.get(path, headers=H)
    return r.status_code, {h.get("X-OAAP-Person-Tenant") for _m, _u, h in CALLS}


print("=== V1: der Mandant der Adresse ===")
as_("server_admin", {"server_admin", "tenant_admin"}, "t-default", "t-kunde")
code, asked = tenants_asked("/zwilling")
ok("Betreiber am Ort von kunde: der Zwilling von kunde", code == 200 and asked == {"t-kunde"},
   (code, asked))
code, asked = tenants_asked("/zwilling/object/" + OBJ["id"].rsplit(":", 1)[-1])
ok("…auch die Objektseite", code == 200 and asked == {"t-kunde"}, (code, asked))
as_("server_admin", {"server_admin", "tenant_admin"}, "t-default", None)
code, asked = tenants_asked("/zwilling")
ok("Betreiber am Knoten: sein eigener Mandant", code == 200 and asked == {"t-default"}, asked)
as_("tenant_admin", {"tenant_admin"}, "t-kunde", "t-kunde")
code, asked = tenants_asked("/zwilling")
ok("tenant_admin am eigenen Ort: der eigene", code == 200 and asked == {"t-kunde"}, asked)
as_("tenant_admin", {"tenant_admin"}, "t-kunde", None)
code, asked = tenants_asked("/zwilling")
ok("tenant_admin am Knoten: der eigene", code == 200 and asked == {"t-kunde"}, asked)
as_("tenant_admin", {"tenant_admin"}, "t-pxx", "t-kunde")
code, asked = tenants_asked("/zwilling")
ok("tenant_admin von pxx am Ort von kunde: 403, der Zwilling wird nicht gefragt",
   code == 403 and not asked, (code, asked))
code, asked = tenants_asked("/zwilling/object/" + OBJ["id"].rsplit(":", 1)[-1])
ok("…auch nicht für ein Objekt", code == 403 and not asked, (code, asked))
as_("", {"user"}, "t-kunde", "t-kunde")
code, asked = tenants_asked("/zwilling")
ok("Mitglied am eigenen Ort: der eigene", code == 200 and asked == {"t-kunde"}, asked)
as_("", {"user"}, "t-kunde", "t-pxx")
code, asked = tenants_asked("/zwilling")
ok("Mitglied am Ort eines anderen: 403, nichts gefragt", code == 403 and not asked, (code, asked))
as_("server_admin", {"server_admin", "tenant_admin"}, "t-default", "t-kunde")
code, asked = tenants_asked("/ereignisse")
ok("Ereignisse: der Betreiber am Ort liest den Mandanten des Orts",
   asked <= {"t-kunde"} and asked, (code, asked))
as_("tenant_admin", {"tenant_admin"}, "t-pxx", "t-kunde")
code, asked = tenants_asked("/ereignisse")
ok("…ein fremder tenant_admin dort nicht", code == 403 and not asked, (code, asked))

print("=== V6: die Kennung oben ===")
as_("tenant_admin", {"tenant_admin"}, "t-kunde", "t-kunde")
t = c.get("/zwilling/object/" + OBJ["id"].rsplit(":", 1)[-1], headers=H).get_data(as_text=True)
head = t[t.find("<h1>Muster GmbH</h1>"):]
ok("die Kennung steht unter der Überschrift, in Schreibmaschinenschrift, mit Kopieren",
   '<code id="twin-obj-id"' in head[:900] and OBJ["id"] in head[:900] and "Kopieren" in head[:900],
   head[:900])

print("=== V7: Assets ===")
portal._read_json = lambda path: {}
t = c.get("/assets", headers=H).get_data(as_text=True)
cont = t[t.find("Container ("):t.find("Volumes (")]
vol = t[t.find("Volumes ("):]
ok("ein gestoppter Container „läuft nicht“, ein laufender „läuft“ -- nicht „erreichbar“",
   "läuft nicht</span>" in cont and ">läuft</span>" in cont and "erreichbar" not in cont, cont[:1500])
ok("Volumes: „In der Sicherung: ja“ und „nein“ in der Liste",
   "In der Sicherung:</span> ja" in vol and "In der Sicherung:</span> nein" in vol, vol[:1500])

print(f"\nFAIL: {fails}" if fails else "\nalle grün")
sys.exit(1 if fails else 0)

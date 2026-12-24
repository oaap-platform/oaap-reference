#!/usr/bin/env python3
"""Eigene Inhalte auf den Seiten Einrichten, Assistenten und Aufbau (RFC-0161 Stufe 2).

  * die Seite schreibt nichts selbst: jeder Knopf ist ein Auftrag mit dem Kürzel
    des eigenen Mandanten; fremde Herkunft und ein Mitglied kommen nicht hin;
  * die Datei gibt es nur aus dem Auftrag, den dieser Mandant gestellt hat;
  * ein Titel aus einer hochgeladenen Datei wird nie zu HTML;
  * erlauben kann nur der Betreiber.

Braucht Flask. Aufruf: python3 test/test_own_content_page.py
"""
import base64
import io
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services", "portal"))
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services"))
import app as portal                                          # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail != "":
        print(f"      {str(detail)[-900:]}")


FLOW = {"id": "boden", "type": "nodered-flow", "type_title": "Flow für Node-RED", "version": "1.0.0", "title": "Boden <b>x</b>",
        "summary": "", "runs_code": True, "receivers": ["flows"], "wizard": False, "allowed": False, "recipe": "eigen-boden",
        "by": "kim", "at": "2026-12-24T18:00:00+00:00", "origin": "hochgeladen"}
ASSI = dict(FLOW, id="werk", type="assistant-template", title="Werkstatt", wizard=True, runs_code=False, allowed=True, recipe="",
            body={"v": 1, "assistants": [{"id": "werk", "title": "Werkstatt", "system": "</textarea><script>1</script>", "from": "recipe:leer@1"}]})
VIEW = {"tenants": [{"label": "kunde", "name": ""}, {"label": "pxx", "name": ""}], "runs": [], "requests": [],
        "content_types": {"nodered-flow": {"title": "Flow für Node-RED", "allowed": []}},
        "own_contents": {"kunde": [FLOW, ASSI], "pxx": [dict(FLOW, title="GEHEIMNIS-PXX")]},
        "recipes": [{"id": "eigen-boden", "tenant": "kunde", "own": True, "title": "Boden", "version": "1.0.0", "free": False, "problem": "",
                     "params": {}, "needs": {}, "steps": [], "app": {}},
                    {"id": "leer", "title": "Leer", "version": "1.0.0", "major": 1, "problem": "", "offers": "assistant", "free": True,
                     "card": {"title": "Leer"}, "needs": {}, "params": {"anweisung": {"kind": "prose", "shape": True, "label": "A"}},
                     "steps": [], "assistant_map": {"system": "anweisung"}}]}
TMP = tempfile.mkdtemp(prefix="oaap-own-page-")
portal.RECIPE_VIEW_FILE = os.path.join(TMP, "recipe-view.json")
portal.BUILD_VIEW_FILE = os.path.join(TMP, "build-view.json")


def view():
    with open(portal.RECIPE_VIEW_FILE, "w", encoding="utf-8") as f:
        json.dump(VIEW, f)


view()
mg = portal.management_api
mg.SPOOL_DIR = TMP
os.makedirs(os.path.join(TMP, "jobs"))
Q = []
mg.CTX["queue"] = lambda rid, name, payload, wait: Q.append(dict(payload, _rid=rid))
portal.load_tenants = lambda: {"t-kunde": {"label": "kunde"}, "t-pxx": {"label": "pxx"}, "t-default": {"label": "node"}}
WHO = {}
portal.caller_roles = lambda: WHO["roles"]
portal.caller_scope = lambda: (WHO["role"], WHO["tenant"])
portal.host_tenant_scope = lambda host: (WHO["host"], True)
c = portal.app.test_client()
H = {"X-OAAP-User": "kim"}


def als(role, tenant, host):
    WHO.update(role=role, roles={role} if role else {"user"}, tenant=tenant, host=host)


def fertig(op, **res):
    rid = os.urandom(16).hex()
    jd = os.path.join(TMP, "jobs", rid)
    os.makedirs(jd)
    with open(os.path.join(jd, "meta.json"), "w") as f:
        json.dump({"id": rid, "op": op, "tenant": WHO["tenant"], "role": WHO["role"]}, f)
    with open(os.path.join(jd, "result.json"), "w") as f:
        json.dump(dict({"id": rid, "op": op, "ok": True}, **res), f)
    return rid


seite = lambda p: c.get(p, headers=H).get_data(as_text=True)                                          # noqa: E731
als("tenant_admin", "t-kunde", "t-kunde")
t = seite("/einrichten")
ok("die eigenen Inhalte, nicht die des anderen Mandanten, kein HTML aus der Datei",
   "Boden &lt;b&gt;x" in t and "<b>x</b>" not in t and "GEHEIMNIS-PXX" not in t, t)
ok("noch nicht erlaubt: Satz und Anfrage, kein Einrichten", "der Betreiber erlaubt diese Art einmal" in t
   and "Beim Betreiber anfragen" in t and "/einrichten/rezept/eigen-boden" not in t)
VIEW["own_contents"]["kunde"][0] = dict(FLOW, allowed=True)
VIEW["recipes"][0]["free"] = True
view()
t = seite("/einrichten")
ok("erlaubt: der Weg zur Vorschau, einmal und nicht auch noch unter Rezepte", t.count('href="/einrichten/rezept/eigen-boden"') == 1)
ok("die Vorschauseite öffnet sich", "Boden" in seite("/einrichten/rezept/eigen-boden"))
t = seite("/assistenten")
ok("Assistenten: die eigene Vorlage, vorausgefüllt und entschärft", "Eigene Vorlagen" in t and 'action="/assistenten/neu/leer"' in t
   and "&lt;/textarea&gt;&lt;script&gt;1" in t and "<script>1</script>" not in t, t)
ASSI["body"]["assistants"][0]["from"] = "recipe:halle@1"
VIEW["recipes"].append({"id": "halle", "title": "Halle einrichten", "version": "1.0.0", "major": 1, "problem": "", "free": False,
                        "tenant": "kunde", "needs": {}, "params": {}, "steps": [], "app": {"id": "hallenteams"}})
view()
t = seite("/assistenten")
ok("Assistent aus der Einrichtung einer App: der Satz nennt sie", "Halle einrichten" in t and 'action="/assistenten/neu/halle"' not in t, t)
VIEW["recipes"][-1]["tenant"] = "pxx"
view()
ok("die Einrichtung eines anderen Mandanten wird nicht genannt", "Halle einrichten" not in seite("/assistenten"))
VIEW["recipes"].pop()
ASSI["body"]["assistants"][0]["from"] = "recipe:leer@1"
view()
r = c.post("/einrichten/inhalte/content-pieces", headers=H)
ok("suchen: ein Auftrag mit dem eigenen Kürzel", Q[-1]["op"] == "content-pieces" and Q[-1]["args"] == {"tenant": "kunde"}
   and Q[-1]["action"] == "tenant-recipe" and "job=" in r.headers["Location"], Q[-1:])
rid = fertig("content-pieces", message="1 Stück", pieces=[
    {"instance": "flows", "type": "nodered-flow", "piece": "t1", "title": "Reiter \"1\"", "note": "", "can": True}])
t = seite(f"/einrichten?job={rid}")
ok("die Stücke stehen zur Auswahl", "flows: Reiter &#34;1&#34;" in t and 'name="piece"' in t, t)
c.post("/einrichten/inhalte/content-save", headers=H, data={"piece": '["flows","nodered-flow","t1"]', "id": "boden", "title": "B", "tenant": "pxx"})
ok("speichern: Auswahl, Kennung, Titel; ein fremdes Kürzel zählt nicht", Q[-1]["args"] == {
   "tenant": "kunde", "instance": "flows", "type": "nodered-flow", "piece": "t1", "id": "boden", "title": "B", "summary": ""}, Q[-1])
n = len(Q)
for piece in ("", "x", '{"a":1}', '["a","b"]', '["a","b",3]'):
    c.post("/einrichten/inhalte/content-save", headers=H, data={"piece": piece, "id": "boden"})
ok("KÖDER eine unsinnige Auswahl kommt nicht in den Spool", len(Q) == n)
c.post("/einrichten/inhalte/content-upload", headers=H, data={"datei": (io.BytesIO('{"ä": 1}'.encode()), "x.json")})
ok("hochladen: der Text geht an den Host", Q[-1]["op"] == "content-upload" and Q[-1]["args"]["file"] == '{"ä": 1}', Q[-1])
c.post("/einrichten/inhalte/content-upload", headers=H, data={"datei": (io.BytesIO(b"PK\x03\x04" + b"\xff" * 9), "p.zip")})
ok("ein Inhaltspaket geht als base64 an den Host (Stufe 3)", base64.b64decode(Q[-1]["args"].get("zip", "")) == b"PK\x03\x04" + b"\xff" * 9
   and "file" not in Q[-1]["args"], Q[-1])
c.post("/einrichten/inhalte/package-delete", headers=H, data={"id": "werkstatt"})
ok("ein Paket löschen: ein Auftrag im eigenen Mandanten", Q[-1]["op"] == "package-delete" and Q[-1]["args"].get("id") == "werkstatt"
   and Q[-1]["tenant"] == "t-kunde" if "tenant" in Q[-1] else Q[-1]["args"].get("tenant") == "kunde", Q[-1])
n = len(Q)
c.post("/einrichten/inhalte/content-upload", headers=H, data={"datei": (io.BytesIO(b"PK\x03\x04" + b"x" * (4 * 1024 * 1024)), "p.zip")})
ok("KÖDER ein Paket über 4 MB: nichts im Spool", len(Q) == n)
PACK = {"id": "werkstatt", "title": "Paket <i>y</i>", "version": "1.0.0", "summary": "", "by": "kim", "at": "2026-12-24T18:00:00", "origin": "hochgeladen",
        "type_title": "Flow für Node-RED", "runs_code": True, "allowed": False, "refused_types": ["nodered-flow"], "lacking": [], "receivers": ["ja"],
        "wizard": False, "recipe": "eigenpaket-werkstatt", "contents": [dict(FLOW, package="werkstatt")]}
VIEW["own_packages"] = {"kunde": [PACK, dict(PACK, id="kaputt", title="Kaputt", contents=[], problem="ein Teil des Pakets fehlt")],
                        "pxx": [dict(PACK, title="GEHEIMNIS-PAKET")]}
view()
t = seite("/einrichten")
ok("die Seite nennt das Paket, seine Inhalte und den Weg zum Betreiber", "Paket &lt;i&gt;y&lt;/i&gt;" in t and "content:nodered-flow" in t
   and "/einrichten/rezept/eigenpaket-werkstatt" not in t and "ein Teil des Pakets fehlt" in t and "GEHEIMNIS-PAKET" not in t, t)
PACK["allowed"], PACK["refused_types"] = True, []
view()
ok("… erlaubt: der Knopf führt zur Vorschau", "/einrichten/rezept/eigenpaket-werkstatt" in seite("/einrichten"))
VIEW.pop("own_packages")
view()
n = len(Q)
for raw in (b"", b"\xff\xfe", b"x" * (1024 * 1024 + 1)):
    c.post("/einrichten/inhalte/content-upload", headers=H, data={"datei": (io.BytesIO(raw), "x.json")})
ok("KÖDER leer, kein UTF-8, über 1 MB: nichts im Spool", len(Q) == n)
ok("KÖDER eine erfundene Tätigkeit, auch das Erlauben: 404", all(
    c.post(f"/einrichten/inhalte/{op}", headers=H).status_code == 404 for op in ("content-allow", "run", "x")) and len(Q) == n)
ok("KÖDER fremde Herkunft: 403", c.post("/einrichten/inhalte/content-delete", headers=dict(H, Origin="http://boese.example"),
                                        data={"id": "boden"}).status_code == 403 and len(Q) == n)
rid = fertig("content-read", message="bereit", content={"content": "oaap.content/1", "id": "boden", "title": "Bö"})
ok("holen: die Seite bietet die Datei an", f"/einrichten/inhalte/datei?job={rid}" in seite(f"/einrichten?job={rid}"))
r = c.get(f"/einrichten/inhalte/datei?job={rid}", headers=H)
ok("… als Datei", r.status_code == 200 and "boden.json" in r.headers["Content-Disposition"]
   and json.loads(r.get_data(as_text=True))["title"] == "Bö", r.headers)
als("tenant_admin", "t-pxx", "t-pxx")
r = c.get(f"/einrichten/inhalte/datei?job={rid}", headers=H)
ok("KÖDER der Auftrag eines anderen Mandanten: keine Datei", r.status_code == 302 and "Bö" not in r.get_data(as_text=True))
als("", "t-kunde", "t-kunde")
ok("KÖDER ein Mitglied: 403", c.post("/einrichten/inhalte/content-pieces", headers=H).status_code == 403
   and c.get(f"/einrichten/inhalte/datei?job={rid}", headers=H).status_code == 403 and len(Q) == n)

als("tenant_admin", "t-kunde", "t-kunde")
r = c.post("/aufbau/inhalte/freigabe", headers=H, data={"op": "content-allow", "type": "nodered-flow", "tenant": "kunde"})
ok("KÖDER der tenant_admin erlaubt sich nichts", r.status_code in (403, 404) and len(Q) == n, r.status_code)
als("server_admin", "t-default", None)
t = seite("/aufbau")
ok("Aufbau: die Art, die ein Programm ist, und kein eigener Inhalt unter den Rezepten", "Eigene Inhalte mit Programmcode" in t
   and "eigen-boden" not in t, t)
c.post("/aufbau/inhalte/freigabe", headers=H, data={"op": "content-allow", "type": "nodered-flow", "tenant": "kunde"})
ok("erlauben: ein Auftrag", Q[-1]["op"] == "content-allow" and Q[-1]["args"] == {"type": "nodered-flow", "tenant": "kunde"}, Q[-1])
n = len(Q)
c.post("/aufbau/inhalte/freigabe", headers=H, data={"op": "content-allow", "type": "erfunden", "tenant": "kunde"})
ok("KÖDER eine unbekannte Art: nichts", len(Q) == n)

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)

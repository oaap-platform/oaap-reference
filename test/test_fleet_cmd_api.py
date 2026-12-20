#!/usr/bin/env python3
"""Kommandos der Zentrale §12 (L8): Besitzer-Kommandos über REST und MCP.

A  die Regeln: nur eigene Verknüpfungen und Zeilen, keine Mandanten-ID
   nach außen, nur freigegebene Verben, Instanz genau wo nötig, keine
   fremden Felder, höchstens zehn wartende Kommandos;
B  die REST-Tür: nur tenant_admin; mit Sitzung braucht Senden
   X-OAAP-API, mit Schlüssel nicht; der Auftrag geht als op service mit
   dem Mandanten des Aufrufers in den Spool; der Auftrag nennt die Nummer;
C  die MCP-Tür: initialize, tools/list (Senden ist schreibend),
   Liste, Senden mit der Antwort des Wirts, Ablehnung als Satz;
D  der Wirt: die Nummer des Kommandos kommt ins Ergebnis des Auftrags.

Braucht Flask; kein Docker, kein Knoten.
Aufruf: python3 test/test_fleet_cmd_api.py
"""
import io
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = tempfile.mkdtemp(prefix="oaap-cmdapi-test-")
os.environ["OAAP_DATA_DIR"] = DATA
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services", "portal"))
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services"))
sys.path.insert(0, os.path.join(HERE, "..", "platform"))

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:600]}")


import fleet_api as f                                          # noqa: E402
import management_api as m                                     # noqa: E402
from flask import Flask, request                               # noqa: E402

NODE = "oaap-test"
VIEW = {"hub": {
    "nodes": [{"name": NODE, "accepts": ["ping", "instance.restart", "instance.wake",
                                         "backup.tenant"],
               "tenants": {"vuebung": ["instance.restart", "instance.standby", "backup.tenant"],
                           "other": ["instance.wake"]},
               "instances": {"vuebung": ["vuebung-wiki"], "other": ["other-x"]}}],
    "links": [{"for": "t-k", "node": NODE, "tenant": "vuebung"},
              {"for": "t-x", "node": NODE, "tenant": "other"}],
    "rows": [{"for": "t-k", "id": "c-a", "node": NODE, "verb": "instance.restart",
              "state": "done", "by": "anna (tenant_admin kunde, hub h)"},
             {"for": "t-x", "id": "c-b", "node": NODE, "verb": "instance.wake", "state": "wartet"},
             {"id": "c-c", "node": NODE, "verb": "ping", "state": "done"}]}}

print("=== A: die Regeln ===")
sv = f.service_view(VIEW, "t-k")
ok("nur die eigene Verknüpfung", [(x["node"], x["tenant"]) for x in sv["links"]]
   == [(NODE, "vuebung")], sv)
ok("nur, was dort frei UND angenommen ist", sv["links"][0]["verbs"]
   == ["backup.tenant", "instance.restart"], sv)
ok("nur die eigenen Zeilen", [r["id"] for r in sv["rows"]] == ["c-a"], sv)
ok("ohne Verknüpfung oder ohne Mandant: nichts",
   f.service_view(VIEW, "t-z") is None and f.service_view(VIEW, "") is None
   and f.service_view(None, "t-k") is None)
pub = f.public(sv)
ok("nach außen keine Mandanten-ID (for) und kein „seen“",
   "t-k" not in json.dumps(pub) and "seen" not in json.dumps(pub), pub)
ok("nach außen: Instanzen und Stand", pub["links"][0]["instances"] == ["vuebung-wiki"]
   and pub["commands"][0]["state"] == "done", pub)
ok("ohne Verknüpfung: leere Listen", f.public(None) == {"links": [], "commands": []})

# Zustandswörter: die Zentrale mischt englische Antworten mit „wartet“ und
# „keine Antwort“; nach außen gilt eine Reihe englischer Codes
import fleet_cmd                                               # noqa: E402
hub_states = list(fleet_cmd.STATES) + ["wartet", "keine Antwort"]
codes = [f.api_state(x) for x in hub_states]
ok("jeder Stand der Zentrale hat einen Code", "unknown" not in codes, codes)
ok("Codes sind englisch und ohne Leerzeichen",
   all(c.isascii() and " " not in c for c in codes), codes)
ok("wartet -> waiting, keine Antwort -> no_answer",
   f.api_state("wartet") == "waiting" and f.api_state("keine Antwort") == "no_answer")
ok("Unbekanntes wird nicht durchgereicht", f.api_state("Quatsch") == "unknown")
desc = next(t for t in f.TOOLS if t["name"] == "fleet_service_list")["description"]
ok("die Werkzeugbeschreibung nennt jeden Code",
   all(c in desc for c in set(f.API_STATE.values())), desc)
mixed = f.public({"links": [], "rows": [{"state": x} for x in hub_states]})
ok("die Liste trägt nur Codes",
   [c["state"] for c in mixed["commands"]] == codes, mixed)


def cs(body, svc=sv):
    return f.check_send(body, svc)


args, why = cs({"node": "OAAP-TEST", "tenant": "Vuebung", "verb": "instance.restart",
                "instance": "vuebung-wiki"})
ok("gültig: Knoten und Mandant klein, Instanz mit", why is None and args
   == {"node": NODE, "verb": "instance.restart", "tenant": "vuebung",
       "instance": "vuebung-wiki"}, (args, why))
args, why = cs({"node": NODE, "tenant": "vuebung", "verb": "backup.tenant"})
ok("Mandant sichern ohne Instanz", why is None and args["instance"] == "", (args, why))
for label, body, word in (
        ("fremdes Feld scope", {"node": NODE, "tenant": "vuebung", "verb": "backup.tenant",
                                "scope": "tenant:other"}, "Unbekannte Felder"),
        ("fremdes Feld for", {"node": NODE, "tenant": "vuebung", "verb": "backup.tenant",
                              "for": "t-x"}, "Unbekannte Felder"),
        ("Knotenverb", {"node": NODE, "tenant": "vuebung", "verb": "reboot.cancel"}, "verb ist"),
        ("ping", {"node": NODE, "tenant": "vuebung", "verb": "ping"}, "verb ist"),
        ("Verknüpfung eines anderen Mandanten", {"node": NODE, "tenant": "other",
                                                 "verb": "instance.wake", "instance": "other-x"},
         "nicht verknüpft"),
        ("dort nicht freigegeben", {"node": NODE, "tenant": "vuebung", "verb": "instance.standby",
                                    "instance": "vuebung-wiki"}, "nicht freigegeben"),
        ("Instanzbefehl ohne Instanz", {"node": NODE, "tenant": "vuebung",
                                        "verb": "instance.restart"}, "braucht instance"),
        ("Sichern mit Instanz", {"node": NODE, "tenant": "vuebung", "verb": "backup.tenant",
                                 "instance": "x"}, "keine Instanz"),
        ("kein Objekt", ["x"], "braucht")):
    args, why = cs(body)
    ok(f"abgelehnt: {label}", args is None and word in (why or ""), why)
busy = dict(sv, rows=[{"state": "wartet"}] * f.WAITING_MAX)
args, why = cs({"node": NODE, "tenant": "vuebung", "verb": "backup.tenant"}, busy)
ok(f"abgelehnt: {f.WAITING_MAX} warten schon", args is None and why.startswith("Schon "), why)

print("\n=== B: die REST-Tür ===")
SPOOL = tempfile.mkdtemp(prefix="oaap-cmdapi-spool-")
for d in ("queue", "claims", "results", "jobs"):
    os.makedirs(os.path.join(SPOOL, d))
m.SPOOL_DIR = SPOOL
WHO = {"name": "anna", "roles": {"tenant_admin"}, "tenant": "t-k"}
QUEUED = []
HOST = {"answer": None}     # what the fake host writes into result.json


def fake_queue(rid, name, payload, wait):
    QUEUED.append((rid, dict(payload)))
    if HOST["answer"] is not None:
        with open(os.path.join(SPOOL, "jobs", rid, "result.json"), "w") as fh:
            json.dump(HOST["answer"], fh)


app = Flask(__name__)
m.init(app, lambda: WHO["name"], lambda: set(WHO["roles"]),
       lambda: ("server_admin" if "server_admin" in WHO["roles"] else
                "tenant_admin" if "tenant_admin" in WHO["roles"] else "", WHO["tenant"]),
       lambda host: None, fake_queue)
f.init(app, m.gate, m.enqueue, lambda: VIEW, m.read_json, SPOOL)
c = app.test_client()
KEY = {"Authorization": "Bearer k"}
SESS = {"X-OAAP-API": "1"}
GOOD = {"node": NODE, "tenant": "vuebung", "verb": "instance.restart", "instance": "vuebung-wiki"}

r = c.get(f.PATH)
ok("Liste: 200, nur Eigenes", r.status_code == 200 and [x["id"] for x in r.json["commands"]]
   == ["c-a"] and "t-k" not in r.get_data(as_text=True), r.get_data(as_text=True))
WHO["roles"] = {"server_admin"}
ok("Server-Admin: Liste 403", c.get(f.PATH).status_code == 403)
ok("Server-Admin: Senden 403, nichts im Spool",
   c.post(f.PATH, json=GOOD, headers=KEY).status_code == 403 and not QUEUED)
ok("Server-Admin: MCP 403", c.post(f.MCP_PATH, json={"jsonrpc": "2.0", "id": 1,
                                                     "method": "tools/list"},
                                   headers=KEY).status_code == 403)
WHO["roles"] = {"user"}
ok("ohne Rolle: 403", c.get(f.PATH).status_code == 403)
WHO["roles"] = {"tenant_admin"}
r = c.post(f.PATH, json=GOOD)
ok("Sitzung ohne X-OAAP-API: 403, nichts im Spool", r.status_code == 403 and not QUEUED,
   r.get_data(as_text=True))
r = c.post(f.PATH, json=GOOD, headers=KEY)
ok("mit Schlüssel: 202 und Auftrag", r.status_code == 202 and r.json["job"]
   and r.json["status_url"].endswith(r.json["job"]), r.get_data(as_text=True))
rid, payload = QUEUED[-1]
meta = m.read_json(os.path.join(SPOOL, "jobs", rid, "meta.json"))
ok("Spool: fleet-command op service, Mandant des Aufrufers, Rolle tenant_admin",
   payload["action"] == "fleet-command" and payload["op"] == "service"
   and payload["args"] == GOOD and meta["tenant"] == "t-k" and meta["role"] == "tenant_admin"
   and meta["by"] == "anna", (payload, meta))
r = c.post(f.PATH, json=dict(GOOD, scope="tenant:other"), headers=KEY)
ok("fremdes Feld: 400", r.status_code == 400 and "Unbekannte" in r.json["error"])
r = c.post(f.PATH, json={"node": NODE, "tenant": "other", "verb": "instance.wake",
                         "instance": "other-x"}, headers=SESS)
ok("Verknüpfung eines anderen: 400", r.status_code == 400 and "nicht verknüpft" in r.json["error"])
r = c.post(f.PATH, data="kein json", headers=KEY)
ok("kein JSON: 400", r.status_code == 400)
n0 = len(QUEUED)
VIEW["hub"]["rows"] = [{"for": "t-k", "state": "wartet"}] * f.WAITING_MAX + VIEW["hub"]["rows"]
r = c.post(f.PATH, json=GOOD, headers=KEY)
ok("zu viele wartend: 429, nichts im Spool", r.status_code == 429 and len(QUEUED) == n0)
VIEW["hub"]["rows"] = VIEW["hub"]["rows"][f.WAITING_MAX:]
WHO["tenant"] = "t-x"
r = c.post(f.PATH, json=GOOD, headers=KEY)
ok("anderer Mandant mit demselben Körper: 400 (seine Verknüpfung ist eine andere)",
   r.status_code == 400 and len(QUEUED) == n0)
WHO["tenant"] = "t-k"
# the host's answer, as appctl writes it
with open(os.path.join(SPOOL, "results", rid + ".json"), "w") as fh:
    json.dump({"ok": True}, fh)
with open(os.path.join(SPOOL, "jobs", rid, "result.json"), "w") as fh:
    json.dump({"id": rid, "op": "service", "ok": True, "message": "An oaap-test gesendet",
               "finished": "x", "command": "c-20261220-abcd"}, fh)
r = c.get(f"/api/v1/tenant/jobs/{rid}", headers=KEY)
ok("Auftrag: fertig, mit der Nummer des Kommandos",
   r.status_code == 200 and r.json.get("command") == "c-20261220-abcd", r.get_data(as_text=True))

print("\n=== C: die MCP-Tür ===")


def rpc(method, params=None, headers=KEY, mid=1):
    body = {"jsonrpc": "2.0", "id": mid, "method": method, **({"params": params} if params else {})}
    return c.post(f.MCP_PATH, data=json.dumps(body), content_type="application/json",
                  headers=headers)


r = rpc("initialize", {"protocolVersion": "2025-06-18"})
ok("initialize: Version, Name, Anleitung", r.json["result"]["protocolVersion"] == "2025-06-18"
   and r.json["result"]["serverInfo"]["name"] == f.SERVER
   and "fleet_service_list" in r.json["result"]["instructions"], r.json)
tools = {t["name"]: t for t in rpc("tools/list").json["result"]["tools"]}
ok("zwei Werkzeuge: Liste liest, Senden schreibt",
   tools["fleet_service_list"]["annotations"]["readOnlyHint"] is True
   and tools["fleet_service_send"]["annotations"]["readOnlyHint"] is False, tools)
ok("Senden: keine Felder außer node, tenant, verb, instance",
   set(tools["fleet_service_send"]["inputSchema"]["properties"]) == {"node", "tenant", "verb",
                                                                     "instance"}
   and tools["fleet_service_send"]["inputSchema"]["additionalProperties"] is False)
r = rpc("tools/call", {"name": "fleet_service_list"})
res = r.json["result"]
ok("Liste: eigene Zeilen, keine Mandanten-ID", not res["isError"]
   and [x["id"] for x in json.loads(res["content"][0]["text"])["commands"]] == ["c-a"]
   and "t-k" not in res["content"][0]["text"], res)
n0 = len(QUEUED)
HOST["answer"] = {"ok": True, "message": "An oaap-test gesendet, Nummer c-9",
                  "command": "c-9"}
r = rpc("tools/call", {"name": "fleet_service_send", "arguments": GOOD})
res = r.json["result"]
ok("Senden: Satz und Nummer des Wirts", not res["isError"]
   and json.loads(res["content"][0]["text"])["command"] == "c-9" and len(QUEUED) == n0 + 1, res)
ok("Senden: derselbe Auftrag wie die REST-Tür",
   QUEUED[-1][1]["op"] == "service" and QUEUED[-1][1]["args"] == GOOD, QUEUED[-1])
HOST["answer"] = {"ok": False, "message": "Dieser Mandant ist mit diesem Knoten nicht verknüpft."}
res = rpc("tools/call", {"name": "fleet_service_send", "arguments": GOOD}).json["result"]
ok("Wirt lehnt ab: isError mit seinem Satz", res["isError"]
   and "nicht verknüpft" in res["content"][0]["text"], res)
HOST["answer"] = None
n0 = len(QUEUED)
res = rpc("tools/call", {"name": "fleet_service_send",
                         "arguments": dict(GOOD, verb="instance.standby")}).json["result"]
ok("nicht freigegeben: Satz, nichts im Spool", res["isError"]
   and "nicht freigegeben" in res["content"][0]["text"] and len(QUEUED) == n0, res)
f.SEND_WAIT = 0
res = rpc("tools/call", {"name": "fleet_service_send", "arguments": GOOD}).json["result"]
ok("Wirt noch still: übergeben, kein Fehler", not res["isError"]
   and "Übergeben" in res["content"][0]["text"], res)
ok("unbekanntes Werkzeug: -32602",
   rpc("tools/call", {"name": "shell"}).json["error"]["code"] == -32602)
ok("unbekannte Methode: -32601", rpc("sampling/x").json["error"]["code"] == -32601)
r = c.post(f.MCP_PATH, data=json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
           content_type="application/json", headers=KEY)
ok("Benachrichtigung: 202 ohne Körper", r.status_code == 202 and not r.data)
r = c.post(f.MCP_PATH, data="{}", content_type="text/plain", headers=KEY)
ok("kein JSON-Inhaltstyp: 415", r.status_code == 415)
r = rpc("tools/list", headers={})
ok("Sitzung ohne X-OAAP-API: 403", r.status_code == 403)
ok("GET: 405", c.get(f.MCP_PATH, headers=KEY).status_code == 405)

print("\n=== D: der Wirt ===")
import appctl as a                                             # noqa: E402

a.fleet_command_links = lambda t: [{"node": NODE, "tenant": "vuebung"}] if t == "t-k" else []
a.fleet_command_send = lambda node, verb, ttl, **k: ({"id": "c-77"}, "h")
a.fleet_command_view_write = lambda *x, **k: None
out = {}
okk, msg = a.fleet_command_job({"op": "service", "args": dict(GOOD)}, "tenant_admin", "anna",
                               "t-k", out=out)
ok("Wirt: Nummer des Kommandos im Ergebnis", okk and out.get("command") == "c-77", (okk, msg, out))
out = {}
okk, msg = a.fleet_command_job({"op": "service", "args": dict(GOOD)}, "tenant_admin", "bert",
                               "t-x", out=out)
ok("Wirt: ohne Verknüpfung keine Nummer", not okk and "command" not in out, (okk, msg, out))
src = io.open(os.path.join(HERE, "..", "platform", "appctl.py"), encoding="utf-8").read()
ok("Wirt schreibt die Nummer in result.json", '"command": _out["command"]' in src)
dock = io.open(os.path.join(HERE, "..", "platform", "services", "portal", "Dockerfile"),
               encoding="utf-8").read()
ok("das Modul kommt ins Abbild des Portals", "portal/fleet_api.py" in dock)
app_src = io.open(os.path.join(HERE, "..", "platform", "services", "portal", "app.py"),
                  encoding="utf-8").read()
ok("die Karte liest dieselbe Funktion", "return fleet_api.service_view(cv, mine)" in app_src
   and "fleet_api.init(app, management_api.gate" in app_src)

print(f"\n{'OK' if not fails else 'FEHLER'}: {fails} Fehler")
sys.exit(1 if fails else 0)

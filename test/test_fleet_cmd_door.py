#!/usr/bin/env python3
"""Kommandos der Zentrale (CS 1234): die Besitzer-Kommandos als Quelle des MCP-Gateways.

Der Chat findet fleet_service_list / fleet_service_send mit der Anmeldung
der Person, ohne Schlüssel.

A  appctl: ein Gateway nennt die Quelle `fleet-service` nur, wenn sein
   Mandant auf dieser Zentrale mit einem Knoten verknüpft ist; die Tür
   fragt identity mit tenant_admin, dem Mandanten und dem Scope des
   Gateways, geht zu portal:8000/fleet-service/mcp und SETZT
   X-OAAP-Fleet-Tenant; Verknüpfen und Lösen schreiben die Sites neu;
   eine Instanz gleichen Namens behält ihn; Generalprobe: nichts.
B  fleet_api.door_refusal (rein): nur eine Person, nur tenant_admin, nur
   des Mandanten der Tür; der Katalog bleibt offen, ein Aufruf bekommt
   den Satz.
C  Portal: /fleet-service/mcp nur mit der Kopfzeile der Tür und nur JSON;
   der Besitzer listet und sendet (Auftrag mit seinem Mandanten im
   Spool), alle anderen bekommen Katalog und Satz, nie einen Auftrag.

Braucht Flask für C; kein Docker, kein Knoten.
Aufruf: python3 test/test_fleet_cmd_door.py
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = tempfile.mkdtemp(prefix="oaap-cmddoor-test-")
os.environ["OAAP_DATA_DIR"] = os.path.join(DATA, "appctl")
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services", "portal"))
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services"))
sys.path.insert(0, os.path.join(HERE, "..", "platform"))

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:700]}")


# ------------------------------------------------------------------ A. appctl
print("=== A: die Quelle fleet-service auf der Site des Gateways ===")
import appctl as a                                             # noqa: E402
import fleet_api as f                                          # noqa: E402

RELOADS = []
a.reload_gateway = lambda: RELOADS.append(1)
os.makedirs(a.CADDY_APPS_DIR, exist_ok=True)


def record(name, tenant, app_id="crm", port=8101, mcp="", sources=False):
    c = f"oaap-app-{name}"
    return {"app_id": app_id, "app_name": app_id, "version": "1.0.0",
            "channel": "production", "port": port, "container": c, "svc_port": 8000,
            "image": f"oaap-app/{app_id}:1.0.0", "tenant": tenant,
            "id": name.replace("-", "")[:12].ljust(12, "x"), "name": name,
            "services": [{"service": "", "container": c, "image": "", "build": "", "port": 8000}],
            "routes": [{"path": "/", "roles": ["user", "admin"]}], "visibility": {},
            "mcp": {"path": mcp} if mcp else {}, "mcp_sources": sources}


def site(name):
    with open(os.path.join(a.CADDY_APPS_DIR, f"{name}.caddy"), encoding="utf-8") as fh:
        return fh.read()


def block(body, opener):
    lines = body.splitlines()
    for i, ln in enumerate(lines):
        if ln.strip() == opener:
            out, depth = [], 0
            for x in lines[i + 1:]:
                if x == "\t}" and depth == 0:
                    return out
                s = x.strip()
                depth += s.endswith("{") - (s == "}")
                out.append(s)
    return None


def write_all():
    for n, rec in a.load_registry()["instances"].items():
        a.write_app_caddy(n, rec)


def names():
    return [s["name"] for s in a.mcp_sources_of(a.load_registry()["instances"], "gw")]


tid = a.ensure_default_tenant()
reg = a.load_registry()
reg["instances"]["gw"] = record("gw", tid, "mcp-gateway", 8120, sources=True)
reg["instances"]["help"] = record("help", tid, "help", 8121, mcp="/mcp")
a.save_registry(reg)
a.save_profiles([])
write_all()
ok("ohne Verknüpfung: keine Quelle fleet-service", "fleet-service" not in names(), names())
ok("… und keine Tür auf der Site", "/platform/mcp/to/fleet-service" not in site("gw"))

LINKS = []
a.fleet_command_links = lambda for_tid=None: [x for x in LINKS
                                              if for_tid is None or x["for"] == for_tid]
LINKS.append({"for": "t-anders", "node": "oaap-test", "tenant": "x"})
ok("Verknüpfung eines anderen Mandanten: keine Quelle", "fleet-service" not in names(), names())
LINKS.append({"for": tid, "node": "oaap-test", "tenant": "vuebung"})
srcs = a.mcp_sources_of(a.load_registry()["instances"], "gw")
fs = next((s for s in srcs if s["name"] == "fleet-service"), {})
door_url = f"http://{a.GATEWAY_CONTAINER}:8120/platform/mcp/to/fleet-service"
ok("mit Verknüpfung: die Liste nennt fleet-service, zuletzt", names()[-1] == "fleet-service",
   names())
ok("… als Plattform-Quelle oaap.core.fleet-service mit dem Pfad des Portals",
   fs.get("app") == "oaap.core.fleet-service" and fs.get("channel") == "platform"
   and fs.get("path") == f.DOOR_PATH and fs.get("version") == f.VERSION, fs)
ok("… Tür und Adresse sind die Tür auf der Site des Gateways (kein Agentenschlüssel)",
   fs.get("door") == door_url and fs.get("address") == door_url, fs)
ok("… die Erkundungs-Tür steht daneben",
   fs.get("discover") == f"http://{a.GATEWAY_CONTAINER}:8120/platform/mcp/discover/fleet-service",
   fs)
ok("der Digest ändert sich mit der Verknüpfung (die Site gilt als veraltet)",
   "gw" in a._cases_sites_behind(), a._cases_sites_behind())
write_all()
body = site("gw")
for opener, kind in (("handle /platform/mcp/to/fleet-service {", "act"),
                     ("handle /platform/mcp/discover/fleet-service {", "discover")):
    d = block(body, opener)
    ok(f"die Site trägt {opener}", d is not None, body[-2500:])
    d = d or []
    fa = next((x for x in d if x.startswith("uri /verify")), "")
    want = "roles=tenant_admin&" if kind == "act" else "roles=tenant_admin,user&"
    ok(f"… fragt identity mit {want[6:-1]}, dem Mandanten und ?{kind}= des Gateways"
       " (die Erkundung trägt die Maschine mit nur `user`, CS 1235)",
       want in fa and f"tenant={tid}" in fa
       and "instance=fleet-service" in fa and f"{kind}=oaap.mcp.sources:gw" in fa, fa)
    ok("… geht zum Portal auf /fleet-service/mcp",
       "rewrite * /fleet-service/mcp" in d and "reverse_proxy portal.oaap_default:8000 {" in d, d)
    sets = [x for x in d if x.startswith("request_header X-OAAP-Fleet-Tenant")]
    ok("… SETZT X-OAAP-Fleet-Tenant auf den Mandanten des Gateways, nach forward_auth",
       sets == [f"request_header X-OAAP-Fleet-Tenant {tid}"]
       and d.index(sets[0]) > next(i for i, x in enumerate(d) if x.startswith("forward_auth")),
       d)
    ok("… und reicht Schlüssel und Act-Token nicht weiter",
       "request_header -Authorization" in d and "request_header -X-OAAP-Act-Token" in d, d)
ok("die Tür einer App-Quelle setzt keine Fleet-Kopfzeile",
   not any("Fleet-Tenant" in x for x in block(body, "handle /platform/mcp/to/help {") or []))
ok("die Site mit der Tür gilt danach nicht als veraltet", "gw" not in a._cases_sites_behind())
ok("die Konstanten von appctl und Portal stimmen überein",
   a.FLEET_MCP_PATH == f.DOOR_PATH and a.FLEET_TENANT_HEADER == f.TENANT_HEADER
   and a.FLEET_MCP_VERSION == f.VERSION)

reg = a.load_registry()
reg["instances"]["fleet-service"] = record("fleet-service", tid, "eigen", 8122, mcp="/rpc")
a.save_registry(reg)
fss = [s for s in a.mcp_sources_of(a.load_registry()["instances"], "gw")
       if s["name"] == "fleet-service"]
ok("eine Instanz fleet-service mit Tür behält den Namen: eine Quelle, die App",
   len(fss) == 1 and fss[0]["app"] == "eigen", fss)
reg = a.load_registry()
del reg["instances"]["fleet-service"]
reg["instances"]["gw"]["rehearsal"] = {"of": "gw-prod", "since": "2026-11-21T00:00:00Z"}
a.save_registry(reg)
ok("Generalprobe: keine Quellen, also auch keine Kommandos", names() == [])
reg = a.load_registry()
reg["instances"]["gw"].pop("rehearsal")
a.save_registry(reg)
gw = dict(reg["instances"]["gw"], port=None)
ok("ohne eigenen Port: keine Quelle", a.fleet_mcp_source(gw, []) is None)

# linking and unlinking rewrite the sites
LINKS.clear()
write_all()
RELOADS.clear()
a._fleet_links_resite()
ok("ohne Änderung: kein Neuladen", not RELOADS)
LINKS.append({"for": tid, "node": "oaap-test", "tenant": "vuebung"})
a._fleet_links_resite()
ok("nach dem Verknüpfen: Site neu geschrieben und Gateway neu geladen",
   RELOADS and "/platform/mcp/to/fleet-service" in site("gw"))
LINKS.clear()
RELOADS.clear()
a._fleet_links_resite()
ok("nach dem Lösen: die Tür ist weg", RELOADS and "/platform/mcp/to/fleet-service" not in site("gw"))
src = open(os.path.join(HERE, "..", "platform", "appctl.py"), encoding="utf-8").read()
for fn in ("def fleet_command_link(", "def fleet_command_forget(", "def fleet_command_prune("):
    body_fn = src[src.index(fn):]
    body_fn = body_fn[:body_fn.index("\ndef ", 10)]
    ok(f"{fn[4:-1]} schreibt die Sites neu", "_fleet_links_resite()" in body_fn)

# ------------------------------------------------------------------ B. die Regel
print("\n=== B: door_refusal ===")
T = {"t-k": {}, "t-x": {}}
ok("Besitzer des Mandanten der Tür: frei", f.door_refusal("anna", "tenant_admin", "t-k", "t-k", T) == "")
for label, args, word in (
        ("Maschine der Erkundungs-Tür", ("instance:gw", "tenant_admin", "t-k", "t-k"), "Katalog"),
        ("Gerät", ("device:x", "tenant_admin", "t-k", "t-k"), "Katalog"),
        ("ohne Person", ("", "tenant_admin", "t-k", "t-k"), "Katalog"),
        ("Benutzer", ("bert", "", "t-k", "t-k"), "tenant_admin"),
        ("server_admin", ("root", "server_admin", "t-k", "t-k"), "Flotte"),
        ("Besitzer eines anderen Mandanten", ("anna", "tenant_admin", "t-x", "t-k"), "gehört nicht"),
        ("Tür ohne Mandant", ("anna", "tenant_admin", "t-k", ""), "keinen Mandanten"),
        ("Tür mit fremdem Mandanten", ("anna", "tenant_admin", "t-z", "t-z"), "keinen Mandanten")):
    ok(f"abgelehnt: {label}", word in f.door_refusal(*args, T), f.door_refusal(*args, T))


def rpc(method, params=None, i=1):
    msg = {"jsonrpc": "2.0", "method": method, "id": i}
    if params is not None:
        msg["params"] = params
    return msg


SENT = []
ctx = {"svc": lambda: None, "send": lambda x: SENT.append(x) or (True, "ok", "c-1"),
       "refuse": "nein"}
ok("mit refuse: Katalog bleibt offen",
   [t["name"] for t in f.mcp_answer(rpc("tools/list"), ctx)["result"]["tools"]]
   == ["fleet_service_list", "fleet_service_send"])
r = f.mcp_answer(rpc("tools/call", {"name": "fleet_service_send",
                                    "arguments": {"node": "n", "tenant": "t",
                                                  "verb": "backup.tenant"}}), ctx)
ok("mit refuse: Senden bekommt den Satz, nichts gesendet",
   r["result"]["isError"] and r["result"]["content"][0]["text"] == "nein" and not SENT, r)
r = f.mcp_answer(rpc("tools/call", {"name": "fleet_service_list"}), ctx)
ok("mit refuse: auch die Liste bekommt den Satz", r["result"]["isError"]
   and r["result"]["content"][0]["text"] == "nein", r)

# ------------------------------------------------------------------ C. Portal
print("\n=== C: /fleet-service/mcp im Portal ===")
try:
    from flask import Flask
except ImportError:
    print("SKIP  flask fehlt")
    print(f"\n{'OK' if not fails else 'FEHLER'}: {fails} Fehler")
    sys.exit(1 if fails else 0)
import management_api as m                                     # noqa: E402

NODE = "oaap-test"
VIEW = {"hub": {
    "nodes": [{"name": NODE, "accepts": ["backup.tenant", "instance.restart"],
               "tenants": {"vuebung": ["instance.restart", "backup.tenant"]},
               "instances": {"vuebung": ["vuebung-wiki"]}}],
    "links": [{"for": "t-k", "node": NODE, "tenant": "vuebung"}],
    "rows": [{"for": "t-k", "id": "c-a", "node": NODE, "verb": "instance.restart",
              "state": "wartet"}]}}
SPOOL = tempfile.mkdtemp(prefix="oaap-cmddoor-spool-")
for d in ("queue", "claims", "results", "jobs"):
    os.makedirs(os.path.join(SPOOL, d))
m.SPOOL_DIR = SPOOL
WHO = {"name": "anna", "roles": {"tenant_admin"}, "tenant": "t-k"}
QUEUED = []


def fake_queue(rid, name, payload, wait):
    QUEUED.append((rid, dict(payload)))
    with open(os.path.join(SPOOL, "jobs", rid, "result.json"), "w") as fh:
        json.dump({"ok": True, "message": "gesendet", "command": "c-9"}, fh)


def scope():
    r = WHO["roles"]
    return ("server_admin" if "server_admin" in r else
            "tenant_admin" if "tenant_admin" in r else "", WHO["tenant"])


app = Flask(__name__)
m.init(app, lambda: WHO["name"], lambda: set(WHO["roles"]), scope, lambda host: None, fake_queue)
f.init(app, m.gate, m.enqueue, lambda: VIEW, m.read_json, SPOOL, scope=scope,
       tenants=lambda: T)
c = app.test_client()


def door(body, tenant="t-k", user=None, **kw):
    h = {f.TENANT_HEADER: tenant, "X-OAAP-User": WHO["name"] if user is None else user}
    if tenant is None:
        h.pop(f.TENANT_HEADER)
    return c.post(f.DOOR_PATH, json=body, headers=h, **kw)


def text(r):
    return r.json["result"]["content"][0]["text"]


ok("ohne Kopfzeile der Tür: 403", door(rpc("tools/list"), tenant=None).status_code == 403)
ok("mit unbekanntem Mandanten: 403", door(rpc("tools/list"), tenant="t-z").status_code == 403)
r = c.post(f.DOOR_PATH, data="x", headers={f.TENANT_HEADER: "t-k", "X-OAAP-User": "anna",
                                           "Content-Type": "text/plain"})
ok("kein JSON: 415", r.status_code == 415)
ok("GET: 405", c.get(f.DOOR_PATH).status_code == 405)
r = door(rpc("initialize", {"protocolVersion": "2025-06-18"}))
ok("initialize: Server oaap-fleet-service", r.status_code == 200
   and r.json["result"]["serverInfo"]["name"] == f.SERVER, r.get_data(as_text=True))
r = door(rpc("tools/call", {"name": "fleet_service_list"}))
ok("Besitzer, ohne Schlüssel und ohne X-OAAP-API: Liste mit Codes, ohne Mandanten-ID",
   r.status_code == 200 and not r.json["result"]["isError"]
   and json.loads(text(r))["commands"][0]["state"] == "waiting" and "t-k" not in text(r),
   r.get_data(as_text=True))
GOOD = {"node": NODE, "tenant": "vuebung", "verb": "instance.restart", "instance": "vuebung-wiki"}
r = door(rpc("tools/call", {"name": "fleet_service_send", "arguments": GOOD}))
rid, payload = QUEUED[-1] if QUEUED else ("", {})
meta = m.read_json(os.path.join(SPOOL, "jobs", rid, "meta.json")) if rid else {}
ok("Besitzer sendet: Antwort des Wirts mit der Nummer",
   not r.json["result"]["isError"] and json.loads(text(r))["command"] == "c-9",
   r.get_data(as_text=True))
ok("… Auftrag op service mit seinem Mandanten, seinem Namen, Rolle tenant_admin",
   payload.get("op") == "service" and payload.get("args") == GOOD and meta.get("tenant") == "t-k"
   and meta.get("by") == "anna" and meta.get("role") == "tenant_admin", (payload, meta))
n0 = len(QUEUED)
for label, who, tenant, user, word in (
        ("Maschine der Erkundungs-Tür", {"roles": {"tenant_admin"}, "tenant": "t-k"}, "t-k",
         "instance:gw", "Katalog"),
        ("Benutzer des Mandanten", {"roles": {"user"}, "tenant": "t-k"}, "t-k", "bert",
         "tenant_admin"),
        ("server_admin", {"roles": {"server_admin", "tenant_admin"}, "tenant": "t-k"}, "t-k",
         "root", "Flotte"),
        ("Besitzer eines anderen Mandanten an dieser Tür", {"roles": {"tenant_admin"},
                                                            "tenant": "t-x"}, "t-k", "xaver",
         "gehört nicht")):
    WHO.update(who)
    tl = door(rpc("tools/list"), tenant=tenant, user=user)
    r = door(rpc("tools/call", {"name": "fleet_service_send", "arguments": GOOD}),
             tenant=tenant, user=user)
    ok(f"{label}: Katalog ja, Senden nein ({word})",
       tl.status_code == 200 and len(tl.json["result"]["tools"]) == 2
       and r.json["result"]["isError"] and word in text(r) and len(QUEUED) == n0,
       r.get_data(as_text=True))
WHO.update({"name": "anna", "roles": {"tenant_admin"}, "tenant": "t-k"})
src = open(os.path.join(HERE, "..", "platform", "services", "portal", "app.py"),
           encoding="utf-8").read()
ok("das Portal reicht Rolle und Mandantenliste an fleet_api",
   "scope=caller_scope, tenants=load_tenants" in src)

print(f"\n{'OK' if not fails else 'FEHLER'}: {fails} Fehler")
sys.exit(1 if fails else 0)

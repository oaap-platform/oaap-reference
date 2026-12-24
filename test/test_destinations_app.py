#!/usr/bin/env python3
"""Zielart `app` -- eine andere App des Mandanten ohne Person rufen
(oaap.net.destinations 0.17, RFC-0146 §15, Befund F1 aus RFC-0152 Stufe 5).

Festgehalten werden die Regeln:

  * `app:<instanz>` zeigt nur auf eine Instanz DES EIGENEN Mandanten, deren
    Dienst `calls: /<pfad>` traegt (Manifest 0.31); eine fremde Instanz ist
    eine, die es nicht gibt; nur http; kein Schluessel;
  * das Manifest nimmt `calls` nur als Pfad, nie `/`, nie `..`;
  * das Gateway entfernt jede Identitaet, setzt die Herkunft selbst
    (X-OAAP-Source-*) und reicht nur unter den erklaerten Pfad weiter;
    ein Pfad mit `..` wird abgelehnt;
  * eine fehlende, schlafende oder rufbare-lose Instanz bekommt 502 mit Satz;
  * eine geschlossene Instanz ruft keine App (RFC-0068), und erlauben laesst
    sich das nicht;
  * die Verbraucher-App sieht dieselbe Adresse wie bei `direct`.

Docker ist durch Attrappen ersetzt.
Aufruf: python3 test/test_destinations_app.py
"""
import contextlib
import io
import ipaddress
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = tempfile.mkdtemp(prefix="oaap-apptarget-test-")
os.environ["OAAP_DATA_DIR"] = DATA
sys.path.insert(0, os.path.join(HERE, "..", "platform"))

import appctl as m                                            # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:900]}")


NETS = {}


def fake_subnets(net=None):
    if net is None:
        return [ipaddress.ip_network(s) for v in NETS.values() for s in v]
    return [ipaddress.ip_network(s) for s in NETS.get(net, [])]


m.docker_subnets = fake_subnets
m.run = lambda cmd, *a, **kw: types.SimpleNamespace(stdout="", stderr="", returncode=0)
m.reload_gateway = lambda: None
m.recreate_instance_containers = lambda *a, **kw: None
m.container_env = lambda c: None
os.makedirs(m.CADDY_APPS_DIR, exist_ok=True)
os.makedirs(m.APPS_DIR, exist_ok=True)
DEFAULT = m.ensure_default_tenant()
OTHER, _ = m.tenant_create("meier")


def refused(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except m.DestinationRefused as e:
        return str(e)
    except m.EgressRefused as e:
        return str(e)
    return ""


def site():
    m.write_destinations_caddy()
    with open(os.path.join(m.CADDY_APPS_DIR, m.DEST_SITE), encoding="utf-8") as f:
        return f.read()


def block(text, need="dienst"):
    start = text.find(f"path /destinations/{need} ")
    if start < 0:
        return ""
    h = text.find("\thandle @", start)
    end = text.find("\n\t}\n", h)
    return text[h:end]


def put(key, rec):
    reg = m.load_registry()
    reg["instances"][key] = rec
    m.save_registry(reg)


def svc(container, port, **kw):
    return dict({"service": "", "container": container, "image": "x/y:1", "port": port}, **kw)


# ------------------------------------------------------------------ Manifest
print("")
print("Manifest 0.31 -- calls nur als Pfad")
BASE = {"oaap_manifest": "0.31", "health": {"path": "/"},
        "app": {"id": "node-red", "name": "NR", "version": "1.0.0",
                                         "type": "wrapped", "description": "x"},
        "routes": [{"path": "/", "roles": ["user"]}]}


def all_errs(mf):
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            m.validate_manifest(mf)
    except SystemExit:
        pass
    return [ln.strip() for ln in out.getvalue().splitlines() if ln.strip().startswith("- ")]


def errs(calls):
    return [e for e in all_errs(dict(BASE, services={"nr": {"build": "nr", "port": 1880,
                                                             "calls": calls}})) if "calls" in e]


ok("calls: /dienst ist gut", errs("/dienst") == [], errs("/dienst"))
GOOD = dict(BASE, services={"nr": {"build": "nr", "port": 1880, "calls": "/dienst"}})
ok("... und das ganze Manifest ist gültig", all_errs(GOOD) == [], all_errs(GOOD))
ok("calls: /a/b ist gut", errs("/a/b") == [])
for bad in ("/", "", "dienst", "/a/../b", "/a b", True, ["/x"], "/a/"):
    ok(f"calls: {bad!r} wird abgelehnt", errs(bad) != [], errs(bad))
ok("die Plattform kennt Manifest 0.31", m.MANIFEST_MINOR >= 31)

# ------------------------------------------------------------------ Instanzen
put("flows", {"tenant": DEFAULT, "name": "flows", "app_id": "node-red",
              "container": "oaap-app-flows", "image": "x/nr:1", "svc_port": 1880,
              "services": [svc("oaap-app-flows", 1880, calls="/dienst")]})
put("plain", {"tenant": DEFAULT, "name": "plain", "app_id": "other",
              "container": "oaap-app-plain", "image": "x/p:1", "svc_port": 80,
              "services": [svc("oaap-app-plain", 80)]})
put("meier-flows", {"tenant": OTHER, "name": "flows", "app_id": "node-red",
                    "container": "oaap-app-meier-flows", "image": "x/nr:1", "svc_port": 1880,
                    "services": [svc("oaap-app-meier-flows", 1880, calls="/dienst")]})
put("vg", {"tenant": DEFAULT, "name": "vg", "app_id": "vorgaenge",
           "container": "oaap-app-vg", "image": "x/vg:1", "svc_port": 8080})
NETS[m.app_network("vg")] = ["172.31.0.0/16"]

# ------------------------------------------------------------------ anlegen
print("")
print("Anlegen -- nur eine rufbare App des eigenen Mandanten, nur http, ohne Schlüssel")
ok("app: auf eine Instanz ohne calls wird abgelehnt",
   "takes calls" in refused(m.destination_add, DEFAULT, "x1", "http", "app:plain"))
ok("app: auf eine Instanz, die es nicht gibt, wird abgelehnt",
   "no instance 'nope'" in refused(m.destination_add, DEFAULT, "x2", "http", "app:nope"))
msg = refused(m.destination_add, OTHER, "x3", "http", "app:plain")
ok("eine Instanz eines ANDEREN Mandanten ist eine, die es nicht gibt",
   "no instance 'plain'" in msg, msg)
ok("tcp wird abgelehnt", "http only" in refused(m.destination_add, DEFAULT, "x4", "tcp", "app:flows"))
ok("ein kaputtes Ziel wird abgelehnt",
   "app:<instance>" in refused(m.destination_add, DEFAULT, "x5", "http", "app:Flows/x"))
ok("ein Schlüssel wird abgelehnt",
   "no credential" in refused(m.destination_add, DEFAULT, "x6", "http", "app:flows",
                              auth_type="bearer", secret="geheim-geheim-123"))
ok("ein Containername als direct-Ziel bleibt verboten",
   refused(m.destination_add, DEFAULT, "x7", "http", "http://oaap-app-flows:1880") != ""
   and refused(m.destination_add, DEFAULT, "x7", "http", "http://oaap-app-flows.oaap-inst-flows:1880") != "")
d = m.destination_add(DEFAULT, "flows", "http", "app:flows")
ok("app: auf die eigene rufbare Instanz wird angelegt", d["target"] == {"app": "flows"}, d)
ok("ohne Geheimnis", d["secret"] is False and d["auth"] == {"type": "none"}, d)
ok("die Anzeige sagt 'app'", m.dest_target_text(d) == "app flows")

# ------------------------------------------------------------------ Gateway
print("")
print("Das Gateway -- ohne Person, mit Herkunft, nur unter /dienst")
reg = m.load_registry()
m.destination_bind(reg, "vg", "flows", need="dienst")
text = site()
b = block(text)
ok("der Aufruf geht an den Container dieses Mandanten",
   "reverse_proxy http://oaap-app-flows.oaap-inst-flows:1880" in b and "meier" not in b, b)
ok("... unter den erklärten Pfad, nach dem eigenen Präfix",
   "uri strip_prefix /destinations/dienst" in b and "rewrite * /dienst{uri}" in b
   and b.index("strip_prefix") < b.index("rewrite * /dienst"), b)
ok("... ein Pfad mit .. wird vorher mit 400 abgelehnt",
   "path_regexp (^|/)\\.\\.(/|$)" in b and " 400" in b
   and b.index("path_regexp") < b.index("rewrite * /dienst"), b)
ok("... ohne jede Identitäts-Kopfzeile",
   all(f"request_header -{h}" in b for h in m.IDENTITY_HEADERS), b)
ok("... die Herkunft des Aufrufers entfernt und vom Gateway selbst gesetzt",
   all(f"request_header -{h}" in b for h in m.SOURCE_HEADERS)
   and 'header_up X-OAAP-Source-Instance "vg"' in b
   and 'header_up X-OAAP-Source-App "vorgaenge"' in b
   and f'header_up X-OAAP-Source-Tenant "{DEFAULT}"' in b, b)
ok("... und ohne die Schlüssel des Aufrufers",
   "header_up -Authorization" in b and "header_up -Cookie" in b
   and "header_up Authorization" not in b, b)
ok("... nur für das Netz des gebundenen Aufrufers", "remote_ip 172.31.0.0/16" in text)
env = m.load_env("vg")
ok("die Verbraucher-App sieht dieselbe Art Adresse wie bei direct",
   env.get("OAAP_DESTINATION_DIENST_URL")
   == f"http://{m.GATEWAY_CONTAINER}:{m.DEST_PORT}/destinations/dienst/", env)

# ------------------------------------------------------------------ Zustand
print("")
print("Der Zustand der gerufenen App wird bei jedem Schreiben gefragt")
reg = m.load_registry()
reg["instances"]["flows"]["state"] = "standby"
m.save_registry(reg)
b = block(site())
ok("schlafend: 502 mit Satz", "asleep" in b and " 502" in b and "reverse_proxy" not in b, b)
reg = m.load_registry()
reg["instances"]["flows"].pop("state")
reg["instances"]["flows"]["services"][0]["calls"] = "/"
m.save_registry(reg)
b = block(site())
ok("handbearbeitet (calls: /): nimmt keine Aufrufe, 502", "takes no calls" in b and "reverse_proxy" not in b, b)
reg = m.load_registry()
reg["instances"]["flows"]["services"][0]["calls"] = "/dienst"
reg["instances"]["flows"]["rehearsal"] = {"of": "x"}
m.save_registry(reg)
b = block(site())
ok("Generalprobe: 502 mit Satz", "rehearsal" in b and "reverse_proxy" not in b, b)
reg = m.load_registry()
reg["instances"]["flows"].pop("rehearsal")
m.save_registry(reg)
ok("wieder da: die Weiterleitung ist zurück", "reverse_proxy http://oaap-app-flows.oaap-inst-flows:1880" in block(site()))
reg = m.load_registry()
gone = reg["instances"].pop("flows")
m.save_registry(reg)
b = block(site())
ok("fehlende Instanz: 502 mit Satz, nie der gleichnamige fremde Container",
   "does not exist" in b and "reverse_proxy" not in b and "meier" not in b, b)
put("flows", gone)

# ------------------------------------------------------------------ geschlossen
print("")
print("Eine geschlossene Instanz ruft keine andere App")
inst = dict(m.load_registry()["instances"]["vg"])
_closed = m.instance_egress_closed
m.instance_egress_closed = lambda i: True        # der Mandant ist geschlossen
why = m.egress_destination_refusal(inst, "flows", m.load_destinations()[DEFAULT]["flows"])
m.instance_egress_closed = _closed
ok("die Regel nennt den Grund", "another app" in why, why)
ok("erlauben lässt es sich nicht",
   "cannot be allowed" in refused(m.egress_allow_destination, DEFAULT, "flows", "weil"))

print("")
print("FAIL" if fails else "OK", f"-- {fails} Fehler" if fails else "")
sys.exit(1 if fails else 0)

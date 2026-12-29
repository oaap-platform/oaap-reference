#!/usr/bin/env python3
"""Suchrunde 27 (CS 1390, 0.1.586): eine neue App unter dem Namen einer entfernten.

Echte Installation und echtes Entfernen (ohne Docker) gegen den echten Identity-Code:
  A  Daten und Einstellungen gehen nur an dieselbe App zurück; eine andere wird
     abgelehnt, auch bei Ankündigung, Hochladen und Generalprobe.
  B  Eingeladene Personen folgen der Instanz, nicht ihrem Namen.
  C  Die Kennung der Instanz geht nur durch die Tür der Vorgänge, und niemand
     schickt sie selbst; `from_operator` steht nur bei Paketen des Betreibers.

Aufruf: bash test/runner/run.sh test_round27.py
"""
import argparse
import contextlib
import importlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLATFORM = os.path.join(HERE, "..", "platform")
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-r27-")
fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}" + ("" if cond else f"\n      {str(detail)[:700]}"))


try:
    import flask  # noqa: F401
except ImportError as e:
    print(f"SKIP  {e}")
    sys.exit(2)
d = tempfile.mkdtemp(prefix="oaap-r27-id-")
os.environ.update(SESSION_SECRET="s", SETUP_TOKEN="t", INTERNAL_API_KEY="k", OAAP_IDENTITY_DATA_DIR=d)
sys.path.insert(0, PLATFORM)
sys.path.insert(0, os.path.join(PLATFORM, "services"))
sys.path.insert(0, os.path.join(PLATFORM, "services", "identity"))
ident = importlib.import_module("app")
sys.path.pop(0)
sys.modules.pop("app", None)
for attr, f in (("USERS_FILE", "users.json"), ("KEYS_FILE", "api-keys.json"),
                ("COUPLINGS_FILE", "couplings.json"), ("AUDIT_LOG", "audit.jsonl")):
    setattr(ident, attr, os.path.join(d, f))
import appctl as m  # noqa: E402


def identity_exec(script, env=None):
    old = dict(os.environ)
    os.environ.update(env or {})
    sys.modules["app"] = ident
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            exec(compile(script, "<identity>", "exec"), {"__name__": "i"})
    finally:
        os.environ.clear()
        os.environ.update(old)
        sys.modules.pop("app", None)
    return out.getvalue()


m._identity_exec = identity_exec
m.run = lambda cmd, *a, **kw: types.SimpleNamespace(stdout="", stderr="", returncode=0)
m.reload_gateway = lambda: None
m.image_uid = lambda img: None
m.recreate_instance_containers = lambda name, *a, **kw: None
m.container_env = lambda container: None
m.audit_tenant = lambda *a, **k: None
m.instance_terminals_retire = lambda *a, **k: None
m.instance_keys_retire = lambda n: {"revoked": [], "deleted": False, "authz": False}
REAL_RUN = m.subprocess.run
m.subprocess.run = lambda cmd, *a, **k: types.SimpleNamespace(stdout="", stderr="", returncode=0) \
    if cmd and cmd[0] == "docker" else REAL_RUN(cmd, *a, **k)
os.makedirs(m.CADDY_APPS_DIR, exist_ok=True)
os.makedirs(m.APPS_DIR, exist_ok=True)
T = m.ensure_default_tenant()


def manifest(app_id, title="Kasse"):
    return "\n".join(['oaap_manifest: "0.1"', "app:", f"  id: {app_id}", f"  name: {title}", "  version: 0.1.0",
                      "  type: native", "services:", "  web:", "    build: .", "    port: 80", "routes:",
                      "  - path: /", "    roles: [user]", "health:", "  path: /healthz", ""])


def install(app_id, name="kasse", title="Kasse"):
    pkg = tempfile.mkdtemp(prefix="oaap-r27-pkg-")
    with open(os.path.join(pkg, "oaap-app.yaml"), "w", encoding="utf-8") as f:
        f.write(manifest(app_id, title))
    args = argparse.Namespace(package=pkg, path="", ref="", name=name, channel="test", store_source="",
                              tenant="", key="", ident=None, rehearsal=None, bind=[])
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            m._install_from_dir(pkg, args, {"kind": "local", "url": pkg, "path": ""})
    except SystemExit:
        return "ABGELEHNT: " + buf.getvalue()
    return buf.getvalue()


def remove(name="kasse"):
    with contextlib.redirect_stdout(io.StringIO()):
        return m.remove_instance(m.load_registry(), name, False)


def inst(name="kasse"):
    return (m.load_registry()["instances"].get(name) or {})


def person(uid):
    return next(u for u in ident.load_users() if u["id"] == uid)


def mine(name, uid):
    return ident._people_mine(ident.load_users(), name, uid) is not None


print("A. Daten und Einstellungen")
out = install("kasse-alt")
first = inst().get("id")
ok("A0 Ausgangslage: installiert", bool(first), out)
folder = m.instance_dir("kasse", inst())
env = m.load_env("kasse", inst())
env["SAP_PASSWORD"] = "geheim"
m.save_env("kasse", env, inst())
json.dump([{"username": "ina", "id": "u-ina", "tenant": T, "invited_by": "instance:kasse", "active": True,
            "people": {"ref": "r1"}},
           {"username": "uwe", "id": "u-uwe", "tenant": T, "invited_by": "instance:andere", "active": True}],
          open(ident.USERS_FILE, "w"))
remove()
rec = m.retained_record(m.load_registry(), T, "kasse")
ok("A1 beim Entfernen gemerkt: welche App es war", rec and rec["app_id"] == "kasse-alt", rec)
out = install("ganz-andere")
ok("A2 KÖDER: eine andere App unter dem Namen wird abgelehnt",
   out.startswith("ABGELEHNT") and "belonged to another app" in out and "purge kasse --yes" in out and not inst(), out)
ok("A3 ... auch mit demselben Anzeigenamen; die Daten liegen unberührt da",
   m.load_env("kasse", dict(rec))["SAP_PASSWORD"] == "geheim" and os.path.isdir(folder))

GRANT = "a" * 64
m.has_profile = lambda p: p in ("dev", "sideload")
m.grant_create("create", "kasse", GRANT, {"channel": "test", "by": "x", "tenant": T, "name": "kasse"})


def announce(app_id):
    try:
        m.announce_artifact("kasse", manifest(app_id), "b" * 64, 100, "c" * 64, create_digest=GRANT)
        return ""
    except m.ArtifactRejected as e:
        return str(e)


ok("A4 KÖDER: schon die Ankündigung mit Anlege-Erlaubnis wird abgelehnt", "belonged to another app" in announce("ganz-andere"))
ok("A5 ... dieselbe App darf ankündigen", announce("kasse-alt") == "", announce("kasse-alt"))
z = os.path.join(d, "p.zip")
with zipfile.ZipFile(z, "w") as f:
    f.writestr("oaap-app.yaml", manifest("ganz-andere"))
    f.writestr("Dockerfile", "FROM scratch\n")
try:
    m.sideload_review(m.load_registry(), z, T, "kasse")
    why = ""
except m.SideloadRefused as e:
    why = str(e)
ok("A6 KÖDER: Hochladen im Portal ebenso", "belonged to another app" in why, why)
reg = m.load_registry()
ok("A7 Reste von früher ohne Kennung: der Name der App entscheidet",
   m.retained_app_refusal({"retained": {f"{T}|x": {"id": "i", "app_name": "Kasse"}}}, T, "x", "a", "Kasse") == ""
   and m.retained_app_refusal({"retained": {f"{T}|x": {"id": "i", "app_name": "Kasse"}}}, T, "x", "a", "Neu")
   and m.retained_app_refusal({"retained": {f"{T}|x": {"id": "i"}}}, T, "x", "a", "Kasse"))
ok("A8 ein freier Name und der eines anderen Mandanten: keine Meldung",
   m.retained_app_refusal(reg, T, "frei", "a") == "" and m.retained_app_refusal(reg, "t2", "kasse", "a") == "")

print("A2. Reste je Mandant löschen")
other = m.create_tenant("zwei") if hasattr(m, "create_tenant") else ""
if isinstance(other, tuple):
    other = other[0]
tens = m.load_tenants()
other = other if other in tens else "22222222-2222-4222-8222-222222222222"
if other not in tens:
    tens[other] = {"label": "zwei", "name": "Zwei"}
    m.save_tenants(tens)
reg = m.load_registry()
for t, i in ((T, "r27aaaaaaaaa"), (other, "r27bbbbbbbbb")):
    reg.setdefault("retained", {})[m.retained_key(t, "beide")] = {"id": i, "name": "beide", "tenant": t}
    os.makedirs(os.path.join(m.tenant_dir(t), "instances", i))
reg["instances"]["beide"] = {"id": "laeuft", "name": "beide", "tenant": T, "app_id": "x"}
m.save_registry(reg)


def purge(tenant, yes=True):
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            m.cmd_purge(argparse.Namespace(name="beide", tenant=tenant, yes=yes))
    except SystemExit:
        return "ABGELEHNT: " + buf.getvalue()
    return buf.getvalue()


label = m.tenant_label(T)
ok("P1 die Meldung nennt den Mandanten, sobald es mehrere gibt",
   f"purge beide --tenant {label} --yes" in m.retained_app_refusal(reg, T, "beide", "a"))
ok("P2 KÖDER: die laufende Instanz des eigenen Mandanten schützt weiter", purge(label).startswith("ABGELEHNT"))
ok("P3 ... die Probe nennt den ganzen Befehl", "purge beide --tenant zwei --yes" in purge("zwei", False))
out = purge("zwei")
left = m.load_registry()["retained"]
ok("P4 gelöscht wird nur beim genannten Mandanten", "Deleted" in out and m.retained_key(other, "beide") not in left
   and m.retained_key(T, "beide") in left and os.path.isdir(os.path.join(m.tenant_dir(T), "instances", "r27aaaaaaaaa"))
   and not os.path.isdir(os.path.join(m.tenant_dir(other), "instances", "r27bbbbbbbbb")), out)
ok("P5 KÖDER: dort noch einmal: abgelehnt, nichts vom anderen angefasst", purge("zwei").startswith("ABGELEHNT"))
reg = m.load_registry()
del reg["instances"]["beide"]
del reg["retained"][m.retained_key(T, "beide")]
m.save_registry(reg)

print("B. Eingeladene Personen")
ok("B1 mit dem Entfernen gehört die Person keinem Namen mehr, Ereignisse gibt es keine",
   person("u-ina")["invited_by"] == f"former:{first}" and not mine("kasse", "u-ina")
   and ident.person_event_item(person("u-ina"), "locked") is None, person("u-ina"))
out = install("kasse-alt")
ok("B2 dieselbe App bekommt Kennung, Einstellungen und Personen zurück",
   inst().get("id") == first and m.load_env("kasse", inst()).get("SAP_PASSWORD") == "geheim" and mine("kasse", "u-ina"), out)
with contextlib.redirect_stdout(io.StringIO()):
    moved = m.instance_access_follow("kasse", "laden")
ok("B3 Umbenennen: die Person zieht mit", moved["people"] == 1 and mine("laden", "u-ina") and not mine("kasse", "u-ina"), moved)
ok("B4 ... gefragt wird der Realm mit dem Namen, der dort steht", ident._people_mark(person("u-ina")) == "kasse")
ok("B5 ... und eine, die nie umzog, mit ihrem", ident._people_mark(person("u-uwe")) == "andere"
   and person("u-uwe")["invited_by"] == "instance:andere")
m.instance_access_retire("laden", first)
with contextlib.redirect_stdout(io.StringIO()):
    m.instance_name_clear("laden", T)
ok("B6 KÖDER: nach endgültigem Löschen bekommt ein Nachfolger sie nicht",
   person("u-ina")["invited_by"] == f"former:{first}" and not mine("laden", "u-ina"))
us = ident.load_users()
us[0]["invited_by"] = "instance:altlast"
ident.save_users(us)
with contextlib.redirect_stdout(io.StringIO()):
    m.instance_name_clear("altlast", T)
ok("B7 KÖDER: Rest eines Knotens von vor 0.1.586: der Neue erbt nichts",
   person("u-ina")["invited_by"] == "former:-" and not mine("altlast", "u-ina"))

print("C. Kopfzeile und Quellenliste")
reg = m.load_registry()
base = {"tenant": T, "channel": "production", "svc_port": 80, "routes": [{"path": "/", "roles": ["user"]}], "version": "1"}
reg["instances"].update({
    "vg": dict(base, app_id="vorgaenge", id="i-vg", port=8501, container="c-vg", name="vg"),
    "web": dict(base, app_id="web", id="i-web", port=8502, container="c-web", name="web"),
    "gw": dict(base, app_id="mcp-gateway", id="i-gw", port=8503, container="c-gw", name="gw", mcp_sources=True),
    "h1": dict(base, app_id="help", id="i-h1", port=8504, name="h1", mcp={"path": "/mcp"}, source={"kind": "git"}),
    "h2": dict(base, app_id="help", id="i-h2", port=8505, name="h2", mcp={"path": "/mcp"},
               source={"kind": "artifact", "promoted_from": "h-test"})})
m.save_registry(reg)
m._CASES_CACHE["stamp"] = None
site = "\n".join(m._platform_site_lines(base["routes"], [], "web", T, False))
submit = site.split("handle /platform/cases/submit {")[1].split("\n\t}")[0]
ok("C1 die Tür der Vorgänge nennt die Kennung", "header_up X-OAAP-Source-Id i-web" in submit, submit)
ok("C2 KÖDER: jede Seite streicht, was ein Client schickt", "\trequest_header -X-OAAP-Source-Id" in site)
ok("C3 sonst geht sie nirgends hinaus", site.count("header_up X-OAAP-Source-Id") == 1, site.count("X-OAAP-Source-Id"))
src = {s["name"]: s.get("from_operator") for s in m.mcp_sources_of(m.load_registry()["instances"], "gw")}
ok("C4 from_operator nur für das Paket aus der Quelle des Betreibers", src.get("h1") is True and "h2" in src
   and src["h2"] is None, src)
shutil.rmtree(d, ignore_errors=True)
print(f"\n{fails} Fehler")
sys.exit(1 if fails else 0)

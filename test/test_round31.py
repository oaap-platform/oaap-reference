#!/usr/bin/env python3
"""Suchrunde 31 (CS 1408, 0.1.591).

  A  Ein Fernzugang (RFC-0044) endet mit seiner Instanz: beim Entfernen, beim
     Umbenennen und spätestens, bevor eine neue den Namen nimmt.
  B  Ein Name, eine Seite: Gast-Stack und Plattform nehmen einander keine
     Adresse weg; Caddy lehnte sonst die ganze Konfiguration ab.

Aufruf: bash test/runner/run.sh test_round31.py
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

HERE = os.path.dirname(os.path.abspath(__file__))
PLATFORM = os.path.join(HERE, "..", "platform")
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-r31-")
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
d = tempfile.mkdtemp(prefix="oaap-r31-id-")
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
NETS = {}                       # Netz -> Mitglieder, wie Docker sie führt


def docker(cmd, *a, **k):
    if not cmd or cmd[0] != "docker":
        return REAL_RUN(cmd, *a, **k)
    code = 0
    if cmd[1:3] == ["network", "connect"]:
        NETS.setdefault(cmd[-2], set()).add(cmd[-1])
    elif cmd[1:3] == ["network", "disconnect"]:
        NETS.get(cmd[-2], set()).discard(cmd[-1])
    elif cmd[1:3] == ["network", "rm"]:
        code = 1 if NETS.get(cmd[3]) else 0         # „has active endpoints“
        if not code:
            NETS.pop(cmd[3], None)
    return types.SimpleNamespace(stdout="", stderr="", returncode=code)


m.subprocess.run = docker
m._network_exists = lambda n: n in NETS
m.refresh_destinations = lambda *a, **k: None
os.makedirs(m.CADDY_APPS_DIR, exist_ok=True)
os.makedirs(m.APPS_DIR, exist_ok=True)
T = m.ensure_default_tenant()


def manifest(app_id, title="Kasse"):
    return "\n".join(['oaap_manifest: "0.1"', "app:", f"  id: {app_id}", f"  name: {title}", "  version: 0.1.0",
                      "  type: native", "services:", "  web:", "    build: .", "    port: 80", "routes:",
                      "  - path: /", "    roles: [user]", "health:", "  path: /healthz", ""])


def install(app_id, name="kasse", title="Kasse"):
    pkg = tempfile.mkdtemp(prefix="oaap-r31-pkg-")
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


def open_for(name, holder="berater"):
    with contextlib.redirect_stdout(io.StringIO()):
        return m.access_open(name, "forward", holder, hours=24, target={"service": m.instance_services(inst(name))[0].get("service") or "", "port": 80})


def ways():
    return sorted(r["instance"] for r in m.access_list())


print("A. Fernzugang")
out = install("kasse-alt") + install("laden-app", "laden")
ok("A0 Ausgangslage: zwei Instanzen", bool(inst()) and bool(inst("laden")), out)
net = m.app_network("kasse")
NETS[net] = {m.GATEWAY_CONTAINER}
open_for("kasse"), open_for("kasse", "zweite"), open_for("laden")
ok("A1 offen, der Verbindungsdienst ist im Netz", ways() == ["kasse", "kasse", "laden"] and m.CONNECT_CONTAINER in NETS[net], (ways(), NETS))
remove()
ok("A2 KÖDER: Entfernen beendet beide, der fremde bleibt", ways() == ["laden"], ways())
ok("A3 KÖDER: das Netz ist wirklich weg", net not in NETS, NETS)
reg = m.load_registry()
with contextlib.redirect_stdout(io.StringIO()) as buf:
    m.rename_instance(reg, "laden", "markt", 0)
ok("A4 KÖDER: Umbenennen beendet ihn und sagt es", ways() == [] and "berater" in buf.getvalue(), (ways(), buf.getvalue()))
ok("A5 ... das alte Netz ist weg", m.app_network("laden") not in NETS, NETS)
left = {"id": "alt1", "instance": "neu", "tenant": T, "shape": "forward", "holder": "berater", "target": {},
        "expires": "2999-01-01T00:00:00+00:00"}
m.save_access({"alt1": left, "alt2": dict(left, id="alt2", instance="andere")})
out = install("neue-app", "neu")
ok("A6 KÖDER: Rest von vor 0.1.591: vor der neuen Instanz beendet", bool(inst("neu")) and ways() == ["andere"], (ways(), out))
real = getattr(m, "access_end_all", None)
m.access_end_all = lambda *a, **k: (_ for _ in ()).throw(OSError("voll"))
with contextlib.redirect_stderr(io.StringIO()) as err:
    remove("neu")
ok("A7 lässt er sich nicht beenden, geht das Entfernen weiter und sagt es", not inst("neu") and "may still be open" in err.getvalue(), err.getvalue())
out = install("dritte-app", "dritte")
ok("A8 ... eine Installation dagegen hält an", out.startswith("ABGELEHNT") and not inst("dritte"), out)
m.access_end_all = real

print("B. Gast-Stack und Plattform")
K = "33333333-3333-4333-8333-333333333333"
tens = m.load_tenants()
tens[K] = {"label": "firma", "name": "Firma", "domain": {"name": "firma.example", "state": "active", "canonical": True}}
m.save_tenants(tens)
m.load_external_conf = lambda: ("node.example.net", "")
m.load_external = lambda: "node.example.net"
m.has_profile = lambda p: True
m.connect_gateway = lambda net: None
m.write_stacks_view = lambda: None
m.forged_in = lambda *a, **k: ""
m.found_stacks = lambda: ({"alt": {}}, [])
m.stacks.check_exposure = lambda fs, s, p, a, r, c: (s, p, a, list(r))
m.stacks.stack_network = lambda fs, s: "alt_default"
m.found_stacks = lambda: ({"alt": {"services": {"web": {"container": "alt-web-1"}}}}, [])
rec = {"project": "alt", "tenant": K, "title": "Alt", "exposures": []}
m.save_stacks({"alt": rec})


def no(fn, *a, **k):
    try:
        fn(*a, **k)
    except (m.stacks.StackRefused, ValueError) as e:
        return str(e) or "ja"
    return ""


reg = m.load_registry()
reg["instances"]["firma-crm"] = {"tenant": K, "name": "crm", "id": "i-crm", "app_id": "crm", "container": "c-crm", "svc_port": 80,
                                 "routes": [{"path": "/", "roles": ["user"]}], "address": "shop.firma.example"}
m.save_registry(reg)
at = m.check_stack_address
ok("B1 KÖDER: der automatische Name einer Instanz unter der Domain", "firma-crm" in no(at, "crm.firma.example", K))
ok("B2 ... ihr eigener wie bisher", "firma-crm" in no(at, "shop.firma.example", K))
ok("B3 KÖDER: die Domain selbst und der Portalname", no(at, "firma.example", K)
   and all(no(at, h, K) for h, _ in m.tenant_portal_hosts("node.example.net") if h.endswith("firma.example")))
ok("B4 ein freier Name geht", at("wiki.firma.example", K) == "wiki.firma.example")
ok("B5 KÖDER: eine Freigabe, deren Name den eigenen einer Instanz träfe", no(m.stack_expose, "alt", "shop", "web", 80))
e = m.stack_expose("alt", "altes-wiki", "web", 80, addresses=["wiki.firma.example"])
ok("B6 KÖDER: danach bekommt keine Instanz den Namen wiki", m.instance_name_taken(None, K, "wiki") and not m.instance_name_taken(None, K, "frei"))
ok("B7 ... ein anderer Mandant schon", not m.instance_name_taken(None, T, "wiki"))
ok("B8 KÖDER: keine Instanz nimmt eine Adresse der Freigabe, auch die automatische nicht",
   all("altes-wiki" in no(m.check_instance_address, m.load_registry(), "firma-crm", reg["instances"]["firma-crm"], h)
       for h in ("wiki.firma.example", "altes-wiki.firma.example")))


def sites():
    out = []
    for f in os.listdir(m.CADDY_APPS_DIR):
        with open(os.path.join(m.CADDY_APPS_DIR, f), encoding="utf-8") as fh:
            for line in fh:
                if line.startswith(("http://", "https://")) and line.rstrip().endswith("{"):
                    out += [x.strip() for x in line.rstrip()[:-1].split(",")]
    return out


# So stünde es da, wenn die Domain erst nach der Freigabe kam.
reg["instances"]["firma-wiki"] = dict(reg["instances"]["firma-crm"], name="wiki", id="i-wiki", container="c-wiki")
del reg["instances"]["firma-wiki"]["address"]
m.save_registry(reg)
m.write_external_caddy(), m.write_instance_address_caddy(), m.write_stacks_caddy()
got = sites()
ok("B9 KÖDER: jede Adresse hat genau eine Seite", len(got) == len(set(got)) and "https://wiki.firma.example" in got,
   sorted(x for x in got if got.count(x) > 1))
ok("B10 ... die Freigabe antwortet unter ihren übrigen Namen", "https://altes-wiki.firma.example" in got, got)
shutil.rmtree(d, ignore_errors=True)
print(f"\n{fails} Fehler")
sys.exit(1 if fails else 0)

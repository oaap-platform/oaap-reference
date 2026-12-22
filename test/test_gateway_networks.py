#!/usr/bin/env python3
"""Das Gateway kommt nach jedem Neuerzeugen in ALLE seine Netze zurück.

Befund oaapx01, 2026-12-22: `oaap node add-profile gateway-only` erzeugte
das Gateway neu und ließ es in 1 von 65 Netzen; alle Apps 502, bis jemand
`migrate-networks` von Hand rief. Auf oaap-test nachgestellt: 78 -> 1
Netz, 76 von 76 Apps 502.

Docker ist hier eine Nachbildung mit genau der Eigenschaft, um die es
geht: `compose up gateway` legt einen Container an, der nur im
Plattformnetz ist.

Run: python3 test/test_gateway_networks.py
"""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(HERE, "..", "platform"))
import appctl as a  # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:600]}")


os.makedirs(a.APP_DIR, exist_ok=True)
os.makedirs(a.APPS_DIR, exist_ok=True)
with open(os.path.join(a.APP_DIR, ".env"), "w", encoding="utf-8") as f:
    f.write("OAAP_HTTP_PORT=80\n")

REG = {"instances": {n: {"container": f"oaap-app-{n}"} for n in ("eins", "zwei", "drei", "zu")}}
INST = {a.app_network(n) for n in ("eins", "zwei", "drei")}
WANT = INST | {a.PLATFORM_NETWORK, "gast_default"}
LINKS = {}
BROKEN = set()          # diese Netze lehnen die Verbindung ab
PROFILES = ["stacks"]
COMPOSE = {"fail": False}


def R(out="", code=0, err=""):
    return types.SimpleNamespace(stdout=out, stderr=err, returncode=code)


def fake_run(cmd, *x, **k):
    if cmd[:3] == ["docker", "network", "connect"]:
        if "--help" in cmd:
            return R("--gw-priority")
        net = cmd[-2]
        if net in BROKEN:
            return R(code=1, err=f"network {net} not found")
        if net in LINKS:
            return R(code=1, err="endpoint already exists")
        LINKS[net] = -1
        return R()
    if cmd[:3] == ["docker", "network", "disconnect"]:
        LINKS.pop(cmd[-2], None)
        return R()
    if cmd[:2] == ["docker", "inspect"]:
        if cmd[-1] == a.GATEWAY_CONTAINER:
            return R(json.dumps({n: {"GwPriority": p} for n, p in LINKS.items()}))
        return R()
    if cmd[:2] == ["docker", "network"]:
        return R()
    raise AssertionError(cmd)


def fake_compose(*args):
    assert args == ("up", "-d", "--no-deps", "gateway"), args
    if COMPOSE["fail"]:
        raise subprocess.CalledProcessError(1, "docker")
    LINKS.clear()
    LINKS[a.PLATFORM_NETWORK] = 0


a.subprocess = types.SimpleNamespace(run=fake_run, CalledProcessError=subprocess.CalledProcessError)
a._compose = fake_compose
a.load_registry = lambda: REG
a.load_profiles = lambda: list(PROFILES)
a.save_profiles = lambda p: PROFILES.__setitem__(slice(None), p)
a.has_profile = lambda n: n in PROFILES
a.load_stacks = lambda: {"gast": {"exposures": [{"name": "w", "network": "gast_default"}]}}
a._network_exists = lambda n: True
# "zu" ist als geschlossen erklärt und ist es nicht: niemand heilt es ins Offene
a.instance_egress_closed = lambda i: i["container"].endswith("-zu")
a.egress_instance_faults = lambda n, i, rule_check=None: ["not internal"]
a.host_care.app_ports_facts = lambda run=None, external="", edge="": {
    "state": "closed" if "gateway-only" in PROFILES else "internet", "why": "8.8.8.8"}


def cli(action, profile="gateway-only"):
    out = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            a.cmd_node(types.SimpleNamespace(action=action, profile=profile))
        except SystemExit as e:
            code = e.code
    return code, out.getvalue()


def whole():
    LINKS.clear()
    LINKS.update({n: -1 for n in WANT})
    LINKS[a.PLATFORM_NETWORK] = 0


print("=== Profil setzen und entfernen ===")
for action in ("add-profile", "remove-profile"):
    whole()
    code, out = cli(action)
    ok(f"{action}: das Gateway ist wieder in allen Netzen, auch dem des Gast-Stacks",
       set(LINKS) == WANT and code == 0, (set(LINKS) ^ WANT, code, out))
    ok("... mit niedriger Priorität, das Plattformnetz bleibt das führende",
       all(p < 0 for n, p in LINKS.items() if n != a.PLATFORM_NETWORK) and LINKS.get(a.PLATFORM_NETWORK) == 0)
    ok("... und nicht in dem der Instanz, die geschlossen sein soll und es nicht ist",
       a.app_network("zu") not in LINKS)

print("=== Verbinden scheitert: laut, mit Namen, Befehl und Rückgabewert ===")
whole()
BROKEN.add(a.app_network("zwei"))
code, out = cli("add-profile")
ok("Rückgabewert 1", code == 1, code)
ok("das fehlende Netz steht da, mit Dockers Worten",
   a.app_network("zwei") in out and "not found" in out, out)
ok("ein heiles steht nicht da", a.app_network("eins") not in out)
ok("der Befehl zum Nachholen steht da, mit dem richtigen Datenverzeichnis",
   f"OAAP_DATA_DIR={a.DATA_DIR}" in out and "migrate-networks" in out, out)
ok("die übrigen sind trotzdem verbunden", WANT - set(LINKS) == {a.app_network("zwei")})
BROKEN.clear()
code, out = cli("add-profile")
ok("noch einmal gerufen heilt es, obwohl das Profil schon gesetzt ist",
   code == 0 and set(LINKS) == WANT, out)

print("=== Neuerzeugen scheitert ===")
COMPOSE["fail"] = True
LINKS.clear()
LINKS[a.PLATFORM_NETWORK] = 0
code, out = cli("remove-profile")
ok("Rückgabewert 1 und beide Befehle, nicht nur der erste",
   code == 1 and "--no-deps gateway" in out and "migrate-networks" in out, out)
ok("die Netze werden trotzdem geholt", set(LINKS) == WANT)
COMPOSE["fail"] = False

print("=== Der Wechsel der Ports 80/443 geht denselben Weg ===")
whole()
ok("set_gateway_ports: alle Netze wieder da", a.set_gateway_ports(80, 443) == [] and set(LINKS) == WANT)
BROKEN.add(a.app_network("drei"))
missing = a.set_gateway_ports(80, 443)
ok("... und was fehlt, wird gemeldet", [n for n, _ in missing] == [a.app_network("drei")]
   and a.app_network("drei") in "".join(a._gateway_missing_de(missing)))
BROKEN.clear()

print("=== migrate-networks benutzt dieselbe Funktion ===")
a.container_networks = lambda c: [a.app_network(c[len("oaap-app-"):])]
a.ensure_app_network = lambda n, closed=None: a.app_network(n)
a.reconcile_links = a.write_internal_health_caddy = lambda *x: None
a.write_destinations_caddy = lambda *x: False


def migrate():
    out = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out):
        try:
            a.cmd_migrate_networks(None)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue()


LINKS.clear()
LINKS[a.PLATFORM_NETWORK] = 0
code, out = migrate()
ok("nach einem Update sind alle zurück", set(LINKS) == WANT and code == 0 and "4 gateway link(s) restored" in out, out)
code, out = migrate()
ok("beim zweiten Mal ist es still", "intact" in out and code == 0, out)
LINKS[a.app_network("eins")] = 0
migrate()
ok("eine alte Verbindung mit hoher Priorität wird einmal neu gemacht", LINKS[a.app_network("eins")] == -1)
BROKEN.add(a.app_network("eins"))
LINKS.pop(a.app_network("eins"))
code, out = migrate()
ok("was fehlt, ist kein 'intact' und kein Rückgabewert 0",
   code == 1 and "NOT connected" in out and "intact" not in out, out)

print("=== Niemand sonst erzeugt das Gateway neu ===")
src = open(a.__file__, encoding="utf-8").read()
hits = [m.start() for m in re.finditer(r'_compose\([^)]*"gateway"\)', src)]
body = src.index("def recreate_gateway(")
ok("genau eine Stelle, und die ist recreate_gateway",
   len(hits) == 1 and body < hits[0] < src.index("\ndef ", body), len(hits))

print("=== Die Warnung folgt dem Schalter sofort ===")
BROKEN.clear()
PROFILES[:] = ["stacks"]
a.host_care.write({"schema": "x", "measured": a.host_care.now_iso(),
                   "app_ports": {"state": "internet", "why": "8.8.8.8"}}, a.APPS_DIR)
cli("add-profile")
ok("nach dem Setzen steht 'zu' im Pflegestand", a.host_care.read(a.APPS_DIR)["app_ports"]["state"] == "closed")
cli("remove-profile")
ok("nach dem Entfernen wieder 'offen'", a.host_care.read(a.APPS_DIR)["app_ports"]["state"] == "internet")

print("=== Die Meldung geht den Weg der Serverpflege ===")
c = a.app_ports_conditions({"app_ports": {"state": "internet", "why": "8.8.8.8"}})
ok("aus dem Internet erreichbar: eine offene Lage mit dem Befehl",
   "add-profile gateway-only" in c["host.app_ports"]["text"] and "8.8.8.8" in c["host.app_ports"]["text"], c)
ok("sie steht im Katalog, für den Knoten, und führt auf die Pflegeseite",
   a.notify.CATALOGUE["host.app_ports"]["scope"] == "node" and a.notify.CATALOGUE["host.app_ports"]["matter"]
   and a.NOTIFY_PAGES["host.app_ports"] == "/health")
for f in ({}, None, {"app_ports": {"state": "closed"}}, {"app_ports": {"state": "lan"}},
          {"app_ports": {"state": "unknown", "why": "behind a router"}}):
    ok(f"sonst keine: {f}", a.app_ports_conditions(f) == {})

print("=== Die Zentrale lernt das neue Feld mit dem Update ===")
reg = []
a._store_running = lambda: True
a.model_register_data_model = lambda *x, **k: reg.append((x, k)) or [("g", "oaap.hostcare", "additive", {})]
a.cmd_migrate_fleet_model(None)
ok("ein Knoten ohne eingerichteten Flottenzwilling: nichts", reg == [])
os.makedirs(os.path.dirname(a.FLEET_HUB_FILE), exist_ok=True)
with open(a.FLEET_HUB_FILE, "w", encoding="utf-8") as f:
    json.dump({"tenant": "t1"}, f)
a.cmd_migrate_fleet_model(None)
ok("Datei da, aber kein fleet-hub: nichts", reg == [])
PROFILES.append("fleet-hub")
out = io.StringIO()
with contextlib.redirect_stdout(out):
    a.cmd_migrate_fleet_model(None)
ok("die Zentrale: angemeldet für ihren Mandanten", len(reg) == 1 and reg[0][1] == {"tenant_id": "t1"}
   and "oaap.hostcare" in out.getvalue())
dm = reg[0][0][3]
key = a._fleet_model_modules()[1].ak("appPorts")
ok("... mit dem Feld in der Pflege-Gruppe",
   any(t["key"] == key for t in dm["attribute_types"])
   and any(key in (t.get("attributes") or []) for t in dm["group_types"] if t["key"] == "oaap.hostcare"))

print(f"\n{'ALLE PASS' if not fails else str(fails) + ' FAIL'}")
sys.exit(1 if fails else 0)

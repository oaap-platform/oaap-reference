#!/usr/bin/env python3
"""MQTT für App-Instanzen (RFC-0162 Stufe 1, oaap.apps.runtime 2.54, oaap.events.broker 0.8).

1. Manifest: `mqtt`, `instance_rights.mqtt`, gesperrte Dienstnamen;
2. Freigaben: Schreibweise, Filter, Umbenennen, Entfernen;
3. die Köder aus dem RFC am echten Identity-Dienst (`decide`): fremde
   Bäume, fremde Mandanten, Zwilling, `#`, Schreiben mit Leserecht, der
   Schlüssel an /verify, nach dem Entziehen;
4. die Netze: der Broker kommt in genau die Netze mit Recht, mit
   niedrigem Vorrang, und nach jedem Neuerzeugen zurück (Docker nachgebildet);
5. die Umgebung der Instanz: Schlüssel einmal, Generalprobe und Knoten ohne
   Broker bekommen nichts, ohne Recht verschwindet alles;
6. vergeben und entziehen mit denselben Prüfungen für Kommandozeile und Portal.

Nicht hier: der echte Broker und die Container (oaap-test, CS 1324).
Teil 3 braucht flask. Aufruf: python3 test/test_mqtt_apps.py
"""
import contextlib
import importlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-mqtt-apps-")
sys.path.insert(0, os.path.join(HERE, "..", "platform"))
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services"))
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services", "identity"))
import appctl as a                                             # noqa: E402
import mqtt_apps as q                                          # noqa: E402
import mqtt_acl as acl                                         # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail != "":
        print(f"      {str(detail)[:700]}")


def raises(fn, *args):
    try:
        fn(*args)
    except ValueError as e:
        return str(e)
    return ""


print("=== 1. Manifest ===")
ok("mqtt: true/false/fehlt sind gültig", not any(q.manifest_errors(m) for m in ({}, {"mqtt": True}, {"mqtt": False})))
ok("mqtt: ja, 1, {} werden abgelehnt", all(q.manifest_errors({"mqtt": x}) for x in ("ja", 1, {})))
ok("instance_rights.mqtt", a.instance_rights_of({"instance_rights": {"mqtt": True}}) == ["mqtt"])
ok("Manifest 0.37 wird gelesen", a.MANIFEST_MINOR >= 37)
base = {"oaap_manifest": "0.37", "app": {"id": "x", "name": "X", "version": "1.0.0", "type": "native"},
        "routes": [{"path": "/", "roles": ["user"]}], "health": {"path": "/h"}}


def errs(n):
    a.LAST_DIE = ""
    with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
        try:
            a.validate_manifest(dict(base, services={n: {"port": 1, "build": "."}}))
        except SystemExit:
            pass
    return [z for z in a.LAST_DIE.splitlines() if "service name" in z]


ok("ein Dienst namens identity, gateway, broker, oaap-mqtt wird abgelehnt",
   all(errs(n) for n in ("identity", "gateway", "broker", "oaap-mqtt")), errs("identity"))
ok("web, db, nr bleiben erlaubt", not any(errs(n) for n in ("web", "db", "nr")))
compose = open(os.path.join(HERE, "..", "platform", "docker-compose.yml"), encoding="utf-8").read()
in_compose = {l.strip()[:-1] for l in compose.split("\nservices:")[1].splitlines()
              if l.startswith("  ") and l[2:3].isalpha() and l.rstrip().endswith(":")}
ok("jeder Dienst der Plattform ist gesperrt", in_compose and in_compose <= q.RESERVED_SERVICES,
   in_compose - q.RESERVED_SERVICES)

print("\n=== 2. Freigaben ===")
ok("halle / halle/+/befehl", q.split("halle") == ("halle", "") and q.split("halle/+/befehl") == ("halle", "+/befehl"))
for bad in ("", "#", "halle/#", "+/zustand", "halle//x", "halle/a+", "Halle", "halle/$x", "halle/" + "/".join("a" * 9)):
    ok(f"abgelehnt: {bad!r}", raises(q.split, bad) != "")
ok("Filter: Teil samt allem darunter",
   q.filters([{"access": "read", "what": "halle/+/zustand"}, {"access": "write", "what": "halle"}], "t1")
   == [{"filter": "oaap-app/t1/halle/+/zustand/#", "access": "read"},
       {"filter": "oaap-app/t1/halle/#", "access": "write"}])
g = {"mqtt": [{"access": "read", "what": "halle/a"}, {"access": "read", "what": "halle2"}]}
ok("Umbenennen folgt, nur dieser Baum", q.retarget(g, "halle", "neu") and g["mqtt"]
   == [{"access": "read", "what": "neu/a"}, {"access": "read", "what": "halle2"}], g)
ok("Entfernen nimmt die Freigabe mit", q.retarget(g, "neu", None) and [x["what"] for x in g["mqtt"]] == ["halle2"], g)
ok("eine Generalprobe hat nichts", q.rights_of({"mqtt": True, "rehearsal": {"of": "x"}}) == (False, []))
ok("ohne instance_rights.mqtt wirkt keine Freigabe",
   q.rights_of({"granted": {"mqtt": [{"access": "read", "what": "halle"}]}}) == (False, []))
ok("Wurzel und Name stimmen mit identity überein", q.ROOT == acl.APP_ROOT)

print("\n=== 3. Köder am Identity-Dienst ===")
try:
    import flask  # noqa: F401
except ImportError:
    flask = None
    print("SKIP  flask fehlt")
    fails += 1
if flask:
    D = tempfile.mkdtemp(prefix="oaap-mqtt-id-")
    os.environ.update(SESSION_SECRET="s", SETUP_TOKEN="t", INTERNAL_API_KEY="k", OAAP_IDENTITY_DATA_DIR=D)
    os.environ.pop("OAAP_METRICS_ROOT", None)
    m = importlib.import_module("app")
    for n, f in (("USERS_FILE", "users.json"), ("KEYS_FILE", "api-keys.json"), ("THROTTLE_FILE", "th.json"),
                 ("AUDIT_LOG", "audit.jsonl"), ("TENANTS_FILE", "tenants.json")):
        setattr(m, n, os.path.join(D, f))
    json.dump({"tenants": {"t1": {"label": "eins"}, "t2": {"label": "zwei"}}}, open(m.TENANTS_FILE, "w"))
    json.dump([{"username": u, "display_name": "", "password_hash": "", "kind": "human", "roles": r, "groups": [],
                "tenant": "t1", "active": True, "session_epoch": 0}
               for u, r in (("root", ["server_admin"]), ("karin", ["tenant_admin", "admin", "user"]))], open(m.USERS_FILE, "w"))
    c = m.app.test_client()
    post = lambda r, b: c.post(f"{r}?k=k", json=b).get_json()                       # noqa: E731
    login = lambda t: post("/mqtt-auth/getuser", {"username": t.split("_")[1], "password": t})["Ok"]  # noqa: E731
    may = lambda t, topic, acc: post("/mqtt-auth/aclcheck",                          # noqa: E731
                                     {"username": t.split("_")[1], "topic": topic, "acc": acc})["Ok"]
    SUB, READ, WRITE = acl.ACC_SUBSCRIBE, acl.ACC_READ, acl.ACC_WRITE
    fs = q.filters([{"access": "read", "what": "halle/+/befehl"}, {"access": "write", "what": "halle/+/zustand"}], "t1")
    _r, halle = m.issue_instance_mqtt_key("halle", "t1", True, [], "root")
    _r, flows = m.issue_instance_mqtt_key("flows", "t1", False, fs, "root")
    _r, dritt = m.issue_instance_mqtt_key("dritt", "t1", True, [], "root")
    H = "oaap-app/t1/halle"
    ok("alle drei melden sich an", login(halle) and login(flows) and login(dritt))
    ok("die Halle liest und schreibt ihren Baum",
       may(halle, H + "/#", SUB) and may(halle, H + "/a/x", WRITE) and may(halle, H + "/a/x", READ))
    ok("Node-RED liest Befehle und schreibt Zustände",
       may(flows, H + "/+/befehl/#", SUB) and may(flows, H + "/a/befehl/boden", READ) and may(flows, H + "/a/zustand/boden", WRITE))
    ok("... schreibt mit Leserecht nicht, liest mit Schreibrecht nicht",
       not may(flows, H + "/a/befehl/boden", WRITE) and not may(flows, H + "/a/zustand/boden", READ)
       and not may(flows, H + "/+/zustand/#", SUB))
    ok("... und nicht weiter als freigegeben", not may(flows, H + "/#", SUB) and not may(flows, H + "/+/+/#", SUB))
    for t in ("#", "+/#", "oaap-app/#", "oaap-app/t1/#", "oaap-app/+/halle/#", "oaap-app/t1/+/zustand", "oaap-app/t2/#",
              "oaap-app/t2/halle/a", H + "/a/zustand", "oaap/t1/#", "oaap-node/#", "oaap-via/#", "oaap-fleet/#",
              "$SYS/#", "$SYS/broker/uptime", "oaap-app/t1/dritt2/x"):
        ok(f"die dritte Instanz hört nichts: {t}", not may(dritt, t, SUB) and not may(dritt, t, READ))
    for t in ("oaap/t1/StockArticle/1", "oaap-node/oaap-test/alive", "oaap-via/a/b/alive", "oaap-fleet/control/a/cmd/b/c",
              "oaap-app/t2/dritt/x", H + "/a/befehl", "oaap-app/t1", "oaap-app"):
        ok(f"und schreibt nirgends sonst: {t}", not may(dritt, t, WRITE))
    rec = lambda **k: dict({"kind": "instance", "principal": "instance:x", "tenant": "t1", "grants": []}, **k)  # noqa: E731
    dec = lambda r, t, w: acl.decide(r, t, w, "oaap-node", lambda *_: True)[0]       # noqa: E731
    for f in ("#", "oaap/#", "oaap-app/#", "oaap-app/+/halle/#", "oaap-app/t2/halle/#", "oaap-app/t1/#", "oaap-app/t1/+/#"):
        ok(f"ein zu weiter Filter im Datensatz öffnet nichts: {f}",
           not any(dec(rec(grants=[{"filter": f, "access": "read"}]), t, SUB)
                   for t in (f, "oaap/t1/x", "oaap-app/t2/halle/x", "oaap-app/t1/halle/x")))
    ok("ohne Mandant oder Name im Datensatz: nichts", not dec(rec(tenant="", own_tree=True), "oaap-app//x/a", WRITE)
       and not dec(rec(principal="", own_tree=True), "oaap-app/t1//a", WRITE))
    r = c.get("/verify", headers={"Authorization": "Bearer " + halle, "X-Forwarded-Uri": "/"})
    ok("der Schlüssel öffnet keine Seite", r.status_code in (401, 403), r.status_code)
    ok("ein Mensch kann ihn nicht ausstellen", raises(m.issue_broker_key, "instance", "xx", None, [], "", 1, "root") != "")
    r = c.post("/internal/keys/broker", json={"kind": "instance", "name": "xx", "actor": "root", "grants": []},
               headers={"X-Internal-Key": "k", "X-OAAP-Internal-Key": "k"})
    ok("... auch nicht über das Portal", r.status_code >= 400, r.status_code)
    ks = lambda who: [k for k in c.get(f"/internal/keys?actor={who}", headers={"X-Internal-Key": "k",  # noqa: E731
                      "X-OAAP-Internal-Key": "k"}).get_json().get("keys", []) if k["kind"] == "instance"]
    ok("die Liste zeigt ihn dem Betreiber, ohne Geheimnis", all("hash" not in k and k["expires"] == "" for k in ks("root")))
    ok("... und keinem Mandanten-Admin", ks("karin") == [])
    ok("neue Rechte wirken am selben Schlüssel", len(m.set_instance_mqtt(
        {"halle": {"tenant": "t1", "own": True, "grants": []}, "flows": {"tenant": "t1", "own": False, "grants": []},
         "dritt": {"tenant": "t1", "own": True, "grants": q.filters([{"access": "read", "what": "halle"}], "t1")}})) == 2
       and may(dritt, H + "/a/zustand", READ) and not may(flows, H + "/a/zustand/b", WRITE))
    m.set_instance_mqtt({"halle": {"tenant": "t1", "own": True, "grants": []}})
    ok("wer nicht genannt ist, darf nichts mehr", not may(dritt, "oaap-app/t1/dritt/x", WRITE) and may(halle, H + "/x", WRITE))
    m.revoke_key(halle.split("_")[1])
    ok("entzogen: keine Anmeldung, kein Thema", not login(halle) and not may(halle, H + "/x", WRITE))

print("\n=== 4. Netze ===")
real = subprocess
LINKS, EXIST, CALLS = {}, set(), []
R = lambda out="", code=0, err="": types.SimpleNamespace(stdout=out, stderr=err, returncode=code)  # noqa: E731


def docker(cmd, *x, **k):
    CALLS.append(cmd)
    if cmd[:3] == ["docker", "network", "connect"]:
        if "--help" in cmd:
            return R("--gw-priority")
        if cmd[-1] == a.BROKER_CONTAINER:
            assert "--gw-priority=-1" in cmd and cmd[cmd.index("--alias") + 1] == "oaap-mqtt", cmd
            LINKS[cmd[-2]] = -1
        return R()
    if cmd[:3] == ["docker", "network", "disconnect"] and cmd[-1] == a.BROKER_CONTAINER:
        LINKS.pop(cmd[-2], None)
    if cmd[:2] == ["docker", "inspect"] and cmd[-1] == a.BROKER_CONTAINER:
        return R(json.dumps({n: {"GwPriority": p} for n, p in LINKS.items()})) if LINKS else R(code=1)
    return R()


PROFILES = ["broker"]
TENANT = "t1"
REG = {"instances": {
    "halle": {"tenant": "t1", "mqtt": True, "app_id": "halle"},
    "flows": {"tenant": "t1", "app_id": "node-red", "instance_rights": ["events", "mqtt", "twin"],
              "granted": {"mqtt": [{"access": "read", "what": "halle/+/befehl"}]}},
    "leer": {"tenant": "t1", "app_id": "node-red", "instance_rights": ["mqtt"]},
    "chat": {"tenant": "t1", "app_id": "chat"},
    "fremd": {"tenant": "t2", "app_id": "halle", "mqtt": True},
    "probe": {"tenant": "t1", "app_id": "halle", "mqtt": True, "rehearsal": {"of": "halle"}},
    "schlaf": {"tenant": "t1", "app_id": "halle", "mqtt": True}}}
a.subprocess = types.SimpleNamespace(run=docker, CalledProcessError=real.CalledProcessError)
a.has_profile = lambda n: n in PROFILES
a.instance_egress_closed = lambda i: False
a._network_exists = lambda n: not n.endswith("-schlaf")
a.load_registry = lambda: REG
a.resolve_tenant = lambda t: t
NET = {a.app_network(n) for n in ("halle", "flows", "fremd")}
LINKS.update({a.PLATFORM_NETWORK: 0})
ok("nach dem Neuerzeugen kommt er in genau die Netze mit Recht",
   a.join_broker_networks() == (3, 0, []) and set(LINKS) == NET | {a.PLATFORM_NETWORK}, LINKS)
ok("noch einmal: nichts zu tun", a.join_broker_networks() == (0, 0, []))
LINKS[a.app_network("halle")] = 0
ok("ein Netz mit gleichem Vorrang wird neu verbunden", a.join_broker_networks()[0] == 1 and LINKS[a.app_network("halle")] == -1)
LINKS[a.app_network("chat")] = -1
LINKS["fremdes-netz"] = 0
ok("aus dem Netz einer App ohne Recht geht er, andere Netze bleiben",
   a.join_broker_networks()[1] == 1 and "fremdes-netz" in LINKS and a.app_network("chat") not in LINKS)
PROFILES.clear()
n = len(CALLS)
ok("ohne Profil broker: keine Frage an Docker", a.join_broker_networks() == (0, 0, []) and len(CALLS) == n)
PROFILES.append("broker")
src = {f: open(os.path.join(HERE, "..", "platform", f), encoding="utf-8").read()
       for f in ("appctl.py", "migrate.sh", "services/broker/mosquitto.conf.template", "docker-compose.yml")}
ok("jedes `up` des Brokers im Code führt zurück in die Netze",
   "join_broker_networks()" in src["appctl.py"].split("def _apply_broker_ports")[1].split("\ndef ")[0]
   and "join_broker_networks()" in src["appctl.py"].split("def broker_sync(")[1].split("\ndef ")[0]
   and "appctl.py\" broker sync" in src["migrate.sh"])
T = src["services/broker/mosquitto.conf.template"]
ok("256 KB je Nachricht, identity unter vollem Namen", "\nmax_packet_size 262144\n" in T
   and f"\nauth_opt_http_host identity.{a.PLATFORM_NETWORK}\n" in T and "http://identity:8000" not in src["docker-compose.yml"].split("  broker:")[1].split("  relay:")[0])
ok("ein laufender Broker ohne die Grenze startet beim Update einmal neu", "'^max_packet_size'" in src["migrate.sh"])

print("\n=== 5. Umgebung ===")
issued, revoked, pushed = [], [], []


def fake_identity(code, env=None):
    env = env or {}
    if "issue_instance_mqtt_key" in code:
        issued.append((env["OAAP_T_INST"], env["OAAP_T_OWN"], json.loads(env["OAAP_T_GRANTS"])))
        return json.dumps(f"oaapk_{len(issued):08x}_geheim") + "\n"
    if "set_instance_mqtt" in code:
        pushed.append(json.loads(env["OAAP_T_STATE"]))
        return "[]\n"
    if "revoke_key" in code:
        revoked.append(env["OAAP_T_IDS"])
    return "\n"


a._identity_exec = fake_identity
e = {}
said = a.mqtt_env_apply("halle", "t1", REG["instances"]["halle"], e)
ok("die Halle bekommt alle sechs Werte", set(e) == set(q.ENV) and e["OAAP_MQTT_HOST"] == "oaap-mqtt"
   and e["OAAP_MQTT_USER"] == "00000001" and e["OAAP_MQTT_TREE"] == "oaap-app/t1/halle" and e["OAAP_MQTT_GRANTS"] == "[]", e)
ok("... und die Ausgabe nennt den Bereich, nie den Schlüssel", "oaap-app/t1/halle/" in " ".join(said) and "geheim" not in " ".join(said), said)
key = e["OAAP_MQTT_PASSWORD"]
a.mqtt_env_apply("halle", "t1", REG["instances"]["halle"], e)
ok("beim zweiten Mal bleibt der Schlüssel", e["OAAP_MQTT_PASSWORD"] == key and len(issued) == 1)
f = {}
a.mqtt_env_apply("flows", "t1", REG["instances"]["flows"], f)
ok("nur Freigaben: kein eigener Baum, die Filter als JSON", f["OAAP_MQTT_TREE"] == "" and json.loads(f["OAAP_MQTT_GRANTS"])
   == [{"filter": "oaap-app/t1/halle/+/befehl/#", "access": "read"}], f)
x = {}
ok("Generalprobe: nichts", a.mqtt_env_apply("probe", "t1", REG["instances"]["probe"], x) == [] and x == {})
ok("ohne Recht: weg und Schlüssel entzogen", a.mqtt_env_apply("halle", "t1", {}, e) and e == {} and revoked == ["00000001"], (e, revoked))
PROFILES.clear()
x = {}
s = a.mqtt_env_apply("halle", "t1", REG["instances"]["halle"], x)
ok("Knoten ohne Broker: sagt, was fehlt, setzt nichts", x == {} and "add-profile broker" in s[0], s)
PROFILES.append("broker")
a.mqtt_push(REG)
ok("identity erfährt die Rechte aller Instanzen, keine Generalprobe",
   set(pushed[-1]) == {"halle", "flows", "fremd", "schlaf"} and pushed[-1]["fremd"]["tenant"] == "t2", pushed[-1])
ok("kein Mensch setzt OAAP_MQTT_* von Hand", set(q.ENV) <= a.RESERVED_ENV)
ok("der Schlüssel läuft mit den anderen (erneuern, umbenennen, entfernen)", q.KEY_VAR in a.INSTANCE_KEY_VARS)

print("\n=== 6. Vergeben und Entziehen ===")
applied = []
a.instance_rights_apply = lambda name, reg=None, quiet=False: applied.append(name) or []
a.audit_tenant = lambda *x, **k: None


def dies(*args):
    a.LAST_DIE = ""
    with contextlib.redirect_stderr(io.StringIO()):
        try:
            a.instance_rights_change(*args)
        except SystemExit:
            return a.LAST_DIE or "died"
    return ""


ok("lesen in der Halle", a.instance_rights_change("leer", "grant", "mqtt-read", "halle/+/zustand")[1]
   and REG["instances"]["leer"]["granted"]["mqtt"] == [{"access": "read", "what": "halle/+/zustand"}] and applied == ["leer"])
ok("noch einmal: nichts zu tun", not a.instance_rights_change("leer", "grant", "mqtt-read", "halle/+/zustand")[1])
fremd, gibtsnicht = dies("leer", "grant", "mqtt-read", "fremd"), dies("leer", "grant", "mqtt-read", "gibtsnicht")
ok("ein anderer Mandant klingt wie eine Instanz, die es nicht gibt",
   fremd and fremd.replace("fremd", "X") == gibtsnicht.replace("gibtsnicht", "X"), (fremd, gibtsnicht))
ok("abgelehnt: ohne eigenen Baum, Generalprobe, sich selbst, `#`",
   all(dies("leer", "grant", "mqtt-read", w) for w in ("chat", "probe", "leer", "halle/#")))
ok("abgelehnt: das Paket erlaubt es nicht", "does not let" in dies("chat", "grant", "mqtt-read", "halle"))
ok("schreiben ist ein eigenes Recht", not a.instance_rights_change("leer", "revoke", "mqtt-write", "halle/+/zustand")[1])
ok("anzeigen nennt es", any("mqtt-read" in l and "halle/+/zustand" in l for l in a.rights_lines("leer", REG["instances"]["leer"])))
ok("entziehen", a.instance_rights_change("leer", "revoke", "mqtt-read", "halle/+/zustand")[1]
   and REG["instances"]["leer"]["granted"]["mqtt"] == [])
ok("Entfernen der Halle nennt, wessen Freigabe endet", a.mqtt_retarget(REG, "halle", None) == ["flows"])

print(f"\n{'ALL PASS' if not fails else 'FAILED'} ({fails} failures)")
sys.exit(1 if fails else 0)

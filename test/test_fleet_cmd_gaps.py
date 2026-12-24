#!/usr/bin/env python3
"""Kommandos: die geschlossenen Lücken (RFC-0089 §11, 0.1.527).

A  die Regeln: trim hält die letzten Kommandos je Mandant der Zentrale
   (L3), settle übernimmt jede neue Antwort genau einmal und meldet
   „keine Antwort“ einmal nach dem Ablauf (L2), die Sicht nimmt die
   Kopie, wenn der Flottendienst die Antwort schon vergessen hat;
B  die Zentrale: Schlüssel entfernen samt Verknüpfungen (L1), Waisen
   bereinigen (L5, nie bei leerer Mandantenliste), Antworten ins
   Flottenprotokoll und ins Protokoll des Mandanten (L2), Senden kürzt
   die Liste ohne die Zeilen eines Besitzers zu verlieren (L3);
C  die Schritte der Karte (L4): einschalten, Schlüssel einmal zeigen,
   Schlüssel einfügen, entfernen, ausschalten -- nur Server-Admin;
D  die Seite: der Schlüssel nur einmal und nur für den, der ihn wollte;
   Knöpfe zum Einschalten/Zeigen/Ausschalten, Formular zum Einfügen,
   Entfernen je Knoten, Auswahllisten (L9).

Braucht kein Docker und keinen Knoten. Aufruf: py -3 -W ignore test/test_fleet_cmd_gaps.py
"""
import argparse
import ast
import io
import json
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = tempfile.mkdtemp(prefix="oaap-cmdgaps-test-")
os.environ["OAAP_DATA_DIR"] = DATA
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services"))
sys.path.insert(0, os.path.join(HERE, "..", "platform"))

import appctl as a                                             # noqa: E402
import fleet_cmd as fc                                         # noqa: E402
import metrics_sender as ms                                    # noqa: E402

try:
    from jinja2 import Environment
except ImportError:                                            # pragma: no cover
    print("jinja2 fehlt -- pip install jinja2")
    sys.exit(1)

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:700]}")


def raises(fn, *x, **k):
    try:
        fn(*x, **k)
    except SystemExit:
        return a.LAST_DIE or "die"
    except Exception as exc:  # noqa: BLE001
        return str(exc)
    return ""


NOW = 1_765_000_000

print("=== A: Regeln ===")
ops = [{"id": f"c-op-{i}", "node": "n"} for i in range(10)]
own = {"id": "c-own", "node": "n", "for": "t-k"}
cut = fc.trim([own] + ops, 5, per_owner=1)
ok("trim: die letzten 5 und die eigene Zeile des Mandanten bleiben, Reihenfolge gleich",
   [c["id"] for c in cut] == ["c-own"] + [f"c-op-{i}" for i in range(5, 10)], cut)
cut = fc.trim([dict(own, id=f"c-own-{i}") for i in range(4)] + ops, 5, per_owner=2)
ok("trim: je Mandant nur die neuesten per_owner", [c["id"] for c in cut][:2] == ["c-own-2", "c-own-3"],
   cut)
ok("trim: ohne Besitzer wie bisher die letzten keep", fc.trim(ops, 3) == ops[-3:])

C1 = {"id": "c-20261220-00000001", "node": "n", "verb": "backup.tenant", "for": "t-k",
      "issued": fc.iso(NOW), "expires": fc.iso(NOW + 900), "args": {"tenant": "vuebung"}}
s1, ev = fc.settle([C1], {C1["id"]: {"node": C1["node"], "state": "accepted", "at": "x1", "text": "läuft"}}, NOW + 60)
ok("settle: neue Antwort -> ein Ereignis, Kopie in der Liste",
   ev and ev[0][1] == "accepted" and s1[0]["answer"]["state"] == "accepted", (ev, s1))
s2, ev = fc.settle(s1, {C1["id"]: {"node": C1["node"], "state": "accepted", "at": "x1", "text": "läuft"}}, NOW + 120)
ok("settle: dieselbe Antwort noch einmal -> nichts", ev == [] and s2 == s1, ev)
s3, ev = fc.settle(s2, {C1["id"]: {"node": C1["node"], "state": "done", "at": "x2", "text": "0.2 GB"}}, NOW + 180)
ok("settle: angenommen -> erledigt ist ein neues Ereignis",
   [e[1] for e in ev] == ["done"] and s3[0]["answer"]["text"] == "0.2 GB", ev)
C2 = dict(C1, id="c-20261220-00000002")
s4, ev = fc.settle([C2], {}, NOW + 600)
ok("settle: vor dem Ablauf ohne Antwort -> nichts", ev == [] and "silent" not in s4[0])
s5, ev = fc.settle(s4, {}, NOW + 900 + fc.SKEW + 1)
ok("settle: nach dem Ablauf einmal „keine Antwort“", [e[1] for e in ev] == ["keine Antwort"]
   and s5[0].get("silent"), ev)
s6, ev = fc.settle(s5, {}, NOW + 5000)
ok("settle: „keine Antwort“ nur einmal", ev == [], ev)
s7, ev = fc.settle(s6, {C2["id"]: {"node": C2["node"], "state": "done", "at": "x3"}}, NOW + 6000)
ok("settle: eine späte Antwort nach „keine Antwort“ wird noch festgehalten",
   [e[1] for e in ev] == ["done"], ev)
rows = fc.view(s3, {}, NOW + 99999)
ok("view: Flottendienst hat die Antwort vergessen -> Kopie aus der Liste",
   rows[0]["state"] == "done" and rows[0]["text"] == "0.2 GB", rows)
ok("judge fragt BUILT nicht mehr (toter Zweig weg)", "noch nicht (RFC-0089" not in
   io.open(fc.__file__, encoding="utf-8").read())

print("\n=== B: die Zentrale ===")
a.METRICS_SENDER_DIR = os.path.join(DATA, "metrics-sender")
a.FLEET_CMD_KEYS = os.path.join(DATA, "fleet", "command-keys.json")
a.FLEET_CMD_SENT = os.path.join(DATA, "fleet", "commands.json")
a.FLEET_CMD_LINKS = os.path.join(DATA, "fleet", "command-links.json")
a.FLEET_STATE = os.path.join(DATA, "fleet", "state.json")
a.FLEET_CMD_VIEW = os.path.join(DATA, "apps", "fleet-command-view.json")
a.APPS_DIR = os.path.join(DATA, "apps")
TENANTS = {"t-k": {"label": "kunde"}, "t-x": {"label": "fremd"}, "t-v": {"label": "vuebung"}}
a.load_tenants = lambda: TENANTS
AUD, TA = [], []
a.audit_fleet = lambda rec: AUD.append(rec)
a.audit_tenant = lambda *x, **k: TA.append((x, k))
a._dest_who = lambda: "jo"
a.fleet_node_name = lambda: "h"
SECRET = fc.new_secret()
a._write_json_private(a.FLEET_CMD_KEYS, {"knoten-a": {"secret": SECRET, "added": "x"},
                                         "knoten-b": {"secret": SECRET, "added": "x"}})
a.fleet_command_link("kunde", "knoten-a", "vuebung", True, "jo")
a.fleet_command_link("fremd", "knoten-a", "other", True, "jo")
a.fleet_command_link("kunde", "knoten-b", "vuebung", True, "jo")
TA.clear()
n = a.fleet_command_forget("knoten-a", "jo")
keys = a._read_json_file(a.FLEET_CMD_KEYS)
ok("L1: Schlüssel weg, zwei Verknüpfungen mit ihm",
   n == 2 and "knoten-a" not in keys and "knoten-b" in keys, (n, keys))
ok("L1: die Verknüpfung zu einem anderen Knoten bleibt",
   [(x["for"], x["node"]) for x in a.fleet_command_links()] == [("t-k", "knoten-b")])
ok("L1: Flottenprotokoll und Protokoll der betroffenen Mandanten hier",
   AUD[-1]["event"] == "command.key-remove" and AUD[-1]["links"] == 2
   and sorted(t[0][1] for t in TA) == ["t-k", "t-x"], (AUD[-1], TA))
ok("L1: unbekannter Knoten -> abgelehnt", "no command key" in raises(a.fleet_command_forget, "nix"))
ns = argparse.Namespace(action="remove", label="knoten-b", extra="", tenant="", via="")
buf = io.StringIO()
_old, sys.stdout = sys.stdout, buf
try:
    a.cmd_fleet_command(ns)
finally:
    sys.stdout = _old
ok("L1: CLI 'oaap fleet command remove <node>'", "removed" in buf.getvalue()
   and "knoten-b" not in (a._read_json_file(a.FLEET_CMD_KEYS) or {}), buf.getvalue())

# L5: orphans
a._write_json_private(a.FLEET_CMD_KEYS, {"knoten-a": {"secret": SECRET, "added": "x"}})
a._write_json_private(a.FLEET_CMD_LINKS, [
    {"for": "t-k", "node": "knoten-a", "tenant": "vuebung"},
    {"for": "t-gone", "node": "knoten-a", "tenant": "x"},
    {"for": "t-k", "node": "knoten-ohne", "tenant": "y"}])
CFG = a.METRICS_SENDER_DIR
ms.configure(CFG, "mqtts://hub.example.org", "u", "geheim", node="knoten-a")
ms.enable_command(CFG, NOW)
ms.set_tenant_accept(CFG, "vuebung", "instance.restart", True)
ms.set_tenant_accept(CFG, "weg", "instance.wake", True)
saved = dict(TENANTS)
a.load_tenants = lambda: {}
ok("L5: leere Mandantenliste (Lesefehler) -> nichts bereinigt",
   a.fleet_command_prune() == (0, 0) and len(a.fleet_command_links()) == 3
   and "weg" in ms.load_command(CFG)["tenants"])
a.load_tenants = lambda: saved
AUD.clear()
ok("L5: Verknüpfung ohne Mandant hier oder ohne Schlüssel weg, Freigabe ohne Mandant zu",
   a.fleet_command_prune() == (2, 1), AUD)
ok("L5: die gültige Verknüpfung bleibt", [(x["for"], x["node"]) for x in a.fleet_command_links()]
   == [("t-k", "knoten-a")])
ok("L5: die gültige Freigabe bleibt", ms.load_command(CFG)["tenants"] == {"vuebung": ["instance.restart"]},
   ms.load_command(CFG)["tenants"])
ok("L5: im Flottenprotokoll", [r["event"] for r in AUD].count("command.unlink") == 2
   and AUD[-1]["event"] == "command.tenant-refuse" and AUD[-1]["tenant"] == "weg", AUD)

# L2: the record of answers
CA = {"id": "c-20261220-0000000a", "node": "knoten-a", "verb": "instance.restart",
      "by": "anna (tenant_admin kunde, hub h)", "for": "t-k", "scope": "tenant:vuebung",
      "issued": fc.iso(NOW), "expires": fc.iso(NOW + 900), "args": {"instance": "vuebung-wiki"}}
CB = {"id": "c-20261220-0000000b", "node": "knoten-a", "verb": "ping", "by": "jo (server_admin, hub h)",
      "issued": fc.iso(NOW), "expires": fc.iso(NOW + 900), "args": {}}
a._write_json_private(a.FLEET_CMD_SENT, [CA, CB])
a._write_json_private(a.FLEET_STATE, {"nodes": {}, "commands": {
    CA["id"]: {"node": CA["node"], "state": "refused", "at": "t1", "text": "nicht freigegeben"},
    CB["id"]: {"node": CB["node"], "state": "done", "at": "t2", "text": "Version 0.1.527"}}})
AUD.clear()
TA.clear()
ok("L2: zwei neue Antworten festgehalten", a.fleet_command_settle(NOW + 60) == 2)
ok("L2: je Antwort eine Zeile command.answer",
   [(r["event"], r["id"], r["state"]) for r in AUD]
   == [("command.answer", CA["id"], "refused"), ("command.answer", CB["id"], "done")], AUD)
ok("L2: Besitzer-Kommando auch im Protokoll seines Mandanten, mit Rolle und Ergebnis",
   len(TA) == 1 and TA[0][0][:2] == ("fleet.command", "t-k") and TA[0][1]["role"] == "tenant_admin"
   and TA[0][1]["who"] == "anna" and TA[0][1]["result"] == "denied"
   and "abgelehnt" in TA[0][1]["detail"], TA)
ok("L2: Kopie der Antwort in der Liste der Zentrale",
   a._read_json_file(a.FLEET_CMD_SENT)[0]["answer"]["state"] == "refused")
ok("L2: der nächste Lauf hält nichts doppelt fest", a.fleet_command_settle(NOW + 120) == 0)

# L3: sending trims, but keeps the owner's rows
a.fleet_command_send.__globals__["_read_platform_env"] = lambda k: "key"
a.container_ip = lambda *x: "10.0.0.2"
a._fleet_cmd_entry = lambda node: "h"


class Cl:
    def __init__(self, *x, **k):
        pass

    def connect(self, key):
        pass

    def publish(self, topic, payload, retain=False):
        pass

    def close(self):
        pass


a.metrics_sender.Client = Cl
a.FLEET_CMD_KEEP = 5
a._write_json_private(a.FLEET_CMD_SENT, [])
a.ACTING_FOR = "anna"
own_cmd, _e = a.fleet_command_send("knoten-a", "instance.restart", 900, NOW,
                                   args={"instance": "vuebung-wiki"}, scope="tenant:vuebung",
                                   owner_for="t-k")
a.ACTING_FOR = None
for i in range(8):
    a.fleet_command_send("knoten-a", "ping", 900, NOW + i)
ids = [c["id"] for c in a._read_json_file(a.FLEET_CMD_SENT)]
ok("L3: nach 8 Pings bei keep=5 steht die Zeile des Besitzers noch da",
   len(ids) == 6 and ids[0] == own_cmd["id"], ids)
a.FLEET_CMD_KEEP = 200
v = a.fleet_command_view_write(now=NOW + 30)
ok("L3: die Sicht nimmt alle Zeilen der gekürzten Liste",
   len(v["hub"]["rows"]) == 6 and v["hub"]["rows"][-1]["id"] == own_cmd["id"], len(v["hub"]["rows"]))

print("\n=== C: die Schritte der Karte (L4) ===")

ms.disable_command(CFG)
a.metrics_sender.open_session = lambda d, *x, **k: (True, "ok")
for op in ("enable", "key", "add", "disable", "key-remove"):
    okk, msg = a.fleet_command_job({"op": op, "args": {}}, "tenant_admin", "anna", "t-k")
    ok(f"Besitzer darf nicht „{op}“", not okk and "Server-Admins" in msg, msg)
AUD.clear()
okk, msg = a.fleet_command_job({"op": "enable", "args": {}}, "server_admin", "jo")
ok("einschalten: an, nur ping und status.send", okk and ms.load_command(CFG)["accept"]
   == ["ping", "status.send"] and AUD[-1]["event"] == "command.enable", (msg, AUD))
out = {}
okk, msg = a.fleet_command_job({"op": "key", "args": {}}, "server_admin", "jo", out=out)
node, sec = fc.read_key_text(out.get("file", ""))
ok("Schlüssel zeigen: im Ergebnis, nicht in der Meldung, mit Protokollzeile",
   okk and node == "knoten-a" and sec == ms.load_command(CFG)["secret"]
   and sec not in msg and "OAAP-CMD1." not in msg and AUD[-1]["event"] == "command.key-show"
   and AUD[-1]["by"] == "jo", (msg, AUD[-1]))
raw = open(a.FLEET_CMD_VIEW, encoding="utf-8").read()
ok("Schlüssel zeigen: die Sicht der Seite nennt ihn nicht", sec not in raw)
a._write_json_private(a.FLEET_CMD_KEYS, {})
okk, msg = a.fleet_command_job({"op": "add", "args": {"text": "  " + out["file"][:40] + "\n"
                                                      + out["file"][40:] + " "}}, "server_admin", "jo")
ok("einfügen: Zeilenumbrüche egal, gespeichert", okk and (a._read_json_file(a.FLEET_CMD_KEYS) or {})
   .get("knoten-a", {}).get("secret") == sec and AUD[-1]["event"] == "command.key", msg)
okk, msg = a.fleet_command_job({"op": "add", "args": {"text": "OAAP-PAIR1.xyz"}}, "server_admin", "jo")
ok("einfügen: falscher Text -> abgelehnt mit Satz", not okk and "Kommandoschlüssel" in msg, msg)
okk, msg = a.fleet_command_job({"op": "key-remove", "args": {"node": "knoten-a"}}, "server_admin", "jo")
ok("entfernen über die Karte", okk and "knoten-a" not in (a._read_json_file(a.FLEET_CMD_KEYS) or {}),
   msg)
okk, msg = a.fleet_command_job({"op": "disable", "args": {}}, "server_admin", "jo")
ok("ausschalten: Geheimnis weg", okk and ms.load_command(CFG) is None
   and AUD[-1]["event"] == "command.disable", msg)
out = {}
okk, msg = a.fleet_command_job({"op": "key", "args": {}}, "server_admin", "jo", out=out)
ok("Schlüssel zeigen bei ausgeschalteten Kommandos: abgelehnt, nichts im Ergebnis",
   not okk and not out.get("file"), msg)
src_a = io.open(os.path.join(HERE, "..", "platform", "appctl.py"), encoding="utf-8").read()
disp = src_a.split('elif action == "fleet-command":')[1].split("elif action")[0]
ok("Ergebnisdatei 0600, Schlüssel nur bei Erfolg", "0o600" in disp
   and '**({"file": _out["file"]} if ok and _out.get("file") else {})' in disp)

print("\n=== D: die Seite ===")
APP_PY = os.path.join(HERE, "..", "platform", "services", "portal", "app.py")
src = io.open(APP_PY, encoding="utf-8").read()
tree = ast.parse(src)


def const(name):
    node = next(n for n in tree.body if isinstance(n, ast.Assign)
                and any(getattr(t, "id", "") == name for t in n.targets))
    return eval(compile(ast.Expression(node.value), APP_PY, "eval"), {})


SPOOL = os.path.join(DATA, "spool")
JOB = "0123456789abcdef0123456789abcdef"
jd = os.path.join(SPOOL, "jobs", JOB)
os.makedirs(jd)


def job(by, res):
    with open(os.path.join(jd, "meta.json"), "w") as f:
        json.dump({"by": by}, f)
    with open(os.path.join(jd, "result.json"), "w") as f:
        json.dump(res, f)


def shred(p):
    os.remove(p)


def read_json(p):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return None


import re                                                      # noqa: E402
mapi = types.SimpleNamespace(JOB_RE=re.compile(r"^[0-9a-f]{32}$"), SPOOL_DIR=SPOOL,
                             read_json=read_json, shred=shred)
ME = ["anna"]
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_cmd_key_ctx")
kns = {"management_api": mapi, "os": os, "json": json, "caller_name": lambda: ME[0]}
exec(compile(ast.Module(body=[fn], type_ignores=[]), APP_PY, "exec"), kns)
KEY = "OAAP-CMD1.abc"
job("anna", {"ok": True, "op": "key", "file": KEY, "message": "x"})
ok("Schlüssel: andere Person sieht ihn nicht", (ME.__setitem__(0, "bert") or True)
   and kns["_cmd_key_ctx"]("server_admin", JOB) == {"cmd_key": ""})
ME[0] = "anna"
ok("Schlüssel: kein Server-Admin -> nichts", kns["_cmd_key_ctx"]("tenant_admin", JOB) == {"cmd_key": ""})
ok("Schlüssel: der, der ihn wollte, sieht ihn", kns["_cmd_key_ctx"]("server_admin", JOB)
   == {"cmd_key": KEY})
left = read_json(os.path.join(jd, "result.json"))
ok("Schlüssel: danach aus dem Ergebnis gelöscht, Meldung bleibt",
   "file" not in left and left.get("ok") and KEY not in json.dumps(left), left)
ok("Schlüssel: Neuladen zeigt ihn nicht mehr", kns["_cmd_key_ctx"]("server_admin", JOB) == {"cmd_key": ""})
job("anna", {"ok": True, "op": "code", "file": KEY})
ok("Schlüssel: nur aus einem Auftrag „key“", kns["_cmd_key_ctx"]("server_admin", JOB) == {"cmd_key": ""})
ok("Seite ruft den Schlüssel-Kontext", '**_cmd_key_ctx(role, request.args.get("job", ""))' in src)

TEXT = const("CMD_VERB_TEXT")
base = {"cmd_text": TEXT, "cmd_help": const("CMD_VERB_HELP"), "cmd_state": const("CMD_STATE_TEXT"),
        "cmd_verbs": list(TEXT), "cmd_tenant_verbs": list(const("CMD_TENANT_VERBS")),
        "cmd_hub_tenants": ["kunde"], "is_server_admin": True}
BODY = Environment(autoescape=True).from_string(const("FLEET_CMD_BODY"))
off = {"me": "h", "node": {"on": False, "accept": [], "tenants": {}, "log": []}, "hub": None}
html = BODY.render(cv=off, cmd_key="", **base)
ok("aus: Knopf „Kommandos einschalten“", 'value="enable"' in html and "Kommandos einschalten" in html)
ok("ohne cmd_key: kein Schlüssel auf der Seite", "OAAP-CMD1." not in html and "textarea readonly" not in html)
html = BODY.render(cv=off, cmd_key=KEY, **base)
ok("mit cmd_key: einmal angezeigt, Hinweis zur Weitergabe", KEY in html and "Nur dieses eine Mal" in html)
html = BODY.render(cv=None, cmd_key=KEY, **dict(base, is_server_admin=False))
ok("kein Server-Admin: auch mit cmd_key nichts", KEY not in html)
on = {"me": "h", "node": {"on": True, "since": "x", "accept": ["ping"], "tenants": {}, "log": []},
      "hub": {"nodes": [], "links": [], "rows": []}}
html = BODY.render(cv=on, cmd_key="", **base)
ok("an: „Schlüssel zeigen“ und „ausschalten“", 'value="key"' in html and 'value="disable"' in html)
ok("Zentrale ohne Knoten: Formular zum Einfügen, keine Tabelle, keine Verknüpfung",
   'value="add"' in html and "noch keinen Kommandoschlüssel" in html
   and "Mandanten-Besitzer auf dieser Zentrale" not in html and 'value="link"' not in html, html[:1500])
on["hub"]["nodes"] = [{"name": "knoten-a", "accepts": ["ping", "instance.restart"], "seen": "x",
                       "tenants": {"vuebung": ["instance.restart"]},
                       "instances": {"vuebung": ["vuebung-wiki"]}}]
html = BODY.render(cv=on, cmd_key="", **base)
ok("je Knoten „Schlüssel entfernen“, mit Rückfrage", 'value="key-remove"' in html
   and "Verknüpfungen von Mandanten" in html)
ok("L9: Auswahllisten für Mandant und Instanz", 'list="cmdt-1"' in html
   and '<option value="vuebung">' in html and '<option value="vuebung-wiki" label="vuebung">' in html)
ok("mit Knoten: Verknüpfungen wieder da", "Mandanten-Besitzer auf dieser Zentrale" in html)
route = src.split("def fleet_command_act")[1]
ok("Route: die neuen Schritte nur für Server-Admin, vor der Verbprüfung",
   route.index('if role != "server_admin"') < route.index('("enable", "disable", "key", "add", "key-remove")')
   < route.index("if verb not in CMD_VERB_TEXT"))
ok("Route: der eingefügte Text ist begrenzt", 'request.form.get("text") or "")[:CMD_KEY_TEXT_MAX]' in route)

print(f"\n{'OK' if not fails else 'FEHLER'}: {fails} Fehler")
sys.exit(1 if fails else 0)

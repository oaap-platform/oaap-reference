#!/usr/bin/env python3
"""Dreizehnte Suchrunde (CS 1347, 0.1.565): fünf Lücken an Kopplung,
Kommandos und Rezeptläufen.

A  ein Kommando, das sich nicht prüfen lässt, wird abgelehnt oder verworfen
   und beendet nie den Lauf des Senders;
B  wer die Zentrale wechselt oder die Kopplung löst, hat die Kommandos aus;
C  der Eingang entfernt eine Zentrale ganz: Schlüssel, Recht auf Codes,
   Schlüssel ihrer Knoten; andere Zentralen bleiben;
D  die Tür /fleet/pair/* lehnt ohne Auftrag ab, was sicher scheitert, lässt
   einen Anruf zur Zeit warten und zählt auch den beschäftigten Knoten;
E  ein Rezeptlauf und eine Anfrage gehören dem Mandanten, nicht dem Kürzel.

Braucht kein Docker. Aufruf: python3 -W ignore test/test_round13.py
"""
import ast
import contextlib
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-r13-")
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services"))
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services", "portal"))
sys.path.insert(0, os.path.join(HERE, "..", "platform"))

import appctl as a                                             # noqa: E402
import fleet_cmd as fc                                         # noqa: E402
import fleet_pair as fp                                        # noqa: E402
import metrics_sender as ms                                    # noqa: E402
import recipe_view as rv                                       # noqa: E402

fails = 0
NOW = int(time.time())


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail != "":
        print(f"      {str(detail)[:600]}")


def refused(fn, *x, **k):
    try:
        fn(*x, **k)
    except (fp.Refusal, a.tenant_build.Refusal) as exc:
        return str(exc)
    return ""


print("=== A: kaputte Kommandos ===")
SEC = fc.new_secret()


class Client:
    def __init__(self):
        self.out = []

    def publish(self, t, p, retain=False):
        self.out.append(json.loads(p))


def handle(*payloads):
    d, c = tempfile.mkdtemp(), Client()
    n = ms.handle_commands(c, {"node": "n1", "root": "oaap-node"}, d,
                           {"secret": SEC, "accept": ["ping"], "tenants": {}},
                           [(t, p) for t, p in payloads], NOW, "x")
    return n, c.out, ms.command_log(d)


good = fc.make("n1", "ping", {}, "Hub", SEC, NOW)
GOOD = (fc.cmd_topic("e", "n1", good["id"]), json.dumps(good).encode())
BASE = {"id": "c-20261225-00000001", "verb": "ping"}
T = "oaap-fleet/control/e/cmd/n1/" + BASE["id"]
for name, bad, state in (
        ("Umlaut in der Signatur", json.dumps({**BASE, "sig": "ü"}).encode(), "refused"),
        ("einzelnes Surrogat", json.dumps({**BASE, "sig": "x", "by": "\ud800"}).encode(), "refused"),
        ("endlos geschachtelt", b"[" * 16000, "ignored"),
        ("zu groß", b'{"id":"' + b"x" * 20000 + b'"}', "ignored")):
    try:
        n, out, log = handle((T, bad), GOOD)
    except Exception as exc:  # noqa: BLE001
        n, out, log = -1, [], repr(exc)
    ok(f"A {name}: {state}, das gute danach läuft",
       n >= 1 and out[-1]["state"] == "done" and log[0]["verdict"] == state, (n, out, log))
ok("A Kopplungsdatei endlos geschachtelt: beschädigt",
   "beschädigt" in refused(fp.decode, fp.PREFIX + fp.base64.urlsafe_b64encode(b"[" * 6000).decode()))

print("\n=== B: Wechsel der Zentrale ===")
root = tempfile.mkdtemp()
for k, v in {"METRICS_SENDER_DIR": "s", "METRICS_DIR": "m", "FLEET_PAIR_DIR": "p",
             "APPS_DIR": "apps"}.items():
    setattr(a, k, os.path.join(root, v))
a.FLEET_PAIR_FILE = os.path.join(root, "p", "pair.json")
a.FLEET_PAIR_VIEW = os.path.join(root, "apps", "fleet-pair-view.json")
a.FLEET_CMD_VIEW = os.path.join(root, "apps", "cmd-view.json")
a.FLEET_LOG = os.path.join(root, "apps", "log.jsonl")
os.makedirs(a.APPS_DIR)
a.fleet_node_name = lambda: "entry1"
a.has_profile = lambda p: False
a.load_external = lambda: "entry.example"
a.audit_tenant = lambda *x, **k: None
if a.__dict__.get("fcntl") is None and sys.platform == "win32":
    @contextlib.contextmanager
    def _tx():                       # Windows kennt die Dateisperre nicht
        d = a._pair_load()
        try:
            yield d
        finally:
            a._pair_save(d)
    a._pair_tx = _tx
PLACE = {"https": "e.example", "broker": "mqtts://e.example:8883", "fp": "ab" * 32}
fp.post = lambda *x, **k: (200, {"ok": True, "broker": PLACE["broker"], "user": "u", "secret": "s"})


def pair(hub):
    text, _r = fp.make_node_code(hub, "e1", PLACE, "g" * 32, "n1", time.time())
    return a.fleet_pair_apply(text)


pair("huba")
first = ms.enable_command(a.METRICS_SENDER_DIR, NOW)[0]["secret"]
msg = pair("huba")
ok("B dieselbe Zentrale neu gekoppelt: Kommandos bleiben",
   (ms.load_command(a.METRICS_SENDER_DIR) or {}).get("secret") == first and "Kommandos" not in msg, msg)
msg = pair("hubb")
ok("B andere Zentrale: Kommandos aus, die Meldung sagt es",
   ms.load_command(a.METRICS_SENDER_DIR) is None and "Kommandos sind aus" in msg, msg)
ms.enable_command(a.METRICS_SENDER_DIR, NOW)
msg = a.fleet_pair_unpair()
ok("B Lösen: Kommandos aus", ms.load_command(a.METRICS_SENDER_DIR) is None
   and "ausgeschaltet" in msg, msg)

print("\n=== C: Zentrale am Eingang entfernen ===")
state = {"hubs": {"huba": {"secret": "a" * 32, "operator": "op-a"},
                  "hubb": {"secret": "b" * 32, "operator": "op-b"},
                  "entry1": {"secret": "c" * 32, "direct": True}},
         "nodes": {"n1": {"hub": "huba"}, "n2": {"hub": "hubb"}},
         "offers": [{"token": "t", "expires": NOW + 900, "replace": "huba"},
                    {"token": "u", "expires": NOW + 900}]}
gone = []
nodes, kids = fp.drop_hub(state, "huba", NOW, "entry1", lambda h: ["op-a", "key-n1", "key-alt"],
                          gone.append)
ok("C Knoten und alle Schlüssel dieser Zentrale", nodes == ["n1"]
   and gone == ["op-a", "key-n1", "key-alt"], (nodes, gone))
ok("C andere Zentrale, ihr Knoten und das freie Angebot bleiben",
   set(state["hubs"]) == {"hubb", "entry1"} and list(state["nodes"]) == ["n2"]
   and len(state["offers"]) == 1, state)
code, _r = fp.make_node_code("huba", "entry1", PLACE, "a" * 32, "neu", NOW)
ok("C ihr Code gilt nicht mehr", "ungültig" in refused(
    fp.claim_node, state, {"code": code, "node": "neu"}, NOW, "entry1", lambda *x: [],
    lambda *x: ("k", "s"), lambda k: None))
ok("C unbekannte Zentrale und der Knoten selbst: abgelehnt",
   "nicht gekoppelt" in refused(fp.drop_hub, state, "huba", NOW, "entry1", lambda h: [], print)
   and "selbst" in refused(fp.drop_hub, state, "entry1", NOW, "entry1", lambda h: [], print))
state["offers"].append({"token": fp.digest("tok"), "expires": NOW + 900})
fp.claim_entry(state, {"token": "tok", "hub": "huba"}, NOW, "entry1", lambda h: ("op2", "s"), "b")
ok("C neu gekoppelt: gilt wieder, die Wache sieht sie wieder",
   "huba" in state["hubs"] and "huba" not in state["gone"], state)
with a._pair_tx() as d:
    d["entry"] = {"hubs": {"huba": {"secret": "a" * 32, "operator": "op-a"}}, "nodes": {}}
calls = []
a._pair_identity = lambda op, env=None, stdin=None: (calls.append((op, env)),
                                                     ["op-a"] if op == "hub" else True)[1]
r = a.fleet_pair_job({"op": "hub-remove", "args": {"hub": "huba"}}, "server_admin", "jo")
ok("C über das Portal: Schlüssel widerrufen, gespeichert", r[0] and "1 Schlüssel" in r[1]
   and calls[-1] == ("revoke", {"OAAP_P_KID": "op-a"}) and not a._pair_load()["entry"]["hubs"], (r, calls))
ok("C nur der Server-Admin", not a.fleet_pair_job(
    {"op": "hub-remove", "args": {"hub": "huba"}}, "tenant_admin", "x")[0])

print("\n=== D: die Tür ===")
VIEW = {"is_entry": True, "hubs": [{"name": "huba"}], "offers": 0, "paired": [{"node": "n1"}]}
code, _r = fp.make_node_code("huba", "entry1", PLACE, "a" * 32, "n1", NOW)
other, _r = fp.make_node_code("hubz", "entry1", PLACE, "a" * 32, "n1", NOW)
old, _r = fp.make_node_code("huba", "entry1", PLACE, "a" * 32, "n1", NOW - 2000)
D = fp.door_problem
ok("D kein Eingang: sofort nein", "keine Kopplungen" in D("claim", {"code": code}, {"is_entry": False}, NOW)
   and D("claim", {"code": code}, None, NOW))
ok("D gültige Anrufe gehen durch", not D("claim", {"code": code}, VIEW, NOW)
   and not D("entry", {"token": "x", "hub": "h"}, dict(VIEW, offers=1), NOW)
   and not D("revoke", {"hub": "huba", "ts": NOW}, VIEW, NOW)
   and not D("unpair", {"node": "n1", "key": "k"}, VIEW, NOW))
ok("D was sicher scheitert, nicht", all((
    D("claim", {"code": other}, VIEW, NOW), D("claim", {"code": old}, VIEW, NOW),
    D("claim", {}, VIEW, NOW), D("entry", {"token": "x"}, VIEW, NOW),
    D("revoke", {"hub": "hubz", "ts": NOW}, VIEW, NOW), D("revoke", {"hub": "huba"}, VIEW, NOW),
    D("unpair", {"node": "n9", "key": "k"}, VIEW, NOW), D("unpair", {"node": "n1"}, VIEW, NOW))))

SRC = open(os.path.join(HERE, "..", "platform", "services", "portal", "app.py"), encoding="utf-8").read()
tree = ast.parse(SRC)
want = {"fleet_pair_door", "_pair_call", "_pair_slot", "_pair_clean"}
body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in want]
for n in body:
    n.decorator_list = [x for x in n.decorator_list if "post" not in ast.dump(x)]
counted, queued, results = [], [], []


class Req:
    content_length = 100

    @staticmethod
    def get_json(silent=True):
        return {"code": code, "node": "n1"}


class Mgmt:
    @staticmethod
    def enqueue(*x, **k):
        queued.append(x)
        return "rid"


@contextlib.contextmanager
def busy():
    yield False


spool = tempfile.mkdtemp()
env = {"contextlib": contextlib, "os": os, "json": json, "fleet_pair": fp, "_time": time,
       "fcntl": getattr(a, "fcntl", None), "SPOOL_DIR": spool, "SPOOL_QUEUE": spool,
       "management_api": Mgmt, "request": Req, "PAIR_WAIT_SECONDS": 1, "PAIR_BODY_MAX": 16384,
       "PAIR_FILE_MAX": fp.MAX_TEXT, "FLEET_PAIR_VIEW": "",
       "PAIR_DOOR_FIELDS": {"claim": ("code", "node", "classes")}, "_client_ip": lambda: "1.2.3.4",
       "_deploy_blocked": lambda k: len(counted) >= 5, "_deploy_failed": counted.append,
       "_deploy_succeeded": lambda k: counted.clear(), "_read_json": lambda p: dict(VIEW),
       "_pair_wait": lambda rid, s: results.pop(0) if results else None}
exec(compile(ast.Module(body=body, type_ignores=[]), "portal", "exec"), env)      # noqa: S102
door = env["fleet_pair_door"]
open(os.path.join(spool, "rid.json"), "w").close()
r = door("claim")
ok("D beschäftigter Knoten: 503, zurückgezogen und gezählt", r[1] == 503 and len(counted) == 1
   and not os.path.exists(os.path.join(spool, "rid.json")), (r, counted))
r = door("claim")
ok("D keine Antwort: 504 und gezählt", r[1] == 504 and len(counted) == 2, r)
slot, env["_pair_slot"] = env["_pair_slot"], busy
n = len(queued)
r = door("claim")
ok("D ein anderer wartet schon: 503, kein Auftrag", r[1] == 503 and len(queued) == n
   and len(counted) == 3, r)
env["_pair_slot"] = slot
env["_read_json"] = lambda p: {"is_entry": False}
r = door("claim")
ok("D kein Eingang: 403, kein Auftrag", r[1] == 403 and len(queued) == n, r)
door("claim")
ok("D danach gebremst", door("claim")[1] == 429)
counted.clear()
Req.content_length = None
ok("D ohne Länge: 411", door("claim")[1] == 411)
Req.content_length = 10 ** 6
ok("D zu groß: 413", door("claim")[1] == 413)
if env["fcntl"] or sys.platform != "win32":
    import fcntl
    env["fcntl"] = fcntl
    with slot() as one, slot() as two:
        ok("D der Platz ist einmal da", one and not two)
    with slot() as again:
        ok("D und danach wieder frei", again)

print("\n=== E: Läufe und Anfragen gehören dem Mandanten ===")
A, B = "aaaa", "bbbb"
TEN = {A: {"label": "neu", "created": "2026-01-01T00:00:00+00:00",
           "label_since": "2026-06-01T00:00:00+00:00", "former_labels": []},
       B: {"label": "kunde", "created": "2026-07-01T00:00:00+00:00"}}
a.load_tenants = lambda: TEN
own = a._recipe_record_tenant
ok("E die Kennung zählt, nicht das Kürzel", own({"tid": A, "label": "kunde", "created": "2026-05"}) == A)
ok("E Kennung eines gelöschten Mandanten: niemand", own({"tid": "weg", "label": "kunde", "created": "2027"}) == "")
ok("E alter Lauf vor dem neuen Mandanten: niemand", own({"label": "kunde", "created": "2026-05-01"}) == "")
ok("E alter Lauf des heutigen Mandanten: seiner", own({"label": "kunde", "created": "2026-08-01"}) == B)
ok("E Kürzel erst später angenommen: nicht seiner", own({"label": "neu", "created": "2026-05-01"}) == "")

os.makedirs(a.RECIPE_RUN_DIR, exist_ok=True)


def run_file(rid, **kw):
    st = {"id": rid, "kind": "recipe", "recipe": "x", "label": "kunde", "state": "paused",
          "steps": [], "params": {}, "created": "2026-05-01T00:00:00+00:00", **kw}
    a.tenant_build.save_state(a.RECIPE_RUN_DIR, st)
    return st


ids = ["r-20260501t000000-kunde", "r-20260801t000000-kunde", "r-20260502t000000-kunde"]
open_state = sorted(a.tenant_build.OPEN_STATES)[0]
run_file(ids[0], state=open_state)
ok("E ein offener Lauf des früheren Mandanten sperrt den neuen nicht", a._recipe_run_open(B) is None)
run_file(ids[1], created="2026-08-01T00:00:00+00:00", tid=B, state=open_state)
run_file(ids[2], tid=A)
ok("E der eigene offene Lauf zählt", (a._recipe_run_open(B) or {}).get("id") == ids[1])
for undo in (False, True):
    ok(f"E fremder Lauf für den tenant_admin abgelehnt (Rücknahme: {undo})",
       "own tenant only" in refused(a._recipe_load, ids[0], "tenant_admin", B, undo)
       and "own tenant only" in refused(a._recipe_load, ids[2], "tenant_admin", B, undo))
ok("E auch der Betreiber wendet ihn nicht auf den neuen Mandanten an",
   "earlier tenant" in refused(a._recipe_load, ids[0], "root"))
del TEN[B]
ok("E umbenannt: der eigene Lauf sagt es", "renamed" in refused(a._recipe_load, ids[2], "tenant_admin", A))
TEN[B] = {"label": "kunde", "created": "2026-07-01T00:00:00+00:00"}
a.recipe_request.all_requests = lambda r: [
    {"id": "q1", "label": "kunde", "created": "2026-05-01"},
    {"id": "q2", "label": "kunde", "created": "2026-05-01", "tid": B}]
a.recipe_request.is_open = lambda r: True
ok("E offene Anfragen nur die eigenen", [r["id"] for r in a._recipe_requests_open("kunde")] == ["q2"])
a.RECIPE_VIEW = os.path.join(a.APPS_DIR, "recipe-view.json")
a.tenant_recipe_view_write()
with open(a.RECIPE_VIEW, encoding="utf-8") as f:
    view = json.load(f)
ok("E die Seite: Läufe nur die eigenen", [r["id"] for r in rv.runs_for(view, "kunde")] == [ids[1]]
   and [r["id"] for r in rv.runs_for(view, "neu")] == [ids[2]], [(r["id"], r["label"]) for r in view["runs"]])
ok("E die Seite: Anfragen nur die eigenen", [r["id"] for r in rv.requests_for(view, "kunde")] == ["q2"])
ok("E der Betreiber sieht die verwaiste Anfrage beschriftet",
   any(r["label"] == "kunde (nicht mehr da)" for r in rv.open_requests(view)), rv.open_requests(view))

print(f"\n{'OK' if not fails else 'FEHLER'}: {fails} Fehler")
sys.exit(1 if fails else 0)

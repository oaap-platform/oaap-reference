#!/usr/bin/env python3
"""Suchrunde 25 (0.1.584): Fachrollen je Mandant, und was ein Paket im
Inneren der Plattform erreicht.

    Ein Paket in EINEM Mandanten aendert keine Rolle eines anderen.
    Ein zweiter Eintrag ohne Einschraenkung hebt sie nicht still auf.
    Ein Mandant ohne eigene Erklaerung liest die von vor 0.1.584 weiter.
    Neue Daten, Ereignisse und Schluessel nennt die Rahmenregel.

Aufruf: python3 test/test_round25.py
"""
import copy
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-round25-")
for p in ("platform", "platform/services"):
    sys.path.insert(0, os.path.join(HERE, "..", p))
import appctl as m               # noqa: E402
import authorization as az       # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}" + (f"  {detail}" if not cond else ""))


BASE = {"objects": [{"key": "doc", "title": "Doc", "activities": ["read", "delete"],
                     "fields": [{"key": "team", "context": "Team"}]}],
        "role_templates": [{"key": "reader", "title": "Reader", "grants": [
            {"object": "doc", "activities": ["read"], "team": "$context"}]}]}
WIDE = copy.deepcopy(BASE)
WIDE["role_templates"][0]["grants"][0]["activities"] = ["read", "delete"]
TWICE = copy.deepcopy(BASE)
TWICE["role_templates"][0]["grants"].append({"object": "doc", "activities": ["read"]})


def build(st, tid):
    rid = az.create_role(st, tid, "crm", "reader", "Leser")
    cid = az.create_collection(st, tid, "Alle", [rid])
    az.assign(st, tid, cid, "u-" + tid, {"team": ["t1"]})


print("Je Mandant")
st = az.empty_state()
for t in ("A", "B"):
    az.register(st, t, "crm", "1.0.0", BASE)
    build(st, t)
before = az.effective(st, "B", "crm", "u-B")
ok("A nimmt eine weitere Fassung an", az.register(st, "A", "crm", "9.0.0", WIDE)[0] == "additive")
ok("die Rechte in B bleiben", az.effective(st, "B", "crm", "u-B") == before)
ok("in A gelten die neuen", "delete" in az.effective(st, "A", "crm", "u-A")[0]["activities"])
ok("das echte Update geht in B ohne Rueckfrage",
   az.register(st, "B", "crm", "1.0.1", BASE)[0] == "unchanged"
   and az.registered(st, "B", "crm")["version"] == "1.0.1")
kind, _r, impact = az.register(st, "A", "crm", "1.0.1", BASE)
ok("in A nennt die Rueckfrage nur A", kind == "destructive" and list(impact) == ["A"], impact)
az.withdraw(st, "A", "crm", confirm=True)
ok("zurueckgezogen in A, nicht in B", not az.registered(st, "A", "crm")
   and az.registered_apps(st, "B") == ["crm"])
try:
    az.register(st, "", "crm", "1", BASE)
    ok("ohne Mandant: abgelehnt", False)
except az.AuthzError:
    ok("ohne Mandant: abgelehnt", True)

print("Zweiter Eintrag fuer dasselbe Objekt")
ok("ohne Einschraenkung: nicht 'unchanged'", az.compare(BASE, TWICE)[0] == "destructive",
   az.compare(BASE, TWICE))
ok("und zurueck auch nicht", az.compare(TWICE, BASE)[0] == "destructive")
ok("gleiche Eintraege in anderer Reihenfolge: unchanged", az.compare(TWICE, dict(
    TWICE, role_templates=[dict(TWICE["role_templates"][0], grants=list(reversed(
        TWICE["role_templates"][0]["grants"])))]))[0] == "unchanged")
ok("widened nennt beides", az.widened(BASE, WIDE) == ["grant:reader:doc.delete"]
   and az.widened(BASE, TWICE) == ["restriction:reader:doc.read"], az.widened(BASE, TWICE))
new = copy.deepcopy(BASE)
new["role_templates"].append(dict(copy.deepcopy(WIDE["role_templates"][0]), key="chief"))
ok("eine neue Vorlage erweitert keine bestehende Rolle", az.widened(BASE, new) == [])

print("Stand von vor 0.1.584")
old = az.empty_state()
del old["tenant_declarations"]
old["declarations"]["crm"] = {"version": "1.0.0", "registered": "", "declaration": BASE}
build(old, "B")
ok("die alte Erklaerung gilt weiter", len(az.effective(old, "B", "crm", "u-B")) == 1)
ok("B wird mit ihr verglichen", az.register(copy.deepcopy(old), "B", "crm", "2", WIDE)[0] == "additive")
ok("ein Mandant ohne die App nicht", az.register(old, "C", "crm", "2", TWICE)[0] == "new")
ok("dieselbe Fassung bekommt B als eigene", az.register(old, "B", "crm", "1.0.0", BASE)[0] == "unchanged"
   and "crm" in old["tenant_declarations"]["B"])
ok("die alte bleibt unberuehrt", old["declarations"]["crm"]["declaration"] == BASE)

print("Rahmenregel: Daten im Zwilling")
B = [{"direction": "consumes", "type_key": "Kunde", "role": "", "group_key": "", "fields": ["name"]},
     {"direction": "contributes", "type_key": "Ticket", "role": "contributor", "group_key": "x.y", "fields": []}]
idx = [{"key": k, "aliases": a} for k, a in (("Kunde", ["Customer"]), ("Ticket", []), ("Person", []))]
reach = lambda man: m.data_widenings(B, m._manifest_reach(man, idx, B))      # noqa: E731
same = {"consumes": [{"type": "Customer", "fields": ["name"]}],
        "contributes": [{"type": "ticket", "role": "contributor", "group": "x.y"}]}
ok("dasselbe wie bisher: nichts", reach(same) == [], reach(same))
ok("weniger als bisher: nichts", reach({}) == [])
ok("ein neuer Typ", reach(dict(same, consumes=same["consumes"] + [{"type": "Person"}])) == ["reads Person"])
ok("alle Felder statt einem", reach(dict(same, consumes=[{"type": "Kunde"}])) == ["reads more of Kunde: every field"])
ok("Eigentuemer statt Beitrag", reach(dict(same, contributes=[{"type": "Ticket"}])) == ["writes Ticket as its owner"])
ok("ein eigener, noch unbekannter Typ zaehlt nicht", reach(
    {"data_model": {"object_types": [{"key": "Neu"}]}, "contributes": [{"type": "Neu"}]}) == [])
ok("Unsinn im Manifest wirft nicht", reach({"consumes": ["x", {}, {"type": 5}]}) == ["reads 5"])

print("Rahmenregel: der ganze Satz")
m.has_profile = lambda p: p == "store"
m._store_running = lambda: True
m.model_bindings_of = lambda name: B
m.model_type_index = lambda: idx
m._authz_registered = lambda t, a: BASE
inst = {"app_id": "crm", "version": "1.0.0", "channel": "test", "routes": [{"path": "/", "roles": ["user"]}],
        "events": {"subscribes": [{"type": "a.b"}]}}
man = {"app": {"id": "crm", "version": "1.0.1"}, "routes": [{"path": "/", "roles": ["user"]}],
       "consumes": [{"type": "Person"}], "events": {"subscribes": [{"type": "a.b"}, {"type": "c.d"}]},
       "people": {"invite": True}, "authorization": WIDE}
hard, confirm = m.envelope_review(inst, man, "crm-test")
text = "\n".join(confirm)
ok("Daten, Ereignis, Schluessel und Rollen werden genannt", not hard and len(confirm) == 4 and all(
    x in text for x in ("reads Person", "c.d", "invites people", "grant:reader:doc.delete")), confirm)
ok("in Produktion zaehlt die Rollenaenderung hier nicht (sie ist dort der normale Weg)",
   len(m.envelope_review(dict(inst, channel="production"), man, "crm")[1]) == 3)
ok("ein Paket ohne Neues: nichts", m.envelope_review(inst, dict(
    app=man["app"], routes=man["routes"], events={"subscribes": [{"type": "a.b"}]},
    authorization=BASE), "crm-test") == ([], []))
m._store_running = lambda: False
ok("ohne Antwort des Speichers: nicht still durch",
   any("cannot be compared" in x for x in m.envelope_review(inst, man, "crm-test")[1]))
new_notes = "\n".join(m.sideload_envelope(man))
ok("eine neue Instanz per Hochladen nennt Daten und Schluessel",
   "reads Person" in new_notes and "invites people" in new_notes, new_notes)
src = open(os.path.join(HERE, "..", "platform", "appctl.py"), encoding="utf-8").read()
calls = [ln for ln in src.splitlines() if "envelope_review(" in ln and "def " not in ln]
ok("jeder Weg nennt die Instanz", len(calls) == 5 and all(ln.count(",") >= 3 for ln in calls), calls)

print("ALLE PASS" if not fails else f"{fails} FAIL")
sys.exit(1 if fails else 0)

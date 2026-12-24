#!/usr/bin/env python3
"""Kommandos: Nachricht bei Misserfolg (RFC-0089 §11 L6, 0.1.528; §11.6, 0.1.529/0.1.530).

A  die Regel: abgelehnt, fehlgeschlagen und „keine Antwort“ ergeben eine
   Nachricht, angenommen und erledigt nicht; „keine Antwort“ sagt, dass
   niemand abgelehnt hat; Besitzer-Kommandos nennen ihren Mandanten;
B  die Zentrale: der minütliche Abgleich legt je Misserfolg genau eine
   Nachricht in den Ausgang -- an den Mandanten des Besitzers, sonst an
   den Knoten; ein inzwischen gelöschter Mandant fällt an den Knoten; der
   nächste Lauf schickt nichts doppelt;
C  der Katalog: Typ command.failed, Betrieb, Geltung Mandant (der Knoten
   hört das Kommando eines Mandanten nur, wenn er es ausdrücklich will),
   Seite /flotte, Betreff und Text der Mail;
D  nur Neues (§11.6): ein Kommando, dessen Ablauf länger als NOTICE_LATE
   zurückliegt, wird festgehalten, aber nicht mehr gemeldet -- der erste
   Abgleich nach dem Update von einer Fassung vor 0.1.527 schickt keine
   alten Antworten als Mail.
E  eine Mail je Kommando (§11.6, 0.1.530): kommt nach „keine Antwort“ noch
   eine Ablehnung (der Knoten war weg und lehnt bei der Rückkehr
   „abgelaufen“ ab), wird sie festgehalten, aber nicht noch einmal gemeldet.

Braucht kein Docker und keinen Knoten. Aufruf: py -3 -W ignore test/test_fleet_cmd_notice.py
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = tempfile.mkdtemp(prefix="oaap-cmdnotice-test-")
os.environ["OAAP_DATA_DIR"] = DATA
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services"))
sys.path.insert(0, os.path.join(HERE, "..", "platform"))

import appctl as a                                             # noqa: E402
import fleet_cmd as fc                                         # noqa: E402
import notify                                                  # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:700]}")


NOW = 1_765_000_000
CA = {"id": "c-20261220-000000a1", "node": "knoten-a", "verb": "instance.restart",
      "by": "anna (tenant_admin kunde, hub h)", "for": "t-k", "scope": "tenant:vuebung",
      "issued": fc.iso(NOW), "expires": fc.iso(NOW + 900), "args": {"instance": "vuebung-wiki"}}
CB = {"id": "c-20261220-000000b1", "node": "knoten-a", "verb": "backup.run",
      "by": "jo (server_admin, hub h)", "issued": fc.iso(NOW), "expires": fc.iso(NOW + 900),
      "args": {}}
CC = {"id": "c-20261220-000000c1", "node": "knoten-b", "verb": "ping",
      "by": "jo (server_admin, hub h)", "issued": fc.iso(NOW), "expires": fc.iso(NOW + 900),
      "args": {}}
CD = {"id": "c-20261220-000000d1", "node": "knoten-a", "verb": "ping",
      "by": "jo (server_admin, hub h)", "issued": fc.iso(NOW), "expires": fc.iso(NOW + 900),
      "args": {}}
CE = dict(CA, id="c-20261220-000000e1", **{"for": "t-weg"})

print("=== A: die Regel ===")
n = fc.notice(CA, "refused", "nicht freigegeben")
ok("abgelehnt -> Nachricht an den Mandanten des Besitzers",
   n and n["for"] == "t-k" and n["kurz"] == "instance.restart an knoten-a: abgelehnt", n)
ok("abgelehnt: Text nennt Ziel, Grund, Absender, Kennung",
   all(s in n["text"] for s in ("instance.restart (vuebung-wiki)", "Grund: nicht freigegeben",
                                "Gesendet von: anna", CA["id"])), n["text"])
n = fc.notice(CB, "failed", "Platte voll")
ok("fehlgeschlagen -> Nachricht an den Knoten (kein Mandant)", n and n["for"] == ""
   and "fehlgeschlagen" in n["kurz"], n)
n = fc.notice(CC, "keine Antwort")
ok("keine Antwort -> Nachricht, die nicht von Ablehnung spricht",
   n and "nicht geantwortet" in n["text"] and "heißt nicht, dass er abgelehnt hat" in n["text"]
   and "Grund:" not in n["text"], n and n["text"])
ok("angenommen und erledigt -> keine Nachricht",
   fc.notice(CD, "done", "x") is None and fc.notice(CD, "accepted") is None)
ok("kein Kommando -> keine Nachricht", fc.notice(None, "failed") is None)
ok("kurz passt in den Betreff (höchstens 80 Zeichen)",
   len(fc.notice(dict(CA, verb="v" * 90), "failed")["kurz"]) <= 80)

print("\n=== B: die Zentrale ===")
a.FLEET_CMD_SENT = os.path.join(DATA, "fleet", "commands.json")
a.FLEET_STATE = os.path.join(DATA, "fleet", "state.json")
a.APPS_DIR = os.path.join(DATA, "apps")
a.METRICS_SENDER_DIR = os.path.join(DATA, "metrics-sender")
a.load_tenants = lambda: {"t-k": {"label": "kunde"}, "node": {"label": "node"}}
a.default_tenant_id = lambda: "node"
a.audit_fleet = lambda rec: None
a.audit_tenant = lambda *x, **k: None
SENT = []
real_event = a.notify_event
a.notify_event = lambda *x, **k: SENT.append((x, k))
a._write_json_private(a.FLEET_CMD_SENT, [CA, CB, CC, CD, CE])
a._write_json_private(a.FLEET_STATE, {"nodes": {}, "commands": {
    CA["id"]: {"node": CA["node"], "state": "refused", "at": "t1", "text": "nicht freigegeben"},
    CB["id"]: {"node": CB["node"], "state": "failed", "at": "t2", "text": "Platte voll"},
    CD["id"]: {"node": CD["node"], "state": "done", "at": "t3", "text": "pong"},
    CE["id"]: {"node": CE["node"], "state": "failed", "at": "t4", "text": "weg"}}})
ok("Abgleich: fünf Ereignisse (vier Antworten, eine ohne Antwort)",
   a.fleet_command_settle(NOW + 900 + fc.SKEW + 1) == 5)
got = {k["key"]: x for x, k in SENT}
ok("vier Nachrichten, keine für erledigt", len(SENT) == 4
   and f"command/{CD['id']}/done" not in got, sorted(got))
ok("alle vom Typ command.failed", all(x[0] == "command.failed" for x, _k in SENT), SENT)
ok("Besitzer-Kommando -> an den Mandanten t-k", got.get(f"command/{CA['id']}/refused", ("", "?"))[1]
   == "t-k", got)
ok("Kommando des Betreibers -> an den Knoten",
   got.get(f"command/{CB['id']}/failed", ("", "?"))[1] == "", got)
ok("keine Antwort -> an den Knoten",
   got.get(f"command/{CC['id']}/keine Antwort", ("", "?"))[1] == "", got)
ok("Mandant inzwischen gelöscht -> an den Knoten statt an niemanden",
   got.get(f"command/{CE['id']}/failed", ("", "?"))[1] == "", got)
ok("Text und kurz aus der Regel",
   [k for x, k in SENT if k["key"].startswith(f"command/{CA['id']}")][0]["kurz"]
   == "instance.restart an knoten-a: abgelehnt")
SENT.clear()
ok("der nächste Lauf schickt nichts doppelt",
   a.fleet_command_settle(NOW + 2000) == 0 and SENT == [], SENT)
a._write_json_private(a.FLEET_STATE, {"nodes": {}, "commands": {
    CC["id"]: {"node": CC["node"], "state": "failed", "at": "t9", "text": "zu spät"}}})
ok("späte Antwort nach „keine Antwort“: festgehalten ...", a.fleet_command_settle(NOW + 2100) == 1)
ok("... aber keine zweite Nachricht (§11.6, eine Mail je Kommando)", SENT == [], SENT)

# the real outbox: one file, for the tenant
a.notify_event = real_event
a.NOTIFY_OUTBOX_DIR = os.path.join(DATA, "notify", "outbox")
a._events_to_sender = lambda item: None
name = a.notify_event("command.failed", "t-k", kurz="ping an n: abgelehnt", text="x",
                      key="command/c1/refused")
with open(os.path.join(a.NOTIFY_OUTBOX_DIR, name), encoding="utf-8") as f:
    item = json.load(f)
ok("echter Ausgang: eine Datei für den Mandanten, Typ bekannt",
   item["type"] == "command.failed" and item["tenant"] == "t-k", item)

print("\n=== C: der Katalog ===")
d = notify.CATALOGUE.get("command.failed") or {}
ok("im Katalog: Betrieb, Ereignis (keine Lage)",
   d.get("category") == "operations" and d.get("matter") is False, d)
ok("Geltung Mandant: der Knoten hört das Kommando eines Mandanten nur auf ausdrücklichen Wunsch",
   d.get("scope") == "tenant", d)
node_scope = notify.scope_of(None, True)
lists, _tpl = notify.route_for(node_scope, "command.failed", True, from_tenant=True)
ok("Knoten ohne eigene Zeile für den Typ hört den Mandanten nicht mit", lists == [], lists)
lists, _tpl = notify.route_for(node_scope, "command.failed", True)
ok("Kommando des Betreibers: der Pflichtverteiler des Knotens", lists == [notify.mandatory_name(True)],
   lists)
ok("Link in der Mail führt zur Seite Flotte", a.NOTIFY_PAGES.get("command.failed") == "/flotte")
subj = notify.expand(d["subject"].replace("{mandant}", "{knoten}"),
                     {"knoten": "hub.example", "kurz": "ping an n: keine Antwort"})
ok("Betreff beim Knoten", subj == "[hub.example] Kommando ohne Erfolg: ping an n: keine Antwort", subj)
body = notify.body("command.failed", "event", {"knoten": "hub.example", "mandant": "Kunde"},
                   fc.notice(CA, "refused", "nicht freigegeben")["text"], "https://h/flotte")
ok("Mail: Titel, Mandant, Grund, Link",
   all(s in body for s in (d["title"], "Mandant: Kunde", "Grund: nicht freigegeben",
                           "Im Portal: https://h/flotte")), body)
ok("keine kritische Wichtigkeit", notify.importance_headers("command.failed", "event") == {})

print("\n=== D: nur Neues (§11.6) ===")
exp = NOW + 900
ok("kurz nach dem Ablauf: noch eine Nachricht",
   fc.notice(CB, "failed", "x", exp + fc.NOTICE_LATE) is not None)
ok("länger als NOTICE_LATE nach dem Ablauf: keine Nachricht mehr",
   fc.notice(CB, "failed", "x", exp + fc.NOTICE_LATE + 1) is None)
ok("„keine Antwort“ zu einem alten Kommando: keine Nachricht",
   fc.notice(CC, "keine Antwort", "", exp + 5 * 86400) is None)
ok("ohne lesbaren Ablauf, mit Zeit: keine Nachricht",
   fc.notice(dict(CB, expires="?"), "failed", "x", NOW) is None)
ok("ohne Zeit: wie bisher (reine Regel)", fc.notice(CB, "failed", "x") is not None)
# the hub's settle after an upgrade from 0.1.526: old entries without `answer`
OLD = [dict(CB, id="c-20261205-000000f1"), dict(CC, id="c-20261205-000000f2"),
       dict(CD, id="c-20261205-000000f3")]
a.notify_event = lambda *x, **k: SENT.append((x, k))
SENT.clear()
a._write_json_private(a.FLEET_CMD_SENT, OLD)
a._write_json_private(a.FLEET_STATE, {"nodes": {}, "commands": {
    OLD[0]["id"]: {"node": OLD[0]["node"], "state": "refused", "at": "t1", "text": "nicht freigegeben"},
    OLD[2]["id"]: {"node": OLD[2]["node"], "state": "done", "at": "t3", "text": "pong"}}})
later = exp + 15 * 86400
ok("erster Abgleich nach dem Update: alles festgehalten (Antwort, Antwort, keine Antwort)",
   a.fleet_command_settle(later) == 3)
ok("... aber keine einzige Nachricht", SENT == [], SENT)
kept = a._read_json_file(a.FLEET_CMD_SENT)
ok("... die Antworten stehen in der Liste, der Altfall ist als still markiert",
   kept[0].get("answer", {}).get("state") == "refused" and kept[1].get("silent")
   and kept[2].get("answer", {}).get("state") == "done", kept)
ok("der nächste Lauf: nichts mehr", a.fleet_command_settle(later + 60) == 0 and SENT == [])

print("\n=== E: eine Mail je Kommando (§11.6) ===")
ok("Ablehnung nach „keine Antwort“: keine zweite Nachricht",
   fc.notice(dict(CC, silent=fc.iso(exp + 60)), "refused", "abgelaufen", exp + 3600) is None)
ok("... auch nicht „fehlgeschlagen“",
   fc.notice(dict(CC, silent=fc.iso(exp + 60)), "failed", "x", exp + 3600) is None)
ok("Ablehnung ohne vorheriges „keine Antwort“: weiter eine Nachricht",
   fc.notice(CC, "refused", "abgelaufen", exp + 60) is not None)
# the measurement of 2026-12-20 on the hub: a node away for an hour
GONE = dict(CC, id="c-20261220-000000f9")
SENT.clear()
a._write_json_private(a.FLEET_CMD_SENT, [GONE])
a._write_json_private(a.FLEET_STATE, {"nodes": {}, "commands": {}})
ok("Ablauf ohne Antwort: festgehalten", a.fleet_command_settle(exp + 180) == 1)
ok("... genau eine Nachricht „keine Antwort“", len(SENT) == 1
   and "keine Antwort" in str(SENT[0][1].get("kurz")), SENT)
a._write_json_private(a.FLEET_STATE, {"nodes": {}, "commands": {
    GONE["id"]: {"node": GONE["node"], "state": "refused", "at": "t9", "text": "abgelaufen"}}})
ok("Rückkehr nach einer Stunde, Ablehnung „abgelaufen“: festgehalten",
   a.fleet_command_settle(exp + 3700) == 1)
ok("... aber keine zweite Nachricht", len(SENT) == 1, SENT)
kept = a._read_json_file(a.FLEET_CMD_SENT)
ok("... die Ablehnung steht in der Liste", kept[0].get("answer", {}).get("state") == "refused"
   and kept[0].get("silent"), kept)

print(f"\n{'OK' if not fails else 'FEHLER'}: {fails} Fehler")
sys.exit(1 if fails else 0)

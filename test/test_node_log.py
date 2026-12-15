"""Das Knotenprotokoll (oaap.core.tenant 1.36, Vorprüfung V12, 0.1.519).

    python3 test/test_node_log.py

Was hier gehalten wird:

1. Ein Neustart-Ereignis steht weiter im Protokoll JEDES Mandanten (1.7),
   jetzt mit derselben Kennung `event` und `scope: "node"` in jeder Zeile;
   zwei Ereignisse haben zwei Kennungen.
2. Die `instance.*`-Einträge (nur der eigene Mandant) tragen keine Kennung.
3. `node_log`: jedes knotenweite Ereignis genau einmal, ohne Mandant;
   Mandanten-Einträge fehlen; ältere Zeilen ohne Kennung (`reboot.*` mit
   gleicher Zeit, Aktion, Gegenstand, Text, Absender) zählen als eines.
4. `collapse`: die Gesamtsicht macht daraus EINE Zeile „alle Mandanten (n)“
   an der Stelle der ersten; andere Zeilen bleiben, Reihenfolge bleibt; ein
   Ereignis in nur einem Protokoll bleibt unverändert.
5. Das Portal zeigt den Abschnitt „Knotenprotokoll“ auf der Gesundheit und
   fasst auf der Mandantenseite zusammen; das Image enthält das Modul.
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = tempfile.mkdtemp(prefix="oaap-nodelog-test-")
os.environ["OAAP_DATA_DIR"] = DATA
sys.path.insert(0, os.path.join(HERE, "..", "platform"))
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services", "portal"))

import appctl as m                                            # noqa: E402
import node_log_view as nl                                    # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {detail}")


TENANTS = {"t-a": {"label": "a"}, "t-b": {"label": "b"}, "t-c": {"label": "c"}}
m.load_tenants = lambda: TENANTS
m._notify_from_audit = lambda *a, **k: None


def lines():
    with open(m.TENANT_LOG, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


# 1 + 2 ----------------------------------------------------------------------
m._care_announce([("reboot.planned", "manual", "2026-12-16 04:15, normal"),
                  ("reboot.cancelled", "manual", "über die Zentrale")],
                 who="joerg", role="server_admin")
m._care_announce([("instance.protected", "a-wiki", "bis 2026-12-20")],
                 only_tenant="t-a")
L = lines()
planned = [e for e in L if e["action"] == "reboot.planned"]
cancelled = [e for e in L if e["action"] == "reboot.cancelled"]
ok("1: reboot.planned stands in every tenant's log",
   sorted(e["tenant"] for e in planned) == ["t-a", "t-b", "t-c"], planned)
ok("1: one event id across the three lines, scope node",
   len({e.get("event") for e in planned}) == 1 and planned[0].get("event")
   and all(e.get("scope") == "node" for e in planned), planned)
ok("1: two events, two ids",
   planned[0]["event"] != cancelled[0]["event"], (planned[0], cancelled[0]))
prot = [e for e in L if e["action"] == "instance.protected"]
ok("2: instance.protected only in its tenant, no event id",
   len(prot) == 1 and prot[0]["tenant"] == "t-a"
   and "event" not in prot[0] and "scope" not in prot[0], prot)

# 3 --------------------------------------------------------------------------
newest_first = list(reversed(L))
node = nl.node_log(newest_first)
ok("3: node log has each node-wide event once, newest first",
   [e["action"] for e in node] == ["reboot.cancelled", "reboot.planned"], node)
ok("3: node log rows name no tenant",
   all("tenant" not in e and "tenant_label" not in e for e in node), node)
legacy = [{"when": "2026-12-01T03:00:00+00:00", "who": "root", "role": "root",
           "action": "reboot.started", "tenant": t, "tenant_label": t,
           "subject": "kernel", "result": "ok", "detail": "6.12.115"}
          for t in ("t-a", "t-b")]
other = {"when": "2026-12-01T02:00:00+00:00", "who": "anna", "role": "tenant_admin",
         "action": "user.create", "tenant": "t-a", "tenant_label": "a",
         "subject": "bob", "result": "ok"}
node2 = nl.node_log(legacy + [other])
ok("3: legacy reboot lines without id count as one event; tenant entries absent",
   len(node2) == 1 and node2[0]["action"] == "reboot.started", node2)
ok("3: limit counts events", len(nl.node_log(newest_first, limit=1)) == 1)

# 4 --------------------------------------------------------------------------
mixed = [other] + newest_first
col = nl.collapse(mixed)
acts = [e["action"] for e in col]
ok("4: overview has one row per node-wide event, other rows kept in order",
   acts == ["user.create", "instance.protected", "reboot.cancelled", "reboot.planned"], acts)
row = [e for e in col if e["action"] == "reboot.planned"][0]
ok("4: the row says 'alle Mandanten (3)'",
   row["tenant_label"] == "alle Mandanten (3)" and row.get("collapsed"), row)
single = [dict(legacy[0])]
ok("4: an event in only one log stays as it is",
   nl.collapse(single) == single, nl.collapse(single))
ok("4: legacy lines of two tenants collapse too",
   len(nl.collapse(legacy)) == 1
   and nl.collapse(legacy)[0]["tenant_label"] == "alle Mandanten (2)")

# 5 --------------------------------------------------------------------------
PORTAL = os.path.join(HERE, "..", "platform", "services", "portal")
src = open(os.path.join(PORTAL, "app.py"), encoding="utf-8").read()
dock = open(os.path.join(PORTAL, "Dockerfile"), encoding="utf-8").read()
ok("5: health page has the section and its jump mark",
   'id="knotenprotokoll"' in src and "<h2>Knotenprotokoll</h2>" in src
   and 'href="#knotenprotokoll"' in src)
ok("5: health route passes the node log",
   "nodelog=node_log_view.node_log(" in src)
ok("5: tenant overview collapses",
   "entries=node_log_view.collapse(" in src)
ok("5: the image carries the module", "portal/node_log_view.py" in dock)

print()
print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)

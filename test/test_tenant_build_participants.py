"""Teilnehmer im Portal (RFC-0055 §19, Stufe 2).

    python3 test/test_tenant_build_participants.py

A. Kern: die Liste eines Aufbaus aus dem Portal liegt im Auftragsordner;
   Teilnehmer eines Aufbaus sperren / entsperren / loeschen, jedes Konto
   fuer sich (T5, T6); ein befoerdertes Konto bleibt; ein API-Schluessel
   haelt nur sein Konto.
B. add-batch (T7): ein bestehender Mandant, Namen auf dem ganzen Knoten
   frei, kein Realm (T8), keine Liste -> nichts angelegt; ein tenant_admin
   nur im eigenen Mandanten (Koeder: fremder Mandant in der Anfrage).
C. Die Liste als ZIP: je Teilnehmer eine Seite (T3), Felder maskiert; die
   Liste einer Kohorte bekommt keine.
D. Die Seiten: Aufbau mit Teilnehmern, Liste genau einmal, Passwort zu
   kurz, Loeschen nur mit getippter Zahl, fremde Herkunft; Benutzer ->
   Teilnehmer anlegen, der Mandant eines tenant_admin kommt nie aus dem
   Formular; eine fremde Liste holt niemand.
"""
import csv
import io
import json
import os
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:600]}")


os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-participants-")
sys.path.insert(0, os.path.join(ROOT, "platform", "services"))
sys.path.insert(0, os.path.join(ROOT, "platform"))
import tenant_build as tb                                      # noqa: E402
import appctl as a                                             # noqa: E402

# ------------------------------------------------- a node's identity, faked
USERS = {}
KEYS = set()
LOG = []
AUDIT = []


def brief():
    return {n: {"tenant": u["tenant"], "roles": list(u["roles"])} for n, u in USERS.items()}


def create(body):
    LOG.append(("create", body["username"]))
    if body["username"] in USERS:
        return 409, {"error": "existiert"}
    if body["username"] == "bruch-tn03":
        return 500, {"error": "identity weg"}
    USERS[body["username"]] = {"tenant": body["tenant"], "roles": body["roles"],
                               "active": True, "body": dict(body)}
    return 201, {"ok": True}


def delete(user):
    LOG.append(("delete", user))
    if user not in USERS:
        return 404, {"error": "Benutzer nicht gefunden."}
    if user in KEYS:
        return 409, {"error": f"Gültige API-Schlüssel — zuerst entziehen: {user}"}
    del USERS[user]
    return 200, {"ok": True}


def set_active(user, active):
    LOG.append(("active" if active else "lock", user))
    if user not in USERS:
        return 404, {"error": "Benutzer nicht gefunden."}
    USERS[user]["active"] = bool(active)
    return 200, {"ok": True}


a.identity_users_brief = brief
a.identity_user_create = create
a.identity_user_delete = delete
a.identity_user_set_active = set_active
a.identity_assignable_roles = lambda: ["support", "admin", "keyuser", "user",
                                       "guest", "tenant_admin", "server_admin"]
a.audit_tenant = lambda action, tenant, **k: AUDIT.append((action, tenant, k))
a.ensure_default_tenant = lambda: "t-default"
a.load_external = lambda: "knoten.example"
TENANTS = {"t-kurs": {"label": "kurs"}, "t-fremd": {"label": "fremd"},
           "t-realm": {"label": "realm", "idp": {"connector": "kc"}}}
a.load_tenants = lambda: TENANTS

# ------------------------------------------------------------------ A
print("A. Kern")
os.makedirs(a.JOBS_DIR, exist_ok=True)
rid = "a" * 32
os.makedirs(os.path.join(a.JOBS_DIR, rid), exist_ok=True)
ok("Liste eines Portal-Auftrags: handout.csv im Auftragsordner",
   a._job_handout(rid) == os.path.join(a.JOBS_DIR, rid, "handout.csv"))
ok("Koeder: keine oder eine fremde Auftragskennung -> keine Liste",
   a._job_handout("") is None and a._job_handout("../../etc") is None
   and a._job_handout("b" * 32) is None)
SEEN = {}


def fake_start(pid, params, who, role, handout=None):
    SEEN["handout"] = handout
    return {"id": "b-1", "state": "done", "steps": []}


real_start = a.tenant_build_start
a.tenant_build_start = fake_start
okj, msg, _bid = a.tenant_build_job({"op": "start", "args": {"profile": "schulung",
                                                             "params": {"label": "k"}}},
                                    "server_admin", "betreiber", rid)
ok("der Start aus dem Portal reicht den Auftragsordner als Ort der Liste weiter",
   okj and SEEN["handout"] == a._job_handout(rid), (msg, SEEN))
a.tenant_build_start = real_start
ok("ein tenant_admin baut nicht (auch nicht die Teilnehmer-Knoepfe)",
   a.tenant_build_job({"op": "participants", "args": {"build": "b-1", "do": "lock"}},
                      "tenant_admin", "tom", rid)[0] is False)

# a build that made three participants
state = {"id": "b-20261219t100000-kurs", "profile": "schulung", "label": "kurs",
         "state": "done", "created": "2026-12-19T10:00:00Z", "by": "betreiber",
         "steps": [{"id": "t", "type": "tenant.create", "state": "done",
                    "made": ["tenant:t-kurs"]},
                   {"id": "tn", "type": "accounts.batch", "state": "done",
                    "made": ["account:kurs-tn01", "account:kurs-tn02", "account:kurs-tn03"],
                    "handouts": [os.path.join(a.JOBS_DIR, rid, "handout.csv")]}]}
os.makedirs(a.BUILD_DIR, exist_ok=True)
tb.save_state(a.BUILD_DIR, state)
for n in ("kurs-tn01", "kurs-tn02", "kurs-tn03"):
    USERS[n] = {"tenant": "t-kurs", "roles": ["user"], "active": True}
USERS["kurs-chef"] = {"tenant": "t-kurs", "roles": ["tenant_admin"], "active": True}
ok("die Teilnehmer eines Aufbaus: genau die aus `made`",
   a.build_participants(state) == ["kurs-tn01", "kurs-tn02", "kurs-tn03"])
LOG.clear()
rows = a.tenant_build_participants(state["id"], "delete", "betreiber", "server_admin",
                                   dry=True)
ok("Vorschau: nennt alle drei, aendert nichts",
   [r["user"] for r in rows] == ["kurs-tn01", "kurs-tn02", "kurs-tn03"] and not LOG, LOG)
rows = a.tenant_build_participants(state["id"], "lock", "betreiber", "server_admin")
ok("sperren: alle drei gesperrt, die Verwaltung nicht angefasst",
   all(not USERS[n]["active"] for n in ("kurs-tn01", "kurs-tn02", "kurs-tn03"))
   and USERS["kurs-chef"]["active"] and all(r["ok"] for r in rows), rows)
rows = a.tenant_build_participants(state["id"], "unlock", "betreiber", "server_admin")
ok("entsperren: alle drei wieder aktiv",
   all(USERS[n]["active"] for n in ("kurs-tn01", "kurs-tn02", "kurs-tn03")))
USERS["kurs-tn02"]["roles"] = ["user", "tenant_admin"]
KEYS.add("kurs-tn03")
AUDIT.clear()
rows = a.tenant_build_participants(state["id"], "delete", "betreiber", "server_admin")
by = {r["user"]: r for r in rows}
ok("T6: jedes Konto fuer sich -- tn01 geloescht, das befoerderte tn02 bleibt "
   "(genannt), tn03 mit API-Schluessel bleibt mit dem Grund von identity",
   "kurs-tn01" not in USERS and "kurs-tn02" in USERS and "kurs-tn03" in USERS
   and by["kurs-tn01"]["ok"] and not by["kurs-tn02"]["ok"]
   and "tenant_admin" in by["kurs-tn02"]["note"]
   and "API-Schlüssel" in by["kurs-tn03"]["note"], rows)
good, text = a.participants_sentence(rows, "delete")
ok("Ergebnis: eine Zeile oben, darunter jedes abgelehnte Konto",
   not good and text.startswith("1 von 3 Teilnehmerkonten gelöscht")
   and "kurs-tn02" in text and "kurs-tn03" in text, text)
ok("Pruefspur: eine Zeile, Ergebnis teilweise",
   AUDIT and AUDIT[-1][0] == "tenant.build.participants"
   and AUDIT[-1][2]["result"] == "partial", AUDIT)
rows = a.tenant_build_participants(state["id"], "delete", "betreiber", "server_admin",
                                   dry=True)
ok("ein schon geloeschtes Konto gilt als erledigt",
   next(r for r in rows if r["user"] == "kurs-tn01")["note"] == "gibt es nicht mehr")
try:
    a.tenant_build_participants(state["id"], "drop", "betreiber", "server_admin")
    ok("Koeder: ein unbekanntes Verb wird abgelehnt", False)
except tb.Refusal:
    ok("Koeder: ein unbekanntes Verb wird abgelehnt", True)
USERS["kurs-tn02"]["roles"] = ["user"]
KEYS.clear()

# ------------------------------------------------------------------ B
print("B. add-batch (T7)")
WORK = tempfile.mkdtemp(prefix="oaap-add-batch-")
path = os.path.join(WORK, "liste.csv")
LOG.clear()
okb, msg, made = a.user_add_batch("t-kurs", {"to": "3", "deactivate_after": "1d",
                                             "delete_after": "14d"},
                                  path, "betreiber", "server_admin")
# the default prefix <label>-tn: kurs-tn02/03 exist from section A
ok("Koeder: Namen des Bereichs bestehen auf dem Knoten -> abgelehnt, keiner angelegt",
   not okb and "kurs-tn02" in msg and not [x for x in LOG if x[0] == "create"]
   and not os.path.exists(path), (msg, LOG))
okb, msg, made = a.user_add_batch("t-kurs", {"prefix": "kurs-neu", "to": "3",
                                             "display_name": "TN {nn}",
                                             "deactivate_after": "1d",
                                             "delete_after": "14d"},
                                  path, "betreiber", "server_admin")
rows = list(csv.DictReader(open(path, encoding="utf-8")))
body = USERS.get("kurs-neu01", {}).get("body", {})
ok("drei Konten kurs-neu01..03, Liste mit Name, Anzeigename, Passwort, Adresse",
   okb and made == ["kurs-neu01", "kurs-neu02", "kurs-neu03"] and len(rows) == 3
   and rows[1]["display_name"] == "TN 02" and len(rows[0]["password"]) >= 12
   and rows[0]["address"] == "https://kurs.knoten.example/", (msg, rows))
ok("jedes Konto: Mandant, Rolle user, Wechselzwang, beide Fristen",
   body.get("tenant") == "t-kurs" and body.get("roles") == ["user"]
   and body.get("must_change_password") is True and body.get("deactivate_at")
   and body.get("delete_at") > body.get("deactivate_at"), body)
import re  # noqa: E402
ok("§19.15: lesbare Bloecke, jedes anders, ohne 0/1/i/l/o",
   all(re.fullmatch(r"(?:[a-hj-km-np-z2-9]{4}-){2}[a-hj-km-np-z2-9]{4}", r["password"]) for r in rows)
   and len({r["password"] for r in rows}) == 3 and "password_stays" not in rows[0], rows)
kp = os.path.join(WORK, "bleibt.csv")
okb, msg, _m = a.user_add_batch("t-kurs", {"prefix": "kb", "to": "2", "keep_password": "true"},
                                kp, "betreiber", "server_admin")
ok("§19.15 Koeder: bleibt ohne Frist -> keiner angelegt, keine Liste",
   not okb and "kb01" not in USERS and not os.path.exists(kp), msg)
okb, msg, _m = a.user_add_batch("t-kurs", {"prefix": "kb", "to": "2", "keep_password": "true",
                                           "deactivate_after": "1d"}, kp, "betreiber", "server_admin")
krows = list(csv.DictReader(open(kp, encoding="utf-8")))
ok("§19.15: bleibt mit Frist -> kein Wechselzwang, Sperrdatum gesetzt, in der Pruefspur vermerkt",
   okb and USERS["kb01"]["body"]["must_change_password"] is False
   and USERS["kb01"]["body"].get("deactivate_at") and krows[0].get("password_stays") == "yes"
   and "Passwort bleibt" in json.dumps(AUDIT, default=str, ensure_ascii=False), (msg, krows))
ok("kein Passwort in Pruefspur oder Satz",
   rows[0]["password"] not in json.dumps(AUDIT, default=str) and rows[0]["password"] not in msg)
okb, msg, _m = a.user_add_batch("t-kurs", {"prefix": "x", "to": "2"}, path,
                                "betreiber", "server_admin")
ok("Liste ueber eine vorhandene Datei abgelehnt", not okb and "gibt es schon" in msg, msg)
okb, msg, _m = a.user_add_batch("t-kurs", {"prefix": "y", "to": "2"}, None,
                                "betreiber", "server_admin")
ok("ohne Ort fuer die Liste: abgelehnt, keiner angelegt",
   not okb and "y01" not in USERS, msg)
okb, msg, _m = a.user_add_batch("t-realm", {"prefix": "r", "to": "2"},
                                os.path.join(WORK, "r.csv"), "betreiber", "server_admin")
ok("T8: Mandant mit eigenem Realm abgelehnt", not okb and "Realm" in msg and "r01" not in USERS, msg)
okb, msg, _m = a.user_add_batch("t-kurs", {"prefix": "z", "to": "2", "roles": "tenant_admin"},
                                os.path.join(WORK, "z.csv"), "betreiber", "server_admin")
ok("Koeder: tenant_admin als Teilnehmerrolle abgelehnt", not okb and "tenant_admin" in msg, msg)
okb, msg, made = a.user_add_batch("t-kurs", {"prefix": "bruch-tn", "to": "4"},
                                  os.path.join(WORK, "b.csv"), "betreiber", "server_admin")
lst = list(csv.DictReader(open(os.path.join(WORK, "b.csv"), encoding="utf-8")))
ok("Abbruch bei Konto 3: zwei angelegt, beide in der Liste, Satz nennt den Halt",
   not okb and made == ["bruch-tn01", "bruch-tn02"] and len(lst) == 2
   and "bruch-tn03" in msg, (msg, made))
# the spool door: who and where from the ACTOR's record
a.acting_tenant = lambda actor, requested="": (
    ("t-kurs", "tenant_admin", "") if not requested or requested == "t-kurs"
    else (None, "tenant_admin", "a tenant_admin acts only in their own tenant"))
rid2 = "c" * 32
os.makedirs(os.path.join(a.JOBS_DIR, rid2), exist_ok=True)
okj, msg = a.user_batch_job({"op": "add", "args": {"tenant": "t-fremd", "prefix": "f",
                                                   "to": "2"}}, rid2, "tom")
ok("Koeder: tenant_admin nennt einen fremden Mandanten -> abgelehnt, keiner angelegt",
   not okj and "own tenant" in msg and "f01" not in USERS, msg)
okj, msg = a.user_batch_job({"op": "add", "args": {"prefix": "eigen", "to": "2"}},
                            rid2, "tom")
ok("tenant_admin im eigenen Mandanten: angelegt, Liste im Auftragsordner",
   okj and USERS.get("eigen01", {}).get("tenant") == "t-kurs"
   and os.path.isfile(os.path.join(a.JOBS_DIR, rid2, "handout.csv")), msg)
ok("die Konten tragen den, der handelte (nicht den Knoten)", a.COHORT_ACTOR is None)

# ------------------------------------------------------------------ C
print("C. Die Liste als ZIP")
sys.path.insert(0, os.path.join(ROOT, "platform", "services", "portal"))
import management_api as mg                                    # noqa: E402
raw = ("username,display_name,password,address\r\n"
       "kurs-tn01,<b>Anna</b>,Abc123xyz,https://kurs.example/\r\n"
       "kurs-tn02,Ben,Def456uvw,https://kurs.example/\r\n").encode()
html = mg.handout_sheets(raw).decode()
ok("T3: eine Seite je Teilnehmer, mit Seitenumbruch",
   html.count("<section>") == 2 and "break-after:page" in html)
ok("Felder maskiert (ein Anzeigename ist fremder Text)",
   "<b>Anna</b>" not in html and "&lt;b&gt;Anna&lt;/b&gt;" in html)
ok("Name, Startpasswort und Adresse auf der Seite",
   "kurs-tn02" in html and "Def456uvw" in html and "https://kurs.example/" in html)
ok("die Liste einer Kohorte (andere Spalten) bekommt keine Seiten",
   mg.handout_sheets(b"seat,username,password\r\ns1,u,p\r\n") is None)
blob, enc = mg.handout_zip(raw, "")
names = zipfile.ZipFile(io.BytesIO(blob)).namelist()
kept = mg.handout_sheets(b"username,display_name,password,address,password_stays\r\nk1,K,abcd-efgh-jkmn,,yes\r\n").decode()
ok("§19.15 Zettel: wer nicht wechselt, liest nichts von einem Wechsel",
   "bis zum Ende des Kurses" in kept and "eigenes Passwort" not in kept and "Startpasswort" not in kept
   and "eigenes Passwort" in html)
ok("ZIP ohne Passwort: handout.csv und zettel.html", names == ["handout.csv", "zettel.html"]
   and enc is False, names)
try:
    import pyzipper                                            # noqa: F401
    blob, enc = mg.handout_zip(raw, "geheim-genug")
    ok("ZIP mit Passwort: AES, beide Dateien", enc and len(blob) > 100)
except ImportError:
    print("SKIP  ZIP mit Passwort (pyzipper fehlt hier; im Container vorhanden)")

# ------------------------------------------------------------------ D
print("D. Die Seiten")
import build_view as bv                                        # noqa: E402
d = bv.detail(state)
ok("Aufbau-Seite: Teilnehmer und Liste im Auftragsordner erkannt",
   d["participants"] == ["kurs-tn01", "kurs-tn02", "kurs-tn03"]
   and d["handouts"] == [{"job": rid}], d["handouts"])
d2 = bv.detail(dict(state, steps=[dict(state["steps"][1], handouts=["/home/op/k.csv"])]))
ok("eine Liste der Kommandozeile: als Pfad genannt, nie abholbar",
   d2["handouts"] == [{"path": "/home/op/k.csv"}])

import app as portal                                          # noqa: E402
TMP = tempfile.mkdtemp(prefix="oaap-participants-page-")
VF = os.path.join(TMP, "build-view.json")
portal.BUILD_VIEW_FILE = VF
json.dump({"schema": "0.1", "profiles": [], "builds": [state]}, open(VF, "w"))
mg.SPOOL_DIR = TMP
for d_ in ("queue", "jobs"):
    os.makedirs(os.path.join(TMP, d_), exist_ok=True)
QUEUED = []
mg.CTX["queue"] = lambda r, name, payload, wait: QUEUED.append(dict(payload, _rid=r))
WHO = {"role": "server_admin", "tenant": "t-default"}
portal.caller_roles = lambda: {WHO["role"]}
portal.caller_scope = lambda: (WHO["role"], WHO["tenant"])
portal.host_tenant_scope = lambda host: (None, True)
portal.require_user_admin = lambda: None
portal._tenant_choices = lambda: [{"id": "t-kurs", "label": "kurs", "name": "Kurs"}]
portal.tenant_label = lambda tid: {"t-kurs": "kurs"}.get(tid, tid)
c = portal.app.test_client()
H = {"X-OAAP-User": "betreiber", "X-OAAP-Roles": "server_admin"}
jdir = os.path.join(TMP, "jobs", rid)
os.makedirs(jdir, exist_ok=True)
open(os.path.join(jdir, "handout.csv"), "wb").write(raw)

t = c.get("/aufbau/" + state["id"], headers=H).get_data(as_text=True)
ok("Aufbau-Seite: Karte Teilnehmer, Liste bereit, drei Knoepfe",
   "3 Teilnehmerkonten" in t and "Teilnehmerliste holen" in t
   and "Teilnehmer sperren" in t and "Teilnehmer entsperren" in t
   and "Teilnehmer löschen" in t, t[:3000])
r = c.post(f"/aufbau/{state['id']}/liste", headers=H, data={"job": rid, "password": "kurz"})
ok("Passwort unter 8 Zeichen: nichts abgeholt",
   r.status_code == 302 and "err=" in r.headers["Location"]
   and os.path.isfile(os.path.join(jdir, "handout.csv")))
r = c.post(f"/aufbau/{state['id']}/liste", headers=dict(H, Origin="http://boese.example"),
           data={"job": rid})
ok("Koeder: fremde Herkunft holt die Liste nicht",
   r.status_code == 403 and os.path.isfile(os.path.join(jdir, "handout.csv")))
r = c.post(f"/aufbau/{state['id']}/liste", headers=H, data={"job": "d" * 32})
ok("Koeder: eine Auftragskennung, die nicht zu diesem Aufbau gehoert -> nichts",
   r.status_code == 302 and r.headers["Location"].endswith("/aufbau"))
r = c.post(f"/aufbau/{state['id']}/liste", headers=H, data={"job": rid})
z = zipfile.ZipFile(io.BytesIO(r.data)) if r.status_code == 200 else None
ok("die Liste: ZIP mit CSV und Zetteln, unverschluesselt so gekennzeichnet",
   z is not None and z.namelist() == ["handout.csv", "zettel.html"]
   and r.headers.get("X-OAAP-Handout") == "unencrypted"
   and r.headers.get("Cache-Control") == "no-store", r.status_code)
ok("danach ist sie auf dem Knoten weg, der Abruf vermerkt (wer, wann)",
   not os.path.exists(os.path.join(jdir, "handout.csv"))
   and mg.handout_fetched(rid)["by"] == "betreiber"
   and any(q["action"] == "tenant-build" and q["op"] == "handout-note" for q in QUEUED))
r = c.post(f"/aufbau/{state['id']}/liste", headers=H, data={"job": rid})
ok("ein zweites Holen: nichts, mit Satz", r.status_code == 302 and "err=" in r.headers["Location"])
t = c.get("/aufbau/" + state["id"], headers=H).get_data(as_text=True)
ok("die Seite sagt: geholt am <Datum Uhrzeit> UTC von betreiber",
   "geholt am 20" in t and " UTC von betreiber" in t and "T" not in t.split("geholt am ")[1][:16])
QUEUED.clear()
r = c.post(f"/aufbau/{state['id']}/teilnehmer", headers=H, data={"do": "delete",
                                                                  "confirm": "2"})
ok("Loeschen ohne die richtige Zahl: nichts in den Spool",
   r.status_code == 302 and "err=" in r.headers["Location"] and not QUEUED)
r = c.post(f"/aufbau/{state['id']}/teilnehmer", headers=H, data={"do": "delete",
                                                                  "confirm": "3"})
ok("Loeschen mit der Zahl: Auftrag participants/delete",
   QUEUED and QUEUED[-1]["action"] == "tenant-build" and QUEUED[-1]["op"] == "participants"
   and QUEUED[-1]["args"] == {"build": state["id"], "do": "delete"}, QUEUED)
r = c.post(f"/aufbau/{state['id']}/teilnehmer", headers=H, data={"do": "lock"})
ok("Sperren ohne Zahl: Auftrag participants/lock", QUEUED[-1]["args"]["do"] == "lock")
n_before = len(QUEUED)
r = c.post(f"/aufbau/{state['id']}/teilnehmer", headers=H, data={"do": "purge"})
ok("Koeder: unbekanntes Verb -> nichts", len(QUEUED) == n_before)

print("   Benutzer -> Teilnehmer anlegen")
t = c.get("/users/participants", headers=H).get_data(as_text=True)
ok("Formular: Mandant waehlbar fuer server_admin, keine Verwalterrollen",
   "Teilnehmer anlegen" in t and 'name="tenant"' in t and 'value="tenant_admin"' not in t, t[:2000])
QUEUED.clear()
r = c.post("/users/participants", headers=H, data={"to": "5", "roles": "user"})
ok("server_admin ohne Mandant: abgelehnt, nichts in den Spool (nie still der Knoten-Mandant)",
   r.status_code == 400 and not QUEUED and "Mandanten wählen" in r.get_data(as_text=True))
ok("Formular: kein Mandant vorgewaehlt", "– Mandant wählen –" in t and 'required>' in t)
r = c.post("/users/participants", headers=H, data={"tenant": "t-kurs", "to": "5",
                                                   "roles": "user"})
q = QUEUED[-1] if QUEUED else {}
ok("server_admin: Auftrag user-batch fuer den gewaehlten Mandanten",
   r.status_code == 303 and q.get("action") == "user-batch" and q.get("op") == "add"
   and q["args"]["tenant"] == "t-kurs" and q["args"]["to"] == "5", q)
ok("§19.15 Formular: aendern vorgewaehlt, bleibt waehlbar",
   'value="false" checked' in t and 'name="keep_password" value="true" >' in t)
n = len(QUEUED)
r = c.post("/users/participants", headers=H, data={"tenant": "t-kurs", "to": "5", "keep_password": "true"})
p = r.get_data(as_text=True)
ok("§19.15 Koeder: bleibt ohne Frist -> abgelehnt, nichts im Spool, Wahl bleibt stehen",
   r.status_code == 400 and len(QUEUED) == n and "braucht ein Ende" in p and 'value="true" checked' in p)
r = c.post("/users/participants", headers=H, data={"tenant": "t-kurs", "to": "5", "keep_password": "true",
                                                   "deactivate_after": "1d"})
ok("§19.15: bleibt mit Frist geht in den Auftrag",
   r.status_code == 303 and QUEUED[-1]["args"]["keep_password"] == "true", QUEUED[-1])
WHO.update(role="tenant_admin", tenant="t-kurs")
H2 = {"X-OAAP-User": "tom", "X-OAAP-Roles": "tenant_admin"}
r = c.post("/users/participants", headers=H2, data={"tenant": "t-fremd", "to": "5"})
ok("Koeder: tenant_admin nennt einen fremden Mandanten -> die Anfrage traegt seinen eigenen",
   QUEUED[-1]["args"]["tenant"] == "t-kurs", QUEUED[-1])
rid3 = QUEUED[-1]["_rid"]
j3 = os.path.join(TMP, "jobs", rid3)
json.dump({"ok": True, "message": "5 Teilnehmerkonten angelegt"}, open(os.path.join(j3, "result.json"), "w"))
open(os.path.join(j3, "handout.csv"), "wb").write(raw)
t = c.get(f"/users/participants?job={rid3}", headers=H2).get_data(as_text=True)
ok("eigener Auftrag: Ergebnis und Liste bereit", "5 Teilnehmerkonten angelegt" in t
   and "Teilnehmerliste holen" in t)
WHO.update(role="tenant_admin", tenant="t-fremd")
H3 = {"X-OAAP-User": "fremd-admin", "X-OAAP-Roles": "tenant_admin"}
r = c.post("/users/participants/liste", headers=H3, data={"job": rid3})
ok("Koeder: ein anderer holt die Liste nicht",
   r.status_code == 302 and os.path.isfile(os.path.join(j3, "handout.csv")))
WHO.update(role="tenant_admin", tenant="t-kurs")
r = c.post("/users/participants/liste", headers=H2, data={"job": rid3})
ok("wer ihn stellte, holt sie einmal",
   r.status_code == 200 and not os.path.exists(os.path.join(j3, "handout.csv"))
   and any(q["action"] == "user-batch" and q["op"] == "handout-note" for q in QUEUED))
portal.identity_users = lambda: []
portal.load_tenants = lambda: {"t-kurs": {"label": "kurs"}}
t = c.get("/users", headers=H2).get_data(as_text=True)
ok("Benutzerliste: Knopf Teilnehmer anlegen", "/users/participants" in t)

print("")
print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)

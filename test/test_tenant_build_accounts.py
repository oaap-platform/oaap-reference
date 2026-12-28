"""Teilnehmerkonten im Aufbau (RFC-0055 §19, Stufe 1, CS 1210).

    python3 test/test_tenant_build_accounts.py

A. Kern: Schritt accounts.batch -- Namen aus Praefix und Bereich (Breite
   der letzten Nummer, mindestens zwei Stellen), hoechstens 200, nie
   tenant_admin/server_admin/support, Kursende und Fristen (T4),
   Parameterarten number und date, Vorgabe "{label}-tn" (T1).
B. Profilpruefung: nach tenant.create, nie mit idp.provision (T8).
C. Start (Koeder): keine Liste an dieser Tuer, ein Name des Bereichs auf
   dem Knoten, eine unbekannte Rolle, eine Liste ueber eine vorhandene
   Datei -- jeweils abgelehnt, bevor etwas angelegt wird.
D. Treiber: legt je Konto an, schreibt `made` je Konto, die Liste vor dem
   ersten Konto; Passwort nie im Zustand; Abbruch dazwischen verliert kein
   Passwort; fremde Konten werden nie uebernommen.
E. Ganzer Lauf mit Rueckbau: die Teilnehmer gehen ohne --purge-accounts,
   ein befoerdertes Konto bleibt und haelt den Rueckbau an.
F. Profil schulung 1.1.0.
"""
import csv
import json
import os
import sys
import tempfile
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:600]}")


def refused(fn, *a, **k):
    try:
        fn(*a, **k)
    except tb.Refusal as exc:
        return str(exc)
    return ""


SERVICES = os.path.join(ROOT, "platform", "services")
sys.path.insert(0, SERVICES)
import tenant_build as tb                                      # noqa: E402

# ------------------------------------------------------------------ A
print("A. Kern")
spec = tb.batch_spec({"prefix": "kurs1-tn", "from": "1", "to": "12",
                      "display_name": "Teilnehmer {nn}"})
names = [n for n, _nn, _s in spec["names"]]
ok("zwoelf Namen kurs1-tn01 bis kurs1-tn12",
   names[0] == "kurs1-tn01" and names[-1] == "kurs1-tn12" and len(names) == 12, names)
ok("{nn} im Anzeigenamen ist die Nummer wie im Namen",
   spec["names"][2][2] == "Teilnehmer 03", spec["names"][2])
ok("Rolle ohne Angabe: user", spec["roles"] == ["user"])
wide = tb.batch_spec({"prefix": "t", "from": "1", "to": "120"})
ok("Breite folgt der letzten Nummer (t001 bis t120)",
   wide["names"][0][0] == "t001" and wide["names"][-1][0] == "t120")
ok("mehr als 200 abgelehnt",
   "at most 200" in refused(tb.batch_spec, {"prefix": "t", "from": "1", "to": "201"}))
ok("from > to abgelehnt",
   "empty" in refused(tb.batch_spec, {"prefix": "t", "from": "5", "to": "4"}))
for role in ("tenant_admin", "server_admin", "support"):
    ok(f"Koeder: {role} als Teilnehmerrolle abgelehnt",
       role in refused(tb.batch_spec, {"prefix": "t", "from": "1", "to": "2",
                                       "roles": "user," + role}))
ok("ein Praefix, das keinen Benutzernamen ergibt, abgelehnt",
   "not a user name" in refused(tb.batch_spec, {"prefix": "Kurs 1", "from": "1",
                                                "to": "2"}))
ok("ungueltige Gruppe abgelehnt",
   "group" in refused(tb.batch_spec, {"prefix": "t", "from": "1", "to": "2",
                                      "groups": "ok,Böse Gruppe"}))
# §19.15: Passwort bleibt -- nur mit einem Ende der Konten
ok("§19.15: ohne Angabe wird gewechselt", spec["keep_password"] is False)
ok("§19.15 Koeder: bleibt ohne Frist abgelehnt",
   "need an end" in refused(tb.batch_spec, {"prefix": "t", "from": "1", "to": "2", "keep_password": "true"}))
ok("§19.15: bleibt mit Sperrfrist oder mit Loeschfrist",
   all(tb.batch_spec({"prefix": "t", "from": "1", "to": "2", "keep_password": "true", k: "1d"})["keep_password"]
       for k in ("deactivate_after", "delete_after")))
ok("§19.15 Koeder: etwas anderes als ja/nein abgelehnt",
   "true or false" in refused(tb.batch_spec, {"prefix": "t", "from": "1", "to": "2", "keep_password": "vielleicht"}))
s2 = tb.batch_spec({"prefix": "t", "from": "1", "to": "2",
                    "deactivate_after": "1d", "delete_after": "2w"})
today = date(2026, 12, 19)
ends, de, dl = tb.batch_dates(s2, "2026-12-19T08:00:00Z", today)
ok("T4: Kursende Vorgabe Start + 7 Tage, Fristen ab dort",
   (ends, de, dl) == ("2026-12-26", "2026-12-27", "2027-01-09"), (ends, de, dl))
s3 = dict(s2, ends="2027-01-15")
ok("T4: Kursende aus dem Formular", tb.batch_dates(s3, "2026-12-19", today)[1]
   == "2027-01-16")
s4 = dict(s2, ends="2026-12-01")
ok("eine Frist in der Vergangenheit wird vor dem Start abgelehnt",
   "not in the future" in refused(tb.batch_dates, s4, "2026-12-19", today))
s5 = tb.batch_spec({"prefix": "t", "from": "1", "to": "2",
                    "deactivate_after": "2w", "delete_after": "1d"})
ok("Loeschung vor Sperre abgelehnt",
   "after the deactivation" in refused(tb.batch_dates, s5, "2026-12-19", today))
ok("ohne Fristen: keine Daten",
   tb.batch_dates(spec, "2026-12-19", today)[1:] == ("", ""))
ok("kind number", tb._kind_problem({"kind": "number"}, "12", None) == ""
   and tb._kind_problem({"kind": "number"}, "-1", None) != ""
   and tb._kind_problem({"kind": "number", "max": 10}, "12", None) != "")
ok("kind date", tb._kind_problem({"kind": "date"}, "2026-12-31", None) == ""
   and tb._kind_problem({"kind": "date"}, "2026-02-30", None) != ""
   and tb._kind_problem({"kind": "date"}, "31.12.2026", None) != "")


def prof(steps, params=None):
    p = {"label": {"kind": "label", "required": True},
         "prefix": {"kind": "word", "default": "{label}-tn"},
         "to": {"kind": "number", "default": "3"}}
    p.update(params or {})
    return {"profile": tb.PROFILE_FORMAT, "id": "probe", "title": "p",
            "params": p, "steps": steps}


T = {"id": "t", "type": "tenant.create", "label": "{label}"}
B = {"id": "tn", "type": "accounts.batch", "prefix": "{prefix}", "from": "1",
     "to": "{to}", "display_name": "TN {nn}"}
v, pr = tb.param_values(prof([T, B]), {"label": "kurs1"})
ok("T1: Vorgabe {label}-tn wird kurs1-tn", pr == [] and v["prefix"] == "kurs1-tn",
   (v, pr))
v2, _pr = tb.param_values(prof([T, B]), {"label": "kurs1", "prefix": "trainee"})
ok("T1: das Praefix ist aenderbar", v2["prefix"] == "trainee")
args = tb.render_step(B, v)
ok("render laesst {nn} stehen", args["display_name"] == "TN {nn}", args)

# ------------------------------------------------------------------ B
print("B. Profilpruefung")
ok("tenant.create + accounts.batch ohne Probleme", tb.profile_problems(prof([T, B])) == [],
   tb.profile_problems(prof([T, B])))
ok("accounts.batch vor tenant.create abgelehnt",
   any("after the tenant.create" in p for p in tb.profile_problems(prof([B, T]))))
R = {"id": "realm", "type": "idp.provision", "connector": "auth",
     "when": "with_realm"}
pr = tb.profile_problems(prof([T, R, B], {"with_realm": {"kind": "bool",
                                                           "default": False}}))
ok("T8: mit idp.provision abgelehnt (auch hinter einem Haken)",
   any("provisions a realm" in p for p in pr), pr)
pr = tb.profile_problems(prof([T, dict(B, roles="user,tenant_admin")]))
ok("Koeder: tenant_admin als woertliche Rolle im Profil abgelehnt",
   any("tenant_admin" in p for p in pr), pr)
pr = tb.profile_problems(prof([T, dict(B, display_name="{vorname}")]))
ok("andere Platzhalter im Anzeigenamen bleiben Parameter",
   any("vorname" in p for p in pr), pr)

# ------------------------------------------------------------------ C/D/E
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-build-accounts-")
sys.path.insert(0, os.path.join(ROOT, "platform"))
import appctl as a                                             # noqa: E402

# a node's identity, kept in a dict
USERS = {}          # name -> {tenant, roles, password, must_change, body}
LOG = []


def brief():
    return {n: {"tenant": u["tenant"], "roles": list(u["roles"])}
            for n, u in USERS.items()}


def create(body):
    LOG.append(("create", body["username"]))
    if body["username"] in USERS:
        return 409, {"error": "existiert"}
    USERS[body["username"]] = {"tenant": body["tenant"], "roles": body["roles"],
                               "password": body["password"], "body": dict(body)}
    return 201, {"ok": True}


def set_pw(user, pw, must=True):
    LOG.append(("password", user))
    USERS[user]["password"] = pw
    USERS[user]["must_change"] = must
    return 200, {"ok": True}


KEYS = set()


def delete(user):
    LOG.append(("delete", user))
    if user not in USERS:
        return 404, {"error": "Benutzer nicht gefunden."}
    if user in KEYS:
        return 409, {"error": f"Gültige API-Schlüssel — zuerst entziehen: {user}"}
    del USERS[user]
    return 200, {"ok": True}


a.identity_users_brief = brief
a.identity_user_create = create
a.identity_user_set_password = set_pw
a.identity_user_delete = delete
a.identity_assignable_roles = lambda: ["support", "admin", "keyuser", "user",
                                       "guest", "partner", "tenant_admin",
                                       "server_admin"]
a.tenant_accounts_delete = lambda tid, who, dry=False: (
    200, {"ok": True, "would_delete" if dry else "deleted":
          sorted(n for n, u in USERS.items() if u["tenant"] == tid)})
WORK = tempfile.mkdtemp(prefix="oaap-handout-")

print("C. Start")
steps = [("tn", "accounts.batch", {"prefix": "kurs1-tn", "from": "1", "to": "3"})]
ok("Koeder: Tuer ohne Liste (Portal in Stufe 1) abgelehnt",
   "Kommandozeile" in a.tenant_build_batch_refusal({}, steps, None))
USERS["kurs1-tn02"] = {"tenant": "t-other", "roles": ["user"], "password": "x"}
why = a.tenant_build_batch_refusal({}, steps, "")
ok("Koeder: ein Name des Bereichs besteht auf dem Knoten -> abgelehnt, genannt",
   "kurs1-tn02" in why and "übernommen" in why, why)
del USERS["kurs1-tn02"]
ok("Koeder: unbekannte Rolle abgelehnt",
   "keine Rolle" in a.tenant_build_batch_refusal(
       {}, [("tn", "accounts.batch", dict(steps[0][2], roles="trainer"))], ""))
taken = os.path.join(WORK, "schon-da.csv")
open(taken, "w").close()
ok("Liste ueber eine vorhandene Datei abgelehnt",
   "gibt es schon" in a.tenant_build_batch_refusal({}, steps, taken))
inside = os.path.join(a.BUILD_DIR, "liste.csv")
os.makedirs(a.BUILD_DIR, exist_ok=True)
ok("Liste in das Verzeichnis der Aufbauten abgelehnt",
   "Aufbauten" in a.tenant_build_batch_refusal({}, steps, inside))
ok("ein sauberer Bereich: keine Ablehnung",
   a.tenant_build_batch_refusal({}, steps, "") == "")
ok("ein Profil ohne accounts.batch fragt identity nicht",
   a.tenant_build_batch_refusal({}, [("t", "tenant.create", {})], None) == "")

print("D./E. Treiber und ganzer Lauf")
TENANT = {"tid": None}


class D(a._BuildDrivers):
    def _tenant(self):
        return (TENANT["tid"], {"label": self.label}) if TENANT["tid"] else (None, None)

    def _check_tenant_create(self, a_, ctx):
        return (tb.PRESENT, "da") if TENANT["tid"] else (tb.ABSENT, "fehlt")

    def _do_tenant_create(self, a_, ctx):
        TENANT["tid"] = "t-kurs1"
        return True, "angelegt", ["tenant:t-kurs1"]

    def _undo_tenant_create(self, a_, item, ctx):
        left = [n for n, u in USERS.items() if u["tenant"] == "t-kurs1"]
        if left:
            return False, f"Konten halten den Mandanten: {left}"
        TENANT["tid"] = None
        return True, "entfernt"

    def _probe_url(self):
        return "https://kurs1.example/"


PROFILE = prof([T, dict(B, deactivate_after="1d", delete_after="14d")])
values, _p = tb.param_values(PROFILE, {"label": "kurs1"})
ROOTDIR = a.BUILD_DIR
state = tb.new_state(PROFILE, "d" * 64, values, "jm")
tb.save_state(ROOTDIR, state)
cwd = os.getcwd()
os.chdir(WORK)
try:
    # an interruption after the first account: identity fails the second
    real_create = a.identity_user_create
    calls = {"n": 0}

    def flaky(body):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("Abbruch")
        return create(body)
    a.identity_user_create = flaky
    st = tb.run(state, PROFILE, D("kurs1", handout=""), ROOTDIR)
    a.identity_user_create = real_create
    rec = st["steps"][1]
    ok("Abbruch: Schritt fehlgeschlagen, ein Konto in made",
       st["state"] == "failed" and rec["made"] == ["account:kurs1-tn01"], (st["state"], rec))
    first = rec["handouts"][0]
    rows = list(csv.DictReader(open(first, encoding="utf-8")))
    ok("die Liste hat genau die Zeile des angelegten Kontos",
       [r["username"] for r in rows] == ["kurs1-tn01"]
       and rows[0]["password"] == USERS["kurs1-tn01"]["password"]
       and rows[0]["display_name"] == "TN 01"
       and rows[0]["address"] == "https://kurs1.example/", rows)
    if os.name == "posix":
        ok("Liste 0600", oct(os.stat(first).st_mode & 0o777) == "0o600")
    b = USERS["kurs1-tn01"]["body"]
    ok("must_change_password immer an, Rollen user, Mandant des Aufbaus",
       b["must_change_password"] is True and b["roles"] == ["user"]
       and b["tenant"] == "t-kurs1", b)
    ok("Fristen gesetzt, Grund nennt den Aufbau",
       b["deactivate_at"] and b["delete_at"] > b["deactivate_at"]
       and b["schedule_reason"] == "Aufbau " + st["id"], b)

    # a process killed between create and `made`: kurs1-tn02 exists, not in made
    USERS["kurs1-tn02"] = {"tenant": "t-kurs1", "roles": ["user"], "password": "verloren"}
    st = tb.load_state(ROOTDIR, st["id"])
    LOG.clear()
    st = tb.run(st, PROFILE, D("kurs1", handout=""), ROOTDIR)
    rec = st["steps"][1]
    ok("Fortsetzen: fertig, alle drei in made",
       st["state"] == "done" and sorted(rec["made"]) == [
           "account:kurs1-tn01", "account:kurs1-tn02", "account:kurs1-tn03"],
       (st["state"], rec))
    ok("kein Konto doppelt angelegt",
       ("create", "kurs1-tn01") not in LOG and ("create", "kurs1-tn02") not in LOG, LOG)
    ok("das Konto ohne bekanntes Passwort bekam ein neues (muss es aendern)",
       ("password", "kurs1-tn02") in LOG and USERS["kurs1-tn02"]["password"] != "verloren"
       and USERS["kurs1-tn02"]["must_change"] is True, LOG)
    second = rec["handouts"][1]
    ok("zweite Liste beim Fortsetzen, die erste bleibt",
       len(rec["handouts"]) == 2 and second.endswith("-handout-2.csv")
       and os.path.exists(first), rec["handouts"])
    rows2 = {r["username"]: r["password"]
             for r in csv.DictReader(open(second, encoding="utf-8"))}
    ok("zweite Liste: nur der Rest, mit gueltigen Passwoertern",
       sorted(rows2) == ["kurs1-tn02", "kurs1-tn03"]
       and rows2["kurs1-tn03"] == USERS["kurs1-tn03"]["password"], rows2)
    raw = open(tb.state_path(ROOTDIR, st["id"]), encoding="utf-8").read()
    ok("Koeder: kein Passwort im Zustand des Aufbaus",
       not any(u["password"] in raw for u in USERS.values()))

    drv = D("kurs1", handout="")
    ctx = {"state": st, "step": rec, "started": st["created"]}
    ok("Pruefung danach: vorhanden",
       drv._check_accounts_batch(tb.render_step(PROFILE["steps"][1], values), ctx)[0]
       == tb.PRESENT)

    # foreign accounts are never adopted
    st2 = {"id": "b-x", "steps": [{"id": "t", "made": []}, {"id": "tn", "made": []}],
           "created": st["created"]}
    ctx2 = {"state": st2, "step": st2["steps"][1], "started": st["created"]}
    ok_, note, _m = D("kurs1", handout="")._do_accounts_batch(
        {"prefix": "kurs1-tn", "from": "1", "to": "1"}, dict(ctx2, save=lambda: None))
    ok("Koeder: Konto im Mandanten, nicht aus diesem Aufbau -> nicht uebernommen",
       not ok_ and "nicht übernommen" in note, note)
    USERS["kurs1-tn09"] = {"tenant": "t-other", "roles": ["user"], "password": "x"}
    v_, note = D("kurs1")._check_accounts_batch(
        {"prefix": "kurs1-tn", "from": "9", "to": "9"}, ctx2)
    ok("Koeder: Konto in einem anderen Mandanten -> Konflikt",
       v_ == tb.CONFLICT and "anderen Mandanten" in note, note)
    del USERS["kurs1-tn09"]
    LOG.clear()
    ok_, note, _m = D("kurs1", handout=None)._do_accounts_batch(
        {"prefix": "kurs1-tn", "from": "7", "to": "8"}, dict(ctx2, save=lambda: None))
    ok("Koeder: Tuer ohne Liste legt kein Konto an",
       not ok_ and "Kommandozeile" in note and not LOG, (note, LOG))

    # rollback: the participants go without --purge-accounts
    why = D("kurs1").rollback_refusal(st)
    ok("Rueckbau: die eigenen Teilnehmer halten den Mandanten nicht", why == "", why)
    USERS["kurs1-chef"] = {"tenant": "t-kurs1", "roles": ["tenant_admin"], "password": "x"}
    why = D("kurs1").rollback_refusal(st)
    ok("... ein fremdes Konto im Mandanten schon (--purge-accounts)",
       "kurs1-chef" in why and "kurs1-tn" not in why, why)
    del USERS["kurs1-chef"]

    USERS["kurs1-tn03"]["roles"] = ["tenant_admin", "user"]
    st = tb.rollback(st, PROFILE, D("kurs1"), ROOTDIR)
    ok("ein befoerdertes Konto bleibt und haelt den Rueckbau an, benannt",
       st["state"] == "failed" and "kurs1-tn03" in st["steps"][1]["note"]
       and "kurs1-tn03" in USERS and TENANT["tid"], st["steps"][1])
    USERS["kurs1-tn03"]["roles"] = ["user"]
    KEYS.add("kurs1-tn02")
    st = tb.rollback(tb.load_state(ROOTDIR, st["id"]), PROFILE, D("kurs1"), ROOTDIR)
    ok("ein Konto mit API-Schluessel bleibt, identity nennt den Grund",
       st["state"] == "failed" and "API-Schlüssel" in st["steps"][1]["note"], st["steps"][1])
    KEYS.clear()
    st = tb.rollback(tb.load_state(ROOTDIR, st["id"]), PROFILE, D("kurs1"), ROOTDIR)
    ok("danach: alle Teilnehmer geloescht, dann der Mandant",
       st["state"] == "rolled-back" and not [n for n in USERS if n.startswith("kurs1-tn")]
       and TENANT["tid"] is None, (st["state"], USERS, st["steps"]))
finally:
    os.chdir(cwd)

# ------------------------------------------------------------------ F
print("F. Profil schulung")
P = os.path.join(ROOT, "..", "oaap-docs", "szenarien", "profile", "schulung.json")
if os.path.exists(P):
    doc = json.load(open(P, encoding="utf-8"))
    ok("schulung ohne Probleme", tb.profile_problems(doc) == [], tb.profile_problems(doc))
    ok("Version 1.1.0", doc.get("version") == "1.1.0")
    ok("kein Realm, kein Warteschritt",
       not [s for s in doc["steps"] if s["type"] in ("idp.provision", "manual")])
    vals, pr = tb.param_values(doc, {"label": "kurs1", "title": "Kurs 1"})
    ok("Vorgaben: kurs1-tn, 1 bis 12, user", pr == [] and vals["prefix"] == "kurs1-tn"
       and (vals["from"], vals["to"], vals["roles"]) == ("1", "12", "user"), (vals, pr))
    plan = dict((sid, a_) for sid, _t, a_ in tb.plan(doc, vals))
    sp = tb.batch_spec(plan["teilnehmer"])
    ok("Plan: kurs1-tn01 bis kurs1-tn12, ohne Gruppen, Kursende leer",
       sp["names"][0][0] == "kurs1-tn01" and sp["names"][-1][0] == "kurs1-tn12"
       and sp["groups"] == [] and "ends" not in plan["teilnehmer"], plan["teilnehmer"])
else:
    print("SKIP  oaap-docs nicht ausgecheckt")

# ------------------------------------------------------------------ G
# Befunde der Messung auf oaap-test (CS 1210): die Vorschau des Rueckbaus
# folgt den Schaltern, nach dem Rueckbau heisst die Liste nicht mehr
# "austeilen", und der Satz zu support passt zur Rolle.
print("G. Rueckbau-Vorschau und Liste danach")
import argparse                                                   # noqa: E402
import contextlib                                                 # noqa: E402
import io                                                         # noqa: E402
ST = {"id": "b-x", "profile": "schulung", "label": "kx", "state": "done",
      "steps": [{"id": "tenant", "type": "tenant.create", "state": "done",
                 "note": "", "made": ["tenant:t1"]},
                {"id": "kurs", "type": "app.install", "state": "done",
                 "note": "", "made": ["instance:kx-w"]},
                {"id": "teilnehmer", "type": "accounts.batch", "state": "done",
                 "note": "", "made": ["account:kx-tn01"],
                 "handouts": ["/tmp/b-x-handout.csv"]}]}
_load, _tad = tb.load_state, a.tenant_accounts_delete
tb.load_state = lambda d, i: json.loads(json.dumps(ST))
a.tenant_accounts_delete = lambda label, who, dry=False: (
    200, {"would_delete": ["kx-tn01", "kx-lehrer"]})


def preview(**flags):
    ns = argparse.Namespace(name="rollback", target="b-x", param=None,
                            as_json=False, yes=False, purge_instances=False,
                            purge_accounts=False)
    for k, v in flags.items():
        setattr(ns, k, v)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        a._tenant_build_cli(ns)
    return buf.getvalue()


try:
    plain = preview()
    ok("ohne Schalter: Daten bleiben, --purge-instances genannt",
       "is KEPT" in plain and "--purge-instances" in plain, plain)
    ok("ohne Schalter: fremdes Konto haelt den Mandanten, --purge-accounts genannt",
       "kx-lehrer -- they keep it" in plain and "kx-tn01," not in plain, plain)
    both = preview(purge_instances=True, purge_accounts=True)
    ok("mit --purge-instances: Daten werden geloescht, kein 'KEPT'",
       "is DELETED" in both and "KEPT" not in both, both)
    ok("mit --purge-accounts: fremdes Konto wird mitgeloescht, kein Rat mehr",
       "deleted with it: kx-lehrer" in both and "say so: --purge-accounts" not in both,
       both)
finally:
    tb.load_state, a.tenant_accounts_delete = _load, _tad

for st, want, unwanted in (("done", "hand them out", "open nothing"),
                           ("rolled-back", "open nothing", "hand them out")):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        a._print_build(dict(ST, state=st), False)
    out = buf.getvalue()
    ok(f"Liste im Zustand {st}: '{want}'", want in out and unwanted not in out, out)
ok("support: Satz spricht nicht vom Verwalter des Mandanten",
   "sees the whole node" in refused(tb.batch_spec, {"prefix": "t", "from": "1",
                                                    "to": "2", "roles": "support"}))

print("")
print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)

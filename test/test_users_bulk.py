"""Benutzer gesammelt sperren, entsperren, loeschen (RFC-0055 §19.6, Stufe 3).

    python3 test/test_users_bulk.py

A. Kommandozeile: die Auswahl kommt aus EINEM Mandanten (Filter der Liste
   plus Namensanfang); ohne --tenant und mit einem einzelnen Namen
   abgelehnt; ohne --yes nur Vorschau.
B. identity (die Regeln, je Konto): jedes Konto fuer sich (T6); das eigene
   Konto, ein server_admin, der letzte tenant_admin (auch zwei in einer
   Auswahl), ein gueltiger API-Schluessel beim Loeschen -- je benannt, der
   Rest geschieht; Vorschau aendert nichts; Termine bleiben beim Sperren;
   je Konto eine Protokollzeile "gesammelt, n von m"; ein tenant_admin
   erreicht keinen Namen eines anderen Mandanten (Koeder in der Anfrage).
C. Die Seiten: Haekchen je Zeile, "alle gezeigten", drei Knoepfe; erst die
   Vorschau (dry), Loeschen nur mit getippter Zahl, fremde Herkunft
   abgelehnt; das Portal reicht nur die Auswahl und den Handelnden weiter.
"""
import importlib
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:600]}")


os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-bulk-")
sys.path.insert(0, os.path.join(ROOT, "platform", "services"))
sys.path.insert(0, os.path.join(ROOT, "platform"))
import appctl as a                                             # noqa: E402

# ------------------------------------------------------------ A. the CLI
print("A. Kommandozeile")
PUB = [
    {"username": "kurs-tn01", "tenant": "t-kurs", "roles": ["user"], "active": True},
    {"username": "kurs-tn02", "tenant": "t-kurs", "roles": ["user"], "active": False},
    {"username": "kurs-trainer", "tenant": "t-kurs", "roles": ["tenant_admin"], "active": True},
    {"username": "kurs-tn99", "tenant": "t-other", "roles": ["user"], "active": True},
    {"username": "chef", "tenant": "", "roles": ["server_admin"], "active": True},
]
a.resolve_tenant = lambda ref: (ref or "t-def") if (ref or "t-def") in ("t-kurs", "t-other", "t-def") else None
sel = a.bulk_selection(PUB, "t-kurs", {"prefix": "kurs-tn"}, "t-def")
ok("Namensanfang im Mandanten: nur dessen Konten",
   sel == ["kurs-tn01", "kurs-tn02"], sel)
sel = a.bulk_selection(PUB, "t-kurs", {"role": "tenant_admin"}, "t-def")
ok("Filter Rolle", sel == ["kurs-trainer"], sel)
sel = a.bulk_selection(PUB, "t-kurs", {"state": "inactive"}, "t-def")
ok("Filter Status", sel == ["kurs-tn02"], sel)
sel = a.bulk_selection(PUB, "t-def", {}, "t-def")
ok("leerer Mandant im Datensatz = Standardmandant", sel == ["chef"], sel)

calls = []
a._identity_exec = lambda code, env=None: json.dumps(PUB)
a.resolve_tenant_arg = lambda t: {"kurs": "t-kurs", "t-kurs": "t-kurs"}.get(t)
a.tenant_label = lambda tid: {"t-kurs": "kurs"}.get(tid, "")
a.ensure_default_tenant = lambda: "t-def"


def fake_bulk(do, names, dry):
    calls.append((do, list(names), dry))
    return 200, {"rows": [{"user": n, "ok": n != "kurs-tn02",
                           "note": "wird gesperrt" if n != "kurs-tn02" else "nein, weil"}
                          for n in names]}


a.identity_users_bulk = fake_bulk


def run(argv):
    import io
    import contextlib
    out = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            args = a.build_parser().parse_args(["user"] + argv)
            args.fn(args)
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
    return code, out.getvalue()


code, out = run(["lock", "--prefix", "kurs-tn"])
ok("ohne --tenant abgelehnt, identity nie gefragt",
   code != 0 and not calls and "tenant" in out, out)
code, out = run(["lock", "kurs-tn01", "--tenant", "kurs"])
ok("lock mit einem einzelnen Namen abgelehnt", code != 0 and not calls, out)
code, out = run(["lock", "--tenant", "kurs", "--prefix", "kurs-tn"])
ok("ohne --yes: Vorschau (dry), jede Zeile genannt",
   code == 0 and calls == [("lock", ["kurs-tn01", "kurs-tn02"], True)]
   and "Vorschau" in out and "kurs-tn02" in out and "nichts ist geschehen" in out, out)
calls.clear()
code, out = run(["lock", "--tenant", "kurs", "--prefix", "kurs-tn", "--yes"])
ok("mit --yes: ausgefuehrt; nicht alle -> Ausgang 1, die Abgelehnte genannt",
   code == 1 and calls == [("lock", ["kurs-tn01", "kurs-tn02"], False)]
   and "1 von 2 Benutzern gesperrt" in out and "kurs-tn02: nein, weil" in out, out)
calls.clear()
code, out = run(["delete", "--tenant", "kurs", "--prefix", "niemand"])
ok("nichts passt: nichts zu tun, identity nie gefragt",
   code == 0 and not calls and "nothing to do" in out, out)
code, out = run(["unlock", "--tenant", "gibtsnicht"])
ok("unbekannter Mandant abgelehnt", code != 0 and not calls, out)

# ------------------------------------------------------- B. identity's rules
print("")
print("B. identity: die Regeln je Konto")
try:
    import flask  # noqa: F401
    from werkzeug.security import generate_password_hash
except ImportError:
    print("SKIP  flask/werkzeug fehlen")
    sys.exit(1 if fails else 0)

D = tempfile.mkdtemp(prefix="oaap-bulk-identity-")
TEN = os.path.join(D, "tenants.json")
json.dump({"tenants": {"t-def": {"label": "default"}, "t-kurs": {"label": "kurs"},
                       "t-other": {"label": "other"}}}, open(TEN, "w"))


def rec(name, roles, tenant="t-kurs", **over):
    r = {"username": name, "display_name": "", "kind": "human",
         "password_hash": generate_password_hash("geheim123"), "roles": roles,
         "groups": [], "tenant": tenant, "active": True, "session_epoch": 0}
    r.update(over)
    return r


def seed():
    users = [rec("chef", ["server_admin"], "t-def"),
             rec("chef2", ["server_admin"], "t-def"),
             rec("trainer", ["tenant_admin"]),
             rec("trainer2", ["tenant_admin"]),
             rec("kurs-tn01", ["user"], deactivate_at="2027-01-05T00:00:00Z",
                 delete_at="2027-01-20T00:00:00Z", schedule_reason="Kurs"),
             rec("kurs-tn02", ["user"]),
             rec("kurs-tn03", ["user"]),
             rec("fremd-tn01", ["user"], "t-other"),
             rec("fremd-admin", ["tenant_admin"], "t-other")]
    json.dump(users, open(os.path.join(D, "users.json"), "w"))
    json.dump({"setup_done": True, "server_admin_migrated": True,
               "support_migrated": True}, open(os.path.join(D, "state.json"), "w"))
    json.dump([{"id": "k-1", "principal": "kurs-tn03", "revoked": False,
                "expires": "2099-01-01T00:00:00Z", "hash": "x", "roles": ["user"],
                "tenant": "t-kurs"}], open(os.path.join(D, "api-keys.json"), "w"))
    open(os.path.join(D, "audit.jsonl"), "w").close()


os.environ["SESSION_SECRET"] = "test-session-secret"
os.environ["SETUP_TOKEN"] = "test-setup-token"
os.environ["INTERNAL_API_KEY"] = "test-internal-key"
os.environ["OAAP_IDENTITY_DATA_DIR"] = D
seed()
sys.path.insert(0, os.path.join(ROOT, "platform", "services", "identity"))
sys.modules.pop("app", None)
m = importlib.import_module("app")
m.USERS_FILE = os.path.join(D, "users.json")
m.STATE_FILE = os.path.join(D, "state.json")
m.KEYS_FILE = os.path.join(D, "api-keys.json")
m.TENANTS_FILE = TEN
m.AUDIT_LOG = os.path.join(D, "audit.jsonl")
m.person_event = lambda u, what, by="": None
c = m.app.test_client()
H = {m.INTERNAL_HEADER: "test-internal-key"}


def users():
    return {u["username"]: u for u in json.load(open(m.USERS_FILE, encoding="utf-8"))}


def audit():
    return [json.loads(x) for x in open(m.AUDIT_LOG, encoding="utf-8") if x.strip()]


def bulk(actor, do, names, dry=False):
    r = c.post("/internal/users/bulk", headers=H,
               json={"actor": actor, "do": do, "usernames": names, "dry": dry})
    return r.status_code, r.get_json()


def row(res, name):
    return next(x for x in res["rows"] if x["user"] == name)


ALL = ["chef", "chef2", "trainer", "trainer2", "kurs-tn01", "kurs-tn02", "kurs-tn03"]
before = users()
code, res = bulk("chef", "delete", ALL, dry=True)
ok("Vorschau: Antwort je Name, nichts geaendert, keine Protokollzeile",
   code == 200 and len(res["rows"]) == 7 and users() == before and audit() == [], res)
ok("Vorschau nennt das eigene Konto", not row(res, "chef")["ok"]
   and "eigene Konto" in row(res, "chef")["note"], res)
ok("Vorschau nennt einen server_admin", not row(res, "chef2")["ok"]
   and "server_admin" in row(res, "chef2")["note"])
ok("zwei tenant_admins in einer Auswahl: der erste ginge, der zweite bleibt",
   row(res, "trainer")["ok"] and not row(res, "trainer2")["ok"]
   and "letzte" in row(res, "trainer2")["note"], res)
ok("Vorschau nennt den gueltigen API-Schluessel",
   not row(res, "kurs-tn03")["ok"] and "k-1" in row(res, "kurs-tn03")["note"])

code, res = bulk("chef", "lock", ["kurs-tn01", "kurs-tn02", "kurs-tn03", "chef", "trainer", "trainer2"])
u = users()
ok("sperren: jedes Konto fuer sich -- drei Teilnehmer und ein Trainer gesperrt",
   code == 200 and res["done"] == 4 and not u["kurs-tn01"]["active"]
   and not u["kurs-tn02"]["active"] and not u["kurs-tn03"]["active"]
   and not u["trainer"]["active"] and u["trainer2"]["active"] and u["chef"]["active"], res)
ok("sperren: der API-Schluessel haelt das Sperren nicht auf (nur das Loeschen)",
   row(res, "kurs-tn03")["ok"])
ok("sperren: die Termine bleiben",
   u["kurs-tn01"]["deactivate_at"] == "2027-01-05T00:00:00Z"
   and u["kurs-tn01"]["delete_at"] == "2027-01-20T00:00:00Z"
   and u["kurs-tn01"]["schedule_reason"] == "Kurs", u["kurs-tn01"])
lines = [x for x in audit() if x["action"] == "user.lock"]
ok("je gesperrtem Konto eine Zeile user.lock, 'gesammelt, n von m'",
   len(lines) == 4 and lines[0]["subject"] == "kurs-tn01"
   and lines[0]["detail"] == "gesammelt, 1 von 6" and lines[0]["who"] == "chef"
   and lines[0]["tenant"] == "t-kurs", lines)
code, res = bulk("chef", "lock", ["kurs-tn01"])
ok("schon gesperrt: ok, 'war schon', keine neue Zeile",
   res["done"] == 1 and "war schon" in row(res, "kurs-tn01")["note"]
   and len([x for x in audit() if x["action"] == "user.lock"]) == 4, res)
code, res = bulk("chef", "lock", ["trainer2"])
ok("der letzte AKTIVE tenant_admin wird nicht gesperrt",
   res["done"] == 0 and "letzte aktive" in row(res, "trainer2")["note"]
   and users()["trainer2"]["active"], res)

code, res = bulk("chef", "lock", ["chef2", "chef"], dry=True)
ok("server_admin und eigenes Konto auch dann benannt, wenn sich nichts aendern wuerde",
   res["done"] == 0 and "server_admin" in row(res, "chef2")["note"]
   and "eigene" in row(res, "chef")["note"], res)
code, res = bulk("chef", "unlock", ["kurs-tn01", "kurs-tn02", "trainer"])
u = users()
ok("entsperren: alle drei, Termine unveraendert",
   res["done"] == 3 and u["kurs-tn01"]["active"] and u["trainer"]["active"]
   and u["kurs-tn01"]["delete_at"] == "2027-01-20T00:00:00Z", res)
ok("je Konto user.unlock",
   len([x for x in audit() if x["action"] == "user.unlock"]) == 3)

# a tenant_admin: own tenant only; the bait is a name of the other tenant
code, res = bulk("trainer", "delete", ["kurs-tn02", "fremd-tn01", "trainer", "gibtsnicht"])
u = users()
ok("tenant_admin: Name eines anderen Mandanten = 'nicht gefunden', bleibt",
   "fremd-tn01" in u and not row(res, "fremd-tn01")["ok"]
   and row(res, "fremd-tn01")["note"] == "Benutzer nicht gefunden."
   and row(res, "gibtsnicht")["note"] == "Benutzer nicht gefunden.", res)
ok("tenant_admin: das eigene Konto nie, der eigene Teilnehmer geloescht",
   "trainer" in u and "kurs-tn02" not in u and res["done"] == 1, res)
dl = [x for x in audit() if x["action"] == "user.delete"]
ok("geloescht: user.delete mit Kennung und 'gesammelt, 1 von 4'",
   len(dl) == 1 and dl[0]["subject"] == "kurs-tn02"
   and "gesammelt, 1 von 4" in dl[0]["detail"] and dl[0]["role"] == "tenant_admin", dl)

code, res = bulk("chef", "delete", ["kurs-tn01", "kurs-tn03", "trainer", "trainer2", "chef2"])
u = users()
ok("loeschen: Schluessel, letzter tenant_admin, server_admin benannt, Rest weg",
   "kurs-tn01" not in u and "trainer" not in u and "kurs-tn03" in u
   and "trainer2" in u and "chef2" in u and res["done"] == 2, res)

code, _ = bulk("kurs-tn03", "lock", ["kurs-tn01"])
ok("ein gewoehnlicher Benutzer: 403", code == 403)
code, _ = bulk("chef", "purge", ["kurs-tn03"])
ok("unbekanntes Verb: 400", code == 400)
code, _ = bulk("chef", "lock", [])
ok("leere Auswahl: 400", code == 400)
code, _ = bulk("chef", "lock", "kurs-tn03")
ok("keine Liste: 400", code == 400)
code, _ = bulk("chef", "lock", ["x%d" % i for i in range(m.BULK_MAX + 1)])
ok("zu viele auf einmal: 400", code == 400)
ok("Namen: getrimmt, klein, je einmal",
   m.bulk_names([" A ", "a", "b", ""]) == ["a", "b"])

# --------------------------------------------------------------- C. the pages
print("")
print("C. Die Seiten")
sys.modules.pop("app", None)
sys.path.insert(0, os.path.join(ROOT, "platform", "services", "portal"))
portal = importlib.import_module("app")
SENT = []


class Resp:
    def __init__(self, code, body):
        self.status_code, self._b = code, body

    def json(self):
        return self._b


ANSWER = {"rows": None}


def post(url, json=None, timeout=None):
    SENT.append((url, dict(json or {})))
    names = json["usernames"]
    rows = ANSWER["rows"] or [{"user": n, "ok": n != "kurs-tn03",
                               "note": "wird gelöscht" if n != "kurs-tn03" else "Schlüssel k-1"}
                              for n in names]
    return Resp(200, {"rows": rows})


portal.INTERNAL.post = post
portal.require_user_admin = lambda: None
portal.caller_scope = lambda: ("tenant_admin", "t-kurs")
portal.host_tenant_scope = lambda host: (None, True)
portal.identity_users = lambda: [
    {"username": "kurs-tn01", "tenant": "t-kurs", "roles": ["user"], "active": True, "groups": []},
    {"username": "kurs-tn03", "tenant": "t-kurs", "roles": ["user"], "active": True, "groups": []}]
portal.load_tenants = lambda: {"t-kurs": {"label": "kurs"}}
pc = portal.app.test_client()
PH = {"X-OAAP-User": "trainer", "X-OAAP-Roles": "tenant_admin"}

t = pc.get("/users", headers=PH).get_data(as_text=True)
ok("Liste: Haekchen je Zeile, 'alle gezeigten', drei Knoepfe",
   'name="u" value="kurs-tn01"' in t and 'name="all_shown"' in t
   and 'value="lock"' in t and 'value="unlock"' in t and 'value="delete"' in t
   and 'action="/users/bulk"' in t, t[-4000:])

r = pc.post("/users/bulk", headers=PH, data={"do": "lock"})
ok("nichts angehakt: zurueck mit Hinweis, identity nie gefragt",
   r.status_code == 303 and "err=" in r.headers["Location"] and not SENT)
r = pc.post("/users/bulk", headers=dict(PH, Origin="https://evil.example"),
            data={"do": "lock", "u": ["kurs-tn01"]})
ok("fremde Herkunft: 403, identity nie gefragt", r.status_code == 403 and not SENT)
r = pc.post("/users/bulk", headers=PH, data={"do": "sprengen", "u": ["kurs-tn01"]})
ok("unbekanntes Verb: abgelehnt", r.status_code == 303 and not SENT)

r = pc.post("/users/bulk", headers=PH,
            data={"do": "delete", "all_shown": "1", "shown": ["kurs-tn01", "kurs-tn03"],
                  "u": ["kurs-tn01"]})
t = r.get_data(as_text=True)
ok("'alle gezeigten': die gezeigten gehen als Vorschau (dry) an identity, mit Handelndem",
   r.status_code == 200 and SENT and SENT[-1][0].endswith("/internal/users/bulk")
   and SENT[-1][1]["dry"] is True and SENT[-1][1]["actor"] == "trainer"
   and SENT[-1][1]["usernames"] == ["kurs-tn01", "kurs-tn03"], SENT)
ok("Vorschau: wer, wer nicht und warum, Zahl eintippen",
   "1 von 2" in t and "Schlüssel k-1" in t and 'name="count"' in t
   and "Noch ist nichts geschehen" in t, t[:3000])
SENT.clear()
r = pc.post("/users/bulk/run", headers=PH,
            data={"do": "delete", "u": ["kurs-tn01", "kurs-tn03"], "count": "2"})
ok("falsche Zahl: 400, nur gefragt (dry), nichts geloescht",
   r.status_code == 400 and all(s[1]["dry"] for s in SENT)
   and "genau 1" in r.get_data(as_text=True), SENT)
SENT.clear()
r = pc.post("/users/bulk/run", headers=PH,
            data={"do": "delete", "u": ["kurs-tn01", "kurs-tn03"], "count": "1"})
t = r.get_data(as_text=True)
ok("richtige Zahl: erst Vorschau, dann ausgefuehrt, Ergebnis je Konto",
   r.status_code == 200 and [s[1]["dry"] for s in SENT] == [True, False]
   and "1 von 2" in t and "Benutzern gelöscht" in t and "Schlüssel k-1" in t, t[:3000])
SENT.clear()
r = pc.post("/users/bulk/run", headers=PH, data={"do": "lock", "u": ["kurs-tn01"]})
ok("sperren: ohne Zahl, gleich ausgefuehrt (ein Aufruf, nicht dry)",
   r.status_code == 200 and [s[1]["dry"] for s in SENT] == [False], SENT)
SENT.clear()
r = pc.post("/users/bulk/run", headers=dict(PH, Origin="https://evil.example"),
            data={"do": "lock", "u": ["kurs-tn01"]})
ok("ausfuehren aus fremder Herkunft: 403", r.status_code == 403 and not SENT)
src = open(os.path.join(ROOT, "platform", "services", "portal", "app.py"), encoding="utf-8").read()
start = src.index("def users_bulk_preview")
ok("das Portal prueft keine Rolle eines Zielkontos selbst (die Regel liegt in identity)",
   "server_admin" not in src[start:src.index("def users_bulk_run")]
   and "tenant_admin" not in src[start:])

print("")
print("D. Konten, die den Knoten verwalten (CS 1332)")
from werkzeug.security import check_password_hash  # noqa: E402
json.dump([rec("chef", ["server_admin", "admin"], "t-def"), rec("hilfe", ["support"], "t-def"),
           rec("verwalter", ["tenant_admin"], "t-def"), rec("person", ["user"], "t-def")],
          open(m.USERS_FILE, "w"))


def who(name):
    return next(u for u in json.load(open(m.USERS_FILE)) if u["username"] == name)


def setpw(actor, target):
    return c.post(f"/internal/users/{target}/password", headers=H, json={
        "actor": actor, "password": "neues-kennwort", "must_change_password": False}).status_code


def put(actor, target, **body):
    return c.put(f"/internal/users/{target}", json=dict(body, actor=actor), headers=H).status_code


for t in ("chef", "hilfe"):
    before = who(t)
    codes = [setpw("verwalter", t), put("verwalter", t, roles=["user"], active=True),
             put("verwalter", t, email="ich@example.org"),
             c.delete(f"/internal/users/{t}", json={"actor": "verwalter"}, headers=H).status_code]
    ok(f"tenant_admin desselben Mandanten an {t}: Passwort, Rollen, E-Mail, Löschen je 403",
       codes == [403] * 4 and who(t) == before, codes)
    r = c.post("/internal/keys", headers=H, json={"actor": "verwalter", "principal": t,
                                                  "label": "x", "roles": ["user"], "days": 1})
    ok(f"... und kein Schlüssel auf {t}", r.status_code == 403
       and "verwaltet den Knoten" in r.get_json()["error"], (r.status_code, r.get_json()))
    ok(f"... und keine Kopplung auf {t}", "verwaltet den Knoten" in m.key_coupling_refusal(
        m.load_users(), "verwalter", t, ["user"], None))
r = c.post("/internal/users/bulk", json={"actor": "verwalter", "do": "delete",
                                         "usernames": ["hilfe", "person"], "dry": True}, headers=H)
rows = {x["user"]: x["ok"] for x in (r.get_json() or {}).get("rows") or []}
ok("gesammelt: support bleibt, die Person geht", rows == {"hilfe": False, "person": True},
   r.get_json())
ok("die eigenen Leute verwaltet er weiter", setpw("verwalter", "person") == 200
   and check_password_hash(who("person")["password_hash"], "neues-kennwort"))
ok("ein server_admin darf es bei allen", [setpw("chef", t) for t in ("hilfe", "verwalter")]
   == [200, 200] and put("chef", "hilfe", roles=["support", "user"]) == 200)


def anlegen():
    return c.post("/internal/users", headers=H, json={
        "actor": "verwalter", "username": "anna", "password": "kennwort-1", "roles": ["user"],
        "must_change_password": False}).status_code


ok("anna angelegt", anlegen() in (200, 201))
# ein neues Passwort zaehlt den Zaehler hoch: er darf danach nicht auf den
# Anfangswert eines gleich darauf angelegten Kontos treffen
for _i in range(3):
    setpw("verwalter", "anna")
b = m.app.test_client()
b.post("/auth/login", data={"username": "anna", "password": "neues-kennwort"},
       headers={"Origin": "http://localhost"})
with b.session_transaction() as s0:
    kept = dict(s0)
ok("anna ist angemeldet", b.get("/auth/whoami").status_code == 200)
c.delete("/internal/users/anna", json={"actor": "verwalter"}, headers=H)
ok("anna gelöscht und unter demselben Namen neu angelegt", anlegen() in (200, 201))
ok("der Zähler beginnt für jedes Konto anders", len({m.fresh_epoch() for _i in range(50)}) == 50)
with b.session_transaction() as s1:
    s1.clear()
    s1.update(kept)
ok("der alte Browser ist nicht als die neue anna angemeldet",
   b.get("/auth/whoami").status_code == 401, b.get("/auth/whoami").get_data(as_text=True)[:200])

print("")
print("ALLE BESTANDEN" if not fails else f"{fails} FEHLGESCHLAGEN")
sys.exit(1 if fails else 0)

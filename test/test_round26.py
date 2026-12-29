#!/usr/bin/env python3
"""Suchrunde 26 (CS 1386, 0.1.585): was am Namen einer Instanz hängt.

Gegen den ECHTEN Identity-Code und eine echte PostgreSQL:
  A  Entfernen beendet Abos, auf die Instanz begrenzte Schlüssel und offene
     Tickets; Umbenennen nimmt sie mit; fremde bleiben.
  B  Datenrechte, Freigaben und Herkunft ziehen beim Umbenennen mit; wer den
     alten Namen neu nimmt, erbt nichts.
  C  Ein hochgeladenes Paket ändert keine Typen einer App, die ein anderer
     Mandant auch hat; `release` gibt unbenutzte Typen frei.

Aufruf: bash test/runner/run.sh test_round26.py
"""
import contextlib
import importlib
import io
import json
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
PLATFORM = os.path.join(HERE, "..", "platform")
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-r26-")
fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}"
          + ("" if cond else f"\n      {str(detail)[:700]}"))


DSN = os.environ.get("TS_DSN", "")
try:
    import flask  # noqa: F401
    import psycopg2
except ImportError as e:
    print(f"SKIP  {e}")
    sys.exit(2)
if not DSN:
    print("SKIP  TS_DSN fehlt (bash test/runner/run.sh test_round26.py)")
    sys.exit(2)

T1, T2 = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
d = tempfile.mkdtemp(prefix="oaap-r26-id-")
os.environ.update(SESSION_SECRET="s", SETUP_TOKEN="t", INTERNAL_API_KEY="k",
                  OAAP_IDENTITY_DATA_DIR=d)
sys.path.insert(0, PLATFORM)
sys.path.insert(0, os.path.join(PLATFORM, "services"))
sys.path.insert(0, os.path.join(PLATFORM, "services", "identity"))
ident = importlib.import_module("app")
sys.path.pop(0)
sys.modules.pop("app", None)
for attr, f in (("USERS_FILE", "users.json"), ("KEYS_FILE", "api-keys.json"),
                ("COUPLINGS_FILE", "couplings.json"), ("AUDIT_LOG", "audit.jsonl")):
    setattr(ident, attr, os.path.join(d, f))
import appctl as a  # noqa: E402

admin = psycopg2.connect(DSN)
admin.autocommit = True


def psql(sql):
    with admin.cursor() as cur:
        cur.execute(sql)
        try:
            rows = cur.fetchall()
        except psycopg2.ProgrammingError:
            rows = []
    return types.SimpleNamespace(stdout="\n".join(
        "|".join("" if v is None else json.dumps(v) if isinstance(v, (dict, list)) else str(v)
                 for v in r) for r in rows))


def identity_exec(script, env=None):
    old = dict(os.environ)
    os.environ.update(env or {})
    sys.modules["app"] = ident
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            exec(compile(script, "<identity>", "exec"), {"__name__": "i"})
    finally:
        os.environ.clear()
        os.environ.update(old)
        sys.modules.pop("app", None)
    return out.getvalue()


a._store_psql, a._identity_exec = psql, identity_exec
a.has_profile, a._store_running = (lambda p: True), (lambda: True)
a.store_schemas = lambda: [{"schema": f"twin_{t}"} for t in (T1, T2)]
a._twin_schema_exists = lambda s: s in (f"twin_{T1}", f"twin_{T2}")
a.resolve_tenant = lambda ref: ref or T1
a.audit_tenant = lambda *x, **k: None
os.makedirs(a.APPS_DIR, exist_ok=True)


def quiet(fn, *x, **k):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            return fn(*x, **k), out.getvalue()
        except SystemExit:
            return SystemExit, out.getvalue()


# ----------------------------------------------------------------- A: Zugänge
print("A. Was auf eine Instanz begrenzt ist")
PATHS = [{"name": "docs", "path": "/api/v1"}]


def setup():
    users = [{"username": "anna", "kind": "human", "roles": ["user"], "groups": [],
              "tenant": T1, "active": True, "password_hash": ""}]
    for inst in ("wiki", "andere"):
        users.append({"username": f"api:{inst}.partner", "kind": "machine", "roles": ["user"],
                      "groups": [], "tenant": T1, "active": True, "password_hash": "",
                      "app_client": {"instance": inst, "label": "partner", "paths": PATHS,
                                     "rate": 120}})
    json.dump(users, open(ident.USERS_FILE, "w"))
    json.dump([], open(ident.KEYS_FILE, "w"))
    json.dump([{"id": f"c-{i}", "kind": "app-client", "state": "open", "instance": i,
                "tenant": T1, "principal": f"api:{i}.partner"} for i in ("wiki", "andere")],
              open(ident.COUPLINGS_FILE, "w"))
    us, out = ident.load_users(), {}
    for inst in ("wiki", "andere"):
        out["api", inst] = ident.issue_key(us, f"api:{inst}.partner", ["user"], inst, "p", 30,
                                           "t", paths=PATHS)[1]
        out["anna", inst] = ident.issue_key(us, "anna", ["user"], inst, "a", 30, "t")[1]
    out["anna", ""] = ident.issue_key(us, "anna", ["user"], "", "frei", 30, "t")[1]
    return out


def opens(tok, inst, uri="/api/v1/x"):
    with ident.app.test_request_context("/verify"):
        user, _m, refusal = ident._by_key(tok, inst, uri=uri)
    return user is not None and refusal is None


ident._login_blocked = lambda b: False
ident._login_failed = lambda b: None
K = setup()
ok("A0 Ausgangslage: alle öffnen ihre Instanz",
   opens(K["api", "wiki"], "wiki") and opens(K["anna", "wiki"], "wiki"))
n = a.instance_access_retire("wiki")
ok("A1 Entfernen beendet Abo, Schlüssel und Ticket", n == {"clients": 1, "keys": 2, "tickets": 1, "people": 0}, n)
ok("A2 ... keiner öffnet eine neue Instanz gleichen Namens",
   not opens(K["api", "wiki"], "wiki") and not opens(K["anna", "wiki"], "wiki"))
ok("A3 ... die der anderen Instanz und der unbegrenzte bleiben",
   opens(K["api", "andere"], "andere") and opens(K["anna", "andere"], "andere")
   and opens(K["anna", ""], "wiki"))
st = {c["id"]: c["state"] for c in ident.load_couplings()}
ok("A4 ... nur das eigene Ticket", st == {"c-wiki": "withdrawn", "c-andere": "open"}, st)

K = setup()
n = a.instance_access_follow("wiki", "handbuch")
ok("A5 Umbenennen: Abo und Schlüssel öffnen die Instanz unter dem neuen Namen",
   opens(K["api", "wiki"], "handbuch") and opens(K["anna", "wiki"], "handbuch"), n)
ok("A6 ... und nicht mehr den alten", not opens(K["api", "wiki"], "wiki")
   and not opens(K["anna", "wiki"], "wiki"))
u = ident.find_user(ident.load_users(), "api:handbuch.partner") or {}
ok("A7 ... das Abo heißt nach der Instanz, das Ticket folgt",
   u.get("app_client", {}).get("instance") == "handbuch"
   and any(c["instance"] == "handbuch" and c["principal"] == "api:handbuch.partner"
           for c in ident.load_couplings()), u)
ok("A8 ... die Pfade begrenzen weiter", not opens(K["api", "wiki"], "handbuch", "/admin"))
found = ident.instance_access_leftovers({"handbuch"})
ok("A9 Überbleibsel werden genannt, nicht beendet",
   list(found) == ["andere"] and len(found["andere"]) == 3 and opens(K["api", "andere"], "andere"), found)
a._identity_exec = lambda *x, **k: (_ for _ in ()).throw(RuntimeError("identity steht"))
r, out = quiet(a.instance_name_clear, "wiki", T1)
ok("A10 kann nicht aufgeräumt werden, wird nicht installiert",
   r is SystemExit and "nothing was installed" in out, out)
a._identity_exec = identity_exec

# ------------------------------------------------------------- B: Datenrechte
print("B. Datenrechte beim Umbenennen")
psql("DROP SCHEMA IF EXISTS oaap_model CASCADE")
for t in (T1, T2):
    psql(f'DROP SCHEMA IF EXISTS "twin_{t}" CASCADE')
    psql(f'CREATE SCHEMA "twin_{t}"')
    a_schema = f"twin_{t}"
    psql(f'CREATE TABLE "{a_schema}".app_shares (principal text, instance text, ended_at timestamptz,'
         ' ended_by text)')
    psql(f'CREATE TABLE "{a_schema}".objects (id int, type_key text, owner_origin text)')
    psql(f'CREATE TABLE "{a_schema}".source_keys (origin text)')
    psql(f'CREATE TABLE "{a_schema}".groups (group_key text, origin text)')
a._model_ensure_schema()
for k in ("Person", "Machine"):
    psql("INSERT INTO oaap_model.type_definitions (key, kind, origin, package, version, definition)"
         f" VALUES ('{k}', 'object_types', 'app:kern', 'kern', '1', '{{\"key\": \"{k}\"}}')")
INST = {"app_id": "node-red", "tenant": T1, "instance_rights": ["twin"],
        "granted": {"reads": ["Person"], "writes": ["Person"]}}
a.instance_rights_bind("flows", T1, INST)
psql("INSERT INTO oaap_model.bindings (instance, type_key, direction) VALUES ('neu', 'Machine', 'consumes')")
s = f'"twin_{T1}"'
psql(f"INSERT INTO {s}.app_shares VALUES ('client:app-flows-aaaaaa', 'flows', NULL, NULL)")
psql(f"INSERT INTO {s}.objects VALUES (1, 'Person', 'app:node-red:flows'), (2, 'Person', 'app:kern')")
psql(f"INSERT INTO {s}.groups VALUES ('g.x', 'app:node-red:flows')")


def rights(i):
    return sorted((b["direction"], b["type_key"]) for b in a.model_bindings_of(i))


before = rights("flows")
a.model_follow_instance(INST, "flows", "neu")
ok("B1 die Rechte ziehen mit, was unter dem neuen Namen lag, geht",
   before and rights("neu") == before and rights("flows") == [], (before, rights("neu")))
ok("B2 die Freigabe gehört der umbenannten Instanz",
   psql(f"SELECT instance FROM {s}.app_shares").stdout == "neu")
ok("B3 ihre Objekte und Gruppen bleiben ihre, fremde bleiben fremd",
   psql(f"SELECT owner_origin FROM {s}.objects ORDER BY id").stdout
   == "app:node-red:neu\napp:kern"
   and psql(f"SELECT origin FROM {s}.groups").stdout == "app:node-red:neu")
psql("INSERT INTO oaap_model.bindings (instance, type_key, direction) VALUES ('alt', 'Person', 'contributes')")
psql(f"INSERT INTO {s}.app_shares VALUES ('client:app-alt-bbbbbb', 'alt', NULL, NULL)")
r, out = quiet(a.instance_name_clear, "alt", T1)
ok("B4 eine neue Instanz erbt keine Rechte und keine Freigabe ihres Vorgängers",
   rights("alt") == [] and psql(f"SELECT count(*) FROM {s}.app_shares WHERE instance = 'alt' "
                                "AND ended_at IS NULL").stdout == "0", out)

a.save_gates({"gates": {}, "processes": {"p": {"tenant": T1, "instance": "flows"},
                                         "q": {"tenant": T1, "instance": "x"}}})
a.save_tenants({T1: {"label": "eins", "shortlinks": {"instance": "flows"}},
                T2: {"label": "zwei", "shortlinks": {"instance": "y"}}})
a.gates_follow_instance("flows", "neu")
ok("B5 Tor-Prozess und Kurzlink-Dienst zeigen auf den neuen Namen",
   {k: p["instance"] for k, p in a.load_gates()["processes"].items()} == {"p": "neu", "q": "x"}
   and [a.load_tenants()[t]["shortlinks"]["instance"] for t in (T1, T2)] == ["neu", "y"])
import inspect  # noqa: E402
src = inspect.getsource(a.rekey_instance)
ok("B6 alles hängt an rekey_instance -- dem Weg, den auch die Mandanten-Umbenennung nimmt",
   all(f in src for f in ("instance_access_follow(", "model_follow_instance(",
                          "events_follow_instance(", "gates_follow_instance("))
   and "events_follow_instance(" not in inspect.getsource(a.rename_instance))

inst_src = inspect.getsource(a._install_from_dir)
ok("B7 aufgeräumt wird erst nach allen Ablehnungen und vor den eigenen Rechten",
   max(inst_src.index(f) for f in ("egress_install_refusal(", "tun_refusal(", "socket_refusal(",
                                   "authz_admin_refusal(", "retained_data_refusal("))
   < inst_src.index("instance_name_clear(") < inst_src.index("model_bind_declarations("))

N = {"instances": {"wiki2": {"tenant": T1, "name": "wiki2",
                             "former_names": [{"name": "wiki", "until": a._in_days(30)}],
                             "former_keys": [{"key": "wiki", "until": a._in_days(30)}]}}}
ok("B8 solange der alte Name antwortet, ist er für andere vergeben (auf oaap-test: zwei Seiten "
   "für eine Adresse, das Gateway lehnte alles ab)",
   a.former_name_held(N, T1, "wiki", "x") and a.former_name_held(N, T2, "y", "wiki"))
ok("B9 ... die umbenannte selbst darf zurück, andere Mandanten bleiben frei",
   not a.former_name_held(N, T1, "wiki", "wiki", mine="wiki2")
   and not a.former_name_held(N, T2, "wiki", "zwei-wiki"))
N["instances"]["wiki2"]["former_names"][0]["until"] = "2000-01-01T00:00:00+00:00"
N["instances"]["wiki2"]["former_keys"][0]["until"] = "2000-01-01T00:00:00+00:00"
ok("B10 nach der Schonfrist ist er frei", not a.former_name_held(N, T1, "wiki", "wiki"))
ok("B11 jede Tür fragt danach", "former_name_held(" in inspect.getsource(a.instance_name_taken))

# --------------------------------------------------------------- C: Typregister
print("C. Typen einer App, die mehrere Mandanten haben")


def dm(*attrs, key="asset.card"):
    return {"group_types": [{"key": key, "on": "Machine", "title": "Karte",
                             "attributes": list(attrs)}]}


def reg(version, decl, app="bestand", **k):
    return quiet(a.model_register_data_model, f"app:{app}", app, version, decl, **k)


def attrs(key="asset.card"):
    return (a.model_show(key) or {}).get("definition", {}).get("attributes")


reg("1.0.0", dm("ort"))
r, out = reg("1.0.1", dm("ort", "xx"), foreign=True)
ok("C1 ein hochgeladenes Paket ergänzt keinen gemeinsamen Typ",
   r is SystemExit and attrs() == ["ort"], out)
try:
    with contextlib.redirect_stderr(io.StringIO()):
        a.model_register_data_model("app:bestand", "bestand", "1.0.1", dm("ort", "xx"), foreign=True)
    said = ""
except SystemExit as e:
    said = str(e.code)
ok("C1b der Grund steht im Abbruch selbst (der Hochladende las sonst „1“)", "comes from a store" in said, said)
ok("C2 ... und die Absage nennt keinen anderen Mandanten",
   "zwei" not in out and T2 not in out, out)
r, out = reg("1.0.1", dm("ort", key="asset.neu"), foreign=True)
ok("C3 ... belegt auch keinen neuen", r is SystemExit and a.model_show("asset.neu") is None, out)
ok("C4 unveränderte Typen darf es benutzen", reg("1.0.1", dm("ort"), foreign=True)[0] is not SystemExit)
reg("1.1.0", dm("ort", "neu"), check_only=True)
ok("C5 eine Generalprobe schreibt nichts", attrs() == ["ort"])
ok("C6 das echte Update geht", reg("1.1.0", dm("ort", "neu"))[0] is not SystemExit
   and attrs() == ["ort", "neu"])
P = a.package_from_operator
ok("C7 Herkunft: Store, Git, Verzeichnis und server_admin ja, Upload mit Token nein",
   P({"kind": "git"}) and P({"kind": "local"}) and P({"kind": "artifact", "store_source": "s"})
   and P({"kind": "artifact", "sideloaded_by": "cli"}) and not P({"kind": "artifact"}))
R = {"instances": {"a": {"app_id": "bestand", "tenant": T2}}}
ok("C8 nur eine App in einem ANDEREN Mandanten zählt, keine Generalprobe",
   a.app_in_other_tenant(R, "bestand", T1) and not a.app_in_other_tenant(R, "bestand", T2)
   and not a.app_in_other_tenant(R, "x", T1)
   and not a.app_in_other_tenant({"instances": {"a": {"app_id": "bestand", "tenant": T2,
                                 "rehearsal": {"of": "b"}}}}, "bestand", T1))
reg("1", {"object_types": [{"key": "Karte", "title": "K"}, {"key": "Frei", "title": "F"}],
          "group_types": [{"key": "karte.g", "on": "Karte", "title": "G", "attributes": []}]},
    app="lager")
psql(f"INSERT INTO \"twin_{T2}\".groups VALUES ('karte.g', 'app:lager')")
r, out = quiet(a.model_release, "lager")
ok("C9 release ohne --yes ändert nichts", r is SystemExit and a.model_show("Frei") is not None, out)
r, out = quiet(a.model_release, "lager", True)
ok("C10 frei wird nur, was nichts benutzt -- auch nicht über einen anderen Typ",
   r == ["Frei"] and a.model_show("Karte") and a.model_show("karte.g"), (r, out))

for t in (T1, T2):
    psql(f'DROP SCHEMA "twin_{t}" CASCADE')
psql("DROP SCHEMA oaap_model CASCADE")
print("\nALL PASS" if not fails else f"\n{fails} FAILURES")
sys.exit(1 if fails else 0)

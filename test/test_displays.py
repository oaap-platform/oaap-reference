#!/usr/bin/env python3
"""Eine Anzeige: ein Bildschirm, der genau eine Adresse einer App erreicht
(RFC-0159 §14, Stufe 2a).

Der Satz, den diese Datei verteidigt: Wer vor dem Bildschirm steht, kommt
nirgends sonst hin. Die Liste der Wege stammt deshalb aus der erzeugten
Gateway-Datei und der festen Caddyfile, nicht aus dem Gedächtnis.

Aufruf: python3 test/test_displays.py
"""
import importlib
import json
import os
import re
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
PLATFORM = os.path.join(HERE, "..", "platform")
fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail != "":
        print(f"      {str(detail)[:500]}")


try:
    import flask  # noqa: F401
except ImportError:
    print("SKIP  flask/werkzeug fehlen")
    sys.exit(0)

DATA = tempfile.mkdtemp(prefix="oaap-display-")
os.makedirs(os.path.join(DATA, "app", "apps-caddy"))
os.environ.update(SESSION_SECRET="s", SETUP_TOKEN="t", INTERNAL_API_KEY="k",
                  OAAP_IDENTITY_DATA_DIR=DATA, OAAP_DATA_DIR=DATA,
                  OAAP_THROTTLE_DB=os.path.join(DATA, "oaap-throttle-x.sqlite"))
sys.path.insert(0, PLATFORM)
sys.path.insert(0, os.path.join(PLATFORM, "services"))
import displays  # noqa: E402
import appctl  # noqa: E402

print("1. Das Manifest")
ROUTES = [{"path": "/", "roles": ["user"]}, {"path": "/offen", "roles": ["public"]},
          {"path": "/admin", "roles": ["admin"]}]


def why(**d):
    return displays.declaration_error({"routes": ROUTES, "display": d})


GOOD = {"path": "/anzeige", "choose": "/tafeln/bildschirm"}
ok("ohne Block kein Fehler, keine Anzeige", displays.declaration_error({}) == "" and displays.display_of({}) == {})
ok("der gute Fall", why(**GOOD) == "", why(**GOOD))
ok("nie die ganze App", why(path="/", choose="/x") != "")
ok("nicht unter einer Route ohne Anmeldung", why(path="/offen/a", choose="/x") != "")
ok("nicht unter einer Route ohne die Rolle user", why(path="/admin/a", choose="/x") != "")
ok("die Auswahl liegt nicht unter der Ansicht", why(path="/anzeige", choose="/anzeige/wahl") != "")
ok("nur die zwei Felder", why(path="/anzeige", choose="/x", mehr=1) != "")
ok("appctl prüft es mit", any("display" in e for e in [displays.declaration_error(
    {"routes": ROUTES, "display": {"path": "/"}})]) and "displays.declaration_error(m)" in
   open(os.path.join(PLATFORM, "appctl.py"), encoding="utf-8").read())
ok("der Kopfzeilenwert kommt heil zurück", displays.site_parse(displays.site_value("tafel", GOOD)) ==
   dict(GOOD, instance="tafel"))
ok("ein gefälschter Wert ist keiner", all(displays.site_parse(v) is None for v in
   ("", "tafel", "tafel / /x", "tafel /a /b /c", "Ta fel /a /b", "tafel /a/.. /b")))

print("\n2. Das Gateway")
with open(appctl.REGISTRY, "w", encoding="utf-8") if os.path.isdir(os.path.dirname(appctl.REGISTRY)) \
        else open(os.devnull, "w") as f:
    pass
os.makedirs(os.path.dirname(appctl.REGISTRY), exist_ok=True)
with open(appctl.REGISTRY, "w", encoding="utf-8") as f:
    json.dump({"instances": {"tafel": {"display": GOOD, "routes": ROUTES}, "ohne": {"routes": ROUTES},
                             "probe": {"display": GOOD, "rehearsal": True, "routes": ROUTES}}}, f)
site = "\n".join(appctl.site_body(ROUTES, "c", 80, scope="tafel", tenant="t-a", login_only=False, opened=frozenset()))
ohne = "\n".join(appctl.site_body(ROUTES, "c", 80, scope="ohne", tenant="t-a", login_only=False, opened=frozenset()))
auth = site.split("handle /auth/*", 1)[1].split("\n\t}", 1)[0]
LINE = 'request_header X-OAAP-Site-Display "tafel /anzeige /tafeln/bildschirm"'
ok("im /auth/*-Block steht, was hier gekoppelt werden kann", LINE in auth and site.count(LINE) == 1, auth)
ok("die Kopfzeile eines Clients fällt vorher weg",
   "\trequest_header -X-OAAP-Site-Display" in site.split("handle /auth/*", 1)[0])
ok("eine App ohne Anzeige und eine Probe setzen nichts",
   'X-OAAP-Site-Display "' not in ohne and appctl.site_display_lines("probe") == [])
ok("X-OAAP-Terminal steht auf der einen Liste und wird kopiert",
   displays.HEADER in appctl.IDENTITY_HEADERS and displays.HEADER in appctl._COPY_IDENTITY.split())
ok("eine Seite von gestern gilt als veraltet", appctl._site_identity_stale(
    site.replace(" X-OAAP-Terminal", "")) and not appctl._site_identity_stale(site))
caddy = open(os.path.join(PLATFORM, "Caddyfile"), encoding="utf-8").read()
want = set(appctl.IDENTITY_HEADERS)
blocks = re.split(r"\n(?=\t+handle)", caddy)
bad = [b.split("\n")[0].strip() for b in blocks
       if 0 < len({h for h in want if re.search(rf"request_header -{h}\n", b)}) < len(want)]
ok("feste Caddyfile: wo eine Kopfzeile gestrichen wird, alle", not bad, bad)
ok("feste Caddyfile: jede Prüfung kopiert alle", all(
    want <= set(ln.split()[1:]) for ln in caddy.splitlines() if ln.strip().startswith("copy_headers")))
portal_auth = caddy.split("handle /auth/*", 1)[1].split("\n\t}", 1)[0]
ok("auf der Portaladresse streicht das Gateway die Kopplungszeile", "-X-OAAP-Site-Display" in portal_auth
   and "-X-OAAP-Site-Display" in "\n".join(appctl._portal_site_body()))
con = open(os.path.join(PLATFORM, "services", "connect", "app.py"), encoding="utf-8").read()
ch = re.search(r"IDENTITY_HEADERS = \((.*?)\n\nHOP|IDENTITY_HEADERS = \((.*?)\"\)\n", con, re.S).group(0)
ok("der Konnektor führt dieselbe Liste", set(re.findall(r'"(X-OAAP-[A-Za-z-]+)"', ch)) == want, ch)

print("\n3. Koppeln")
sys.path.insert(0, os.path.join(PLATFORM, "services", "identity"))
sys.modules.pop("app", None)
m = importlib.import_module("app")
for n, fn in (("USERS_FILE", "users.json"), ("KEYS_FILE", "api-keys.json"),
              ("THROTTLE_FILE", "login-throttle.json"), ("AUDIT_LOG", "audit.jsonl"),
              ("TENANTS_FILE", "tenants.json"), ("MODES_FILE", "modes.json")):
    setattr(m, n, os.path.join(DATA, fn))
with open(m.TENANTS_FILE, "w", encoding="utf-8") as f:
    json.dump({"tenants": {"t-d": {"label": "default"}, "t-a": {"label": "a"}, "t-b": {"label": "b"}}}, f)


def person(name, roles, tenant, kind="human", pw=""):
    return {"username": name, "display_name": name, "kind": kind, "roles": roles, "groups": [],
            "password_hash": m.generate_password_hash(pw) if pw else "", "tenant": tenant,
            "active": True, "session_epoch": 0}


with open(m.USERS_FILE, "w", encoding="utf-8") as f:
    json.dump([person("root", ["server_admin", "user"], "t-d"), person("chef", ["tenant_admin", "user"], "t-a", pw="geheim-123"),
               person("fremd", ["tenant_admin", "user"], "t-b"), person("anna", ["user"], "t-a"),
               person("platz", ["admin", "user"], "t-a", "machine")], f)

SITE = {"X-OAAP-Site-Display": displays.site_value("tafel", GOOD), "X-OAAP-Site-Tenant": "t-a",
        "X-Forwarded-Host": "tafel.node.test:8443", "X-Forwarded-Proto": "https"}
INT = {"X-OAAP-Internal-Key": "k"}
NAV = {"Sec-Fetch-Mode": "navigate", "Accept": "text/html"}


def screen(ip="10.0.0.1", c=None):
    c = c or m.app.test_client()
    r = c.get("/auth/terminal", headers={**SITE, "X-Forwarded-For": ip})
    t = r.get_data(as_text=True)
    code = re.search(r'class="code">([A-Z0-9]{4})-([A-Z0-9]{4})<', t)
    dig = re.search(r'class="digits">(\d{3})<', t)
    return c, r, (code.group(1) + code.group(2)) if code else "", dig.group(1) if dig else ""


api = m.app.test_client()


def pair(code, digits, actor="chef", view="/anzeige/uebung", instance="tafel", place="Halle 2", **kw):
    return api.post("/internal/displays/pair", headers=INT, json={
        "actor": actor, "code": code, "digits": digits, "view": view, "instance": instance,
        "place": place, **kw})


def poll(c):
    return c.post("/auth/terminal/poll", headers=SITE).get_json()


def verify(c, uri, instance="tafel", roles="user", tenant="t-a", **h):
    q = f"/verify?roles={roles}" + (f"&instance={instance}" if instance else "") + (f"&tenant={tenant}" if tenant else "")
    return c.get(q, headers={**({"X-Forwarded-Uri": uri} if uri is not None else {}), **h})


c, r, code, dig = screen()
ok("der Bildschirm zeigt Code, Ziffern und QR", r.status_code == 200 and code and dig
   and "<svg" in r.get_data(as_text=True), r.get_data(as_text=True)[-600:])
ok("ohne die Zeile des Gateways gibt es nichts zu koppeln",
   "keine Ansicht" in m.app.test_client().get("/auth/terminal").get_data(as_text=True))
raw = open(os.path.join(DATA, "oaap-pairing-x.sqlite"), "rb").read()
ok("gespeichert sind nur Hashes", code.encode() not in raw)
ok("vor dem Koppeln: offen, und kein Zugang", poll(c)["state"] == "open" and
   verify(c, "/anzeige/uebung").status_code == 303)
ok("ein Mitglied ohne die Rolle: 403", pair(code, dig, "anna").status_code == 403)
ok("der Administrator eines anderen Mandanten: wie ein unbekannter Code",
   pair(code, dig, "fremd").status_code == 404 and
   api.get("/internal/displays/pairing", headers=INT, query_string={"actor": "fremd", "code": code}).status_code == 404)
ok("eine Adresse außerhalb der Ansichten", all(pair(code, dig, view=v).status_code == 400 for v in
   ("/anzeige", "/", "/v/1", "/anzeige/../v", "/anzeigen/x", "/anzeige/%2e%2e/v", "")))
ok("eine andere Anwendung", pair(code, dig, instance="ohne").status_code == 400)
ok("ohne Ort und mit 400 Tagen nicht", pair(code, dig, place=" ").status_code == 400
   and pair(code, dig, days=400).status_code == 400)
falsch = f"{(int(dig) + 1) % 1000:03d}"
r = pair(code, falsch)
ok("falsche Ziffern: noch zwei Versuche", r.status_code == 400 and "2 Versuche" in r.get_json()["error"], r.get_json())
other = m.app.test_client()
ok("ein zweiter Browser, der den Code kennt, bekommt nichts", poll(other)["state"] == "gone")
r = pair(code, dig, title="Übungsteam")
ok("Koppeln", r.status_code == 201, r.get_json())
key = r.get_json()["key"]
kid = key["id"]
ok("derselbe Code ein zweites Mal: nein", pair(code, dig).status_code == 404)
ok("der zweite Browser weiterhin nichts", poll(other)["state"] == "gone")
twin = m.app.test_client()               # dieselbe Sitzung, vor dem Abholen kopiert
with c.session_transaction() as s0, twin.session_transaction() as s1:
    s1.update(dict(s0))
r = poll(c)
ok("der Bildschirm holt die Sitzung ab, mit der Ansicht als Ziel", r == {"state": "paired", "next": "/anzeige/uebung"}, r)
ok("genau einmal, auch mit kopiertem Keks", poll(twin)["state"] == "gone")
rec = next(k for k in m.load_keys() if k["id"] == kid)
u = m.find_user(m.load_users(), f"display:tafel.{kid}")
ok("ein eigenes Maschinenkonto mit dem Ort als Namen", u and u["kind"] == "machine" and u["roles"] == ["user"]
   and u["display_name"] == "Halle 2" and u["tenant"] == "t-a", u)
ok("die Antwort trägt kein Geheimnis", "secret" not in r and "hash" not in json.dumps(key))
ok("die Tür für Personen stellt dafür keinen Schlüssel aus", api.post("/internal/keys", headers=INT, json={
    "actor": "root", "principal": u["username"], "roles": ["user"]}).status_code == 403)
c3, _r, code3, dig3 = screen("10.0.0.3")
f3 = f"{(int(dig3) + 1) % 1000:03d}"
codes = [pair(code3, f3).status_code for _ in range(3)]
ok("dreimal falsch beendet die Kopplung, auch für die richtigen Ziffern",
   codes == [400, 400, 409] and pair(code3, dig3).status_code == 404 and poll(c3)["state"] == "gone", codes)
c4, _r, code4, dig4 = screen("10.0.0.4")
real = m.time.time
m.time.time = lambda: real() + 301
ok("abgelaufen nach fünf Minuten", pair(code4, dig4).status_code == 404 and poll(c4)["state"] == "gone")
m.time.time = real
st = [screen("10.0.0.9")[1].status_code for _ in range(11)]
ok("höchstens zehn offene je Adresse", st == [200] * 10 + [429], st)
c5, _r, a5, _d = screen("10.0.0.5")
_c, _r, b5, _d = screen("10.0.0.5", c5)
ok("neu laden ersetzt die eigene Kopplung", a5 != b5 and pair(a5, "000").status_code == 404)

print("\n4. Was die Anzeige erreicht")
r = verify(c, "/anzeige/uebung/karten?x=1")
ok("ihre Ansicht und alles darunter", verify(c, "/anzeige/uebung").status_code == 204 and r.status_code == 204, r.get_data())
ok("die App erfährt Art und Kennung", r.headers.get("X-OAAP-Terminal") == f"display:{kid}", dict(r.headers))
ok("… mit dem eigenen Konto und ohne Zusicherung einer Person",
   r.headers.get("X-OAAP-User") == u["username"] and r.headers.get("X-OAAP-User-Assertion") == "")
LEAVE = ["/", "/v/1", "/anzeige", "/anzeige/ueb", "/anzeige/uebung2", "/anzeige/uebung/../../v/1", "/mcp",
         "/anzeige/uebung/%2e%2e/x", "/anzeige%2fuebung", "/anzeige/uebung/..%2fx", "//anzeige/uebung",
         "/anzeige/uebung\\..\\v", "/platform/cases/v1", "/tafeln/bildschirm", "", None]
through = [p for p in LEAVE if verify(c, p).status_code == 204]
ok("keine andere Adresse derselben App, auch nicht mit Umwegen", not through, through)
uris = sorted(set(re.findall(r"uri (/verify\S*)", site + caddy + "\n".join(appctl._portal_site_body()))))
inner = [x for x in uris if "instance=tafel" in x and "roles=user" in x]
open_ = [(x, p) for x in uris for p in ("/", "/twin/v1/x", "/broker/", "/m/api/lage", "/platform/feedback", "/v/1")
         if c.get(x, headers={"X-Forwarded-Uri": p}).status_code < 300]
ok(f"alle {len(uris)} Prüfadressen des Gateways weisen sie ab", len(uris) > 5 and inner and not open_, open_)
foreign = [x for x in uris if x not in inner and c.get(x, headers={"X-Forwarded-Uri": "/anzeige/uebung"}).status_code < 300
           and "instance=tafel" not in x]
ok("auch mit ihrer eigenen Adresse nur an ihrer App", not foreign, foreign)
ok("eine andere Instanz und keine Instanz: nein", verify(c, "/anzeige/uebung", "ohne").status_code == 403
   and verify(c, "/anzeige/uebung", "").status_code == 403)
nobody = {p: c.get(p).status_code for p in ("/auth/whoami", "/auth/signins", "/auth/profile", "/auth/password",
                                             "/authz/effective", "/authz/admin/x", "/people/v1")}
ok("überall sonst ist sie niemand", all(v in (303, 401, 403, 404) for v in nobody.values()), nobody)
r = verify(c, "/v/1", **NAV)
t = r.get_data(as_text=True)
ok("wer sich verläuft, findet den Weg zurück", r.status_code == 403 and
   'href="https://tafel.node.test:8443/anzeige/uebung"' in t, t[-300:])
r = verify(c, "/v/1", Accept="text/html")
ok("auch über einfaches http ohne Sec-Fetch", "Zurück zur Ansicht" in r.get_data(as_text=True))
shut = [c.open(p, method=me, headers=NAV).status_code for p, me in (
    ("/auth/login", "GET"), ("/auth/login", "POST"), ("/auth/logout", "POST"), ("/auth/oidc/start", "GET"),
    ("/auth/oidc/callback", "GET"), ("/auth/terminal", "POST"))]
ok("Anmelden, Abmelden und Einrichten sind gesperrt", shut == [403] * 6, shut)
r = c.post("/auth/login", data={"username": "chef", "password": "geheim-123"})
ok("… auch mit richtigem Passwort, und sie läuft weiter", r.status_code == 403 and verify(c, "/anzeige/uebung").status_code == 204)
r = c.get("/auth/terminal", headers=SITE)
ok("neu gestartet auf /auth/terminal: zurück zur Ansicht", r.status_code == 303 and r.headers["Location"].endswith("/anzeige/uebung"))
r = c.get("/auth/terminal/state")
ok("der tägliche Ruf schreibt den Keks neu", r.status_code == 200 and "oaap_session" in r.headers.get("Set-Cookie", ""))
ok("eine Person mit gefälschter Kopfzeile bekommt sie leer",
   m.identity_headers(person("x", ["user"], "t-a"))["X-OAAP-Terminal"] == "")
with open(m.MODES_FILE, "w", encoding="utf-8") as f:
    json.dump({"instances": {"tafel": {"maintenance": {"message": "gleich"}, "tenant": "t-a"}}}, f)
t = verify(c, "/anzeige/uebung", **NAV).get_data(as_text=True)
ok("Wartung lädt sich selbst neu und bietet keine Anmeldung", 'content="60"' in t and "/auth/login" not in t, t)
t = verify(m.app.test_client(), "/", **NAV).get_data(as_text=True)
ok("für alle anderen wie bisher", 'content="60"' not in t and "/auth/login" in t)
os.remove(m.MODES_FILE)
with c.session_transaction() as s:
    ok("die Sitzung trägt kein Feld, das eine ältere Version liest", set(s) <= {"display_key", "_permanent"}, dict(s))

print("\n5. Verlängern und Trennen")


def door(what, actor="chef", **kw):
    return api.post(f"/internal/displays/{kid}/{what}", headers=INT, json={"actor": actor, **kw})


ok("nicht durch Fremde und nicht durch Mitglieder", door("extend", "fremd").status_code == 404
   and door("remove", "fremd").status_code == 404 and door("remove", "anna").status_code == 403)
with m._keys_lock():
    ks = m.load_keys()
    next(k for k in ks if k["id"] == kid)["expires"] = m._in_days_iso(3)
    m._save(m.KEYS_FILE, ks)
ok("Verlängern", door("extend", days=365).get_json()["expires"] > m._in_days_iso(300))
ok("Trennen", door("remove").status_code == 200)
r = verify(c, "/anzeige/uebung", **NAV)
ok("der nächste Aufruf ist abgewiesen, mit dem Weg zum Koppeln", r.status_code == 303 and r.headers["Location"] == "/auth/terminal")
r = verify(c, "/anzeige/uebung/karten", **{"Sec-Fetch-Mode": "cors"})
ok("ein Skript bekommt 401 display_ended", r.status_code == 401 and r.get_json() == {"error": "display_ended"})
ok("das Konto ist weg", m.find_user(m.load_users(), u["username"]) is None)
ok("Verlängern geht danach nicht", door("extend").status_code == 409)
t = c.get("/auth/terminal", headers={**SITE, "X-Forwarded-For": "10.0.0.7"}).get_data(as_text=True)
ok("der Bildschirm sagt es und zeigt einen neuen Code", "wurde abgemeldet" in t and 'class="digits"' in t)
c6, _r, code6, dig6 = screen("10.0.0.6")
k6 = pair(code6, dig6, "root").get_json()["key"]["id"]
poll(c6)
ok("ein server_admin darf es auch", verify(c6, "/anzeige/uebung").status_code == 204)
api.post(f"/internal/keys/{k6}/revoke", headers=INT, json={"actor": "chef"})
ok("Entziehen über die Schlüsselseite trennt genauso", verify(c6, "/anzeige/uebung").status_code == 401
   and m.find_user(m.load_users(), f"display:tafel.{k6}") is None)
c7, _r, code7, dig7 = screen("10.0.0.16")
k7 = pair(code7, dig7).get_json()["key"]["id"]
poll(c7)
vor = verify(c7, "/anzeige/uebung").status_code
m.revoke_key(k7)                         # nur der Schlüssel, das Konto bleibt (oaap key revoke)
ok("der entzogene Schlüssel allein genügt", vor == 204 and verify(c7, "/anzeige/uebung").status_code == 401)
c10, _r, code10, dig10 = screen("10.0.0.20")
pair(code10, dig10, place="Lager")
poll(c10)
rec10, _s = m.issue_key(m.load_users(), "platz", ["user"], "tafel", "Pult", 30, "chef", terminal=True)
rec11, _s = m.issue_key(m.load_users(), "platz", ["user"], "", "Frei", 30, "chef", terminal=True)
ended = m.retire_instance_terminals("tafel")
ok("mit der Instanz enden ihre Bildschirme und Terminals, sonst sähe sie die nächste gleichen Namens",
   sorted(ended) == ["Lager", "Pult"] and verify(c10, "/anzeige/uebung").status_code == 401
   and not next(k for k in m.load_keys() if k["id"] == rec11["id"])["revoked"], ended)
ok("ohne Namen endet nichts", m.retire_instance_terminals("") == [])
src = open(os.path.join(PLATFORM, "appctl.py"), encoding="utf-8").read()
for fn in ("remove_instance", "rekey_instance"):
    part = src.split(f"\ndef {fn}(", 1)[1].split("\ndef ", 1)[0]
    ok(f"{fn} ruft es", "instance_terminals_retire(" in part)
log = open(m.AUDIT_LOG, encoding="utf-8").read()
ok("im Protokoll stehen Ort und Ansicht, nie der Code", all(w in log for w in
   ("display.pair", "display.refused", "display.extend", "display.revoke", "Halle 2", "/anzeige/uebung"))
   and code not in log and code3 not in log)
c8 = m.app.test_client()
c8.post("/auth/login", data={"username": "chef", "password": "geheim-123"})
t = c8.get("/auth/terminal", headers={**SITE, "X-Forwarded-For": "10.0.0.8"}).get_data(as_text=True)
ok("ein angemeldeter Browser wird vorher gewarnt", "chef" in t and "Trotzdem koppeln" in t and "digits" not in t.split("</style>")[-1])

print("\n6. Arbeitsplatz-Terminals")


def enrol(instance="", roles=("user",), terminal=True, **kw):
    rec, secret = m.issue_key(m.load_users(), "platz", list(roles), instance, "Platz", 30, "chef", terminal=terminal, **kw)
    c = m.app.test_client()
    return c, c.post("/auth/terminal", data={"key": secret}), rec["id"]


w, r, wid = enrol()
ok("ohne Grenze wie bisher überall", r.status_code == 200 and verify(w, "/", "tafel").status_code == 204
   and verify(w, "/", "ohne").status_code == 204 and verify(w, "/", "").status_code == 204)
r = verify(w, "/", "tafel")
ok("es trägt seine Art und nur die Rollen des Schlüssels (D15)", r.headers["X-OAAP-Terminal"] == f"workplace:{wid}"
   and r.headers["X-OAAP-Roles"] == "user" and verify(w, "/", "tafel", roles="admin").status_code == 403, dict(r.headers))
w, r, _ = enrol("tafel")
ok("auf eine Instanz begrenzt lässt es sich einrichten (M1)", r.status_code == 200, r.get_data(as_text=True))
ok("… und bleibt dort", verify(w, "/", "tafel").status_code == 204 and verify(w, "/", "ohne").status_code == 403
   and verify(w, "/", "").status_code == 403)
ok("ein Schlüssel für eine Fähigkeit oder ein Abo wird kein Terminal",
   enrol("oaap.twin")[1].status_code == 403 and enrol("tafel", terminal=False)[1].status_code == 403
   and enrol("tafel", paths=[{"name": "api", "path": "/api"}])[1].status_code == 403)

print("\n7. Das Portal")
sys.path.insert(0, os.path.join(PLATFORM, "services", "portal"))
ident = sys.modules.pop("app")
sys.modules.pop("tenant_health_view", None)
pm = importlib.import_module("app")
INST = {"tafel": {"display": GOOD, "tenant": "t-a", "address": "tafel.node.test", "app_id": "tafel"},
        "eng": {"display": GOOD, "tenant": "t-a", "address": "eng.node.test", "visibility": {"groups": ["halle"]}},
        "ohne": {"tenant": "t-a", "address": "ohne.node.test"}}


class Bridge:
    """Der Weg vom Portal zum echten Anmeldedienst, ohne Netz."""
    @staticmethod
    def _wrap(r):
        return types.SimpleNamespace(status_code=r.status_code, json=r.get_json)

    def get(self, url, params=None, timeout=0):
        return self._wrap(api.get(url[len(pm.IDENTITY):], headers=INT, query_string=params))

    def post(self, url, json=None, timeout=0):
        return self._wrap(api.post(url[len(pm.IDENTITY):], headers=INT, json=json))


pm.INTERNAL = Bridge()
pm.load_instances = lambda: INST
pm.load_tenants = lambda: {"t-a": {"label": "a"}, "t-b": {"label": "b"}, "t-d": {"label": "default"}}
pm.external_host = lambda: ""
pc = pm.app.test_client()


def portal(who="chef", roles="tenant_admin,user"):
    return {"X-OAAP-User": who, "X-OAAP-Roles": roles}


c9, _r, code9, dig9 = screen("10.0.0.19")
t = pc.get("/bildschirme", headers=portal()).get_data(as_text=True)
ok("die Codeseite nennt die Adressen zum Öffnen", "https://tafel.node.test/<" in t or "https://tafel.node.test/auth/terminal" in t.replace("</code>", ""), t[-900:])
ok("ohne die Rolle: 403", pc.get("/bildschirme", headers=portal("anna", "user")).status_code == 403
   and pc.post("/instances/tafel/bildschirm", headers=portal("anna", "user")).status_code == 403)
r = pc.post("/bildschirme", headers=portal(), data={"c": code9[:4] + "-" + code9[4:].lower()})
ok("der getippte Code führt zur Auswahl in der App", r.status_code == 303 and
   r.headers["Location"] == f"https://tafel.node.test/tafeln/bildschirm?c={code9}", r.headers.get("Location"))
r = pc.get(f"/instances/tafel/bildschirm?pfad=/anzeige/uebung&titel=Team&c={code9}", headers=portal())
t = r.get_data(as_text=True)
ok("das Formular zeigt Ansicht und Adresse und fragt die Ziffern", r.status_code == 200 and "Team" in t
   and "https://tafel.node.test/anzeige/uebung" in t and 'name="ziffern"' in t and dig9 not in re.findall(r'value="([^"]*)"', t))
r = pc.get("/instances/tafel/bildschirm?pfad=/v/1", headers=portal())
ok("eine andere Adresse bekommt kein Formular", r.status_code == 400 and 'name="ziffern"' not in r.get_data(as_text=True))
ok("eine Anwendung ohne Ansichten: 404", pc.get("/instances/ohne/bildschirm?pfad=/anzeige/x", headers=portal()).status_code == 404)
ok("ein Skript im Titel bleibt Text", "<script>x" not in pc.get(
    "/instances/tafel/bildschirm?pfad=/anzeige/a&titel=<script>x", headers=portal()).get_data(as_text=True))
form = {"pfad": "/anzeige/uebung", "titel": "Team", "c": code9, "ort": "Tor 4", "tage": "20"}
r = pc.post("/instances/tafel/bildschirm", headers=portal(), data=dict(form, ziffern="x"))
ok("falsche Ziffern: das Formular bleibt ausgefüllt", r.status_code == 400 and "Tor 4" in r.get_data(as_text=True))
r = pc.post("/instances/tafel/bildschirm", headers=portal(), data=dict(form, ziffern=dig9))
ok("Koppeln über das Portal", r.status_code == 303 and "msg=" in r.headers["Location"], r.get_data(as_text=True)[-500:])
ok("der Bildschirm bekommt seine Ansicht", poll(c9).get("next") == "/anzeige/uebung")
t = pc.get("/keys", headers=portal()).get_data(as_text=True)
ok("die Liste zeigt Ort, Ansicht und das nahe Ende", "Tor 4" in t and "Team" in t and "läuft bald ab" in t)
k9 = next(k["id"] for k in m.load_keys() if (k.get("display") or {}).get("place") == "Tor 4")
r = pc.post(f"/bildschirme/{k9}/verlaengern", headers=portal())
ok("Verlängern und Trennen", "msg=" in r.headers["Location"] and
   "msg=" in pc.post(f"/bildschirme/{k9}/trennen", headers=portal()).headers["Location"]
   and verify(c9, "/anzeige/uebung").status_code == 401)
t = pc.get("/instances/eng/bildschirm?pfad=/anzeige/x", headers=portal()).get_data(as_text=True)
ok("ist die Anwendung auf Gruppen begrenzt, bietet die Seite sie an", 'value="halle"' in t)
sys.modules["app"] = ident

print("")
print("ALLES GRÜN" if not fails else f"{fails} FEHLER")
sys.exit(1 if fails else 0)

#!/usr/bin/env python3
"""Die Hauptadresse eines Mandanten (RFC-0115 §18, Stufe 1).

Die Adresse des Mandanten (`<label>.<knoten>`, ein früheres Label, der
Scheitel seiner Domain) zeigt eine Instanz -- ausgeliefert, nicht
umgeleitet (D13). Der Ort (Portal, Anmeldung) antwortet unter
`<portalname>.<adresse>`, immer, mit oder ohne Hauptadresse (D15); der
Portalname ist wählbar, `portal` als Vorgabe (D14). Nur eine App mit
`front` im Manifest (D16), nie im Standard-Mandanten; das Anmelde-Cookie
erreicht die App dort nur mit `front.session` (D18).

Stufe 0 (17.12., oaap-test) fand F4: Unter `portal.<label>.<knoten>` las
die Anmeldung einen Instanznamen und zeigte die Seite des Knotens ohne
den Anbieter des Mandanten. Und F5: Der Anbieter-Rücksprung kann auf
`<label>.<knoten>` bleiben, weil die Seite der Hauptadresse `/auth/*` an
identity gibt.

Köder:
- eine App ohne `front`, eine Instanz eines anderen Mandanten, eine Probe,
  der Standard-Mandant: abgelehnt;
- die Redaktion des Webbaukastens (`when` passt nicht): kein `front`;
- eine Instanz namens `portal` (neu): abgelehnt, und ein Portalname, den
  eine Instanz trägt, ebenso;
- eine Hauptadresse, die nicht mehr taugt: Der Ort bekommt die Adresse
  zurück, nie nichts;
- ein Name `portal.<…>` eines Mandanten, den der Knoten nicht hat: nichts;
- der Scheitel einer Domain als eigener Name, solange es eine
  Hauptadresse gibt: abgelehnt.

Braucht kein Docker und keinen Knoten.

Aufruf: python3 test/test_tenant_front.py
"""
import argparse
import contextlib
import importlib.util
import io as _io
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = tempfile.mkdtemp(prefix="oaap-front-test-")
os.environ["OAAP_DATA_DIR"] = DATA
ID_DATA = tempfile.mkdtemp(prefix="oaap-front-id-")
os.environ["OAAP_IDENTITY_DATA_DIR"] = ID_DATA
SERVICES = os.path.join(HERE, "..", "platform", "services")
sys.path.insert(0, os.path.join(SERVICES, "portal"))
sys.path.insert(0, SERVICES)
sys.path.insert(0, os.path.join(HERE, "..", "platform"))

import appctl as m                                             # noqa: E402
import place                                                   # noqa: E402

m.reload_gateway = lambda: None
m.sync_instance_names = lambda *a, **k: None
os.makedirs(m.CADDY_APPS_DIR, exist_ok=True)

HOST = "oaap.example.org"
DOM = "verein.example"
NOW = "2026-12-17T00:00:00+00:00"
fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:600]}")


def quiet(fn, *a, **k):
    buf = _io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            fn(*a, **k)
            return 0, buf.getvalue()
        except SystemExit as e:
            return (e.code or 0), buf.getvalue()


def tenant(action, name=None, target=None, title=""):
    return quiet(m.cmd_tenant, argparse.Namespace(
        action=action, name=name, target=target, title=title, account="",
        account_name="", grace_days=30, yes=True, count=50, dry_run=False))


def caddy():
    with open(os.path.join(m.CADDY_APPS_DIR, "external.caddy"), encoding="utf-8") as f:
        return f.read()


def site(text, head):
    """The block of the site whose header line is exactly `head {`."""
    i = text.find("\n" + head + " {\n")
    if i < 0:
        return ""
    j = text.find("\n}\n", i + 1)
    return text[i:j]


# ---------------------------------------------------------------------------
print("place.py: Portalname, Hauptadresse, Ortserkennung (F4)")

T = {"D": {"label": "default"},
     "V": {"label": "vuebung", "front": "vuebung-www"},
     "P": {"label": "pxx", "portal_name": "partner",
           "former_portal_names": [{"name": "portal", "until": "2027-01-01T00:00:00+00:00"},
                                   {"name": "alt", "until": "2026-01-01T00:00:00+00:00"}]},
     "B": {"label": "bec", "front": "bec-www",
           "domain": {"name": DOM, "state": "active", "canonical": "domain"}}}
ok("portal.<label>.<knoten> nennt den Mandanten (Stufe 0: nichts)",
   place.host_place(f"portal.vuebung.{HOST}", HOST, T, "D", NOW) == ("V", True))
ok("auch ohne Hauptadresse (D15)", place.host_place(f"partner.pxx.{HOST}", HOST, T, "D", NOW) == ("P", True))
ok("ein früherer Portalname in der Schonfrist nennt ihn auch",
   place.host_place(f"portal.pxx.{HOST}", HOST, T, "D", NOW) == ("P", True))
ok("KÖDER: ein abgelaufener früherer Portalname nennt nichts",
   place.host_place(f"alt.pxx.{HOST}", HOST, T, "D", NOW) == (None, True))
ok("KÖDER: eine Instanz <name>.<label>.<knoten> bleibt keine Ortsadresse",
   place.host_place(f"chat.vuebung.{HOST}", HOST, T, "D", NOW) == (None, True))
ok("KÖDER: portal.<unbekannt>.<knoten> nennt nichts",
   place.host_place(f"portal.gibtsnicht.{HOST}", HOST, T, "D", NOW) == (None, True))
ok("KÖDER: portal.default.<knoten> nennt nicht den Standard-Mandanten",
   place.host_place(f"portal.default.{HOST}", HOST, T, "D", NOW) == (None, True))
ok("portal.<domain> nennt den Mandanten der Domain",
   place.host_place(f"portal.{DOM}", HOST, T, "D", NOW) == ("B", True)
   and place.host_place(f"chat.{DOM}", HOST, T, "D", NOW) == (None, True))
ok("gedruckt: mit Hauptadresse portal.<…>, sonst wie bisher",
   place.canonical_place_host("V", T, HOST, "D") == f"portal.vuebung.{HOST}"
   and place.canonical_place_host("P", T, HOST, "D") == f"pxx.{HOST}"
   and place.canonical_place_host("B", T, HOST, "D") == f"portal.{DOM}")
ok("Rücksprung des Anbieters bleibt <label>.<knoten> (F5), das Portal steht davor",
   place.place_host_of("V", T, HOST, "D", f"portal.vuebung.{HOST}") == f"vuebung.{HOST}"
   and place.portal_host_of("V", T, HOST, "D", f"portal.vuebung.{HOST}") == f"portal.vuebung.{HOST}")
ok("die Hauptadresse hält die Mandantenadresse, nicht portal.<…> und keine Instanz",
   place.front_holds(f"vuebung.{HOST}", T, HOST, "D", NOW) == "V"
   and place.front_holds(f"portal.vuebung.{HOST}", T, HOST, "D", NOW) is None
   and place.front_holds(f"pxx.{HOST}", T, HOST, "D", NOW) is None
   and place.front_holds(DOM, T, HOST, "D", NOW) == "B")
ok("das Gesicht nennt den Ort unter dem Portalnamen",
   place.theme_of(T["V"], "vuebung", HOST)["address"] == f"portal.vuebung.{HOST}"
   and place.theme_of(T["P"], "pxx", HOST)["address"] == f"pxx.{HOST}")
for bad in ("", "-x", "x-", "Groß", "a.b", "a" * 33):
    ok(f"KÖDER: Portalname '{bad}' abgelehnt", place.portal_name_refusal(bad) != "")
ok("KÖDER: das Label selbst ist kein Portalname", place.portal_name_refusal("pxx", "pxx") != "")
ok("partner ist ein Portalname", place.portal_name_refusal("partner", "pxx") == "")

# ---------------------------------------------------------------------------
print("\nManifest 0.33: front")

BASE = {"oaap_manifest": "0.33", "config": [{"key": "WEBBAU_MODE", "default": "single"}]}
W = dict(BASE, front={"when": {"WEBBAU_MODE": ["single", "outlet"]}})
ok("front: true", m.front_wanted({"front": True}) == {"session": False})
ok("front.session: true", m.front_wanted({"front": {"session": True}}) == {"session": True})
ok("Webbaukasten im Normalfall und als Ausgabe", m.front_wanted(W, {}) == {"session": False}
   and m.front_wanted(W, {"WEBBAU_MODE": "outlet"}) == {"session": False})
ok("KÖDER: die Redaktion bietet sich nicht an", m.front_wanted(W, {"WEBBAU_MODE": "office"}) == {})
ok("ohne front: nichts", m.front_wanted(BASE) == {} and m.front_wanted({"front": False}) == {})
for bad in ("ja", {"sesion": True}, {"session": "yes"}, {"when": {}}, {"when": {"K": 1}}):
    ok(f"KÖDER: front {bad!r} ist ein Fehler", m.front_error({"front": bad}) != "")
with open(os.path.join(HERE, "..", "..", "oaap-apps", "apps", "webbau", "oaap-app.yaml"),
          encoding="utf-8") as f:
    _wb = m.yaml.safe_load(f) if hasattr(m, "yaml") else None
if _wb is not None:
    ok("das Paket webbau erklärt front für single und outlet",
       m.front_wanted(_wb, {}) == {"session": False}
       and m.front_wanted(_wb, {"WEBBAU_MODE": "office"}) == {} and not m.front_error(_wb))

# ---------------------------------------------------------------------------
print("\nappctl: setzen, ausliefern, zurücknehmen")

os.makedirs(os.path.dirname(m.EXTERNAL_FILE), exist_ok=True)
with open(m.EXTERNAL_FILE, "w", encoding="utf-8") as f:
    json.dump({"host": HOST}, f)
default_id = m.ensure_default_tenant()
tenant("create", "vuebung", title="Verein Uebung")
tenant("create", "cls", title="Clausen")
vid = m.tenant_by_label("vuebung")[0]
cid = m.tenant_by_label("cls")[0]
WEB = [{"path": "/", "roles": ["public"]}, {"path": "/edit", "roles": ["admin"]}]
reg = m.load_registry()
for key, local, tid, front, routes in (
        ("vuebung-www", "www", vid, {"session": False}, WEB),
        ("vuebung-sess", "sess", vid, {"session": True}, WEB),
        ("vuebung-chat", "chat", vid, {}, [{"path": "/", "roles": ["user"]}]),
        ("cls-www", "www", cid, {"session": False}, WEB),
        ("www", "www", default_id, {"session": False}, WEB)):
    reg["instances"][key] = {"name": local, "tenant": tid, "container": f"oaap-app-{key}",
                             "svc_port": 8000, "port": 8100, "routes": routes, "front": front,
                             "app_id": "webbau" if front else "chat"}
m.save_registry(reg)
m.write_external_caddy()
c = caddy()
ok("ohne Hauptadresse: der Ort auf vuebung.<knoten> wie bisher",
   "_portal" in site(c, f"https://vuebung.{HOST}") or "identity" in site(c, f"https://vuebung.{HOST}"),
   site(c, f"https://vuebung.{HOST}")[:200])
ok("portal.vuebung.<knoten> antwortet immer mit dem Ort (D15)",
   site(c, f"https://portal.vuebung.{HOST}") != ""
   and site(c, f"https://portal.vuebung.{HOST}").count("/platform/couple/") >= 1)
ok("KÖDER: der Standard-Mandant bekommt keinen Portalnamen", f"https://portal.{HOST} {{" not in c)

for target, why in (("vuebung-chat", "App ohne front"), ("cls-www", "Instanz eines anderen Mandanten"),
                    ("gibtsnicht", "keine Instanz")):
    rc, out = tenant("front", "vuebung", target)
    ok(f"KÖDER: abgelehnt -- {why}", rc != 0 and not place.tenant_front(m.load_tenants()[vid]), out)
rc, out = tenant("front", "default", "www")
ok("KÖDER: der Standard-Mandant hat keine Hauptadresse", rc != 0, out)
reg = m.load_registry()
reg["instances"]["vuebung-www"]["rehearsal"] = {"source": "x"}
m.save_registry(reg)
rc, out = tenant("front", "vuebung", "www")
ok("KÖDER: eine Probe ist nie Hauptadresse", rc != 0, (rc, out))
reg["instances"]["vuebung-www"].pop("rehearsal")
m.save_registry(reg)

rc, out = tenant("front", "vuebung", "www")
t = m.load_tenants()[vid]
ok("gesetzt mit dem lokalen Namen: vuebung-www", rc == 0 and t.get("front") == "vuebung-www", out)
ok("der Satz nennt portal.vuebung.<knoten> und den Neustart",
   f"portal.vuebung.{HOST}" in out and "oaap app restart vuebung-www" in out, out)
c = caddy()
fs = site(c, f"https://vuebung.{HOST}")
ok("vuebung.<knoten> liefert die Instanz aus (D13), mit ihrer Anmeldung unter /auth/*",
   "reverse_proxy oaap-app-vuebung-www:8000" in fs and "handle /auth/*" in fs, fs[:300])
ok("dort bleiben Kopplungstür und Tore des Mandanten",
   "/platform/couple/" in fs)
ok("D18: das Cookie geht dort nicht an die App", fs.count("header_up -Cookie") >= 2, fs)
ok("... aber die Prüfung des Editors (forward_auth) bleibt", "forward_auth identity:8000" in fs)
ws = site(c, f"https://www.vuebung.{HOST}")
ok("www.vuebung.<knoten> bleibt, unverändert mit Cookie", ws != "" and "header_up -Cookie" not in ws)
ok("portal.vuebung.<knoten> ist der Ort", site(c, f"https://portal.vuebung.{HOST}") != "")
ok("die App erfährt die Mandantenadresse zuerst (OAAP_INSTANCE_NAMES)",
   m.instance_names_env("vuebung-www", m.load_registry()["instances"]["vuebung-www"],
                        (HOST, "")).startswith(f"https://vuebung.{HOST},"))
ok("... eine andere Instanz nicht",
   f"https://vuebung.{HOST}," not in m.instance_names_env(
       "vuebung-chat", m.load_registry()["instances"]["vuebung-chat"], (HOST, "")))
ok("OAAP_PORTAL_URL nennt portal.<…>",
   m.portal_instance_url("vuebung-chat", vid) == f"https://portal.vuebung.{HOST}/instances/vuebung-chat")

rc, out = tenant("front", "vuebung", "sess")
fs = site(caddy(), f"https://vuebung.{HOST}")
ok("front.session: die App bekommt das Cookie", rc == 0 and "header_up -Cookie" not in fs
   and "oaap-app-vuebung-sess:8000" in fs, out)
tenant("front", "vuebung", "www")

# ein neuer Name 'portal' ist vergeben, solange er der Portalname ist
ok("KÖDER: eine neue Instanz 'portal' im Mandanten ist vergeben",
   m.instance_name_taken(None, vid, "portal"))
ok("... im Standard-Mandanten nicht", not m.instance_name_taken(None, default_id, "portal"))

# Portalname ändern
rc, out = tenant("portal-name", "vuebung", "chat")
ok("KÖDER: ein Portalname, den eine Instanz trägt, wird abgelehnt", rc != 0, out)
rc, out = tenant("portal-name", "vuebung", "vuebung")
ok("KÖDER: das Label ist kein Portalname", rc != 0, out)
rc, out = tenant("portal-name", "vuebung", "partner")
t = m.load_tenants()[vid]
ok("partner gesetzt, portal antwortet in der Schonfrist weiter",
   rc == 0 and t.get("portal_name") == "partner"
   and any(f["name"] == "portal" for f in t.get("former_portal_names", [])), out)
ok("der Satz sagt: kein Geheimnis", "not a secret" in out, out)
c = caddy()
ok("beide Namen haben eine Seite des Orts",
   site(c, f"https://partner.vuebung.{HOST}") != "" and site(c, f"https://portal.vuebung.{HOST}") != "")
ok("gedruckt wird partner.<…>",
   m.portal_instance_url("vuebung-chat", vid) == f"https://partner.vuebung.{HOST}/instances/vuebung-chat")
ok("'portal' bleibt in der Schonfrist vergeben", m.instance_name_taken(None, vid, "portal"))
rc, out = tenant("portal-name", "vuebung", "portal")
t = m.load_tenants()[vid]
ok("zurück zur Vorgabe: kein portal_name mehr gespeichert, partner in der Schonfrist",
   rc == 0 and "portal_name" not in t
   and any(f["name"] == "partner" for f in t.get("former_portal_names", []))
   and not any(f["name"] == "portal" for f in t.get("former_portal_names", [])), (out, t))

# eine Hauptadresse, die nicht mehr taugt
reg = m.load_registry()
reg["instances"]["vuebung-www"]["front"] = {}
m.save_registry(reg)
m.write_external_caddy()
fs = site(caddy(), f"https://vuebung.{HOST}")
ok("KÖDER: neu installiert ohne front -- der Ort bekommt die Adresse zurück",
   fs != "" and "oaap-app-vuebung-www" not in fs, fs[:200])
rc, out = tenant("front", "vuebung")
ok("... und `tenant front` sagt warum", "Not served as front" in out, out)
reg["instances"]["vuebung-www"]["front"] = {"session": False}
m.save_registry(reg)

rc, out = tenant("front", "vuebung", "off")
c = caddy()
ok("off: der Ort wieder auf vuebung.<knoten>, portal.<…> antwortet weiter",
   rc == 0 and "oaap-app-vuebung-www" not in site(c, f"https://vuebung.{HOST}")
   and site(c, f"https://portal.vuebung.{HOST}") != "", out)
ok("gedruckt wieder vuebung.<knoten>",
   m.portal_instance_url("vuebung-chat", vid) == f"https://vuebung.{HOST}/instances/vuebung-chat")

# eine alte Instanz namens 'portal': der Ort weicht, Caddy bekommt keine zwei Seiten
reg = m.load_registry()
reg["instances"]["cls-portal"] = {"name": "portal", "tenant": cid, "container": "oaap-app-cls-portal",
                                  "svc_port": 8000, "port": 8101, "routes": [{"path": "/", "roles": ["user"]}]}
m.save_registry(reg)
m.write_external_caddy()
c = caddy()
ok("KÖDER: eine Instanz von früher namens portal behält ihren Namen, eine Seite statt zwei",
   c.count(f"https://portal.cls.{HOST} {{") == 1 and "held by an instance" in c)

# Domain: Scheitel für die Hauptadresse, portal.<domain> für den Ort
TT = m.load_tenants()
TT[vid]["domain"] = {"name": DOM, "state": "active", "canonical": "domain"}
m.save_tenants(TT)
tenant("front", "vuebung", "www")
c = caddy()
ok("mit Domain: der Scheitel zeigt die Hauptadresse",
   "oaap-app-vuebung-www:8000" in site(c, f"https://vuebung.{HOST}, https://{DOM}"), c[:0])
ok("portal.<domain> ist der Ort", site(c, f"https://portal.{DOM}") != "")
ok("gedruckt: portal.<domain>",
   place.canonical_place_host(vid, m.load_tenants(), HOST, default_id) == f"portal.{DOM}")
try:
    m.check_instance_address(m.load_registry(), "vuebung-chat",
                             m.load_registry()["instances"]["vuebung-chat"], DOM)
    refused = ""
except ValueError as e:
    refused = str(e)
ok("KÖDER: der Scheitel als eigener Name, solange es eine Hauptadresse gibt: abgelehnt",
   "front" in refused, refused)
try:
    m.check_instance_address(m.load_registry(), "vuebung-chat",
                             m.load_registry()["instances"]["vuebung-chat"], f"portal.{DOM}")
    refused = ""
except ValueError as e:
    refused = str(e)
ok("KÖDER: portal.<domain> als eigener Name: abgelehnt", "portal name" in refused, refused)
TT = m.load_tenants()
TT[vid].pop("domain")
m.save_tenants(TT)

# ---------------------------------------------------------------------------
print("\nDer Anmeldedienst (F4, F5)")

os.environ.setdefault("SESSION_SECRET", "test-session-secret")
spec = importlib.util.spec_from_file_location("identity_app_front", os.path.join(SERVICES, "identity", "app.py"))
ident = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ident)
TEN = {"D": {"label": "default", "former_labels": []},
       "V": {"label": "vuebung", "name": "Verein Uebung", "former_labels": [], "front": "vuebung-www",
             "theme": {"title": "Verein Uebung"},
             "idp": {"kind": "oidc", "issuer": "http://127.0.0.1:9", "client_id": "oaap-node",
                     "label": "Mit dem Vereinskonto anmelden"}}}
ident.known_tenants = lambda: TEN
ident._external_host = lambda: HOST
ident.default_tenant_id = lambda: "D"
ident.AUDIT_LOG = os.path.join(ID_DATA, "tenant-log.jsonl")
with open(os.path.join(ID_DATA, "secrets.json"), "w", encoding="utf-8") as f:
    json.dump({"providers": {"V": {"client_secret": "geheim"}}}, f)
ident.IDP_SECRETS_FILE = os.path.join(ID_DATA, "secrets.json")
ident.app.config["TESTING"] = True
cl = ident.app.test_client()


def get(path, host):
    return cl.get(path, headers={"Host": host, "X-Forwarded-Host": host, "X-Forwarded-Proto": "https"})


P = f"portal.vuebung.{HOST}"
body = get("/auth/login", P).get_data(as_text=True)
ok("F4: auf portal.<…> die Anmeldung des Mandanten mit seinem Anbieter (Stufe 0: „OAAP“, kein Knopf)",
   "Mit dem Vereinskonto anmelden" in body, body[:300])
r = get("/auth/oidc/start?next=%2Finstances", P)
loc = r.headers.get("Location", "")
ok("F5: der Anbieter startet auf vuebung.<knoten> (dem bekannten Rücksprung) und kommt zu portal.<…> zurück",
   r.status_code == 303 and loc.startswith(f"https://vuebung.{HOST}/auth/oidc/start?")
   and f"back={P}" in loc and "next=%2Finstances" in loc, (r.status_code, loc))
r = get(f"/auth/oidc/start?back={P}", f"vuebung.{HOST}")
ok("KÖDER: auf vuebung.<knoten> selbst kein zweiter Umweg (der Anbieter wird angefragt)",
   not r.headers.get("Location", "").startswith(f"https://vuebung.{HOST}/auth/oidc/start"),
   r.headers.get("Location"))
with ident.app.test_request_context("/", headers={"Host": f"vuebung.{HOST}", "X-Forwarded-Host": f"vuebung.{HOST}",
                                                  "X-Forwarded-Proto": "https"}):
    ok("Anmeldung auf der Webseite ohne Ziel landet im Portal", ident._landing("") == f"https://{P}/")
    ok("... mit Ziel beim Ziel", ident._landing("/edit") == "/edit")
    ok("Rücksprung nach portal.<…> ist erlaubt (gleiches Cookie)", ident._return_host(P) == P)
with ident.app.test_request_context("/", headers={"Host": P, "X-Forwarded-Host": P, "X-Forwarded-Proto": "https"}):
    ok("auf portal.<…> landet sie auf /", ident._landing("") == "/")
TEN["V"].pop("front")
with ident.app.test_request_context("/", headers={"Host": f"vuebung.{HOST}", "X-Forwarded-Host": f"vuebung.{HOST}",
                                                  "X-Forwarded-Proto": "https"}):
    ok("ohne Hauptadresse wie bisher: /", ident._landing("") == "/")

print("ALLE PASS" if not fails else f"{fails} FAIL")
sys.exit(1 if fails else 0)

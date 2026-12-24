#!/usr/bin/env python3
"""RFC-0089 §11 / RFC-0147 F8 am Portal: 401 statt 303 ohne Schlüssel.

Ein Skript ohne Anmeldung unter /api/v1/tenant oder /api/v1/operator bekommt
401 mit Satz, nie die Weiterleitung zur Anmeldung (wer der 303 folgt, sieht
200 und HTML). Ein Browser, der dorthin navigiert, bekommt weiter das
Anmeldeformular. Beide Gateway-Stellen (Grund-Caddyfile und die Portal-Site
aus appctl) nennen dieselbe Prüfadresse.

Aufruf: python3 test/test_portal_api_401.py  (identity-Teil braucht flask)
"""
import importlib
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLATFORM = os.path.join(HERE, "..", "platform")
SERVICES = os.path.join(PLATFORM, "services")
DATA = tempfile.mkdtemp(prefix="oaap-portal401-")
os.environ["OAAP_DATA_DIR"] = DATA
sys.path.insert(0, PLATFORM)
sys.path.insert(0, SERVICES)

fails = 0


def ok(label, cond, detail=""):
    global fails
    print(("OK   " if cond else "FAIL ") + label + ("" if cond else f"  -- {detail}"))
    if not cond:
        fails += 1


print("Gateway: beide Stellen")
import appctl as ac  # noqa: E402

ok("G1 Präfixe des Portals", ac.PORTAL_API_PREFIXES == ("/api/v1/tenant", "/api/v1/operator"),
   ac.PORTAL_API_PREFIXES)
body = ac.upstream_once("\n".join(ac._portal_site_body()))
last = body[body.rindex("\thandle {"):]
ok("G2 Portal-Site: die Standard-Route nennt apis",
   f"uri {ac.PORTAL_VERIFY_URI}" in last and "reverse_proxy portal.oaap_default:8000" in last, last)
caddy = open(os.path.join(PLATFORM, "Caddyfile"), encoding="utf-8").read()
tail = caddy[caddy.rindex("\n\thandle {"):]
ok("G3 Grund-Caddyfile: dieselbe Prüfadresse wie appctl",
   f"uri {ac.PORTAL_VERIFY_URI}\n" in tail and "reverse_proxy portal.oaap_default:8000" in tail, tail[:300])
ok("G4 jedes Präfix ist für identity gültig",
   all(not __import__("app_apis").path_error(p) for p in ac.PORTAL_API_PREFIXES))

print("")
print("identity: /verify mit den Präfixen")
try:
    import flask  # noqa: F401
except ImportError:
    flask = None
if flask is None:
    print("SKIP identity (flask fehlt)")
else:
    idata = tempfile.mkdtemp(prefix="oaap-portal401-identity-")
    os.environ.update(SESSION_SECRET="s", SETUP_TOKEN="t", INTERNAL_API_KEY="k",
                      OAAP_IDENTITY_DATA_DIR=idata,
                      OAAP_THROTTLE_DB=os.path.join(idata, "throttle.sqlite"),
                      ASSERTION_KEY_FILE=os.path.join(idata, "assertion.key"))
    sys.path.insert(0, os.path.join(SERVICES, "identity"))
    sys.modules.pop("app", None)
    ident = importlib.import_module("app")
    ident.load_users = lambda: []
    ident.load_keys = lambda: []
    ident.audit = lambda *a, **k: None
    cl = ident.app.test_client()
    uri = ac.PORTAL_VERIFY_URI

    def bare(path, verify=uri, **hdr):
        return cl.get(verify, headers=dict({"X-Forwarded-Uri": path}, **hdr))

    for path in ("/api/v1/tenant", "/api/v1/tenant/fleet-commands",
                 "/api/v1/tenant/mcp", "/api/v1/operator/tenant-builds"):
        r = bare(path)
        ok(f"I1 {path}: 401 mit Satz, keine Weiterleitung",
           r.status_code == 401 and "Bearer" in r.headers.get("WWW-Authenticate", ""),
           (r.status_code, r.headers.get("Location")))
    r = bare("/api/v1/tenant/fleet-commands", **{"Sec-Fetch-Mode": "navigate"})
    ok("I2 Browser navigiert dorthin: weiter 303 zur Anmeldung",
       r.status_code == 303 and "/auth/login" in r.headers.get("Location", ""), r.status_code)
    codes = [bare(p).status_code for p in ("/", "/portal", "/api/v1/tenantx", "/api/v1")]
    ok("I3 Portalseiten und Nachbarpfade: weiter 303", codes == [303] * 4, codes)
    r = bare("/api/v1/tenant", verify="/verify")
    ok("I4 Gegenprobe: ohne apis wäre es 303 (der alte Befund)", r.status_code == 303,
       r.status_code)

print("")
print(f"{fails} Fehler")
sys.exit(1 if fails else 0)

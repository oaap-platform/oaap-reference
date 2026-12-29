#!/usr/bin/env python3
"""Jede Anfrage an eine App bekommt ihre eigene Verbindung (0.1.539).

Drei Netze, damit kein Weg fehlt:

  1. die Ergänzung selbst (upstream_once): jede Form von reverse_proxy;
  2. JEDER Erzeuger einer Gateway-Datei: im Quelltext gibt es keinen, der
     eine Datei nach CADDY_APPS_DIR schreibt und die Ergänzung auslässt;
  3. das Neuladen: eine Datei, die irgendwer anders geschrieben hat, wird
     davor ergänzt -- Rechte bleiben, ein zweites Mal ändert nichts.

Aufruf: python3 test/test_upstream_once.py
"""
import ast
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-upstream-once-test-")
sys.path.insert(0, os.path.join(HERE, "..", "platform"))

import appctl as m                                            # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:900]}")


def blocks(text):
    """[(Ziel, Zeilen im Block)] jedes reverse_proxy, verschachtelt gelesen."""
    out, lines = [], text.split("\n")
    for i, ln in enumerate(lines):
        mm = re.match(r"\s*reverse_proxy\s+(.*?)\s*(\{)?$", ln)
        if not mm:
            continue
        body, depth = [], 1
        for nxt in lines[i + 1:] if mm.group(2) else []:
            st = nxt.strip()
            depth += st.endswith("{") - (st == "}")
            if not depth:
                break
            body.append(st)
        out.append((mm.group(1), body))
    return out


def bare(text):
    """Ziele, die eine Verbindung wiederverwenden dürften."""
    return [t for t, b in blocks(text) if "https://" not in t and "keepalive off" not in b]


print("=== die Ergänzung ===")
src = """:80 {
	reverse_proxy app:8000
	reverse_proxy /x app:8000 app2:8000 {
		header_up -Cookie
		stream_close_delay 12h
	}
	handle {
		reverse_proxy http://app:9 {
			transport http {
				read_timeout 5m
			}
			handle_response {
				respond 502
			}
		}
	}
	reverse_proxy app:7 {
		transport http
	}
	reverse_proxy https://fremd.example:443 {
		header_up Host fremd.example
	}
}
"""
once = m.upstream_once(src)
ok("jedes Ziel ohne https hat es", not bare(once), once)
ok("vier Blöcke ergänzt, genau einmal je Block", once.count("keepalive off") == 4, once)
ok("vorhandenes transport wird ergänzt, nicht verdoppelt", once.count("transport http") == 4
   and "read_timeout 5m" in once, once)
ok("ein fremdes https-Ziel bleibt, wie es ist",
   "reverse_proxy https://fremd.example:443 {\n\t\theader_up Host fremd.example\n\t}" in once, once)
ok("ein zweites Mal ändert nichts", m.upstream_once(once) == once)
ok("Klammern gehen auf", once.count("{") == once.count("}"), once)
ok("alles andere bleibt Zeile für Zeile", [x for x in once.split("\n") if "app" not in x and "reverse" not in x
   and "transport" not in x and "keepalive" not in x].count("\t\tstream_close_delay 12h") == 1, once)
ok("ein Text ohne Ziel bleibt gleich", m.upstream_once(":80 {\n\trespond 404\n}\n") == ":80 {\n\trespond 404\n}\n")

print("=== App-Seite aus dem Erzeuger ===")
site = m.caddy_site(8150, [{"path": "/", "roles": ["user"]}, {"path": "/pub", "roles": ["public"]},
                           {"path": "/media", "roles": ["public"], "service": "media"}],
                    "oaap-app-x", 8080, scope="x", services={"media": ("oaap-app-x-media", 7880)})
ok("die Seite hat Wege zur App", len([t for t, _ in blocks(site) if t.startswith("oaap-app-x")]) >= 3, site)
ok("und keiner verwendet eine Verbindung wieder", not bare(site), bare(site))

print("=== jeder Erzeuger im Quelltext ===")
path = os.path.join(HERE, "..", "platform", "appctl.py")
with open(path, encoding="utf-8") as f:
    source = f.read()
tree = ast.parse(source)
source_lines = source.split("\n")


def segment(fn):
    """Quelltext einer Funktion (get_source_segment zerlegt jedes Mal alles)."""
    return "\n".join(source_lines[fn.lineno - 1:fn.end_lineno])


writers, naked = [], []
for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
    text = segment(fn)
    writes = re.search(r"open\(.{0,200}?[\"']w[\"']|O_WRONLY", text, re.S)
    if not writes or "CADDY_APPS_DIR" not in text or fn.name == "sweep_upstreams":
        continue
    writers.append(fn.name)
    # Ziele entstehen hier direkt oder in einem Helfer: wer eine Seite schreibt,
    # geht durch die Ergänzung, durch caddy_site oder durch app_caddy_text.
    if not re.search(r"upstream_once\(|caddy_site\(|app_caddy_text\(", text):
        naked.append(fn.name)
ALLOWED = {"write_internal_care_caddy", "write_edge_trust"}       # ohne reverse_proxy
print("      Erzeuger:", ", ".join(writers))
ok("die bekannten Erzeuger sind dabei", {"write_destinations_caddy", "write_exposures_caddy", "write_app_caddy",
   "write_external_caddy", "write_instance_address_caddy", "write_internal_health_caddy",
   "write_stacks_caddy", "write_edge_caddy"} <= set(writers), writers)
ok("keiner lässt die Ergänzung aus", set(naked) <= ALLOWED, naked)
ok("und die Ausnahmen haben wirklich kein Ziel", not any(
   "reverse_proxy" in segment(fn) for fn in ast.walk(tree)
   if isinstance(fn, ast.FunctionDef) and fn.name in ALLOWED))

print("=== der Anmelde-Cookie endet am Gateway (0.1.540) ===")


def keeps(text):
    """Ziele, die den Anmelde-Cookie noch bekämen."""
    return [t for t, b in blocks(m.upstream_once(text))
            if "header_up -Cookie" not in b and not all(x in b for x in m.SESSION_STRIP)]


ok("eine App bekommt ihn nicht", keeps(":80 {\n\treverse_proxy app:8000\n}\n") == [])
ok("mit Matcher davor auch nicht", keeps(":80 {\n\treverse_proxy /x app:8000\n}\n") == [])
ok("ein Block, der alle Kekse nimmt, bleibt, wie er ist", m.upstream_once(
    ":80 {\n\treverse_proxy app:1 {\n\t\theader_up -Cookie\n\t}\n}\n").count("Cookie") == 1)
for who in ("identity:8000", "portal:8000", "connect:8000"):
    ok(f"{who} behält ihn", keeps(f":80 {{\n\treverse_proxy {who}\n}}\n") == [who.replace(":", ".oaap_default:")])
ok("ein Name, der nur so anfängt, ist nicht die Plattform",
   keeps(":80 {\n\treverse_proxy portal.oaap_default:8000 app:1\n}\n") == [] and
   keeps(":80 {\n\treverse_proxy portal.oaap_default:80001\n}\n") == [])
os.makedirs(os.path.dirname(m.EDGE_FILE), exist_ok=True)
with open(m.EDGE_FILE, "w", encoding="utf-8") as f:
    f.write('{"routes": [{"host": "innen.example", "target": "10.0.0.9"}]}')
os.makedirs(m.CADDY_APPS_DIR, exist_ok=True)
m.write_edge_caddy()
edge_text = m._read_file(os.path.join(m.CADDY_APPS_DIR, "edge.caddy"))
ok("ein Edge reicht die Anmeldung des anderen Knotens durch",
   "oaap_session" not in edge_text and "reverse_proxy 10.0.0.9:80" in edge_text, edge_text)
os.remove(os.path.join(m.CADDY_APPS_DIR, "edge.caddy"))


def after(cookie):
    """Was die zwei Ersetzungen aus einer Kopfzeile machen (Go: ReplaceAll)."""
    for rule in m.SESSION_STRIP:
        cookie = re.sub(rule.split("`")[1], "", cookie)
    return cookie


for have, want in (("oaap_session=S", ""), ("oaap_session=S; a=1", "a=1"), ("a=1; oaap_session=S", "a=1"),
                   ("a=1; oaap_session=S; b=2", "a=1; b=2"), ("a=1; b=2", "a=1; b=2"),
                   ("oaap_session=S; oaap_session=T; a=1", "a=1"),
                   ("xoaap_session=1; oaap_session_x=2", "xoaap_session=1; oaap_session_x=2")):
    ok(f"{have!r} -> {want!r}", after(have) == want, after(have))

print("=== Connection des Aufrufers (0.1.588) ===")
hop = m.upstream_once("# x\n:80 {\n\thandle /a {\n\t\treverse_proxy app:1\n\t}\n}\n"
                      "https://a.example, https://b.example {\n\troute {\n\t\treverse_proxy app:2\n\t}\n}\n"
                      "http://a.example {\n\tredir https://{host}{uri} permanent\n}\n").split("\n")
ok("jede Seite mit Ziel beginnt mit der Regel, eine Umleitung nicht",
   [tuple(hop[i + 1:i + 5]) == m.HOP_LINES for i, ln in enumerate(hop) if re.match(r"^\S.*\{$", ln)]
   == [True, True, False], hop)
ok("ein zweites Mal ändert nichts", m.upstream_once("\n".join(hop)) == "\n".join(hop))
ok("auch eine erzeugte Seite", site.split("\n") [1:5] == list(m.HOP_LINES), site[:400])
ok("auch der Edge", all(ln in edge_text.split("\n") for ln in m.HOP_LINES), edge_text)
with open(os.path.join(HERE, "..", "platform", "Caddyfile"), encoding="utf-8") as f:
    base = f.read().split("\n")
at = base.index(":80 {")
ok("das feste Caddyfile trägt dieselben Zeilen vor dem ersten handle",
   [ln for ln in base[at:next(i for i in range(at, len(base)) if base[i].startswith("\thandle"))]
    if ln in m.HOP_LINES] == list(m.HOP_LINES))
for have, up in (("Upgrade", True), ("keep-alive, Upgrade", True), ("upgrade,X-OAAP-User", True),
                 ("X-OAAP-User", False), ("X-Upgrade", False), ("close", False)):
    ok(f"Connection: {have} -> {'Upgrade' if up else 'weg'}", bool(re.search(m._HOP_RE, have)) == up)

print("=== das Neuladen ergänzt, was andere schrieben ===")
os.makedirs(m.CADDY_APPS_DIR, exist_ok=True)
hand = os.path.join(m.CADDY_APPS_DIR, "von-hand.caddy")
with open(hand, "w", encoding="utf-8") as f:
    f.write(":9 {\n\treverse_proxy app:1\n}\n")
os.chmod(hand, 0o600)
other = os.path.join(m.CADDY_APPS_DIR, "edge-trust.servers")
with open(other, "w", encoding="utf-8") as f:
    f.write("trusted_proxies static 10.0.0.1\n")
seen = []
m.run = lambda cmd, *a, **kw: seen.append((cmd, m._read_file(hand)))
m.reload_gateway()
ok("beim Neuladen steht es schon in der Datei", len(seen) == 1 and not bare(seen[0][1]), seen)
if os.name != "nt":
    ok("die Rechte bleiben (0600)", os.stat(hand).st_mode & 0o777 == 0o600)
ok("andere Dateien bleiben unberührt", m._read_file(other) == "trusted_proxies static 10.0.0.1\n")
ok("ein zweites Mal ist nichts zu tun", m.sweep_upstreams() == [])

print("\n" + ("ALLES GRÜN" if not fails else f"{fails} FEHLER"))
sys.exit(1 if fails else 0)

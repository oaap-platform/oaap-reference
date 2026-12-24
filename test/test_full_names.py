#!/usr/bin/env python3
"""Das Gateway spricht jeden Dienst mit vollem Namen an (0.1.556, CS 1325).

Es hängt in jedem Instanznetz. Einen kurzen Namen fragt Docker in ALLEN
diesen Netzen: Ein Container mit dem Alias `oaap-app-<andere App>` bekam
deren Aufrufe, einer namens `identity`, sobald der echte gerade fehlte.

Aufruf: python3 test/test_full_names.py
"""
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-full-names-test-")
sys.path.insert(0, os.path.join(HERE, "..", "platform"))
import appctl as m                                            # noqa: E402
import mqtt_apps                                              # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:900]}")


SHORT = re.compile(r"^\s*(?:reverse_proxy|forward_auth|ask)\s.*?(?<=[\s/])([A-Za-z0-9_-]+):\d+", re.M)
NETS = {"oaap-app-a": "oaap-inst-a", "oaap-app-a-db": "oaap-inst-a", "wiki-web-1": "wiki_default"}

print("=== die Umschreibung ===")
src = """:80 {
	reverse_proxy oaap-app-a:8000
	reverse_proxy /x oaap-app-a:8000 oaap-app-a-db:5000 {
		header_up Host portal:8000
	}
	forward_auth identity:8000 {
		uri /auth/verify
	}
	reverse_proxy portal:8000
	reverse_proxy http://wiki-web-1:81
	reverse_proxy wiki-web-1:80
	reverse_proxy https://fremd.example:443
	reverse_proxy 10.0.0.7:8000
	reverse_proxy unbekannt:8000
}
"""
out = m.upstream_once(src, NETS)
for want in ("reverse_proxy oaap-app-a.oaap-inst-a:8000 {",
             "reverse_proxy /x oaap-app-a.oaap-inst-a:8000 oaap-app-a-db.oaap-inst-a:5000 {",
             "forward_auth identity.oaap_default:8000 {", "reverse_proxy portal.oaap_default:8000 {", "http://wiki-web-1.wiki_default:81 {",
             "wiki-web-1.wiki_default:80 {", "https://fremd.example:443", " 10.0.0.7:8000", " unbekannt:8000",
             "header_up Host portal:8000"):
    ok(want, want in out, out)
ok("ein zweites Mal ändert nichts", m.upstream_once(out, NETS) == out)
ok("Anmelde-Cookie: das Portal behält ihn, die App nicht",
   m.SESSION_STRIP[0] not in out.split("reverse_proxy portal.oaap_default")[1].split("}")[0]
   and m.SESSION_STRIP[0] in out.split("wiki_default")[1].split("}")[0], out)
edge = m.EDGE_SITE_MARK + "\n:443 {\n\treverse_proxy portal:80\n}\n"
ok("Edge: ein Rechner im LAN, der portal heißt, bleibt es", "reverse_proxy portal:80 {" in m.upstream_once(edge, NETS))

print("=== woher die Netze kommen ===")
os.makedirs(m.APPS_DIR, exist_ok=True)
reg = {"instances": {"a": {"container": "oaap-app-a", "services": [{"service": "web", "container": "oaap-app-a"},
                                                                   {"service": "db", "container": "oaap-app-a-db"}]}}}
stacks = {"wiki": {"exposures": [{"name": "wiki", "container": "wiki-web-1", "network": "wiki_default"},
                                 {"name": "b", "container": "oaap-app-a", "network": "boese"}]}}
with open(m.STACKS_FILE, "w", encoding="utf-8") as f:
    json.dump({"schema": "0.1", "stacks": stacks}, f)
ok("Instanzen und Freigaben; die Instanz geht vor", m.container_nets(reg) == NETS, m.container_nets(reg))

print("=== die Grundkonfiguration ===")
with open(os.path.join(HERE, "..", "platform", "Caddyfile"), encoding="utf-8") as f:
    base = f.read()
ok("kein kurzer Name", not SHORT.findall(base), SHORT.findall(base))
ok("die Suche findet einen", SHORT.findall("\tforward_auth identity:8000 {") == ["identity"])
ok("jeder Dienst dort ist einer der bekannten",
   set(re.findall(r"([a-z]+)\.oaap_default:", base)) == set(m.PLATFORM_UPSTREAMS))
with open(os.path.join(HERE, "..", "platform", "services", "connect", "app.py"), encoding="utf-8") as f:
    con = f.read()
ok("connect hängt auch in Instanznetzen und fragt mit vollem Namen",
   "http://identity.oaap_default:8000" in con and "http://identity:8000" not in con and "'oaap-inst-' + str(rec" in con)

print("=== Dienstnamen im Manifest ===")
ok("`oaap-…` ist der Plattform vorbehalten", all(mqtt_apps.service_name_error(n) for n in
   ("oaap-app-chat", "oaap-identity-1", "identity")))
ok("gewöhnliche Namen gehen", not any(mqtt_apps.service_name_error(n) for n in ("web", "db", "oaap", "wiki")))

print("=== Gast-Stacks ===")


def c(name, net, *alias):
    return {"Name": "/" + name, "NetworkSettings": {"Networks": {net: {"Aliases": list(alias), "DNSNames": [name]}}}}


others = {"oaap_default", "blog_default"}
f = m.stacks.forged_names
ok("ein voller Name eines fremden Netzes fällt auf", f([c("x", "wiki_default", "identity.oaap_default"),
   c("y", "wiki_default", "oaap-app-a.oaap-inst-a"), c("z.blog_default", "wiki_default")], "wiki_default", others)
   == ["identity.oaap_default", "oaap-app-a.oaap-inst-a", "z.blog_default"])
ok("kurze Namen, eigenes Netz und gewöhnliche Punkte nicht", f([c("x", "wiki_default", "identity", "portal",
   "web.wiki_default", "wiki.example.org")], "wiki_default", others) == [])
ok("ein Container in einem anderen Netz zählt nicht", f([c("x", "n2", "identity.oaap_default")], "wiki_default", others) == [])
calls = []


class R:
    returncode, stdout, stderr = 0, "", ""


m.subprocess.run = lambda cmd, **k: calls.append(cmd) or R()
m.docker_inspect_all = lambda strict=False: [c("x", "wiki_default", "identity.oaap_default")]
ok("das Gateway tritt so einem Netz nicht bei", "identity.oaap_default" in m.connect_gateway("wiki_default")
   and not [x for x in calls if "connect" in x and "--help" not in x], calls)
ok("der Dienst connect auch nicht", m.connect_join_network("wiki_default") is False)
ok("ein Instanznetz wird nicht erst befragt", m.connect_gateway("oaap-inst-a") == "" and calls[-1][-2] == "oaap-inst-a")
m.docker_inspect_all = lambda strict=False: [c("x", "wiki_default", "web")]
ok("ein gewöhnlicher Stack kommt hinein", m.connect_gateway("wiki_default") == "" and calls[-1][-2] == "wiki_default")
calls.clear()
m.has_profile = lambda p: True
m.found_stacks = lambda: ({"wiki": {"services": {"web": {"container": "wiki-web-1", "networks": ["wiki_default"]}}}}, [])
m.stacks.stack_network = lambda fs, s: "wiki_default"
m.network_members = lambda n: [m.GATEWAY_CONTAINER]
m.docker_inspect_all = lambda strict=False: [c("x", "wiki_default", "identity.oaap_default")]
m.load_stacks = lambda: {"wiki": {"tenant": "t", "exposures": [{"name": "wiki", "service": "web",
                                  "container": "wiki-web-1", "network": "wiki_default"}]}}
said = []
m.audit_tenant = lambda ev, *a, **k: said.append(ev)
m.stacks_heal()
ok("kommt so ein Name später dazu, geht das Gateway hinaus, mit Eintrag im Protokoll",
   any("disconnect" in x for x in calls) and said == ["stack.cut"], (calls, said))

print("ALLES GRÜN" if not fails else f"{fails} FEHLER")
sys.exit(1 if fails else 0)

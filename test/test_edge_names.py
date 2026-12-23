#!/usr/bin/env python3
"""The edge asks the node behind it before it fetches a certificate
(oaap.core.gateway 0.2.38, 0.1.549).

Both ends are the real code: the portal of the node BEHIND runs on a real
port, the edge's portal asks it over HTTP. Only the peer address the gateway
would write (X-OAAP-Edge-Peer) is supplied by a small front, as Caddy does.

Run: python3 test/test_edge_names.py
"""
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = tempfile.mkdtemp(prefix="oaap-edge-names-")
os.environ["OAAP_DATA_DIR"] = DATA
sys.path[:0] = [os.path.join(HERE, "..", "platform"),
                os.path.join(HERE, "..", "platform", "services"),
                os.path.join(HERE, "..", "platform", "services", "portal")]
import appctl as m                                            # noqa: E402
import edge_names as en                                       # noqa: E402
import host_care                                              # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail != "":
        print(f"      {str(detail)[:600]}")


def load_portal(name):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(HERE, "..", "platform", "services", "portal", "app.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def dump(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)


HOST = "node.edge.example.org"
print("=== the node behind: the list comes from the gateway's files ===")
os.makedirs(m.CADDY_APPS_DIR, exist_ok=True)
os.makedirs(m.APPS_DIR, exist_ok=True)
dump(m.EXTERNAL_FILE, {"host": HOST, "edge": "10.0.0.1"})
m.ensure_default_tenant()
m.run = lambda *a, **k: None
m.write_external_caddy()
with open(os.path.join(m.CADDY_APPS_DIR, "app.caddy"), "w", encoding="utf-8") as f:
    f.write(f"# http://comment.{HOST} {{\n:8101 {{\n\trespond 200\n}}\n"
            f"http://chat.t1.{HOST}, http://chat--ui.t1.{HOST}:80 {{\n"
            f"\thandle /x {{\n\t}}\n}}\nhttp://own.example.com {{\n}}\n"
            f"http://*.t.{HOST} {{\n}}\n")
with open(os.path.join(m.CADDY_APPS_DIR, "edge.caddy"), "w", encoding="utf-8") as f:
    f.write("https://elsewhere.example.net {\n}\n")
m.reload_gateway()
names = en.load_names(m.APPS_DIR, en.SERVED_FILE)
ok("a reload writes the list", names is not None)
ok("node, instance, sandbox origin and own domain are in it",
   {HOST, f"chat.t1.{HOST}", f"chat--ui.t1.{HOST}", "own.example.com"} <= names, names)
ok("no comment, no wildcard, nothing merely forwarded",
   not any("comment" in n or "*" in n or "elsewhere" in n for n in names), names)
ok("every generated external site is in it", all(
    n in names for n in en.site_names(m._read_file(os.path.join(m.CADDY_APPS_DIR, "external.caddy")))))

print("=== its answer over HTTP ===")
back = load_portal("portal_back")
back.EXTERNAL_FILE = m.EXTERNAL_FILE
back.EDGE_FILE = os.path.join(DATA, "none.json")
soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 600))
past = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 60))
back._connect_data = lambda: (None, {"exposures": {
    "a": {"host": f"alive.t.{HOST}", "expires": soon},
    "b": {"host": f"over.t.{HOST}", "expires": past}}})
client = back.app.test_client()
peer = {"now": "10.0.0.1"}
asked = []


class Front(BaseHTTPRequestHandler):
    def do_GET(self):
        asked.append(self.path)
        r = client.get(self.path, headers={"X-OAAP-Edge-Peer": peer["now"]})
        self.send_response(r.status_code)
        self.end_headers()
        self.wfile.write(r.data)

    def log_message(self, *a):
        pass


srv = HTTPServer(("127.0.0.1", 0), Front)
threading.Thread(target=srv.serve_forever, daemon=True).start()

EDGE = os.path.join(DATA, "edge-node")
edge = load_portal("portal_edge")
edge.EDGE_FILE = os.path.join(EDGE, "edge.json")
edge.EXTERNAL_FILE = os.path.join(EDGE, "external.json")
dump(edge.EXTERNAL_FILE, {"host": "edge.example.org"})
route = {"host": HOST, "target": "127.0.0.1", "port": srv.server_port}
dump(edge.EDGE_FILE, {"routes": [route]})
ec = edge.app.test_client()


def tls(domain, **headers):
    edge._edge_silent.clear()
    return ec.get("/edge/tls-ask?domain=" + domain, headers=headers).status_code


for n in (HOST, f"chat.t1.{HOST}", f"chat--ui.t1.{HOST}", f"alive.t.{HOST}"):
    ok(f"real name approved: {n}", tls(n) == 200)
ok("case and a trailing dot do not matter", tls(f"CHAT.t1.{HOST}.") == 200)
for n in (f"www.chat.t1.{HOST}", f"notexists123.{HOST}", f"over.t.{HOST}", f"x1y2.t.{HOST}",
          f"t.{HOST}", f"profundis-wildcard-0bef.t1.{HOST}"):
    ok(f"invented name refused: {n}", tls(n) == 404)
asked.clear()
ok("a name under no route is refused without asking anybody",
   tls("other.example.org") == 404 and tls("evil" + HOST) == 404 and not asked, asked)
ok("rubbish is refused without asking anybody",
   tls("a%20b." + HOST) == 400 and tls("..") == 400 and tls(f"*.{HOST}") == 400 and not asked, asked)
ok("a signed-in visitor cannot use either door",
   tls(f"chat.t1.{HOST}", **{"X-OAAP-User": "eve"}) == 404
   and client.get(f"/edge/serves?domain={HOST}", headers={
       "X-OAAP-User": "eve", "X-OAAP-Edge-Peer": "10.0.0.1"}).status_code == 404)
peer["now"] = "10.0.0.7"
ok("another machine than the edge gets 403",
   client.get(f"/edge/serves?domain={HOST}", headers={"X-OAAP-Edge-Peer": "10.0.0.7"}).status_code == 403
   and client.get(f"/edge/serves?domain={HOST}").status_code == 403)
peer["now"] = "10.0.0.1"

print("=== no usable answer ===")
dump(os.path.join(EDGE, en.CERTS_FILE), {"names": [f"chat.t1.{HOST}", f"gone.{HOST}"]})
os.rename(os.path.join(m.APPS_DIR, en.SERVED_FILE), os.path.join(m.APPS_DIR, "away"))
ok("without its list the node says 'cannot tell', not 'no'",
   en.ask_target(route, HOST) == (None, "silent"))
ok("... a name with a certificate keeps it", tls(f"chat.t1.{HOST}") == 200)
ok("... a new name gets none", tls(f"new.{HOST}") == 404)
os.rename(os.path.join(m.APPS_DIR, "away"), os.path.join(m.APPS_DIR, en.SERVED_FILE))
ok("a clear no counts, certificate or not", tls(f"gone.{HOST}") == 404)
ok("back again, new real names get one", tls(HOST) == 200)


class Old(Front):
    def do_GET(self):
        self.send_response(303)
        self.send_header("Location", f"http://127.0.0.1:{srv.server_port}/edge/serves?domain={HOST}")
        self.end_headers()


old = HTTPServer(("127.0.0.1", 0), Old)
threading.Thread(target=old.serve_forever, daemon=True).start()
oldr = dict(route, port=old.server_port)
ok("a node from before answers with its login page: 'old', the redirect is not followed",
   en.ask_target(oldr, HOST) == (None, "old"))
old.shutdown()
old.server_close()
dump(edge.EDGE_FILE, {"routes": [oldr]})
ok("nobody there: known name yes, new name no",
   tls(f"chat.t1.{HOST}") == 200 and tls(f"new.{HOST}") == 404)
calls = []
real = en.ask_target
en.ask_target = lambda r, d: (calls.append(d), (None, "silent"))[1]
edge._edge_silent.clear()
for i in range(5):
    ec.get(f"/edge/tls-ask?domain=n{i}.{HOST}")
ok("a silent node is asked once, not once per scanner request", len(calls) == 1, calls)
en.ask_target = real

print("=== the most specific route decides ===")
rs = [{"host": "edge.example.org", "target": "1"}, {"host": HOST, "target": "2"}]
ok("inner route wins", en.route_for(f"a.{HOST}", rs)["target"] == "2")

print("=== what the host measures ===")
now = 1_800_000_000
base = os.path.join(DATA, "data/gateway/caddy-data/caddy/certificates/acme-v02.api.letsencrypt.org-directory")
ages = {f"a.{HOST}": 1, f"b.{HOST}": 8, "edge.example.org": 2, "own.example.com": 1}
for n in ages:
    os.makedirs(os.path.join(base, n))
LOG = "\n".join(json.dumps({"identifier": n, "error": "429 rateLimited - too many certificates (50) "
                            'already issued for "example.org" in the last 168h0m0s'})
                for n in (f"n1.{HOST}", f"n2.{HOST}", f"n1.{HOST}", f"bogus.{HOST}", f"a.{HOST}")) + "\nnot json\n"


def fake(cmd, timeout=0):
    if cmd[0] == "stat":
        return "".join(f"{now - ages[os.path.basename(p)] * 86400} {p}\n" for p in cmd[3:])
    return LOG if "24h" in cmd else ""


def answer(r, d):
    return (None, "old") if r["host"] == "other.example.net" else ("bogus" not in d, "answered")


routes = [route, {"host": "other.example.net", "target": "9"}]
f = en.facts(DATA, "edge.example.org", routes, run=fake, ask=answer, now=now)
ok("only names younger than a week count, a routed name below the own host with it",
   f["new"] == {"edge.example.org": 2, "other.example.net": 0}, f)
ok("refusals: each name once, without those nobody serves or that got one since",
   f["refused"] == {"example.org": {"count": 2, "names": [f"n1.{HOST}", f"n2.{HOST}"]}}, f)
ok("the edge's list of held names is written",
   en.load_names(m.APPS_DIR, en.CERTS_FILE) == set(ages))
for de in (False, True):
    ls = en.lines(f, de)
    ok(f"lines ({'de' if de else 'en'}): refusal and old node warn, the count is fine",
       [s for s, _ in ls] == ["warn", "warn", "ok"] and "n1." in ls[0][1]
       and "other.example.net" in ls[1][1] and "2/50" in ls[2][1], ls)
ok("near the limit the count warns", en.lines({"new": {"x": 40}})[0][0] == "warn")
ok("a node that fetches no certificate says nothing",
   en.facts(tempfile.mkdtemp(), "", [], run=fake) is None and en.lines(None) == [])
ok("the status shows them", any("2/50" in t for _s, t in host_care.status_lines({"certificates": f})))

caddy = m._read_file(os.path.join(HERE, "..", "platform", "Caddyfile"))
block = caddy.split("handle /edge/serves {")[1].split("\n\t}")[0]
ok("the gateway writes the peer itself", "header_up X-OAAP-Edge-Peer {http.request.remote.host}" in block)
ok("... and strips every identity header", all(f"-{h}" in block for h in m.IDENTITY_HEADERS), block)

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)

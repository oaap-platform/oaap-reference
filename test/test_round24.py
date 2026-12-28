#!/usr/bin/env python3
"""CS 1379: what one app or one tenant answers never holds up the others.

  * a long gate name gives numbered principals, never an endless search;
  * a call at an app has one time and a bound, however slowly it answers;
  * numbers of a short-link service are bounded, each tenant for itself.

    python3 test/test_round24.py
"""
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-r24-")
P = os.path.join(HERE, "..", "platform")
sys.path[:0] = [P, os.path.join(P, "services")]
import appctl as m                                              # noqa: E402
import report                                                   # noqa: E402
import shortlinks_stats as sl                                   # noqa: E402
import situation                                                # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond:
        print(f"      {str(detail)[:600]}")


print("=== a gate's principals ===")
src = open(os.path.join(P, "services", "identity", "app.py"), encoding="utf-8").read()
asked = [0]


def find_user(users, name):
    asked[0] += 1
    if asked[0] > 5000:
        raise RuntimeError("endless search")
    return name if name in users else None


env = {"find_user": find_user}
exec(re.search(r"(?s)def _gate_principal_name.*?\n\n\n", src).group(0), env)
for size in (3, 33, 34, 40):
    users = []
    try:
        for _ in range(25):
            asked[0] = 0
            users.append(env["_gate_principal_name"](users, "g" * size))
    except RuntimeError as e:
        users.append(str(e))
    ok(f"25 accesses at a gate of {size} characters, all different, at most 40 long",
       len(set(users)) == 25 and all(len(u) <= 40 and re.search(r"-\d+$", u) for u in users), users)
ok("a short name stays as it was", env["_gate_principal_name"](["gate-sap-1"], "sap") == "gate-sap-2")
cli = open(os.path.join(P, "appctl.py"), encoding="utf-8").read()
ok("the command line's access takes the same name rule",
   "m._gate_principal_name(users, a['name'])" in cli and "[:40]\\n" not in cli)


print("=== one time for a whole call ===")


def server(answer):
    s = socket.create_server(("127.0.0.1", 0))

    def run():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            threading.Thread(target=one, args=(c,), daemon=True).start()

    def one(c):
        try:
            c.recv(65536)
            answer(c)
        except OSError:
            pass
        finally:
            c.close()
    threading.Thread(target=run, daemon=True).start()
    return s.getsockname()[1]


def drops(head):
    def answer(c):
        c.sendall(head)
        for _ in range(60):
            c.sendall(b"x")
            time.sleep(0.5)
    return answer


m.GUARD_PROBE_TIMEOUT = 1
for label, head in (("body", b"HTTP/1.1 200 OK\r\nContent-Length: 65536\r\n\r\n"),
                    ("body without a length", b"HTTP/1.0 200 OK\r\n\r\n"),
                    ("header", b"HTTP/1.1 200 OK\r\nX-A: ")):
    t = time.monotonic()
    got = m._guard_fetch("127.0.0.1", server(drops(head)), "/")
    ok(f"a {label} in drops ends with the time of the call", time.monotonic() - t < 3 and got == (None, b""), got)
port = server(lambda c: c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhello"))
ok("a normal answer comes as before", m._guard_fetch("127.0.0.1", port, "/") == (200, b"hello"))


def flood(c):
    c.sendall(b"HTTP/1.0 200 OK\r\n\r\n")
    for _ in range(4000):
        c.sendall(b"y" * 65536)


st, body = m._guard_fetch("127.0.0.1", server(flood), "/")
ok("an endless answer is read to the bound", st == 200 and len(body) == m.guard.MAX_BODY, (st, len(body)))
m.container_ip = lambda *a: "127.0.0.1"
m.app_network = lambda k: "n"
ok("the short-link service: json as before",
   m.shortlinks_http("k", {"container": "c", "svc_port": server(lambda c: c.sendall(
       b'HTTP/1.1 200 OK\r\nContent-Length: 8\r\n\r\n{"a": 1}'))}, "GET", "about") == (200, {"a": 1}))
t = time.monotonic()
ok("the short-link service in drops: no answer, in time",
   m.shortlinks_http("k", {"container": "c", "svc_port": server(drops(b"HTTP/1.0 200 OK\r\n\r\n"))},
                     "GET", "about", timeout=1) == (None, None) and time.monotonic() - t < 3)

# the daily scan: one instance's share of the time, and the messages go first
m.GUARD_INSTANCE_SECONDS, m.guard_allowed = 0, lambda n: set()
rec = m.guard_scan_instance("k", {"container": "c", "svc_port": port, "routes": []})
ok("an instance over its share is left, and says so", "slowly" in rec.get("error", ""), rec)
order = []
for f in ("notify_view_write", "notify_matters", "notify_login_locks", "idp_watch_minute",
          "shortlinks_pull_minute", "shortlinks_watch_minute", "ledger_minute", "report_minute"):
    setattr(m, f, lambda *a, **k: None)
m.notify_paused_by_backup = lambda: False
m.notify_deliver = lambda *a: order.append("messages") or {"sent": 1}
m.guard_minute = lambda *a: order.append("scan")
ok("the messages leave before every app is asked",
   m.notify_minute() == {"sent": 1} and order == ["messages", "scan"], order)


print("=== the short-link service's numbers ===")
now = time.time()
day = time.strftime("%Y-%m-%d", time.gmtime(now - 86400))


def store(calls, depth=1):
    s = sl.empty("t")
    links = json.loads(json.dumps([{"id": "1", "calls": calls, "visitors": 1, "campaign": "k"}]))
    for i in range(8):
        s["days"][sl.day_add(day, -i)] = sl.day_entry(links)
    s["tree"] = sl.tree_of([{"key": "k", "title": "K", "depth": depth}])
    s["pulled_through"], s["summary"] = day, sl.summarize(s, day)
    return s


for label, s in (("a number of 400 digits", store(10 ** 400)), ("infinity", store(float("inf"))),
                 ("a text", store("x")), ("a negative number", store(-5)),
                 ("a depth of 10**12", store(5, 10 ** 12)), ("a list", store([1]))):
    try:
        nums, _ = situation.campaigns_of("t", s["summary"], now)
        text = report.links_section(sl.week_part(s, sl.days_back(day, 7), sl.days_back(sl.day_add(day, -7), 7)))
        good = len("\n".join(text)) < 5000
    except Exception as e:  # noqa: BLE001
        good, nums = False, repr(e)
    ok(f"{label}: picture and report still stand", good, nums)
ok("normal numbers stay", store(7)["summary"]["campaigns"][0]["last7"] == 49)
ok("not a list where one belongs: nothing, no error",
   sl.day_entry({"a": 1})["links"] == {} and sl.tree_of(5) == {})
chain = sl.tree_of([{"key": f"k{i}", "key_path": [f"k{i-1}", f"k{i}"]} for i in range(5000)])
ok("the tree has a bound, and so has the way up", len(chain) == sl.MAX_TREE
   and len(sl.ancestors("k1999", chain)) == sl.MAX_DEPTH)

bad = {"through": day, "campaigns": [{"key": "k", "series": [10 ** 400] * 9, "last7": 1}]}
views = situation.build({"now": now, "tenants": {"a": "a", "b": "b"}, "instances": {}, "live": {},
                         "campaigns": {"a": bad, "b": store(5)["summary"]}})
ok("an old store with such a number costs its own tenant only", "b" in views and "node" in views, list(views))

tenants = {t: {"label": t, "shortlinks": {"instance": t + "-w"}} for t in ("a", "b")}
m.load_tenants = lambda: tenants
m.shortlinks_provider_key = lambda insts, tid, tenants=None: tid + "-w"
m.instance_name = lambda k, i: k
m.shortlinks_follow_sync = lambda *a: "ok"


def answers(key, prov, method, path, *a, **k):
    if path == "about":
        return 200, {"area": "x", "hosts": 5 if key == "a-w" else ["h"]}
    if path == "links":
        return 200, {"links": [{"id": "1", "url": "https://h/1", "title": "t" * 9999}]}
    return 200, {"links": [{"id": "1", "calls": "x" if key == "a-w" else 3}]}


m.shortlinks_http = answers
ok("the view is written although one service answers nonsense",
   m.shortlinks_view_write({"instances": {"a-w": {}, "b-w": {}}}) is True)
view = json.load(open(m.SHORTLINKS_VIEW, encoding="utf-8"))["tenants"]
ok("its tenant sees that, the other one its links", view["a"]["error"].startswith("answer")
   and view["b"]["links"][0]["today_calls"] == 3 and len(view["b"]["links"][0]["title"]) == 2048, view["a"])

print()
print("all green" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)

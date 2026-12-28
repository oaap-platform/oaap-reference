#!/usr/bin/env python3
"""CS 1377: what one app names itself never replaces, blocks or fills the node.

  * a container name built from instance and service never takes another's;
  * an oversized text is left out, everything behind it still goes;
  * a program of an image is read to a bound, and its container is gone.

    python3 test/test_round23.py
"""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-r23-")
P = os.path.join(HERE, "..", "platform")
sys.path[:0] = [P, os.path.join(P, "services", "portal")]
import appctl as m                                              # noqa: E402
import fleet_links as fl                                        # noqa: E402
import images                                                   # noqa: E402
import metrics_sender as ms                                     # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond:
        print(f"      {str(detail)[:600]}")


print("=== container names ===")
tid = m.ensure_default_tenant()


def inst(names, multi):
    return {"tenant": tid, "app_id": "x", "image": "i",
            "container": names[0],
            "services": [{"service": n if multi else "", "container": n2, "image": "i", "port": 1}
                         for n, n2 in zip(multi or [""], names)]}


REG = {"instances": {
    "crm-web": inst(["oaap-app-crm-web"], None),
    "shop": inst(["oaap-app-shop-main", "oaap-app-shop-db"], ["main", "db"]),
    "alt": {"tenant": tid, "container": "oaap-app-alt", "image": "i"},
    "leer": {"tenant": tid}, "halb": {"tenant": tid, "container": "oaap-app-halb"}}}
m.load_registry = lambda: json.loads(json.dumps(REG))
ok("service `web` of `crm` is `crm-web`", m.container_holder(REG, "crm", [m.container_name("crm", "web")])
   == ("crm-web", "oaap-app-crm-web"))
ok("an instance never stands in its own way",
   m.container_holder(REG, "shop", ["oaap-app-shop-main", "oaap-app-shop-db"]) == ("", ""))
ok("a record of the old shape counts, one without containers does not break it",
   m.container_holder(REG, "x", ["oaap-app-alt"])[0] == "alt")
ok("a new `shop-db` is refused as taken", m.instance_name_taken(REG, tid, "shop-db"))
ok("a free name stays free", not m.instance_name_taken(REG, tid, "shop-dc"))
ok("the sentence does not say whose it is", "crm" not in m.container_taken_msg("oaap-app-x"))
REG["instances"]["lager"] = inst(["oaap-app-lager-web", "oaap-app-lager-db"], ["web", "db"])
ok("rename into another's container name: refused", m.rename_check(REG, "lager", "crm")[1])
ok("rename to a free name: allowed", m.rename_check(REG, "lager", "depot") == ("lager", ""),
   m.rename_check(REG, "lager", "depot"))
calls, real = [], subprocess.run
subprocess.run = lambda c, *a, **k: calls.append(c)
try:
    m.recreate_instance_containers("crm", [{"service": "main", "container": "oaap-app-crm-main", "image": "i"},
                                           {"service": "web", "container": "oaap-app-crm-web", "image": "i"}], [])
    why = ""
except m.DiagnoseRefused as e:
    why = str(e)
finally:
    subprocess.run = real
ok("(re)creation is refused before the first docker command", "already in use" in why and not calls,
   (why, calls))

print("\n=== the size of a message ===")
SRC = [{"kind": "source", "name": f"q{i:03}" + "x" * 70} for i in range(100)]
MOD = [{"kind": "model", "name": f"m{i:03}" + "x" * 70, "uses": [s["name"] for s in SRC]}
       for i in range(100)]
got = fl.read_assets_answer({"v": 1, "assets": SRC + MOD})
ok("sources per model and per answer are bounded", max(len(r.get("uses", [])) for r in got) == fl.USES_MAX
   and sum(len(r.get("uses", [])) for r in got) == fl.USES_TOTAL and len(got) == 200)
ok("one app stays far below the limit", len(json.dumps(got)) < ms.MESSAGE_MAX / 3, len(json.dumps(got)))
small = {"kind": "app", "instance": "klein", "state": "ok", "assets": [{"kind": "source", "name": "a"}]}
doc = {"node": "n", "instances": [1], "links": [small] + [
    {"kind": "app", "instance": f"a{i}", "state": "ok", "assets": got} for i in range(8)]}
out = ms.status_payload(doc)
back = json.loads(out)
ok("a status too large loses the largest app lists, not itself",
   len(out) <= ms.MESSAGE_MAX and back["instances"] == [1] and back["links"][0] == small
   and any(r["state"] == "unknown" and "assets" not in r for r in back["links"])
   and any(r["state"] == "ok" for r in back["links"][1:]), len(out))
ok("the document handed in is untouched", all("assets" in r for r in doc["links"]))


class Client:
    def __init__(self):
        self.sent = []

    def publish(self, name, payload, retain=True):
        if len(payload) > 262144:
            raise ms.SenderError("connection closed")
        self.sent.append(name)


with tempfile.TemporaryDirectory() as d:
    now = int(time.time())
    for name, body in ((ms.STATUS_OUT, {"digest": "d1", "document": {"x": "y" * 300_000}}),
                       (ms.BROKER_OUT, {"at": now, "clients": 1})):
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            json.dump(body, f)
    c, st = Client(), {}
    cfg = {"node": "n", "root": "oaap-node"}
    ms._publish_classes(c, cfg, d, st, now, "0")
    ok("an oversized status is left out, the broker data behind it goes",
       [n.rsplit("/", 1)[-1] for n in c.sent] == ["alive", "broker"], c.sent)
    ok("... and is not tried every minute", st.get("status_sent") == "d1")
ok("a node's `t` is a time or nothing", m.ALIVE_TIME.fullmatch("2026-12-28T10:00:00Z")
   and not m.ALIVE_TIME.fullmatch("2026-12-28T10:00:00Z" + "x" * 9) and not m.ALIVE_TIME.fullmatch("x" * 9))

print("\n=== a look into an image ===")
ENDLESS = "import sys\nwhile True: sys.stdout.write('x'*65536)"
t = time.time()
ok("output without end: None, at once", images.sh([sys.executable, "-c", ENDLESS], timeout=20) is None
   and time.time() - t < 10, time.time() - t)
t = time.time()
ok("a program that says nothing ends at the time limit",
   images.sh([sys.executable, "-c", "import time; time.sleep(30)"], timeout=1) is None and time.time() - t < 10)
ok("an ordinary answer comes whole", images.sh([sys.executable, "-c", "print('ä'*3)"]) is not None)
ok("a failing program is None", images.sh([sys.executable, "-c", "print(1); raise SystemExit(3)"]) is None)
seen = []


def run(answer):
    def f(cmd, timeout=60):
        seen.append(cmd)
        return answer if cmd[1] == "run" else ""
    return f


ok("a probe has bounds", images.probe("i", "id", ["-u"], run("7")) == "7" and len(seen) == 1
   and {"--memory", "--pids-limit", "--cpus", "--read-only"} <= set(seen[0]), seen)
images.probe("i", "id", ["-u"], run(None))
ok("cut off: its container is removed by name", seen[-1][:3] == ["docker", "rm", "-f"]
   and seen[-1][3] == seen[-2][seen[-2].index("--name") + 1], seen[-1])
images.inspect_image = lambda ref, run=None: {"Id": "x"}
for word, want in (("10001\n", 10001), ("-1", None), ("9" * 40, None), ("root", None), ("", None)):
    images.probe = lambda *a, **k: word
    ok(f"uid {word[:8]!r} -> {want}", m.image_uid("i") == want)
rows = "".join(f"openssl\t1.{i}\tp{i}\tinstall ok installed\n" for i in range(200))
images.probe = lambda i, entry, a, *r, **k: rows if entry == "dpkg-query" else "VERSION_CODENAME=trixie\n"
ok("hundreds of versions of one package: said, not compared",
   images.read_image("i", "", older=lambda a, b: 1 / 0)["open"] is None)
print("\nrot" if fails else "\nalles grün")
sys.exit(1 if fails else 0)

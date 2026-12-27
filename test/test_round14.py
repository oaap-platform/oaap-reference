"""Round 14 (CS 1350): the site check unpacks a bounded amount and ends a
trickling answer; an own content nested too deep is refused before it is
written out.

    python3 test/test_round14.py
"""
import contextlib
import gzip
import http.server
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import tracemalloc
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services"))
import app_content as ac  # noqa: E402
import own_content as oc  # noqa: E402
import site_check as sc  # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}" + ("" if cond else f"\n      {str(detail)[:300]}"))


# --- a start page that means harm
_c = zlib.compressobj(9, zlib.DEFLATED, 31)
BOMB = b"".join(_c.compress(b"\0" * 2 ** 20) for _ in range(60)) + _c.flush()
PAGE = b"<title>Verein</title>" * 500
ANSWERS = {"/bomb": BOMB, "/good": gzip.compress(PAGE), "/fake": b"not gzip at all"}
stop = threading.Event()


class Bad(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        with contextlib.suppress(OSError):
            if self.path == "/head":                      # even the header trickles
                self.wfile.write(b"HTTP/1.1 200 OK\r\nX-A: ")
                self.trickle()
                return
            self.send_response(200)
            if self.path == "/body":
                self.send_header("Content-Length", "100000")
                self.end_headers()
                self.trickle()
                return
            body = ANSWERS[self.path]
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def trickle(self):
        for _ in range(40):                               # 8 s, then it gives up itself
            self.wfile.write(b"x")
            self.wfile.flush()
            if stop.wait(0.2):
                return


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Bad)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
p = sc.Probe("t", ipv4_only=True, gap=0, timeout=1)

r = p.get(base + "/bomb")
ok("a gzip answer unpacks to 5 MB at most", len(r["body"]) <= sc.MAX_BYTES and r["status"] == 200, len(r["body"]))
r = p.get(base + "/good")
ok("an honest gzip page is read whole", r["body"] == PAGE, len(r["body"]))
r = p.get(base + "/good", limit=len(ANSWERS["/good"]))
ok("the small limit counts what is sent, as before", r["body"] == PAGE, len(r["body"]))
r = p.get(base + "/fake")
ok("what only says gzip stays as it came", r["body"] == ANSWERS["/fake"], r)
for path, word in (("/body", "body"), ("/head", "header")):
    t = time.time()
    r = p.get(base + path)
    took = time.time() - t
    ok(f"a trickling {word} is ended after twice the timeout", 1.5 < took < 4 and r["status"] == 0, (took, r.get("err")))
r = p.get(base + "/good")
ok("the next request works again, no watcher is left", r["body"] == PAGE and threading.active_count() < 12
   and getattr(p, "_line", None) is None, threading.enumerate())

# TLS: a server that takes the connection and trickles inside the handshake
quiet = socket.create_server(("127.0.0.1", 0))


def drip():
    while not stop.is_set():
        with contextlib.suppress(OSError):
            s, _ = quiet.accept()
            s.sendall(b"\x16\x03\x03\x40\x00")            # a record of 16 KB that never comes to an end
            for _ in range(40):
                s.sendall(b"\0")
                if stop.wait(0.2):
                    break
            s.close()


threading.Thread(target=drip, daemon=True).start()
q = sc.Probe("t", ipv4_only=True, gap=0, timeout=1)
q._ip = lambda host: "127.0.0.1"
real = socket.create_connection
socket.create_connection = lambda addr, timeout=None: real(("127.0.0.1", quiet.getsockname()[1]), timeout)
try:
    t = time.time()
    r = q.get("https://verein.example/")
    ok("a trickling TLS handshake is ended too", time.time() - t < 4 and r["status"] == 0, (time.time() - t, r))
    t = time.time()
    days, _v, err = q.cert("verein.example")
    ok("... for the look at the certificate as well", time.time() - t < 4 and days is None and err, (time.time() - t, err))
finally:
    socket.create_connection = real

# a run stops asking after RUN_MAX; what was not fetched is not called fetched
page = b"<title>x</title>" + b"".join(b"<img src=/b%d.png>" % i for i in range(9))


class Slow:
    requests = bytes = 0

    def get(self, url, limit=0, method="GET"):
        self.requests += 1
        html = url == "https://verein.example/"
        return {"status": 200, "h": {"content-type": "text/html" if html else "image/png"}, "raw": 10,
                "body": page if html else b"", "ttfb": 0.1, "big": False, "cookies": []}

    def cert(self, host):
        return 60, "TLSv1.3", ""

    def old_tls(self, host):
        return "refused"

    def ipv6(self, host):
        return "none"


was = getattr(sc, "RUN_MAX", None)
sc.RUN_MAX = -1
obs = sc.collect("verein.example", probe=Slow())
sc.RUN_MAX = was
ok("past its time a run asks for no more files", obs["assets"]["fetched"] == 0 and obs["assets"]["named"] == 9, obs["assets"])
obs = sc.collect("verein.example", probe=Slow())
ok("within its time it asks for all", obs["assets"]["fetched"] == 9, obs["assets"])


# --- own contents
def raw(depth, n=20000, body=None):
    inner = "[" * depth + ",".join(["1"] * n) + "]" * depth
    return ('{"content":"oaap.content/1","type":"nodered-flow","id":"probe-x","version":"1.0.0","title":"t",'
            '"body":{"x":' + inner + "}}").encode()


def peak(fn):
    tracemalloc.start()
    out = fn()
    mb = tracemalloc.get_traced_memory()[1] / 2 ** 20
    tracemalloc.stop()
    return out, mb


(doc, why), mb = peak(lambda: oc.read_file(raw(800)))
ok("a content nested 800 deep is refused, small", doc is None and "verschachtelt" in why and mb < 8, (why, mb))
doc, why = oc.read_file(raw(40, 5))
ok("40 levels are fine", doc and not why, why)
ok("the edge: 50 levels pass, 51 do not",
   not ac.too_deep(json.loads("[" * 50 + "]" * 50)) and ac.too_deep(json.loads("[" * 52 + "]" * 52)))
z = io.BytesIO()
with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
    f.writestr("oaap-content.json", json.dumps({"package": "oaap.content-package/1", "id": "probe", "version": "1.0.0", "title": "t"}))
    f.writestr("content/a.json", raw(800))
(got, mb) = peak(lambda: oc.read_package(z.getvalue()))
ok("the same inside a package", got[0] is None and "verschachtelt" in got[2] and mb < 8, (got[2], mb))
with tempfile.TemporaryDirectory() as d:
    os.makedirs(os.path.join(d, "p", "content"))
    for name, text in (("deep", raw(800, 5)), ("deeper", b"[" * 200000 + b"]" * 200000)):
        with open(os.path.join(d, "p", "content", name + ".json"), "wb") as f:
            f.write(text)
    pub, drop = ac.extract(os.path.join(d, "p"), "content", "probe", os.path.join(d, "out"))
    ok("an app's package only loses such a file, the install goes on", not pub and len(drop) == 2, (pub, drop))

stop.set()
srv.shutdown()
print("alles grün" if not fails else f"{fails} FEHLER")
sys.exit(1 if fails else 0)

"""Round 15 (CS 1351): one partner or webhook never stops the hooks service,
nor holds it; a share only reads; a call to the twin has a largest size; a
share limited to groups hands over no time series.

The database is a stand-in, so this runs without PostgreSQL (needs Flask):

    python3 test/test_round15.py
"""
import contextlib
import io
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
import tracemalloc
import types

HERE = os.path.dirname(os.path.abspath(__file__))
PLATFORM = os.path.join(HERE, "..", "platform")
sys.path[:0] = [os.path.join(PLATFORM, "services", "twin"), os.path.join(PLATFORM, "services"),
                PLATFORM]
os.environ.setdefault("OAAP_DATA_DIR", tempfile.mkdtemp(prefix="oaap-r15-"))
try:
    import flask  # noqa: F401
except ImportError as exc:
    print(f"SKIP  {exc}")
    sys.exit(2)

# a stand-in for the driver: no test here talks to a database
pg, extras, errors = (types.ModuleType(n) for n in
                      ("psycopg2", "psycopg2.extras", "psycopg2.errors"))


class PgError(Exception):
    pass


class UndefinedTable(PgError):
    pass


pg.Error, pg.extras, pg.errors, extras.RealDictCursor = PgError, extras, errors, object
errors.UndefinedTable = UndefinedTable
sys.modules.update({"psycopg2": pg, "psycopg2.extras": extras, "psycopg2.errors": errors})

import app as twin                  # noqa: E402
import hooks                        # noqa: E402
import twin_share_in as tsin        # noqa: E402
import twin_sync as tsy             # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}" + ("" if cond else f"\n      {str(detail)[:400]}"))


SHARE = dict(id=1, label="partner", address="https://p.example", key="k", cursor=None, trust={},
             names={}, bell_hook=1, bell_url=None)


class Cur:
    def __init__(self, conn):
        self.c = conn

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, q, args=()):
        if any(isinstance(x, str) and "\x00" in x for x in args or ()):
            raise ValueError("A string literal cannot contain NUL (0x00) characters.")
        self.q, self.a = q, args
        self.c.log.append((" ".join(q.split()), args))

    def fetchone(self):
        return {"got": True, "ok": True, "n": 0, "t": None}

    def fetchall(self):
        for key, rows in self.c.rows.items():
            if key in self.q:
                return [dict(r) for r in rows]
        return []


class Conn:
    def __init__(self, rows=None):
        self.rows, self.log = rows or {}, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self, **k):
        return Cur(self)

    def commit(self):
        self.log.append(("COMMIT", ()))

    def rollback(self):
        pass

    def close(self):
        pass


def said(conn, start):
    return [a for q, a in conn.log if q.startswith(start)]


# --- 1. an answer of the wrong form
print("--- an incoming share whose provider answers nonsense")
MODEL = {"types": [], "groups": {}, "relations": {}}
for name, export in (("a node without an id", {"nodes": [{}], "edges": []}),
                     ("nodes is a number", {"nodes": 5}), ("a node is a text", {"nodes": ["x"]})):
    c = Conn()

    def fetch(m, u, k, body=None, ca=None):
        return 200, ({"next": "1", "changes": []} if "/changes" in u else
                     MODEL if "/model" in u else export)
    word = tsin.step(c, "T", "l", dict(SHARE), fetch)
    notes = said(c, "UPDATE share_in SET last_error")
    ok(f"{name}: failed, said at the share, waits", word == "failed" and notes
       and "expected form" in notes[-1][0] and notes[-1][1] >= 60, (word, notes))

print("--- the service visits every tenant")
seen = []


def connect(schema, creds):
    seen.append(schema)
    return Conn({"FROM share_in": [SHARE]} if schema == "twin_a" else {})


FILES = {"twin-secrets.json": {"twin_a": {"role": "r"}, "twin_b": {"role": "r"}},
         "tenants.json": {"tenants": {t: {"id": t, "label": t} for t in "ab"}}}
real = hooks.connect, hooks._json, hooks.get_json
hooks.connect = connect
hooks._json = lambda path, d: FILES.get(os.path.basename(path), d)
hooks.get_json = lambda m, u, k, b=None, ca=None, **kw: (
    200, {"next": "1", "changes": []} if "/changes" in u else MODEL if "/model" in u
    else {"nodes": [{}], "edges": []})
with contextlib.redirect_stdout(io.StringIO()):
    hooks.one_round(hooks.serve_incoming, {})
ok("a broken provider at the first: the second has its turn", seen == ["twin_a", "twin_b"], seen)
seen.clear()


def broken(conn, schema, *a):
    if schema == "twin_a":
        raise KeyError("id")


out, quiet = io.StringIO(), {}
with contextlib.redirect_stdout(out):
    hooks.one_round(broken, quiet)
    hooks.one_round(broken, quiet)
ok("anything else that goes wrong stays with its tenant, said once",
   seen == ["twin_a", "twin_b"] * 2 and out.getvalue().count("KeyError") == 1, (seen, out.getvalue()))
hooks.connect, hooks._json, hooks.get_json = real

print("--- a webhook of its own trouble")
HOOK = dict(principal="client:x", types=[], kinds=[], own=True, failures=0, cursor=0, secret="s",
            format="oaap-v1", handshake_at=None, bus_cursor=0)
c = Conn({"FROM webhooks": [dict(HOOK, id=i) for i in (1, 2, 3)]})
real_one = hooks.deliver_one


def one(conn, hook, *a, **k):
    if hook["id"] == 1:
        raise TypeError("bad\x00row")
    return "sent 1"


hooks.deliver_one = one
done = hooks.run_tenant(c, "T", {}, False)
ok("the first breaks: counted there, the others are delivered",
   done == [(1, "failed"), (2, "sent 1"), (3, "sent 1")], done)
ok("each is committed on its own", sum(q == "COMMIT" for q, _ in c.log) == 3, c.log)

print("--- a tenant's round has an end")
hooks.TENANT_S = 0.15
hooks.deliver_one = lambda conn, hook, *a, **k: time.sleep(0.1) or "sent 1"
rounds = [[h for h, _ in hooks.run_tenant(c, "T", {}, False)] for _ in range(3)]
ok("the next round goes on behind the last webhook", rounds == [[1, 2], [3, 1], [2, 3]], rounds)
hooks.TENANT_S = 30
hooks.deliver_one = real_one

print("--- names no host can have")
for host in ("a" * 70 + ".invalid", "a..invalid"):
    url = f"https://{host}/"
    ok(f"{host[:20]}: refused at the registration", "not a host name" in tsy.hook_problem(url),
       tsy.hook_problem(url))
    try:
        hooks.post(url, b"{}", {})
        got = "sent"
    except hooks.Refused as e:
        got = "refused"
    except Exception as e:          # noqa: BLE001
        got = type(e).__name__
    ok("... and at the delivery, for one from before", got == "refused", got)
for url in ("https://example.org/x", "https://bücher.example/x", "https://1.1.1.1/x",
            "https://example.org./x"):
    ok(f"{url}: still taken", tsy.hook_problem(url) == "", tsy.hook_problem(url))


# --- 2. an answer without an end
def server(answer):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(5)

    def run():
        while True:
            try:
                con, _ = s.accept()
            except OSError:
                return
            with contextlib.suppress(OSError), con:
                time.sleep(0.2)          # head and body are two packets
                con.recv(4096)
                answer(con)
    threading.Thread(target=run, daemon=True).start()
    return f"http://127.0.0.1:{s.getsockname()[1]}/"


def drip(con):
    con.sendall(b"HTTP/1.1 200 ")
    for _ in range(200):
        con.sendall(b"O")
        time.sleep(0.1)


print("--- an answer that trickles, a feed that never ends")
hooks.ALLOW = ("127.0.0.1",)
hooks.TOTAL_S = 1
t0 = time.time()
try:
    hooks.post(server(drip), b"{}", {})
    got = "answer"
except TimeoutError as e:
    got = str(e)
took = time.time() - t0
ok("a trickling webhook ends with the total time", "within 1 s" in got and took < 3, (got, took))
hooks.TOTAL_S = 15
got = hooks.post(server(lambda con: con.sendall(
    b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\na\x00b")), b"{}", {})
ok("an answer in time arrives, without its NUL", got == (200, "ab"), got)

calls = [0]


def endless(step):
    def fetch(m, u, k, body=None, ca=None):
        calls[0] += 1
        if calls[0] > 1000:
            raise SystemExit("never ends")
        since = int(re.search(r"since=(\d+)", u).group(1))
        return 200, {"next": str(since + step), "more": True, "changes": []}
    return fetch


c = Conn()
word = tsin.step(c, "T", "l", dict(SHARE, cursor="1"), endless(0))
ok("'more' without going on: failed at the first page", word == "failed" and calls[0] == 1,
   (word, calls))
calls[0] = 0
c = Conn()
word = tsin.step(c, "T", "l", dict(SHARE, cursor="1"), endless(1))
kept = said(c, "UPDATE share_in SET cursor")
ok("'more' for ever: PAGES_MAX pages, the cursor kept for the next read",
   calls[0] == tsin.PAGES_MAX and kept and kept[-1][0] == str(1 + tsin.PAGES_MAX), (word, calls, kept))

hooks.READ_TOTAL_S = 0.3
hooks.get_json = lambda m, u, k, b=None, ca=None, total=0, budget=None: (
    time.sleep(0.1), (200, {"next": str(int(u.split("since=")[1].split("&")[0]) + 1),
                            "more": True, "changes": []}))[1]
c = Conn({"FROM share_in": [dict(SHARE, cursor="1"), dict(SHARE, id=2, cursor="1")]})
t0 = time.time()
done = hooks.run_incoming(c, "a", {"tenants": {"a": {"id": "a", "label": "a"}}}, False)
notes = said(c, "UPDATE share_in SET last_error")
ok("one read of one share has a time for all its calls, the next its own",
   done == [(1, "failed"), (2, "failed")] and time.time() - t0 < 2
   and len(notes) == 2 and "for one read" in notes[0][0], (done, notes))
hooks.get_json = real[2]
tsin.due(c)
due = [q for q, _ in c.log if "FROM share_in" in q][-1]
ok("a ring does not shorten the wait after a failure",
   "rung_at IS NOT NULL AND last_error IS NULL" in due, due)

# --- 3, 4, 5: the door
print("--- a share only reads")
ROOT = "11111111-1111-1111-1111-111111111111"
RECORDS = {"partner": {"tenant": "T", "reads": ["t.p.K"], "share": {"root": ROOT,
                                                                    "relations": ["hasPart"]}},
           "limited": {"tenant": "T", "reads": ["t.p.K"], "share": {
               "root": ROOT, "relations": ["hasPart"], "groups": ["t.stock"]}},
           "erp": {"tenant": "T", "reads": ["t.p.K"], "writes": ["t.p.K"]}}
real_load = twin._load_json
twin._load_json = lambda path, d: {"clients": RECORDS} if path == twin.CLIENTS_FILE else {}
twin.get_conn = lambda t: Conn()
twin._bindings = lambda conn, name: []
twin.cu.over_limit = lambda *a, **k: 0
twin.cu.count = lambda *a, **k: None
twin.tsi.add = lambda *a: {"name": "rein"}
twin.tsy.add_hook = lambda *a: {"id": 1, "secret": "s"}
twin.tsi.find = lambda conn, principal, name: {"id": 1, "events": {"types": []}, "mapping": None}
twin.tsi.check_signature = lambda *a: False
web = twin.app.test_client()


def call(method, path, who="partner", **k):
    r = web.open(path, method=method, headers={"X-OAAP-User": f"client:{who}",
                                               "X-OAAP-Roles": "user"}, **k)
    return r.status_code, r.get_data(as_text=True)


OBJ = f"/twin/v1/objects/urn:oaap:obj:{ROOT}"
writes = [("POST", "/twin/v1/receivers"), ("PUT", "/twin/v1/receivers/rein"),
          ("DELETE", "/twin/v1/receivers/rein"), ("POST", "/twin/v1/types"),
          ("POST", "/twin/v1/batch"), ("PUT", "/twin/v1/objects/by-key/x"),
          ("PUT", OBJ + "/groups/a.b"), ("POST", OBJ + "/groups/a.b/periods"),
          ("POST", OBJ + "/retire"), ("POST", OBJ + "/status")]
known = {(m, re.sub(r"<[^>]*>", "*", str(r))) for r in twin.app.url_map.iter_rules()
         for m in r.methods & {"POST", "PUT", "DELETE", "PATCH"} if str(r).startswith("/twin/v1/")}
named = {(m, p.replace(f"urn:oaap:obj:{ROOT}", "*").replace("a.b", "*").replace("/rein", "/*")
          .replace("by-key/x", "by-key/*")) for m, p in writes}
rest = {p for m, p in known - named}
ok("every other write of the door is one of the known few",
   rest <= {"/twin/v1/mcp", "/twin/v1/webhooks", "/twin/v1/webhooks/*",
            "/twin/v1/webhooks/*/resume", "/twin/v1/inbound/share/*/*", "/twin/v1/inbound/*/*",
            "/twin/v1/shares", "/twin/v1/shares/*/end"}, rest)
for m, p in writes:
    st, text = call(m, p, json={})
    ok(f"{m} {p[:45]}: 403", st == 403 and "share reads only" in text, (st, text))
st, text = call("POST", "/twin/v1/webhooks", json={"url": "https://p.example/"})
ok("its webhook, the partner's bell, stays", st == 201, (st, text))
st, text = call("POST", "/twin/v1/receivers", who="erp", json={})
ok("a client that is no share still adds a receiver", st == 201, (st, text))
st, _ = call("POST", "/twin/v1/inbound/partner/rein", json={})
st2, _ = call("POST", "/twin/v1/inbound/erp/rein", json={})
ok("a share's receiver from before takes nothing, another client's is asked", (st, st2) == (404, 401),
   (st, st2))
for who in ("partner", "erp"):
    ok(f"{who}: the lists stay readable", call("GET", "/twin/v1/webhooks", who=who)[0] == 200
       and call("GET", "/twin/v1/receivers", who=who)[0] == 200)

print("--- a call has a largest size")
big = b'{"url":"x","pad":"' + b"A" * (30 * 1024 * 1024) + b'"}'
tracemalloc.start()
for path in ("/twin/v1/webhooks", "/twin/v1/mcp", "/twin/v1/batch", "/twin/objects"):
    for chunked in (False, True):
        k = ({"input_stream": io.BytesIO(big), "environ_overrides": {"wsgi.input_terminated": True}}
             if chunked else {"data": big})
        tracemalloc.reset_peak()
        base = tracemalloc.get_traced_memory()[0]
        st, text = call("POST", path, who="erp", content_type="application/json", **k)
        peak = (tracemalloc.get_traced_memory()[1] - base) / 1024 ** 2
        want = (403,) if path == "/twin/objects" else (413,)   # refused before the body is read
        ok(f"{path}{' without a length' if chunked else ''}: {want[0]}, little memory",
           st in want and peak < 30, (st, text, peak))
tracemalloc.stop()
two = json.dumps({"pad": "A" * 2 * 1024 * 1024}).encode()
for chunked in (False, True):
    k = ({"input_stream": io.BytesIO(two), "environ_overrides": {"wsgi.input_terminated": True}}
         if chunked else {"data": two})
    st, _ = call("POST", "/twin/v1/mcp", content_type="application/json", **k)
    ok(f"the MCP door stays at 1 MB{' without a length' if chunked else ''}", st == 413, st)
caddy = open(os.path.join(PLATFORM, "Caddyfile"), encoding="utf-8").read()
block = caddy[caddy.index("\thandle /twin/* {"):]
src = open(os.path.join(PLATFORM, "appctl.py"), encoding="utf-8").read()
size = re.search(r'^TWIN_BODY_MAX = "(\d+)MB"', src, re.M).group(1)
ok("the gateway says the same, base file and generated sites",
   f"max_size {size}MB" in block[:block.index("reverse_proxy")]
   and int(size) * 1024 ** 2 == twin.app.config["MAX_CONTENT_LENGTH"]
   and 'f"\\t\\t\\tmax_size {TWIN_BODY_MAX}"' in src)
ok("an update writes the sites again that lack it", 'f"max_size {TWIN_BODY_MAX}" not in have' in src)

print("--- time series of a share limited to groups")
twin._object_type = lambda conn, raw: (ROOT, "t.p.K")
twin._share_hides = lambda conn, name, oid: False


class Drv:
    conn = Conn()

    def get_series(self, sid):
        return {"id": sid, "object": ROOT}

    def list(self, oid):
        return [{"id": 7}]

    def latest(self, sid):
        return [1, 2]


twin.get_ts = lambda t: Drv()
twin._ts_public = lambda s: s
twin._aliases_of = lambda conn, oid: []
twin._v1_types = lambda conn, tenant_id, name: [{"key": "t.p.K", "kind": "object_types"}]
twin.tsy.client_bindings = lambda *a, **k: [{"type_key": "t.p.K", "direction": "consumes",
                                             "role": "reader"}]
twin._bindings = lambda conn, name: twin.tsy.client_bindings()
for who, n, latest in (("limited", 0, 404), ("partner", 1, 200), ("erp", 1, 200)):
    st, text = call("GET", f"/twin/v1/series?object=urn:oaap:obj:{ROOT}", who=who)
    doc = json.loads(text)
    ok(f"{who}: {n} series" + (", with the reason" if not n else ""),
       st == 200 and len(doc.get("series", "xx")) == n and bool(doc.get("note")) == (n == 0), (st, text))
    st, text = call("GET", "/twin/v1/series/7/latest", who=who)
    ok(f"{who}: the values of one: {latest}", st == latest, (st, text))
st, text = call("GET", "/twin/v1/series/7/range?from=1&to=2", who="limited")
ok("limited: the range of one: 404", st == 404, (st, text))

print(f"\n{'ALL PASS' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)

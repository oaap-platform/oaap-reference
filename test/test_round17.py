"""Round 17 (CS 1354): a pattern somebody else wrote never holds the twin; one
app never holds the event push of the others, neither by a NUL in its answer nor
by an answer that trickles; a sign-in sent by another site is not carried out.

Runs without PostgreSQL and Docker (the sign-in part needs flask):

    python3 test/test_round17.py
"""
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
PLATFORM = os.path.join(HERE, "..", "platform")
sys.path[:0] = [os.path.join(PLATFORM, "services", "identity"), PLATFORM]
sys.path.append(os.path.join(PLATFORM, "services", "twin"))
pg, extras, errors = (types.ModuleType(n) for n in ("psycopg2", "psycopg2.extras", "psycopg2.errors"))
pg.Error, pg.extras, pg.errors = type("PgError", (Exception,), {}), extras, errors
errors.UndefinedTable = type("UndefinedTable", (pg.Error,), {})
sys.modules.update({"psycopg2": pg, "psycopg2.extras": extras, "psycopg2.errors": errors})

import bus_model as bm              # noqa: E402
import bus_push as bp               # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail != "":
        print(f"      {str(detail)[:400]}")


def timed(fn):
    t = time.monotonic()
    r = fn()
    return r, time.monotonic() - t


print("=== 1. Muster im Schema ===")


def sch(p):
    return {"type": "object", "properties": {"x": {"type": "string", "pattern": p},
                                             "y": {"type": "array", "items": {"type": "string", "pattern": p}}}}


LIMIT = bm.PATTERN_S + 3
for p, v in (("(a+)+$", "a" * 40 + "!"), ("^(a|a)*$", "a" * 40 + "!"), ("a?" * 40 + "a" * 40, "a" * 39),
             ("a*a*a*a*b", "a" * 20000), ("a+$", "a" * 60000 + "!")):
    r, s = timed(lambda: bm.validate({"x": v}, sch(p)))
    ok(f"{p[:16]} auf {len(v)} Zeichen endet nach der Frist", r and r[0] == "data.x" and s < LIMIT, (r, s))
ok("kurze einfache Muster ohne eigenen Prozess", bm._plain_pattern("^[A-Z]{2}-[0-9]+$", "AB-1")
   and not bm._plain_pattern("^[a-z]+(-[a-z]+)*$", "a-b") and not bm._plain_pattern("a{1,}b{2,}", "ab")
   and not bm._plain_pattern("a+", "a" * 129))
for p, good, bad in (("^[A-Z]{2}-[0-9]+$", "AB-12", "ab-12"), ("^[a-z]+(-[a-z]+)*$", "eins-zwei-drei", "eins--zwei"),
                     (r"^\d{4}-\d\d$", "2026-12", "26-12"), ("^(Tür|§)$", "Tür", "Tor")):
    ok(f"{p}: passt / passt nicht wie bisher", bm.validate({"x": good, "y": [good, good]}, sch(p)) is None
       and bm.validate({"x": bad}, sch(p)) == ("data.x", f"does not match {p}")
       and bm.validate({"y": [good, bad]}, sch(p)) == ("data.y[1]", f"does not match {p}"),
       (bm.validate({"x": good}, sch(p)), bm.validate({"y": [good, bad]}, sch(p))))
r, s = timed(lambda: bm.validate({"y": ["a-b"] * 3000}, sch("^[a-z]+(-[a-z]+)*$")))
ok("3000 Werte in einem Prozess", r is None and s < LIMIT, (r, s))
EV = {"specversion": "1.0", "source": "s", "type": "ext.a.b.c.v1", "data": {"x": "a" * 40 + "!"}}
later = []
for i in range(50):
    bm.map_cloudevent(dict(EV, id=str(i)), [{"type": "ext.a.b.c.v1", "schema": sch("(a+)+$")}], later)
r, s = timed(lambda: bm.patterns_error(later))
ok("50 Ereignisse einer Lieferung teilen sich eine Frist", len(later) == 50 and r and s < LIMIT, (len(later), r, s))
ok("Muster, das Python nicht übersetzt, wird beim Anlegen abgelehnt",
   "pattern" in bm.schema_error(sch("a{99999999999}")) and "pattern" in bm.schema_error(sch("(")))
src = open(os.path.join(PLATFORM, "services", "twin", "app.py"), encoding="utf-8").read()
ok("die Tür prüft die Muster der ganzen Lieferung zusammen", "bm.patterns_error(later)" in src
   and re.search(r"map_cloudevent\(ev, .*, later\)", src))

print("=== 2./3. Zustellung ===")


def server(chunks, pause):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(5)

    def run():
        c, _ = s.accept()
        try:
            c.recv(65536)
            for x in chunks:
                c.sendall(x)
                time.sleep(pause)
            time.sleep(.3)      # the client reads first; closing at once would reset it
        except OSError:
            pass
        c.close()
    threading.Thread(target=run, daemon=True).start()
    return "127.0.0.1:%d" % s.getsockname()[1]


bm.PUSH_TOTAL_S = 2
HEAD = b"HTTP/1.1 200 OK\r\nContent-Length: 300\r\n\r\n"
r, s = timed(lambda: bp.post("x", b"{}", {}, server([HEAD] + [b"x"] * 40, .4)))
ok("tropfende Antwort endet nach der Gesamtfrist", r[0] == 0 and "within 2 s" in r[1] and s < 4, (r, s))
r, s = timed(lambda: bp.post("x", b"{}", {}, server([bytes([c]) for c in HEAD], .4)))
ok("tropfender Kopf auch", r[0] == 0 and s < 4, (r, s))
r = bp.post("x", b"{}", {}, server([b"HTTP/1.1 500 X\r\nContent-Length: 6\r\n\r\nka\x00put"], 0))
ok("Nullzeichen der Antwort kommt nicht in die Datenbank", r == (500, "kaput"), r)
r = bp.post("x", b"{}", {}, server([b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"], 0))
ok("gewöhnliche Antwort wie bisher", r == (200, "ok"), r)
r = bp.post("x", b"{}", {}, "127.0.0.1:1")
ok("nicht erreichbar bleibt ein Satz", r[0] == 0 and r[1], r)


class Conn:
    closed = 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return self


asked = []


def fake(cur, tid, name, e, secret):
    asked.append(name)
    if name == "a":
        raise ValueError("A string literal cannot contain NUL")
    if name == "b":
        raise pg.Error("kaputt")
    return "delivered 1"


real, bp.push_instance = bp.push_instance, fake
held, items = {}, [("a", {}), ("b", {}), ("c", {})]
bp.push_tenant(Conn(), "t", items, dict.fromkeys("abc", "s"), {}, held)
ok("ein Fehler bei einer App hält die übrigen nicht an", asked == ["a", "b", "c"], asked)
asked.clear()
bp.push_tenant(Conn(), "t", items, dict.fromkeys("abc", "s"), {}, held)
ok("die gescheiterten warten, die andere läuft weiter", asked == ["c"], asked)
errors_ = []
bp.push_instance = lambda *a: (_ for _ in ()).throw(errors.UndefinedTable("x"))
try:
    bp.push_tenant(Conn(), "t", items, dict.fromkeys("abc", "s"), {}, {})
except errors.UndefinedTable as e:
    errors_.append(e)
ok("fehlende Tabellen meldet weiter der Mandant", len(errors_) == 1)
bp.push_instance = real


class Cur:
    def __init__(self):
        self.n, self.r = 0, []

    def execute(self, sql, args=()):
        if "FROM bus_deliveries" in sql:
            self.r = [{"stopped_at": None, "next_at": None, "last_seq": 0, "failures": 0}]
        elif "FROM bus_grants" in sql:
            self.r = [{"type": "app.x.y.z.v1", "subject_prefix": None, "granted_at": "2026-01-01"}]
        elif "FROM bus_events" in sql:
            self.r = [dict(seq=i, id=str(i), type="app.x.y.z.v1", source_instance="s", source_app="x", subject="s",
                           time=__import__("datetime").datetime.now(__import__("datetime").timezone.utc), data={},
                           semantic=None, oaapto=None, ext=None) for i in range(1, 11)]
        elif "SET last_seq" in sql:
            self.n = args[0]

    def fetchone(self):
        return self.r[0]

    def fetchall(self):
        return self.r


bm.PUSH_INSTANCE_S = .3
cur = Cur()
what = bp.push_instance(cur, "t", "i", {"subscribes": [{"type": "app.x.y.z.v1"}]}, "s",
                        send=lambda *a: (time.sleep(.2), (200, ""))[1])
ok("eine langsame App gibt nach ihrer Zeit ab, der Stand bleibt richtig", what == "delivered 2" and cur.n == 2, (what, cur.n))
docker = open(os.path.join(PLATFORM, "services", "twin", "Dockerfile"), encoding="utf-8").read()
ok("linetime.py ist im Abbild", "linetime.py" in docker)

print("=== 4. Anmeldung von einer fremden Seite ===")
try:
    import flask                    # noqa: F401
    from werkzeug.security import generate_password_hash
except ImportError:
    print("SKIP  flask/werkzeug fehlen.")
    sys.exit(1 if fails else 2)
os.environ.update(SESSION_SECRET="s", SETUP_TOKEN="t", INTERNAL_API_KEY="k",
                  OAAP_IDENTITY_DATA_DIR=tempfile.mkdtemp(prefix="oaap-r17-"))
import app as m                     # noqa: E402

base = {"active": True, "roles": ["user"], "tenant": "t-a"}
with open(m.USERS_FILE, "w", encoding="utf-8") as f:
    json.dump([dict(base, id="1", username="anna", kind="human", password_hash=generate_password_hash("richtig")),
               dict(base, id="2", username="tafel", kind="machine", password_hash="")], f)
_rec, secret = m.issue_key(m.load_users(), "tafel", ["user"], "", "Tafel", 365, "anna", terminal=True)
HOST = "node.example"
n = [0]


def send(path, headers, host=HOST):
    n[0] += 1
    c = m.app.test_client()
    data = {"username": "anna", "password": "richtig"} if path == "/auth/login" else {"key": secret}
    r = c.post(path, data=data, headers={"X-Forwarded-Host": host, "X-Forwarded-Proto": "https",
                                         "X-Forwarded-For": f"203.0.113.{n[0]}", **headers})
    return r.status_code, "Set-Cookie" in r.headers


for path, good in (("/auth/login", 303), ("/auth/terminal", 200)):
    for label, h in (("fremde Seite", {"Sec-Fetch-Site": "cross-site", "Origin": "https://boese.example"}),
                     ("Nachbar unter dem Knotennamen", {"Sec-Fetch-Site": "same-site", "Origin": "https://app.node.example"}),
                     ("nur Origin", {"Origin": "https://boese.example"}), ("Origin null", {"Origin": "null"}),
                     ("Origin unlesbar", {"Origin": "http://[x"})):
        r = send(path, h)
        ok(f"{path}: {label} -> 403, keine Sitzung", r == (403, False), r)
    for label, h, host in (("eigene Seite", {"Sec-Fetch-Site": "same-origin", "Origin": "https://" + HOST}, HOST),
                           ("ohne Kopfzeilen", {}, HOST), ("http im Hausnetz", {"Origin": "http://10.0.0.5"}, "10.0.0.5"),
                           ("anderer Port", {"Origin": "http://10.0.0.5:8080"}, "10.0.0.5:80"),
                           ("IPv6", {"Origin": "http://[fd00::1]"}, "[fd00::1]")):
        r = send(path, h, host)
        ok(f"{path}: {label} -> angemeldet", r == (good, True), r)

print(f"\n{fails} Fehler" if fails else "\nalles grün")
sys.exit(1 if fails else 0)

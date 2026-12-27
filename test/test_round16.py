"""Round 16 (CS 1352): what another node answers never becomes code in the
phone's app; a time series neither holds nor stops the service; an app that is
called like Nginx Proxy Manager is not taken for it, and NPM's own data is read
as what it is -- foreign.

Runs without PostgreSQL (the database's part: test_timeseries.py) and Docker:

    python3 test/test_round16.py
"""
import base64
import hashlib
import json
import os
import random
import re
import sqlite3
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
PLATFORM = os.path.join(HERE, "..", "platform")
sys.path[:0] = [os.path.join(PLATFORM, "services", "twin"), os.path.join(PLATFORM, "services", "portal"),
                os.path.join(PLATFORM, "services"), PLATFORM]
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-r16-")
pg, extras, errors = (types.ModuleType(n) for n in ("psycopg2", "psycopg2.extras", "psycopg2.errors"))
pg.Error, pg.extras, pg.errors = type("PgError", (Exception,), {}), extras, errors
sys.modules.update({"psycopg2": pg, "psycopg2.extras": extras, "psycopg2.errors": errors})

import appctl as a                  # noqa: E402
import mobile_view as mv            # noqa: E402
import qr                           # noqa: E402
import stacks as s                  # noqa: E402
import timeseries as ts             # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(("OK    " if cond else "FEHLER") + f" {label}" + (f"  -- {detail}" if not cond else ""))


def refused(fn, *args, **kw):
    try:
        fn(*args, **kw)
    except ts.TimeseriesError as e:
        return str(e)
    return ""


print("=== A. Die Handy-App ===")
page = mv.page("Lage <b>", "Lage", "knoten", "x")
ok("keine Antwort wird HTML", not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", page))
ok("der QR-Code ist ein Bild", "qrImage(made.qr)" in page and "data:image/svg+xml" in page)
ok("... und unser SVG trägt seinen Namensraum (sonst zeigt <img> nichts)",
   'xmlns="http://www.w3.org/2000/svg"' in qr.svg(qr.encode("https://a.example")))
ok("die Chat-Adresse geht durch die Prüfung", "webAddress((who||{}).chat)" in page)
script = page.split("<script>", 1)[1].split("</script>", 1)[0]
want = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
ok("die Richtlinie erlaubt genau das ausgelieferte Skript", f"'sha256-{want}'" in mv.policy()
   and "unsafe" not in mv.policy() and page.count("<script") == 1)
ok("die Seite hat keine Handler in Attributen", not re.search(r"<[a-z]+[^<>]*\son[a-z]+=", page.split("<script>")[0]))
with open(os.path.join(PLATFORM, "services", "portal", "app.py"), encoding="utf-8") as f:
    portal = f.read()
ok("das Portal setzt sie", '["Content-Security-Policy"] = mv.policy()' in portal)

print("=== B. Zeitreihen ===")
for bad in (1e200, -1.1e100, 10 ** 400, float("inf"), float("nan")):
    ok(f"Wert {str(bad)[:8]} abgelehnt", refused(ts.check_number, bad))
ok("1e100 geht", ts.check_number(1e100) == 1e100 and ts.check_number(-3) == -3.0)
for bad in (float("nan"), 1e300, -1e300, 10 ** 400, "9999-12-31T23:59:59Z"):
    ok(f"Zeit {str(bad)[:12]} abgelehnt", "not a time" in refused(ts.parse_time, bad))
ok("übliche Zeiten gehen", ts.parse_time("2026-12-27T00:00:00Z") == 1798329600.0 and ts.parse_time(0) == 0.0)


class Conn:
    def rollback(self):
        pass

    commit = rollback


def driver(iv):
    d = ts.PostgresDriver.__new__(ts.PostgresDriver)
    d.conn = Conn()
    d.intervals = lambda *_a: ({"id": 1}, iv)
    return d


def before(iv, frm, to, step):
    """The buckets as they were computed until 0.1.568: every state per bucket."""
    out, b = [], ts._floor(frm, step)
    while b < to:
        e, held, changes, at_end = b + step, {}, 0, None
        for i in iv:
            overlap = min(i["to"], e) - max(i["from"], b)
            if overlap > 0:
                held[i["value"]] = held.get(i["value"], 0) + overlap
            changes += b <= i["start"] < e
            if i["from"] < e and (i["to"] >= e or i["open"]):
                at_end = i["value"]
        out.append({"t": ts.iso(b), "at_end": at_end, "changes": changes,
                    "longest": max(held, key=held.get) if held else None})
        b = e
    return out


rnd, same = random.Random(16), 0
for _ in range(400):
    frm, step = 1.8e9 + rnd.randrange(5000), rnd.choice((60, 300, 777))
    to = frm + rnd.randrange(1, 40) * step + rnd.randrange(step)
    t, iv = frm - rnd.randrange(900), []
    for _n in range(rnd.randrange(30)):
        end = t + rnd.choice((0, 1, 60, 300, 1000))
        iv.append((t, end))
        t = end + rnd.choice((0, 0, 0, 1, 500))
        t += t == iv[-1][0]                    # one state per start (primary key)
    opens = rnd.random() < .5
    iv = [{"from": max(f, frm), "to": min(e, to), "start": f, "value": rnd.choice("abc"),
           "open": opens and k == len(iv) - 1}
          for k, (f, e) in enumerate(iv) if e >= frm and f < to]
    same += driver(iv)._range_text({"id": 1}, frm, to, step, to)["buckets"] == before(iv, frm, to, step)
ok("400 zufällige Reihen: dieselbe Antwort wie bisher", same == 400, same)
n, now = ts.MAX_STATES, 1.8e9
iv = [{"from": now - n + i, "to": now - n + i + 1, "value": "ab"[i % 2], "start": now - n + i,
       "open": False} for i in range(n)]
t0 = time.time()
r = driver(iv)._range_text({"id": 1}, now - 2000 * 300, now, 300, now)
took = time.time() - t0
ok(f"{n} Zustände in 2000 Schritten unter 3 s ({took:.2f} s; vorher über 40 s)", took < 3
   and sum(b["changes"] for b in r["buckets"]) == n)
calls = []
d = driver([])
d.ensure_partitions = lambda now: None
d.expire = lambda now: calls.append("expire") or {"partitions_dropped": [], "text_states_expired": 0}


def boom(now):
    raise ValueError("overflow")


d.roll_up = boom
try:
    d.job(1.0)
    said = ""
except ValueError as e:
    said = str(e)
ok("scheitert das Verdichten, wird trotzdem gelöscht -- und es wird gesagt",
   calls == ["expire"] and said == "overflow")

print("=== C. Nginx Proxy Manager ===")


def cont(name, image, src, **labels):
    return {"Name": "/" + name, "Config": {"Image": image, "Labels": labels}, "State": {},
            "NetworkSettings": {"Networks": {}}, "HostConfig": {},
            "Mounts": [{"Type": "bind", "Destination": "/data", "Source": src}]}


a._own_container_names = lambda: {"oaap-app-alt-nginx-proxy-manager"}
if os.name == "nt":                            # a Windows path is no host path for Docker
    a._npm_dir = lambda c: c["Mounts"][0]["Source"]
data = tempfile.mkdtemp(prefix="oaap-r16-npm-")
APP = cont("oaap-app-nginx-proxy-manager-x", "oaap-inst/nginx-proxy-manager-x:1.0", data,
           **{"oaap.instance": "x"})
OLD = cont("oaap-app-alt-nginx-proxy-manager", "oaap-app/nginx-proxy-manager:1", data)
NPM = cont("npm-app-1", "jc21/nginx-proxy-manager:2", data, **{s.PROJECT_LABEL: "npm"})
ok("eine App von OAAP ist nie NPM", s.npm_containers([APP, OLD, NPM], {OLD["Name"][1:]}) == [NPM]
   and a.npm_read([APP, OLD])["containers"] == [])
db = os.path.join(data, "database.sqlite")


def make(sql, *rows):
    if os.path.exists(db):
        os.remove(db)
    con = sqlite3.connect(db)
    con.execute(sql)
    for row in rows:
        con.execute("INSERT INTO proxy_host VALUES (?,?,?,?)", row)
    con.commit()
    con.close()


TABLE = "CREATE TABLE proxy_host (id, domain_names, forward_host, forward_port)"
make(TABLE, (1, '["wiki.example.org"]', "gast-web-1", 80), ("x", '["a.example.org"]', "h", 1),
     (3, "[" * 100000, "h", 1), (4, '["b.example.org"]', "h", float("inf")))
r = a.npm_read([NPM])
ok("die Datenbank wird gelesen; eine kaputte Zeile kostet nur sich selbst",
   r["source"] == "sqlite" and [h["id"] for h in r["hosts"]] == [1], r)
for what, sql in (("Sicht", "CREATE VIEW proxy_host AS WITH RECURSIVE c(id) AS (SELECT 1 UNION ALL "
                            "SELECT id+1 FROM c) SELECT max(id) AS id FROM c"),):
    make(sql)
    t0 = time.time()
    r = a.npm_read([NPM])
    ok(f"eine {what} statt der Tabelle wird nicht gerechnet", time.time() - t0 < 2 and r.get("error"), r)
with open(db, "wb") as f:
    f.truncate(a.NPM_DB_MAX + 1)
r = a.npm_read([NPM])
ok("eine zu große Datenbank wird nicht kopiert", "nicht lesbar" in r.get("error", ""), r)
os.remove(db)
conf = os.path.join(data, "nginx", "proxy_host")
os.makedirs(conf)
TEXT = 'server {\n set $forward_scheme http;\n set $server "gast-web-1";\n set $port 80;\n server_name w.example.org;\n}\n'
with open(os.path.join(conf, "7.conf"), "w", encoding="utf-8") as f:
    f.write(TEXT)
with open(os.path.join(conf, "8.conf"), "wb") as f:
    f.truncate(a.NPM_CONF_MAX + 1)
r = a.npm_read([NPM])
ok("die nginx-Dateien werden gelesen, eine zu große nicht",
   r["source"] == "conf" and [h["id"] for h in r["hosts"]] == [7], r)
if hasattr(os, "mkfifo"):
    import signal

    def late(*_a):
        raise KeyboardInterrupt("hängt")

    outside = tempfile.mkdtemp(prefix="oaap-r16-aussen-")
    with open(os.path.join(outside, "9.conf"), "w", encoding="utf-8") as f:
        f.write(TEXT)
    os.mkfifo(os.path.join(conf, "1.conf"))
    os.symlink(os.path.join(outside, "9.conf"), os.path.join(conf, "9.conf"))
    os.mkfifo(db)
    signal.signal(signal.SIGALRM, late)
    signal.alarm(10)
    r = a.npm_read([NPM])
    signal.alarm(0)
    ok("eine Pipe hält den Leser nicht an, ein Verweis nach draußen wird nicht verfolgt",
       [h["id"] for h in r["hosts"]] == [7], r)
    os.rename(conf, conf + "-alt")
    os.symlink(outside, conf)
    ok("auch nicht als Verzeichnis", a.npm_read([NPM])["hosts"] == [])
else:
    print("--    Pipe und Verweis: nur unter Linux")

EVIL = "wiki.example.org;id>/tmp/x"
rows = [{"id": 1, "domain_names": json.dumps(["wiki.example.org", EVIL, "a.b\x1b[2J", "*.x.example.org"]),
         "forward_host": "$(id)", "forward_port": 80, "enabled": 1}]
hosts = s.npm_hosts_from_rows(rows)
ok("Namen ohne Steuer- und Shell-Zeichen", not re.search(r"[;>$()\x1b\s]", json.dumps(
   [hosts[0]["domains"], hosts[0]["host"]]).replace(", ", "")), hosts)
tgt = {1: {"kind": "stack", "project": "gast", "service": "web;id", "container": "c", "port": 80, "via": "x"}}
p = s.npm_proposals(hosts, tgt, {"gast": {"exposures": []}})[0]
ok("der Vorschlag trägt nur volle Namen, jedes Wort geschützt", p["command"] ==
   "sudo oaap stacks expose gast --name wiki --service 'web;id' --port 80 --address wiki.example.org", p["command"])
ok("... und sagt, was fehlt", any("*.x.example.org" in x for x in p["notes"]))
hosts[0]["domains"] = ["*.x.example.org"]
ok("ohne einen vollen Namen kein Befehl", s.npm_proposals(hosts, tgt, {"gast": {"exposures": []}})[0]["command"] == "")
tgt[1]["project"] = "g;id"
ok("auch das Übernehmen ist geschützt", "'g;id'" in s.npm_proposals(hosts, tgt, {})[0]["command"])
with open(os.path.join(PLATFORM, "migrate.sh"), encoding="utf-8") as f:
    unit = f.read().split("oaap-instance-watch.service <<EOF", 1)[1].split("\nEOF", 1)[0]
ok("der Minutendienst hat ein Zeitlimit", "TimeoutStartSec=15min" in unit)

print(f"\n{'ALLES OK' if not fails else str(fails) + ' FEHLER'}")
sys.exit(1 if fails else 0)

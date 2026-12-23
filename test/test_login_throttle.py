#!/usr/bin/env python3
"""Die Anmeldebremse hält auch gegen gleichzeitige Versuche (CS 1293).

Bis 0.1.544 wurde ein Fehlversuch erst nach der Prüfung gezählt, ohne
Schloss: 16 Fäden brachten 19-21 Passwörter durch, wo 5 die Grenze ist.

    Höchstens fünf Passwörter werden geprüft, gleich wie viele auf einmal
    kommen. Die richtige Anmeldung räumt die Bremse wieder ab.

Aufruf: python3 test/test_login_throttle.py
"""
import json
import os
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "platform"))
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services", "identity"))
fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:400]}")


try:
    from werkzeug.security import generate_password_hash
    import flask  # noqa: F401
except ImportError:
    print("SKIP  flask/werkzeug fehlen.")
    sys.exit(2)

DATA = tempfile.mkdtemp(prefix="oaap-throttle-test-")
os.environ.update(SESSION_SECRET="test-session-secret", SETUP_TOKEN="test-setup-token",
                  INTERNAL_API_KEY="test-internal-key", OAAP_IDENTITY_DATA_DIR=DATA)
import app as m  # noqa: E402

with open(m.USERS_FILE, "w", encoding="utf-8") as f:
    json.dump([{"id": "1", "username": "anna", "active": True, "kind": "human", "roles": ["user"],
                "password_hash": generate_password_hash("richtig")}], f)


def login(pw, ip="203.0.113.7"):
    return m.app.test_client().post("/auth/login", data={"username": "anna", "password": pw},
                                    headers={"X-Forwarded-For": ip}).status_code


def burst(n, fn):
    out, gate = [], threading.Barrier(n)

    def one():
        gate.wait()
        out.append(fn())
    ts = [threading.Thread(target=one) for _ in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return out


ok("nacheinander: fünf geprüft, dann 429", [login("falsch", "203.0.113.1") for _ in range(7)] == [401] * 5 + [429] * 2)
got = burst(32, lambda: login("falsch"))
ok("32 zugleich: genau fünf geprüft", got.count(401) == 5 and got.count(429) == 27, got)
ok("gebremst auch mit dem richtigen Passwort", login("richtig") == 429)
ok("eine andere Adresse kommt hinein", login("richtig", "203.0.113.8") == 303)

# Nach Ablauf der Minute: ein Versuch, nicht einer je Faden
key = "203.0.113.7|anna"
table = json.load(open(m.THROTTLE_FILE))
table[key] = [t - m._LOCK_SECONDS - 1 for t in table[key]]
json.dump(table, open(m.THROTTLE_FILE, "w"))
got = burst(16, lambda: login("falsch"))
ok("nach der Minute 16 zugleich: einer geprüft", got.count(401) == 1, got)

for _ in range(4):
    login("falsch", "203.0.113.9")
ok("fünfter Versuch richtig: hinein, Bremse leer", login("richtig", "203.0.113.9") == 303
   and "203.0.113.9|anna" not in json.load(open(m.THROTTLE_FILE)))

# Dieselbe Bremse beim aktuellen Passwort (CS 1299): wer eine offene Sitzung hat, rät es nicht
with open(m.USERS_FILE, encoding="utf-8") as f:
    people = json.load(f)
people.append(dict(people[0], id="2", username="bert"))
with open(m.USERS_FILE, "w", encoding="utf-8") as f:
    json.dump(people, f)


def session(name):
    c = m.app.test_client()
    assert c.post("/auth/login", data={"username": name, "password": "richtig"},
                  headers={"X-Forwarded-For": "203.0.113.20"}).status_code == 303
    return c


def change(c, current, ip="203.0.113.21", new="neues-pw-1"):
    return c.post("/auth/password", data={"current": current, "new": new},
                  headers={"X-Forwarded-For": ip}).status_code


a, b = session("anna"), session("bert")
got = [change(a, "falsch", f"203.0.113.{100 + i}") for i in range(12)]
ok("Passwort ändern: fünf geprüft, dann 429, auch von wechselnden Adressen", got == [403] * 5 + [429] * 7, got)
ok("gebremst auch mit dem richtigen", change(a, "richtig") == 429)
ok("die Anmeldung und andere Benutzer bleiben frei", login("richtig", "203.0.113.22") == 303
   and change(b, "richtig", new="kurz") == 400)
got = [change(b, "richtig", new="kurz") for _ in range(8)]
ok("zu kurzes neues Passwort zählt nicht als Raten", got == [400] * 8, got)
table = json.load(open(m.THROTTLE_FILE))
table["password|anna"] = [t - m._LOCK_SECONDS - 1 for t in table["password|anna"]]
json.dump(table, open(m.THROTTLE_FILE, "w"))
ok("nach der Minute geht es, und die Bremse ist leer", change(a, "richtig") == 200
   and "password|anna" not in json.load(open(m.THROTTLE_FILE)))
ok("ohne Sitzung: zur Anmeldung, nichts gezählt", change(m.app.test_client(), "x") in (302, 303)
   and "password|" not in json.load(open(m.THROTTLE_FILE)))

burst(20, lambda: m._login_failed("couple|203.0.113.7"))
ok("zwanzig Fehlversuche zugleich zählen als zwanzig",
   len(json.load(open(m.THROTTLE_FILE))["couple|203.0.113.7"]) == 20)

print("\nALLE PASS" if not fails else f"\n{fails} FAIL")
sys.exit(1 if fails else 0)

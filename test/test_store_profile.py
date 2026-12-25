#!/usr/bin/env python3
"""Profil 'store' schaltet alle seine Dienste (CS 1349, 0.1.566).

'oaap node add-profile store' startete nur Postgres und Zwilling; 'hooks' und
'bus' kamen erst mit dem nächsten Update. Beim Ausschalten blieben sie an.
Hier laufen beide Befehle mit nachgestelltem Compose, und die Liste muss zu
docker-compose.yml passen.

Braucht kein Docker. Aufruf: python3 test/test_store_profile.py
"""
import argparse
import contextlib
import io
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-store-")
sys.path.insert(0, os.path.join(HERE, "..", "platform"))
import appctl as a                                             # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail != "":
        print(f"      {str(detail)[:400]}")


with open(os.path.join(HERE, "..", "platform", "docker-compose.yml"), encoding="utf-8") as f:
    compose = f.read()
gated = {m.group(1) for m in re.finditer(r"(?ms)^  ([a-z-]+):\n(.*?)(?=^  [a-z-]+:\n|^[a-z]|\Z)", compose)
         if re.search(r'^    profiles: \[.*"store".*\]', m.group(2), re.M)}
ok("docker-compose.yml: vier Dienste mit dem Profil", len(gated) == 4, gated)

calls, held = [], []
a.load_profiles = lambda: list(held)
a.has_profile = lambda p: p in held
a.save_profiles = lambda p: held.__setitem__(slice(None), p)
a.store_schemas = lambda: []
a._store_running = lambda: True
a.store_close = lambda: None
a.store_open_doors = lambda: []
a._compose = lambda *x: calls.append(x)


def node(action):
    calls.clear()
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        a.cmd_node(argparse.Namespace(action=action, profile="store"))
    return out.getvalue()


out = node("add-profile")
ok("Einschalten startet genau diese Dienste", len(calls) == 1
   and calls[0][:4] == ("--profile", "store", "up", "-d") and set(calls[0][4:]) == gated, calls)
ok("die Meldung nennt sie", all(s in out for s in gated) and "closed" in out, out)
out = node("remove-profile")
ok("Ausschalten hält genau diese an", len(calls) == 1 and calls[0][0] == "stop"
   and set(calls[0][1:]) == gated, calls)


def broken(*x):
    raise OSError("kein Docker")


a._compose = broken
out = node("add-profile")
ok("Fehlschlag: Hinweis mit allen Diensten", "WARNING" in out and all(s in out for s in gated), out)

print(f"\n{'OK' if not fails else 'FEHLER'}: {fails} Fehler")
sys.exit(1 if fails else 0)

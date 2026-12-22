#!/usr/bin/env python3
"""Das Signal „gesichert bis“ (RFC-0076 §5, oaap.data.backup 2.10, Manifest 0.35).

Eine App, die danach fragt, bekommt nach jedem gelungenen Archiv den Beginn
des Laufs in ihre Ablage. Sie loescht daraufhin Mails auf einem fremden
Server -- also gilt ueberall: im Zweifel bleibt die alte Zeit stehen.

Aufruf: python3 test/test_backup_covered.py
"""
import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = tempfile.mkdtemp(prefix="oaap-backup-tenant-test-")
os.environ["OAAP_DATA_DIR"] = DATA
sys.path.insert(0, os.path.join(HERE, "..", "platform"))

import appctl as m                                            # noqa: E402

m.reload_gateway = lambda: None

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:500]}")


class _Empty:
    """Was `docker` in diesem Lauf antwortet: nichts laeuft."""
    stdout = ""
    stderr = ""
    returncode = 0


_real_run = m.run


def _no_docker(cmd, **kw):
    if cmd and cmd[0] == "docker":
        return _Empty()
    return _real_run(cmd, **kw)


m.run = _no_docker

# Eine Plattform, wie sie nach einer Installation aussieht.
os.makedirs(m.APP_DIR, exist_ok=True)
with open(os.path.join(m.APP_DIR, ".env"), "w", encoding="utf-8") as f:
    f.write("OAAP_VERSION=0.1.112\nOAAP_HTTP_PORT=80\n")
os.makedirs(os.path.join(DATA, "data", "identity"), exist_ok=True)

DEFAULT = m.ensure_default_tenant()
with contextlib.redirect_stdout(io.StringIO()):
    m.cmd_tenant(argparse.Namespace(
        action="create", name="cls", target=None, title="Kunde",
        account="", account_name="", grace_days=30, yes=True, count=50))
CLS, _t = m.tenant_by_label("cls")

reg = m.load_registry()
for label, tid, key in (("eigen", DEFAULT, "portal"), ("cls", CLS, "cls-viewer")):
    reg["instances"][key] = {
        "app_id": key, "app_name": key.title(), "version": "1.0",
        "channel": "production", "port": 8900 + len(reg["instances"]),
        "svc_port": 80, "container": f"oaap-app-{key}", "tenant": tid,
        "image": f"oaap/{key}:1.0", "build": "",
        "name": key.split("-")[-1], "id": m.new_instance_id(),
        "backup_covered": "data", "routes": [{"path": "/", "roles": ["user"]}]}
m.save_registry(reg)
for key, inst in m.load_registry()["instances"].items():
    d = os.path.join(m.instance_dir(key, inst), "storage", "data")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "daten.txt"), "w", encoding="utf-8") as f:
        f.write(f"Nutzdaten von {key}\n")

with open(m._identity_users_path(), "w", encoding="utf-8") as f:
    json.dump([{"username": "joerg", "tenant": DEFAULT},
               {"username": "kunde", "tenant": CLS}], f)

OUT = tempfile.mkdtemp(prefix="oaap-backup-out-")
m._backup_base = lambda: OUT


def backup(**kw):
    ns = argparse.Namespace(action="create", to=OUT, at="", keep=None, on=False, off=False,
                            refresh=False, target=None, tenant="", reason="")
    for k, v in kw.items():
        setattr(ns, k, v)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            m.cmd_backup(ns)
    except SystemExit:
        pass
    return buf.getvalue()


def storage(key):
    return os.path.join(m.instance_dir(key, m.load_registry()["instances"][key]), "storage", "data")


def covered(key):
    try:
        with open(os.path.join(storage(key), m.COVERED_FILE), encoding="utf-8") as f:
            return json.load(f)["covered_until"]
    except OSError:
        return ""


clock = ["2026-12-22T01:00:00+00:00"]
m._iso_now = lambda: clock[0]

print("Manifest")
st = [{"name": "data", "mount": "/data"}]
ok("0.35 bekannt", m.MANIFEST_MINOR >= 35)
ok("gueltig: der Name einer Ablage", m.backup_covered_error({"backup": {"covered": "data"}, "storage": st}) == ""
   and m.backup_covered_storage({"backup": {"covered": "data"}}) == "data")
ok("abgelehnt: fremder Name, Pfad, true, anderer Schluessel, keine Ablage",
   all(m.backup_covered_error({"backup": b, "storage": st}) for b in
       ({"covered": "x"}, {"covered": "../data"}, {"covered": True}, {"covered": "data", "y": 1}, {}, "data"))
   and m.backup_covered_error({"backup": {"covered": "data"}}))

print("Mandantenarchiv")
said = backup(tenant="cls")
ok("die Instanz des Mandanten kennt den Beginn des Laufs", covered("cls-viewer") == clock[0], said)
ok("die des anderen nicht", covered("portal") == "")
arc = next(os.path.join(OUT, f) for f in os.listdir(OUT) if f.startswith("oaap-tenant-"))
names = subprocess.run(["tar", "-tzf", arc], check=True, text=True, capture_output=True).stdout
ok("das Archiv selbst traegt die Zeit noch nicht: wer es zurueckspielt, hat nie eine spaetere",
   m.COVERED_FILE not in names, names)
clock[0] = "2026-12-22T02:00:00+00:00"
away = tempfile.mkdtemp(prefix="oaap-anderswo-")
said = backup(tenant="cls", to=away)
ok("ein Archiv ausserhalb des Sicherungsordners zaehlt nicht", os.listdir(away)
   and covered("cls-viewer") == "2026-12-22T01:00:00+00:00", said)

print("Knotenarchiv")
with contextlib.redirect_stdout(io.StringIO()):
    m.cmd_backup(argparse.Namespace(action="exclude", target="cls", reason="sichert selbst", to="", at="",
                                    keep=None, on=False, off=False, refresh=False, tenant=""))
clock[0] = "2026-12-22T03:00:00+00:00"
said = backup()
ok("wer im Archiv ist, erfaehrt es", covered("portal") == clock[0], said)
ok("der ausgenommene Mandant behaelt die alte Zeit", covered("cls-viewer") == "2026-12-22T01:00:00+00:00")
_left = m.backup_test_left_out
m.backup_test_left_out = lambda reg, ex=None: {"portal": reg["instances"]["portal"]}
clock[0] = "2026-12-22T04:00:00+00:00"
said = backup()
ok("eine ausgelassene Test-Instanz auch", covered("portal") == "2026-12-22T03:00:00+00:00", said)
m.backup_test_left_out = _left
_miss = m._backup_missing_instances
m._backup_missing_instances = lambda *a: ["portal"]
clock[0] = "2026-12-22T05:00:00+00:00"
said = backup()
ok("ein gescheiterter Lauf aendert nichts", "Nothing was written" in said
   and covered("portal") == "2026-12-22T03:00:00+00:00", said)
m._backup_missing_instances = _miss

print("Ablage der App")
target = os.path.join(DATA, "fremd.txt")
with open(target, "w", encoding="utf-8") as f:
    f.write("bleibt")
p = os.path.join(storage("portal"), m.COVERED_FILE)
os.remove(p)
try:
    os.symlink(target, p)
    clock[0] = "2026-12-22T06:00:00+00:00"
    backup()
    ok("einem Verweis der App folgt das Schreiben nicht", open(target, encoding="utf-8").read() == "bleibt"
       and not os.path.islink(p) and covered("portal") == clock[0])
except OSError:
    print("SKIP  Verweise gehen hier nicht (Windows ohne Recht)")
ok("kein Rest bleibt liegen", [f for f in os.listdir(storage("portal")) if f.startswith(m.COVERED_FILE + ".")] == [])
reg = m.load_registry()
reg["instances"]["portal"]["backup_covered"] = ""
m.save_registry(reg)
if os.path.lexists(p):
    os.remove(p)
backup()
ok("wer nicht fragt, bekommt keine Datei", not os.path.exists(p))

print("")
print("ALLE PASS" if not fails else f"{fails} FAIL")
sys.exit(1 if fails else 0)

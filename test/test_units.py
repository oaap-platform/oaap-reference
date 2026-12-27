"""Every systemd timer has three places: the installer writes it, an update
brings it to a node installed before it existed, removing the platform takes
it away. The site check timer had only the first (CS 1350).

    python3 test/test_units.py
"""
import os
import re
import sys

REF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
ASKED = {"oaap-wlan-watchdog"}      # set up on a question of the installer, not part of the platform
TIMES = ("OnCalendar", "OnBootSec", "OnUnitActiveSec", "Persistent", "RandomizedDelaySec")
fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}" + ("" if cond else f"\n      {detail}"))


def text(*path):
    with open(os.path.join(REF, *path), encoding="utf-8") as f:
        return f.read()


def written(src):
    """{file name: body} of every unit a script writes with a here-document."""
    return {n: b for n, _q, b in re.findall(
        r"cat > /etc/systemd/system/(oaap-[a-z@-]+\.[a-z]+) <<('?EOF'?)\n(.*?)\nEOF\n", src, re.S)}


def settings(body, *keys):
    return [line.replace("$OAAP_DATA_DIR/app/", "$APP_DIR/") for line in body.splitlines() if line.split("=")[0] in keys]


install, migrate, remove = text("install.sh"), text("platform", "migrate.sh"), text("bin", "oaap")
new, upd = written(install), written(migrate)
timers = sorted(n for n in new if n.endswith(".timer") and n[:-6] not in ASKED)
ok("the installer's timers are found", len(timers) >= 6 and "oaap-site-check.timer" in timers, timers)
loop = " ".join(re.findall(r"for unit in (.*?); do", remove, re.S)).split()
for t in timers:
    u = t[:-6]
    s = u + ".service"
    ok(f"{u}: an update brings it", t in upd and s in upd and f"enable --now {t}" in migrate)
    ok(f"{u}: removing the platform takes it away", u in loop, loop)
    if t in upd and s in upd:
        a, b = settings(new[t], *TIMES), settings(upd[t], *TIMES)
        ok(f"{u}: same times on both ways", a and a == b, (a, b))
        a, b = settings(new[s], "ExecStart"), settings(upd[s], "ExecStart")
        ok(f"{u}: same command on both ways", a and a == b, (a, b))

print("alles grün" if not fails else f"{fails} FEHLER")
sys.exit(1 if fails else 0)

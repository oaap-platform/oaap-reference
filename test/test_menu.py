#!/usr/bin/env python3
"""`oaap menu` (oaap.core.host 2.7, 0.1.546), without a node.

1. `0` goes back and `q` quits at EVERY prompt, found by walking the whole
   menu; no entry anywhere is keyed `0` or `q`;
2. nothing changes without `j`: neither back, quit, Enter nor a wrong key
   starts a command, and numbers on the command line never confirm;
3. what is shown is what runs; three entries lead to "update all";
4. narrowing to a tenant or apps reaches the plan AND the command;
5. long lists page and search; names cannot send control characters;
6. every command the menu can run is one the real parser accepts;
7. without a terminal it refuses instead of waiting.

Run: python3 test/test_menu.py   (no Docker, no node)
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLATFORM = os.path.join(HERE, "..", "platform")
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-menu-test-")
sys.path.insert(0, PLATFORM)
sys.path.insert(0, os.path.join(PLATFORM, "services"))

import menu  # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:900]}")


def inst(key, tenant="default", **kw):
    return {"key": key, "name": key, "app": "Wegweiser", "version": "0.1.0", "tenant": tenant,
            "test": False, "standby": False, "maintenance": False, **kw}


class Fake:
    def __init__(self, **kw):
        self.rows = kw.get("rows", [inst("go"), inst("schlaf", standby=True, maintenance=True), inst("rzt-go", "rzt")])
        self.names = kw.get("admins", ["joerg"])
        self.job = kw.get("job")
        self.asked = []

    def name(self): return "knoten"
    def version(self): return "0.1.546"
    def summary(self): return ["Overall: HEALTHY"]
    def instances(self): return self.rows
    def tenants(self): return [("default", "default (2)"), ("rzt", "rzt (1)")]
    def app_ids(self): return [("chat", "Chat (1)"), ("wegweiser", "Wegweiser (3)")]
    def admins(self): return self.names
    def running(self): return self.job if self.job and self.job["state"] == "running" else None
    def jobs(self): return [self.job] if self.job else []
    def backup_stop(self): return 133

    def plan(self, kind, tenant, apps):
        self.asked.append((kind, tenant, tuple(apps)))
        return [{"name": "go", "tenant": "", "channel": "production", "from": "1", "to": "2"}], ["x: erst Test"]


JOB = {"id": "20261223-120000-update", "kind": "update", "state": "running",
       "steps": [{"name": "go", "tenant": "", "state": "running"}]}


def play(keys, jump=(), node=None):
    """(commands run, text, how it ended, prompts asked)."""
    keys, out, cmds, prompts = list(keys), [], [], []

    def ask(p):
        prompts.append(len(out))
        if not keys:
            raise EOFError
        return keys.pop(0)

    m = menu.Menu(node or Fake(), jump, ask=ask, say=out.append, run=lambda a: cmds.append(a) or 0)
    try:
        m.main()
        end = "zurück"
    except menu.Quit:
        end = "q" if not keys else "q-früh"
    except menu.Restart:
        end = "neu"
    return cmds, "\n".join(out), end, prompts


UPDATE_ALL = ["oaap", "app", "bulk", "start", "update", "--as", "joerg"]

# --- 3 ---------------------------------------------------------------
c, t, e, _ = play(["2", "2", "1", "j", "0", "0", "0"])
ok("Haupt → 2 → 2 → Alle → j startet das Update aller Apps", c == [UPDATE_ALL], c)
ok("... der gezeigte Befehl ist der ausgeführte", "sudo " + " ".join(UPDATE_ALL) in t, t[-900:])
ok("... der Plan und das Ausgelassene stehen davor",
   t.index("1 → 2") < t.index("Ausgeführt wird") and "x: erst Test" in t)
ok("0 im Hauptmenü beendet", e == "zurück", e)

# --- 2 ---------------------------------------------------------------
for keys, why in ((["2", "2", "1", "0", "q"], "0"), (["2", "2", "1", "q"], "q"),
                  (["2", "2", "1", "", "x", "2", "J a", "q"], "Eingabetaste und falsche Tasten"),
                  (["2", "2", "1"], "Ende der Eingabe")):
    c, t, e, _ = play(keys)
    ok(f"{why} startet nichts", c == [], c)
c, t, e, _ = play([], jump=["2", "2", "1", "j"])
ok("Zahlen (und j) auf der Befehlszeile bestätigen nie", c == [] and "Ausgeführt wird" in t, (c, t[-300:]))
c, t, e, _ = play(["j", "0", "0", "0"], jump=["2", "2", "1"])
ok("... von Hand bestätigt läuft es", c == [UPDATE_ALL], c)
c, t, e, _ = play(["q"], jump=["2", "9", "2", "1"])
ok("eine falsche Sprungzahl verwirft den Rest", c == [] and "gibt es hier nicht" in t and e == "q", e)

# --- 4 ---------------------------------------------------------------
n = Fake()
c, t, e, _ = play(["2", "4", "2", "2", "j", "0", "0", "0"], node=n)
ok("nur ein Mandant: Plan und Befehl", n.asked == [("rebuild", "rzt", ())]
   and c == [["oaap", "app", "bulk", "start", "rebuild", "--as", "joerg", "--tenant", "rzt"]], (n.asked, c))
n = Fake(admins=["anna", "joerg"])
c, t, e, _ = play(["2", "3", "3", "1,2", "2", "j", "0", "0", "0"], node=n)
ok("nur bestimmte Apps, Person aus der Liste", n.asked == [("promote", "", ("chat", "wegweiser"))]
   and c == [["oaap", "app", "bulk", "start", "promote", "--as", "joerg", "--app", "chat", "--app", "wegweiser"]],
   (n.asked, c))
c, t, e, _ = play(["2", "2", "1", "", "q"], node=Fake(admins=[]))
ok("ohne server_admin: Satz statt Lauf", c == [] and "keinen aktiven server_admin" in t)
c, t, e, _ = play(["2", "2", "a", "j", "", "0", "0", "0"], node=Fake(job=JOB))
ok("läuft schon einer: dorthin, anhalten geht", c == [["oaap", "app", "bulk", "stop", JOB["id"]]], c)
c, t, e, _ = play(["2", "1", "j", ""])
ok("Plattform: erst prüfen, dann aktualisieren, dann Menü neu laden",
   c == [["oaap", "update", "--check"], ["oaap", "update"]] and e == "neu", (c, e))

# --- apps, backup ----------------------------------------------------
c, t, e, _ = play(["3", "1", "1", "1", "", "2", "j", "", "3", "j", "", "4", "Bis 14 Uhr", "j", "", "q"])
ok("App: Protokoll, Neustart, Schlafen, Wartung mit Satz", c == [
    ["oaap", "app", "logs", "go", "--tail", "50"], ["oaap", "app", "restart", "go"], ["oaap", "app", "standby", "go"],
    ["oaap", "app", "maintenance", "go", "on", "--message=Bis 14 Uhr"]], c)
c, t, e, _ = play(["3", "1", "1", "4", "--tail", "j", "", "q"])
ok("ein Satz, der wie ein Schalter aussieht, bleibt ein Satz", c[-1][-1] == "--message=--tail", c)
c, t, e, _ = play(["3", "1", "2", "3", "j", "", "4", "j", "", "q"])
ok("schlafende App: Aufwecken und Wartung beenden",
   c == [["oaap", "app", "wake", "schlaf"], ["oaap", "app", "maintenance", "schlaf", "off"]], c)
c, t, e, _ = play(["4", "3", "j", "", "q"])
ok("Sicherung warnt vor dem Anhalten", c == [["oaap", "backup", "create"]] and "133 Sekunden" in t, c)

# --- 5 ---------------------------------------------------------------
many = Fake(rows=[inst(f"app{i:02d}") for i in range(40)])
c, t, e, _ = play(["3", "w", "w", "40", "2", "j", "", "q"], node=many)
ok("blättern, Nummern gelten über die Seiten", c == [["oaap", "app", "restart", "app39"]], c)
c, t, e, _ = play(["3", "p17", "18", "2", "j", "", "q"], node=many)
ok("Buchstaben suchen, die Nummer bleibt dieselbe", c == [["oaap", "app", "restart", "app17"]], c)
c, t, e, _ = play(["3", "1", "q"], node=Fake(rows=[inst("x", app="Böse\x1b[2J\r\nApp")]))
ok("Namen bringen keine Steuerzeichen auf den Schirm", "\x1b" not in t and "\r" not in t and "Böse" in t)

# --- 1: walk everything ----------------------------------------------
seen, bad, ran = set(), [], []
todo = [()]
while todo:
    path = todo.pop()
    for job in (None, JOB):
        c, t, e, _ = play(path, node=Fake(job=job))
        last = t.rsplit("─", 1)[-1] if "─" in t else t
        ran += c
        if e not in ("q", "q-früh"):
            continue                       # left the menu (0 at the top)
        _, tq, eq, _ = play([*path, "q", "NIE"], node=Fake(job=job))
        if eq != "q-früh":
            bad.append(("q", path, eq))
        c0, t0, e0, p0 = play([*path, *["0"] * 12], node=Fake(job=job))
        if e0 not in ("zurück", "neu"):
            bad.append(("0", path, e0))
    if len(path) < 5:
        for k in ("1", "2", "3", "4", "5", "j", "n", ""):
            sig = (*path, k)
            c, t, e, _ = play(sig)
            state = (len(c), t[-260:])
            if e.startswith("q") and state not in seen:
                seen.add(state)
                todo.append(sig)
ok(f"q und 0 an jeder erreichten Stelle ({len(seen)})", not bad and len(seen) > 40, bad[:5])
for keys, node, why in ((["2", "2", "1", "j"], Fake(job=JOB), "laufende Sammelaktion"), (["2", "2", "1"], Fake(), "Bestätigung"),
                        (["3"], Fake(rows=[inst(f"app{i:02d}") for i in range(40)]), "lange Liste"), (["1"], Fake(), "Menü"),
                        (["2", "2", "3"], Fake(), "mehrere wählen"), (["3", "1", "1", "4"], Fake(), "Texteingabe")):
    t = play(keys, node=node)[1]
    foot = [x for x in t.splitlines() if "Beenden" in x or "Zurück" in x]
    ok(f"eine Taste je Zeile, eine Spalte: {why}", foot and set(foot) == {" 0   Zurück", " q   Beenden"}, set(foot))
t = play(["2", "5"], node=Fake(job=JOB))[1]
ok("laufende Sammelaktion: n, a, f untereinander",
   " n   Neu anzeigen\n a   Anhalten\n f   Frühere Läufe\n 0   Zurück\n q   Beenden" in t, t[-300:])
c, t, e, _ = play(["2", "2", "1", "j", "q"])
ok("ein eben gestarteter Lauf heißt nicht „Fertig.“", c == [UPDATE_ALL] and "Fertig." not in t)
src = open(os.path.join(PLATFORM, "menu.py"), encoding="utf-8").read()
ok("kein Eintrag ist mit 0 oder q belegt", '("0",' not in src and '("q",' not in src)

# --- 6 ---------------------------------------------------------------
import appctl  # noqa: E402
parser, wrong = appctl.build_parser(), []
for a in {tuple(x) for x in ran} | {tuple(UPDATE_ALL) + ("--app", "chat", "--tenant", "rzt")}:
    args = list(a[1:])
    if args[0] in ("status", "update"):
        continue                           # bin/oaap itself
    if args[0] == "app":
        args = args[1:]
    try:
        parser.parse_args(args)
    except SystemExit:
        wrong.append(a)
ok(f"der echte Parser nimmt jeden Befehl des Menüs ({len({tuple(x) for x in ran})})", not wrong and len(ran) > 5, wrong)

# --- summary, 7 ------------------------------------------------------
b = menu.brief("OAAP node status\n  Version: 1\n\nCore services:\nbus: running\ntwin: exited\n\nApps:\na: Up 3 hours\n"
               "b: Exited (1) 2 minutes ago\nc: Up 1 hour (unhealthy)\ns: Exited (0) 6 weeks ago\n\n"
               "Host care (measured 2026-12-23):\n  Kernel: 6.12 running, newest installed — no reboot needed\n"
               "  Updates: 4 waiting\n  Etwas Neues: ?\n\nDisk: 9G free\nOverall: DEGRADED (1/2)", {"s"})
ok("Kurz: nur, was nicht stimmt, und das Urteil", b == [
    "Dienst twin: exited", "App b: Exited (1) 2 minutes ago", "App c: Up 1 hour (unhealthy)", "Updates: 4 waiting",
    "Etwas Neues: ?", "Disk: 9G free",
    "Overall: DEGRADED (1/2)"], b)
p = subprocess.run([sys.executable, os.path.join(PLATFORM, "menu.py")], stdin=subprocess.DEVNULL,
                   capture_output=True, text=True, timeout=30)
ok("ohne Terminal: Absage statt Warten", p.returncode == 1 and "needs a terminal" in p.stderr, p.stderr)

print("ALLE PASS" if not fails else f"{fails} FEHLER")
sys.exit(1 if fails else 0)

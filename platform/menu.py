#!/usr/bin/env python3
"""`oaap menu` -- a text menu for the commands nobody keeps in mind
(oaap.core.host 2.7, reference 0.1.546).

It asks and then runs the ordinary `oaap` commands; it has no rules of its
own. Every change is shown first -- in words, and as the command -- and runs
only after `j`. The keys `0` (back) and `q` (quit) mean the same everywhere,
text prompts included.

Texts are German like the portal; the commands below it stay English.
"""
import os
import re
import shlex
import shutil
import subprocess
import sys

BACK, QUIT = "0", "q"
PAGE = 15
RULE = "─"
FOOT = ((BACK, "Zurück"), (QUIT, "Beenden"))

KINDS = {"update": "Alle Apps aktualisieren",
         "promote": "Alle getesteten übernehmen",
         "rebuild": "Alle Apps neu bauen"}
STATES = {"planned": "geplant", "running": "läuft", "done": "fertig", "stopped": "angehalten",
          "failed": "gescheitert", "pending": "wartet", "ok": "fertig"}


class Quit(Exception):
    """q, end of input or Ctrl-C at a prompt."""


class Restart(Exception):
    """The platform under this menu was replaced."""


def clean(text):
    """Names and messages come from tenants and packages: no control
    characters, or a name could repaint the operator's screen."""
    return "".join(c if c.isprintable() else " " for c in str(text))


class Menu:
    def __init__(self, node, jump=(), ask=input, say=print, run=None):
        self.node, self.jump = node, list(jump)
        self._ask, self.say = ask, say
        self.run_cmd = run or self._run

    # ------------------------------------------------------------ input
    def ask(self, prompt="> ", jump=True):
        """One answer, trimmed. The numbers given on the command line answer
        first -- but never a confirmation (jump=False)."""
        if jump and self.jump:
            a = self.jump.pop(0)
            self.say(f"{prompt}{clean(a)}")
        else:
            self.jump = []
            try:
                a = self._ask(prompt)
            except (EOFError, KeyboardInterrupt):
                raise Quit() from None
        a = a.strip()
        if a.lower() == QUIT:
            raise Quit()
        return a

    def width(self):
        return max(30, min(78, shutil.get_terminal_size((78, 24)).columns - 1))

    def title(self, text):
        self.say("")
        self.say(text)
        self.say(RULE * min(self.width(), max(len(text), 30)))

    def keys(self, *entries):
        """One key per line, all in one column, back and quit always last."""
        for k, text in (*entries, *FOOT):
            self.say(f" {k:<3} {text}")

    def choose(self, title, entries):
        """entries: [(key, text)]. Returns the key, or None for back."""
        while True:
            self.title(title)
            self.keys(*entries)
            a = self.ask().lower()
            if a == BACK:
                return None
            if a in {k for k, _ in entries}:
                return a
            if a:
                self.wrong(a)

    def wrong(self, a):
        self.jump = []
        self.say(f"„{clean(a)}“ gibt es hier nicht.")

    def pick(self, title, rows, many=False):
        """rows: [(value, text)]. A numbered list; long ones in pages, and
        letters narrow it down. Returns value(s), or None for back."""
        shown, start = list(range(len(rows))), 0
        while True:
            self.title(title)
            for n in shown[start:start + PAGE]:
                self.say(f" {n + 1:<3} {clean(rows[n][1])}")
            more = len(shown) > start + PAGE
            hint = []
            if more:
                hint.append(("w", f"Weitere ({len(shown) - start - PAGE})"))
            if len(shown) < len(rows) or start:
                hint.append(("a", "Alle zeigen"))
            self.keys(*hint)
            if len(rows) > PAGE:
                self.say("Suchen: mindestens zwei Buchstaben eingeben.")
            if many:
                self.say("Mehrere auf einmal: zum Beispiel 1,3,5")
            a = self.ask()
            low = a.lower()
            if a == BACK:
                return None
            if low == "w" and more:
                start += PAGE
            elif low == "a":
                shown, start = list(range(len(rows))), 0
            elif a and all(c in "0123456789, " for c in a):
                nums = [int(x) for x in a.replace(",", " ").split()]
                if nums and all(1 <= x <= len(rows) for x in nums) and (many or len(nums) == 1):
                    vals = list(dict.fromkeys(rows[x - 1][0] for x in nums))
                    return vals if many else vals[0]
                self.wrong(a)
            elif len(a) >= 2:
                hits = [n for n, r in enumerate(rows) if low in r[1].lower()]
                if hits:
                    shown, start = hits, 0
                else:
                    self.say(f"Nichts gefunden zu „{clean(a)}“.")
            elif a:
                self.wrong(a)

    # ------------------------------------------------------------ doing
    def _run(self, argv):
        try:
            return subprocess.run(argv).returncode
        except KeyboardInterrupt:
            return 130
        except OSError as e:
            self.say(f"Der Befehl ließ sich nicht starten: {e}")
            return 127

    def show(self, *args):
        """A command that only reads: no question."""
        argv = ["oaap", *args]
        self.say(f"\n$ {shlex.join(argv)}")
        rc = self.run_cmd(argv)
        self.wait()
        return rc

    def change(self, what, *args, warn=(), wait=True):
        """A command that changes something: say it, show it, ask, run it.
        Returns the exit code, or None when it was not started."""
        argv = ["oaap", *args]
        self.say("")
        self.say(what)
        for w in warn:
            self.say(f"  Achtung: {w}")
        self.say("Ausgeführt wird:")
        self.say(f"   sudo {clean(shlex.join(argv))}")
        while True:
            self.keys(("j", "Starten"))
            a = self.ask(jump=False).lower()
            if a == BACK:
                self.say("Nichts geändert.")
                return None
            if a == "j":
                break
            if a:
                self.wrong(a)
        rc = self.run_cmd(argv)
        if rc != 0:
            self.say(f"Nicht gelungen (Code {rc}), die Meldung steht darüber.")
        elif wait:                 # without: it only began, the next screen shows how it goes
            self.say("Fertig.")
        if wait:
            self.wait()
        return rc

    def wait(self):
        self.jump = []
        self.ask("Weiter mit der Eingabetaste: ", jump=False)

    # ------------------------------------------------------------ menus
    def main(self):
        while True:
            a = self.choose(f"OAAP · {clean(self.node.name())} · {clean(self.node.version())}", [
                ("1", "Zustand ansehen"),
                ("2", "Aktualisieren und neu bauen"),
                ("3", "Apps"),
                ("4", "Sicherung")])
            if a is None:           # there is nothing above the first menu
                return
            {"1": self.state, "2": self.updates, "3": self.apps, "4": self.backup}[a]()

    def state(self):
        while True:
            a = self.choose("Zustand", [("1", "Kurz: was nicht stimmt"), ("2", "Alles im Einzelnen"),
                                        ("3", "Pflege des Servers")])
            if a is None:
                return
            if a == "1":
                self.say("")
                for line in self.node.summary():
                    self.say(clean(line))
                self.wait()
            elif a == "2":
                self.show("status")
            else:
                self.show("node", "care")

    def updates(self):
        while True:
            a = self.choose("Aktualisieren und neu bauen", [
                ("1", "Plattform aktualisieren"), ("2", KINDS["update"]), ("3", KINDS["promote"]),
                ("4", KINDS["rebuild"]), ("5", "Sammelaktion ansehen oder anhalten")])
            if a is None:
                return
            if a == "1":
                self.platform()
            elif a == "5":
                self.runs()
            else:
                self.bulk({"2": "update", "3": "promote", "4": "rebuild"}[a])

    def platform(self):
        self.say("")
        self.run_cmd(["oaap", "update", "--check"])
        rc = self.change("Die Plattform wird auf den verfügbaren Stand gebracht.", "update",
                         warn=["Portal und Anmeldung sind dabei kurz nicht erreichbar. Die Apps laufen weiter."])
        if rc is not None:
            raise Restart()

    def bulk(self, kind):
        cur = self.node.running()
        if cur:
            self.say("\nEs läuft schon eine Sammelaktion. Es geht immer nur eine zurzeit.")
            return self.runs()
        a = self.choose(KINDS[kind], [("1", "Alle"), ("2", "Nur ein Mandant"), ("3", "Nur bestimmte Apps")])
        if a is None:
            return None
        tenant, apps, opts = "", [], []
        if a == "2":
            tenant = self.pick("Welcher Mandant?", self.node.tenants())
            if tenant is None:
                return None
            opts = ["--tenant", tenant]
        elif a == "3":
            apps = self.pick("Welche Apps?", self.node.app_ids(), many=True)
            if apps is None:
                return None
            opts = [x for i in apps for x in ("--app", i)]
        steps, notes = self.node.plan(kind, tenant, apps)
        self.title(f"{KINDS[kind]}: {len(steps)} {'Schritt' if len(steps) == 1 else 'Schritte'}")
        wide = max([len(self.label(s)) for s in steps] or [0])
        for s in steps:
            how = f"{s['from']} → {s['to']}" if s["from"] != s["to"] else s["to"]
            self.say(clean(f"  {self.label(s):<{wide}}  {how}" + ("  (Test)" if s["channel"] == "test" else "")))
        if notes:
            self.say("Ausgelassen:")
            for n in notes:
                self.say(clean(f"  {n}"))
        if not steps:
            self.say("Es ist nichts zu tun.")
            return self.wait()
        who = self.person()
        if not who:
            return None
        rc = self.change(f"Der Lauf arbeitet im Namen von {who} und hält beim ersten Fehler an.",
                         "app", "bulk", "start", kind, "--as", who, *opts, wait=False)
        if rc == 0:
            return self.runs()
        return self.wait() if rc is not None else None

    @staticmethod
    def label(step):
        return step["name"] + (f" [{step['tenant']}]" if step.get("tenant") else "")

    def person(self):
        """In whose name: the node takes a step only from a signed-in person."""
        names = self.node.admins()
        if not names:
            self.say("\nAuf diesem Knoten gibt es keinen aktiven server_admin, in dessen Namen der Lauf arbeiten könnte.")
            self.wait()
            return None
        if len(names) == 1:
            return names[0]
        return self.pick("In wessen Namen?", [(n, n) for n in names])

    def runs(self):
        while True:
            jobs = self.node.jobs()
            if not jobs:
                self.say("\nAuf diesem Knoten lief noch keine Sammelaktion.")
                return self.wait()
            j = jobs[0]
            live = j.get("state") in ("planned", "running")
            done = sum(1 for s in j["steps"] if s.get("state") == "ok")
            self.title(f"{KINDS.get(j['kind'], j['kind'])}: {STATES.get(j['state'], j['state'])}, "
                       f"{done} von {len(j['steps'])}")
            for s in j["steps"]:
                self.say(clean(f"  {STATES.get(s.get('state'), s.get('state')):<12} {self.label(s)}"))
            if j.get("reason"):
                self.say(clean(f"Grund: {j['reason']}"))
            self.keys(*((("n", "Neu anzeigen"), ("a", "Anhalten")) if live else ()), ("f", "Frühere Läufe"))
            a = self.ask().lower()
            if a == BACK:
                return None
            if a == "a" and live:
                self.change("Der laufende Schritt wird noch fertig, danach hält der Lauf an.",
                            "app", "bulk", "stop", j["id"])
            elif a == "f":
                self.show("app", "bulk", "list")
            elif a and not (a == "n" and live):
                self.wrong(a)

    def apps(self):
        while True:
            rows = self.node.instances()
            if not rows:
                self.say("\nAuf diesem Knoten ist keine App installiert.")
                return self.wait()
            tenants = sorted({r["tenant"] for r in rows})
            if len(tenants) > 1:
                t = self.pick("Apps: welcher Mandant?",
                              [(t, f"{t} ({sum(r['tenant'] == t for r in rows)})") for t in tenants])
                if t is None:
                    return None
                rows = [r for r in rows if r["tenant"] == t]
            while True:
                key = self.pick("Welche App?", [(r["key"], self.app_line(r)) for r in rows])
                if key is None:
                    break
                self.app(key)
                fresh = {r["key"]: r for r in self.node.instances()}
                rows = [fresh[r["key"]] for r in rows if r["key"] in fresh]
            if len(tenants) < 2:
                return None

    @staticmethod
    def app_line(r):
        flags = [w for w, on in (("Test", r["test"]), ("schläft", r["standby"]), ("Wartung", r["maintenance"])) if on]
        return f"{r['name']}: {r['app']} {r['version']}" + (f" ({', '.join(flags)})" if flags else "")

    def app(self, key):
        while True:
            r = next((x for x in self.node.instances() if x["key"] == key), None)
            if not r:
                self.say("\nDiese App gibt es nicht mehr.")
                return
            a = self.choose(clean(self.app_line(r)), [
                ("1", "Protokoll ansehen (letzte 50 Zeilen)"),
                ("2", "Neu starten"),
                ("3", "Aufwecken" if r["standby"] else "Schlafen legen"),
                ("4", "Wartung beenden" if r["maintenance"] else "Wartung einschalten"),
                ("5", "Adresse ansehen")])
            if a is None:
                return
            if a == "1":
                self.show("app", "logs", key, "--tail", "50")
            elif a == "2":
                self.change("Die App startet neu und ist kurz nicht erreichbar.", "app", "restart", key)
            elif a == "3" and r["standby"]:
                self.change("Die App wird gestartet.", "app", "wake", key)
            elif a == "3":
                self.change("Die App wird angehalten. Die Daten bleiben. Sie schläft auch nach einem "
                            "Neustart des Servers weiter, bis jemand sie weckt.", "app", "standby", key)
            elif a == "4" and r["maintenance"]:
                self.change("Alle Besucher kommen wieder herein.", "app", "maintenance", key, "off")
            elif a == "4":
                self.maintain(key)
            else:
                self.show("app", "address", "show", key)

    def maintain(self, key):
        self.say("\nWelchen Satz sollen Besucher lesen? Eingabetaste = der übliche Satz.")
        self.keys()
        text = clean(self.ask("Text: ", jump=False)).strip()
        if text == BACK:
            return
        self.change("Nur noch die Administration kommt herein, alle anderen sehen eine Wartungsseite.",
                    "app", "maintenance", key, "on", *([f"--message={text}"] if text else []))

    def backup(self):
        while True:
            a = self.choose("Sicherung", [("1", "Zeitplan und letzter Lauf"), ("2", "Was wird gesichert?"),
                                          ("3", "Jetzt sichern")])
            if a is None:
                return
            if a == "1":
                self.show("backup", "schedule")
            elif a == "2":
                self.show("backup", "status")
            else:
                s = self.node.backup_stop()
                self.change("Der ganze Knoten wird gesichert.", "backup", "create", warn=[
                    "Alle Apps halten so lange an." + (f" Beim letzten Mal waren es {s} Sekunden." if s else "")])


class Node:
    """What the menu shows, read with the functions the commands use."""

    def __init__(self):
        import appctl
        self.m = appctl

    def name(self):
        import socket
        return socket.gethostname()

    def version(self):
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "VERSION"), encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            return "?"

    def summary(self):
        """`oaap status` without the lines that say everything is fine."""
        try:
            p = subprocess.run(["oaap", "status"], capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.SubprocessError) as e:
            return [f"Der Zustand ließ sich nicht lesen: {e}"]
        return brief(p.stdout, self.sleeping()) or [p.stderr.strip() or "Der Zustand ließ sich nicht lesen."]

    def sleeping(self):
        import json
        try:
            with open(self.m.MODES_FILE, encoding="utf-8") as f:
                return set(json.load(f).get("standby_containers") or [])
        except (OSError, ValueError, AttributeError):
            return set()

    def tenant_name(self, inst):
        m = self.m
        return (m.load_tenants().get(m.resolve_tenant(inst.get("tenant")) or "") or {}).get("label", "?")

    def instances(self):
        m = self.m
        return sorted(({"key": k, "name": m.instance_name(k, i), "app": i.get("app_name") or i["app_id"],
                        "version": i.get("version", ""), "tenant": self.tenant_name(i),
                        "test": i.get("channel") == "test", "standby": m.is_standby(i),
                        "maintenance": bool(m.maintenance_of(i))}
                       for k, i in m._bulk_visible(m.load_registry(), "server_admin", None).items()),
                      key=lambda r: (r["name"], r["key"]))

    def tenants(self):
        have = {}
        for r in self.instances():
            have[r["tenant"]] = have.get(r["tenant"], 0) + 1
        return [(t, f"{t} ({n})") for t, n in sorted(have.items())]

    def app_ids(self):
        m, have = self.m, {}
        for i in m._bulk_visible(m.load_registry(), "server_admin", None).values():
            e = have.setdefault(i["app_id"], [i.get("app_name") or i["app_id"], 0])
            e[1] += 1
        return [(a, f"{n} ({c})") for a, (n, c) in sorted(have.items(), key=lambda x: x[1][0].lower())]

    def plan(self, kind, tenant, apps):
        return self.m.bulk_plan(kind, "server_admin", None,
                                only=self.m.bulk_only(apps, tenant))

    def admins(self):
        names = [u["username"] for u in (self.m._read_identity_users() or [])
                 if u.get("active") is not False and u.get("kind", "human") != "machine"
                 and "server_admin" in (u.get("roles") or [])]
        me = os.environ.get("SUDO_USER", "")
        return sorted(names, key=lambda n: (n != me, n))

    def running(self):
        return self.m.bulk_running()

    def jobs(self):
        m = self.m
        try:
            names = sorted((n for n in os.listdir(m.BULK_DIR) if n.endswith(".json")), reverse=True)
        except OSError:
            return []
        cur = m.bulk_running()
        rest = (j for j in (m.bulk_load(n[:-5]) for n in names) if j)
        return [cur] if cur else [j for j in rest][:1]

    def backup_stop(self):
        return (self.m.last_backup_run() or {}).get("downtime_seconds")


# Lines of the care block that say "nothing to do". Anything not known to be
# fine is shown -- a new line in `oaap status` appears here by itself.
FINE = (re.compile(r"^Host care \(measured"), re.compile(r"^Kernel: .*no reboot needed"),
        re.compile(r"^Auto-updates: on, last run "), re.compile(r"^Advisories: 0 open"),
        re.compile(r"^Updates: 0 waiting"), re.compile(r"^Gateway: listeners are plain TCP"),
        re.compile(r"^App ports [0-9-]+: "),
        re.compile(r"^Certificates: new in 7 days "))


def brief(text, sleeping=()):
    """The lines of `oaap status` that need a look, and the verdict. An
    instance somebody put to sleep is no fault."""
    out, part = [], ""
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s in ("Core services:", "Apps:"):
            part = s
            continue
        if s.startswith("Host care"):
            part = "care"
        elif s.startswith(("Disk:", "Overall:")):
            part = ""
            out.append(s)
            continue
        if part == "Core services:" and not s.endswith(": running"):
            out.append(f"Dienst {s}")
        elif part == "Apps:" and ": " in s and s.split(": ", 1)[0] not in sleeping and (
                not s.split(": ", 1)[1].startswith("Up ") or "unhealthy" in s):
            out.append(f"App {s}")
        elif part == "care" and not any(r.search(s) for r in FINE):
            out.append(s)
    return out


def main(argv):
    if argv and argv[0] in ("-h", "--help"):
        print("usage: sudo oaap menu [number ...]\n\n"
              "Text menu for the common tasks. Numbers jump straight to a place:\n"
              "  oaap menu 2 2     update all apps (asks before it starts)\n"
              "0 = back, q = quit, everywhere.")
        return 0
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("ERROR: oaap menu needs a terminal (ssh -t ...). For scripts use the "
              "commands themselves, see: oaap help", file=sys.stderr)
        return 1
    if os.geteuid() != 0:
        os.execvp("sudo", ["sudo", "/usr/local/bin/oaap", "menu", *argv])
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    try:
        import readline  # noqa: F401 -- arrow keys and backspace in the prompt
    except ImportError:
        pass
    try:
        Menu(Node(), argv).main()
    except Quit:
        print("")
    except Restart:
        os.execvp("oaap", ["oaap", "menu"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

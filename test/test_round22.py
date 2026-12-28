"""Round 22 (CS 1374): what a participant, an app or a foreign disk puts in a
folder never leads the node, writing as root, somewhere else; a date Python
cannot hold is not written to the twin, and one that is there does not end the
reading of a tenant.

Runs without PostgreSQL and Docker, on Linux (as root the mount part too):

    python3 test/test_round22.py
"""
import datetime
import os
import shutil
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
SERVICES = os.path.join(HERE, "..", "platform", "services")
sys.path[:0] = [SERVICES, os.path.join(SERVICES, "twin")]
import cohort                       # noqa: E402
import disks                        # noqa: E402
import twin_values as tv            # noqa: E402
import twin_write as tw             # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail != "":
        print(f"      {str(detail)[:400]}")


def put(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


TMP = tempfile.mkdtemp(prefix="round22-")
POSIX = os.open in os.supports_dir_fd

print("=== Course material ===")
SRC, OUT = os.path.join(TMP, "src"), os.path.join(TMP, "outside")
put(os.path.join(SRC, "a.md"), "course")
put(os.path.join(SRC, "sub", "b.md"), "course")
put(os.path.join(SRC, "sub", "c.md"), "course")
put(os.path.join(OUT, "victim"), "mine")
put(os.path.join(OUT, "dir", "b.md"), "mine")


def untouched():
    return text(os.path.join(OUT, "victim")) == "mine" and text(os.path.join(OUT, "dir", "b.md")) == "mine" \
        and os.listdir(os.path.join(OUT, "dir")) == ["b.md"]


def seat(n):
    d = os.path.join(TMP, n)
    os.makedirs(d)
    return d


if POSIX:
    for replace in (False, True):
        d = seat(f"seat{replace}")
        os.symlink(os.path.join(OUT, "victim"), os.path.join(d, "a.md"))
        os.symlink(os.path.join(OUT, "dir"), os.path.join(d, "sub"))
        left = []
        n = cohort.copy_material(SRC, d, os.getuid(), replace=replace, skipped=left)
        ok(f"replace={replace}: a link in the seat leads no write outside",
           untouched())
        if replace:
            ok("replace=True: the links are gone, the material is there",
               n == 3 and text(os.path.join(d, "sub", "b.md")) == "course"
               and not os.path.islink(os.path.join(d, "a.md")) and left == [], (n, left))
        else:
            ok("replace=False: what stands in a folder's place is named", n == 0 and left == ["sub"], (n, left))
    d, stop = seat("race"), threading.Event()

    def swap():
        while not stop.is_set():
            for name, to in (("a.md", "victim"), ("sub", "dir")):
                p = os.path.join(d, name)
                try:
                    if not os.path.islink(p):
                        (shutil.rmtree if os.path.isdir(p) else os.unlink)(p)
                    os.symlink(os.path.join(OUT, to), p)
                except OSError:
                    pass

    t = threading.Thread(target=swap, daemon=True)
    t.start()
    for _i in range(150):
        cohort.copy_material(SRC, d, os.getuid(), replace=True)
    stop.set()
    t.join()
    ok("150 runs against somebody swapping links in: nothing outside is touched",
       untouched())
    d = seat("own")
    put(os.path.join(d, "a.md"), "participant")
    cohort.copy_material(SRC, d, os.getuid())
    ok("without replace the participant's own file stays", text(os.path.join(d, "a.md")) == "participant")

    d = seat("home")
    ok("a seed is written with its folders", cohort.write_seed(d, "x/y/s.txt", b"seed", os.getuid())
       and text(os.path.join(d, "x", "y", "s.txt")) == "seed")
    ok("a seed there stays, or is replaced with overwrite",
       not cohort.write_seed(d, "x/y/s.txt", b"two", os.getuid())
       and cohort.write_seed(d, "x/y/s.txt", b"two", os.getuid(), overwrite=True)
       and text(os.path.join(d, "x", "y", "s.txt")) == "two")
    os.symlink(os.path.join(OUT, "dir"), os.path.join(d, "l"))
    os.symlink(os.path.join(OUT, "victim"), os.path.join(d, "f"))
    inside, cohort._inside = cohort._inside, lambda *_a: True    # as if the link came after the check
    try:
        led = cohort.write_seed(d, "l/b.txt", b"seed", os.getuid())
    except ValueError:
        led = False
    ok("a link that came after the check carries no seed outside",
       not led and not cohort._seed_at(d, "f", b"seed", os.getuid(), False) and untouched())
    cohort._inside = inside

print("\n=== Disks ===")
MNT = os.path.join(TMP, "disk")
disks.disk_mount = lambda name: MNT
disks.ismount = lambda p: True
put(os.path.join(MNT, "good", "f"), "disk")
put(os.path.join(MNT, "real.tar"), "tar")
reg = {"disks": {"d": {"name": "d", "role": "work"}},
       "sources": {"good": {"kind": "path", "disk": "d", "path": "good"},
                   "bad": {"kind": "path", "disk": "d", "path": "link"},
                   "deep": {"kind": "path", "disk": "d", "path": "link/dir"},
                   "arch": {"kind": "archive", "disk": "d", "path": "l.tar", "format": "tar", "index_on": "d"}}}
if POSIX:
    os.symlink(OUT, os.path.join(MNT, "link"))
    os.symlink(os.path.join(OUT, "victim"), os.path.join(MNT, "l.tar"))
    os.symlink(OUT, os.path.join(MNT, "index"))

    def refused(fn, *a):
        try:
            fn(*a)
        except disks.DiskRefused:
            return True
        return False

    ok("a source that is, or lies behind, a link is not available",
       disks.source_available(reg, "good") and not disks.source_available(reg, "bad")
       and not disks.source_available(reg, "deep"))
    ok("on_disk refuses links and '..', takes the rest",
       refused(disks.on_disk, MNT, "link") and refused(disks.on_disk, MNT, "good/../../x")
       and disks.on_disk(MNT, "good/f") == os.path.join(MNT, "good", "f"))
    ok("an archive that is a link is not opened, an index folder that is one not used",
       refused(disks.archive_argv, reg, "arch") and refused(disks.index_file, reg, "arch"))
    found = [x["rel"] for x in disks.scan(MNT)]
    ok("the scan lists files of the disk, no links", "real.tar" in found and "l.tar" not in found, found)
    before = os.stat(OUT)
    ok("no folder outside is given away", refused(disks.give_folder, reg, "bad", os.getuid())
       and os.stat(OUT).st_uid == before.st_uid)
    calls = []
    real_sh, disks.sh = disks.sh, lambda cmd, *a, **k: calls.append(cmd)
    ok("a link that came after the check is not mounted",
       refused(disks.bind_source, reg, "bad", "/t", "bind") and calls == [], calls)
    disks.sh = real_sh
    if os.getuid() == 0 and shutil.which("mount"):
        target = seat("target")
        try:
            disks.bind_source(reg, "good", target, "bind,ro")
            mounted = True
        except subprocess.CalledProcessError as e:
            mounted = False
            print("SKIP  no right to mount here:", e)
        if mounted:
            try:
                try:
                    put(os.path.join(target, "new"))
                    rw = True
                except OSError:
                    rw = False
                ok("the folder is mounted by its descriptor, read-only", os.listdir(target) == ["f"] and not rw)
            finally:
                subprocess.run(["umount", target], check=True)

print("\n=== Dates of the twin ===")


def wrong(fn, *a):
    try:
        fn(*a)
    except tv.Wrong:
        return True
    return False


BAD = ["0044-03-15 BC", "12026-01-01", "infinity", "now", 5, ["2026-01-01"], "0000-01-01", "2026-13-01"]
ok("what is no date between year 1 and 9999 is refused",
   all(wrong(tv.day, b, "valid_from") and wrong(tv.instant, b, "started_at") for b in BAD),
   [b for b in BAD if not (wrong(tv.day, b, "x") and wrong(tv.instant, b, "x"))])
ok("dates, date-times and nothing are taken",
   tv.day("2026-01-31", "x") == datetime.date(2026, 1, 31) == tv.day("2026-01-31T10:00:00Z", "x")
   and tv.day("", "x") is None and tv.day(None, "x") is None and tv.instant(None, "x") is None
   and tv.instant("2026-01-31T10:00:00+01:00", "x").hour == 9)
ok("a zone that leads out of the calendar is refused, not an error",
   wrong(tv.instant, "0001-01-01T00:00:00+05:00", "x") and wrong(tv.moment, "9999-12-31", "x", True)
   and wrong(tv.instant, "9999-12-31T23:00:00-05:00", "x"))


class Cur:
    def __init__(self, log):
        self.log = log

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def execute(self, sql, args=()):
        self.log.append((sql, args))

    def fetchone(self):
        return {"id": 1} if self.log[-1][0].startswith("INSERT") else None

    def fetchall(self):
        return []


class Conn:
    def __init__(self):
        self.log = []

    def cursor(self, *_a, **_k):
        return Cur(self.log)


def write(origin, payload):
    c = Conn()
    try:
        tw.write_group_content(c, "o", "g", origin, "me", payload)
    except tw.Refused as e:
        return e.code if hasattr(e, "code") else getattr(e, "status", "refused"), c.log
    return "written", [x for x in c.log if x[0].startswith("INSERT")]


old = "0044-03-15 BC"
for label, payload in (("attribute", {"attributes": {"a": "x"}, "valid_from": old}),
                       ("activity", {"activities": [{"key": "Task", "planned_end": old}]})):
    said, log = write("app:x", payload)
    ok(f"{label}: an app is refused and nothing is written", said != "written"
       and not any(x[0].startswith("INSERT") for x in log), (said, log))
    said, log = write("platform:fleet", payload)
    ok(f"{label}: the platform's own writer leaves the date out", said == "written" and len(log) == 1
       and old not in log[0][1], (said, log))

import pgdates                      # noqa: E402


def base(value, _cur):
    if value.endswith("BC") or value.startswith("12026"):
        raise ValueError("year is out of range")
    return value


cast = pgdates._nearest(base, "low", "high")
ok("a date that is already there reads as the nearest one",
   (cast(old, None), cast("12026-01-01", None), cast("2026-01-01", None))
   == ("low", "high", "2026-01-01"))
if os.environ.get("TS_DSN"):
    import psycopg2                 # noqa: E402

    def read(sql):
        conn = psycopg2.connect(os.environ["TS_DSN"])
        try:
            with conn.cursor() as cur:
                cur.execute(sql)
                return cur.fetchone()
        finally:
            conn.close()

    rows = "SELECT DATE '0044-03-15 BC', DATE '12026-01-01', TIMESTAMPTZ '0044-03-15 BC', " \
           "TIMESTAMPTZ '12026-01-01', DATE '2026-01-31', NULL::date, TIMESTAMPTZ '2026-01-31 10:00+00'"
    try:
        read(rows)
        ok("without pgdates such a row ends the read", False)
    except ValueError:
        ok("without pgdates such a row ends the read", True)
    pgdates.register()
    pgdates.register()
    got = read(rows)
    ok("PostgreSQL: with it the row is read, in the types the code compares with",
       got[0] == datetime.date.min and got[1] == datetime.date.max and got[2].year == 1
       and got[3].year == 9999 and got[2].tzinfo is not None and got[4] == datetime.date(2026, 1, 31)
       and got[5] is None and got[6] == datetime.datetime(2026, 1, 31, 10, tzinfo=datetime.timezone.utc), got)
else:
    print("SKIP  the real PostgreSQL part (TS_DSN)")
shutil.rmtree(TMP, ignore_errors=True)
print("ALL PASSED" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)

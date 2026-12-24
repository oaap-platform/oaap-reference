"""An app may read its own files, whatever modes its package arrived with.

COPY bakes the modes of the build folder into the image. Seen on oaap-test
2026-09-09 and 2026-11-11: files with 0600, an app that runs as its own user,
"can't open file '/srv/app.py': Permission denied", a restart loop.

    python3 test/test_build_context.py      # the modes need Linux: test/runner/run.sh
"""
import os
import re
import stat
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "platform"))
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services"))
sys.dont_write_bytecode = True
import appctl as a  # noqa: E402

fails = 0


def ok(name, good, got=""):
    global fails
    fails += not good
    print(("PASS  " if good else "FAIL  ") + name + ("" if good else f"\n      {got}"))


src = open(a.__file__, encoding="utf-8").read().replace("\r\n", "\n").split("\n")
calls = [i for i, ln in enumerate(src) if re.search(r"\bdocker_build_cmd\(", ln)
         and not ln.startswith("def ")]
ok("every build of an app image goes through readable_context", len(calls) == 3 and all(
    "with readable_context(" in src[i - 1] and re.search(r", ctx\)\)", src[i]) for i in calls),
   [src[i].strip() for i in calls])
ok("nobody calls `docker build` past it",
   sum('"docker", "build"' in ln for ln in src) == 1, [ln for ln in src if '"docker", "build"' in ln])

pkg = tempfile.mkdtemp()
os.makedirs(os.path.join(pkg, "sub"))
for n in ("Dockerfile", "app.py", "sub/data.txt", "run.sh"):
    with open(os.path.join(pkg, n), "w", encoding="utf-8") as f:
        f.write(n)
if os.name != "posix":
    with a.readable_context(pkg) as ctx:
        ok("an ordinary package is built where it lies", ctx == pkg)
    print("SKIP  the modes themselves: only on Linux")
else:
    mode = lambda *p: stat.S_IMODE(os.lstat(os.path.join(*p)).st_mode)
    os.umask(0o022)
    for p, m in ((".", 0o755), ("sub", 0o755), ("Dockerfile", 0o644), ("app.py", 0o644),
                 ("sub/data.txt", 0o644), ("run.sh", 0o755)):
        os.chmod(os.path.join(pkg, p), m)
    with a.readable_context(pkg) as ctx:
        ok("an ordinary package is built where it lies, no copy", ctx == pkg)

    secret = os.path.join(tempfile.mkdtemp(), "shadow")     # outside the package
    with open(secret, "w") as f:
        f.write("x")
    os.chmod(secret, 0o600)
    os.symlink(secret, os.path.join(pkg, "link"))
    with a.readable_context(pkg) as ctx:
        ok("a link to a closed file is no reason for a copy", ctx == pkg)
    for p, m in (("app.py", 0o600), ("sub", 0o700), ("sub/data.txt", 0o600), ("run.sh", 0o700)):
        os.chmod(os.path.join(pkg, p), m)
    with a.readable_context(pkg) as ctx:
        ok("0600 and 0700 become what a plain checkout has",
           (mode(ctx, "app.py"), mode(ctx, "sub"), mode(ctx, "sub/data.txt"), mode(ctx, "run.sh"))
           == (0o644, 0o755, 0o644, 0o755), [oct(mode(ctx, n)) for n in ("app.py", "sub", "run.sh")])
        ok("the package itself keeps its modes", ctx != pkg and mode(pkg, "app.py") == 0o600
           and mode(pkg, "sub") == 0o700)
        ok("BAIT a link stays a link and its target stays closed",
           os.path.islink(os.path.join(ctx, "link")) and mode(secret) == 0o600, oct(mode(secret)))
        kept = ctx
    ok("the copy is gone afterwards", not os.path.exists(kept))
    try:
        with a.readable_context(pkg) as kept:
            raise SystemExit("the build failed")
    except SystemExit:
        pass
    ok("... also when the build fails", not os.path.exists(kept))

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)

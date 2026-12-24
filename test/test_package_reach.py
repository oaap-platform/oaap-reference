"""CS 1342: what a tenant's app and package may reach on the node.

1. A link between apps goes past the gateway: a tenant_admin draws one inside
   their own tenant, across tenants only server_admin (RFC-0016) -- the
   portal's worker judges the target, the page offers only one's own apps.
2. An access is closed through its own instance only.
3. A package path and a build directory stay inside the package.
4. No package stands on the image this node built for an instance.

Usage: python3 test/test_package_reach.py   (4's last part needs docker)
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid

DATA = tempfile.mkdtemp(prefix="oaap-reach-")
os.environ["OAAP_DATA_DIR"] = DATA
HERE = os.path.dirname(os.path.abspath(__file__))
PLATFORM = os.path.join(HERE, "..", "platform")
sys.path.insert(0, PLATFORM)
sys.dont_write_bytecode = True
import appctl as m  # noqa: E402

fails = 0


def ok(name, good, got=""):
    global fails
    fails += not good
    print(("PASS  " if good else "FAIL  ") + name + ("" if good else f"\n      {got}"))


m.reload_gateway = lambda: None
m.reap_stale_claims = lambda r: None
WIRED, CUT = [], []
m.setup_link_network = lambda reg, a, b: WIRED.append((a, b))
m.teardown_link_network = lambda a, b: CUT.append((a, b))
m.connect_leave_network = lambda n: None
m.ensure_default_tenant()
A, _ = m.tenant_create("aa", "A")
B, _ = m.tenant_create("bb", "B")
os.makedirs(os.path.join(DATA, "data", "identity"))
with open(os.path.join(DATA, "data", "identity", "users.json"), "w") as f:
    json.dump([{"id": n, "username": n, "roles": r, "tenant": t, "groups": [], "active": True}
               for n, r, t in (("adm-a", ["tenant_admin"], A), ("root-adm", ["server_admin"], A))], f)


def inst(t, iid, **kw):
    return dict({"id": iid, "app_id": "demo", "app_name": "D", "version": "1.0", "channel": "production",
                 "container": "oaap-app-" + iid, "image": "x:1", "port": 8100, "svc_port": 80, "tenant": t,
                 "routes": [{"path": "/", "roles": ["user"]}]}, **kw)


reg = m.load_registry()
reg["instances"] = {"aa-x": inst(A, "i1"), "aa-y": inst(A, "i2"), "bb-y": inst(B, "i3"),
                    "aa-probe": inst(A, "i4", rehearsal={"of": "aa-y", "expires": "2099-01-01T00:00:00Z"})}
m.save_registry(reg)


def job(name, by="adm-a", **p):
    q = os.path.join(m.SPOOL_DIR, "queue")
    os.makedirs(q, exist_ok=True)
    rid = uuid.uuid4().hex
    with open(os.path.join(q, rid + ".json"), "w") as f:
        json.dump(dict(p, id=rid, instance=name, by=by), f)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        m.cmd_process_deploys(None)
    with open(os.path.join(m.SPOOL_DIR, "results", rid + ".json")) as f:
        return json.load(f)


links = lambda n: m.load_registry()["instances"][n].get("links") or []  # noqa: E731

print("=== links ===")
r = job("aa-x", action="link", op="add", target="bb-y")
fremd = r["message"]
ok("a tenant_admin gets no link to another tenant's app", not r["ok"] and not links("aa-x") and not WIRED, (r, WIRED))
r = job("aa-x", action="link", op="add", target="bb-gibts-nicht")
ok("and hears what an unknown name hears", not r["ok"]
   and r["message"].replace("bb-gibts-nicht", "bb-y") == fremd, (fremd, r))
r = job("aa-x", action="link", op="remove", target="bb-y")
r2 = job("aa-x", action="link", op="remove", target="bb-gibts-nicht")
ok("removing tells the two apart as little", not r["ok"]
   and r["message"].replace("bb-y", "#") == r2["message"].replace("bb-gibts-nicht", "#"), (r, r2))
r = job("aa-x", action="link", op="add", target="aa-y")
ok("inside the tenant it works as before", r["ok"] and links("aa-x") == ["aa-y"] and WIRED == [("aa-x", "aa-y")], r)
r = job("aa-x", action="link", op="remove", target="aa-y")
ok("and is taken back", r["ok"] and not links("aa-x") and CUT == [("aa-x", "aa-y")], (r, CUT))
r = job("aa-x", action="link", op="add", target="aa-probe")
ok("the worker refuses a rehearsal, like the command line", not r["ok"] and "rehearsal" in r["message"], r)
r = job("aa-x", by="root-adm", action="link", op="add", target="bb-y")
ok("server_admin may link across tenants (RFC-0016)", r["ok"] and links("aa-x") == ["bb-y"], r)
psrc = open(os.path.join(PLATFORM, "services", "portal", "app.py"), encoding="utf-8").read()
ok("the page offers only the instances its reader administers",
   '"link_candidates": sorted(n for n in visible_instances()' in psrc)

print("\n=== access ===")
row = lambda i, n, t: {"id": i, "instance": n, "tenant": t, "shape": "forward", "target": {}, "holder": "x"}  # noqa: E731
m.save_access({"deadbeef": row("deadbeef", "bb-y", B), "cafecafe": row("cafecafe", "aa-x", A)})
r = job("aa-x", action="access", op="close", ref="deadbeef")
ok("another instance's access stays open", not r["ok"] and "deadbeef" in m.load_access(), r)
r = job("aa-x", action="access", op="close", ref="cafecafe")
ok("one's own closes", r["ok"] and "cafecafe" not in m.load_access(), r)

print("\n=== package and build directory ===")


def man(**svc):
    return {"oaap_manifest": "0.1", "app": {"id": "demo", "name": "D", "version": "1.0.0", "type": "native"},
            "services": {"web": dict(svc, port=80)}, "routes": [{"path": "/", "roles": ["user"]}],
            "health": {"path": "/"}}


def refused(**svc):
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(err):
            m.validate_manifest(man(**svc))
        return ""
    except SystemExit:
        return err.getvalue()


for good in ({"build": "."}, {"build": "db"}, {"build": "./a/b"}, {"image": "nginx:1"},
             {"image": "ghcr.io/oaap-inst/x:1"}):
    ok(f"manifest takes {good}", refused(**good) == "", refused(**good))
for bad in ({"build": "/var/lib/oaap"}, {"build": "../x"}, {"build": "a/../../x"},
            {"image": "oaap-inst/bb-y:1.0"}, {"image": "docker.io/oaap-app/x:1"}, {"image": "oaap-prev/bb-y:prev"}):
    ok(f"manifest refuses {bad}", "services.web." in refused(**bad), refused(**bad))


def why(fn, *a):
    try:
        fn(*a)
        return ""
    except m.ArtifactRejected as e:
        return str(e)


root = tempfile.mkdtemp()
pkg, other = os.path.join(root, "pkg"), os.path.join(root, "pkg-andere")
os.makedirs(os.path.join(pkg, "sub"))
os.makedirs(other)
for d in (pkg, os.path.join(pkg, "sub"), other):
    with open(os.path.join(d, "Dockerfile"), "w") as f:
        f.write("# never use FROM oaap-inst/x here\nFROM python:3.12-slim AS b\nFROM nginx:1\nCOPY --from=b /a /a\n")
ok("a directory inside, and the root itself", not why(m.build_dir, pkg, "sub") and not why(m.build_dir, pkg, None)
   and not why(m.package_path, pkg, "", "p"), why(m.build_dir, pkg, "sub"))
ok("'..' and an absolute path leave it", "leaves the package" in why(m.build_dir, pkg, "../pkg-andere")
   and "leaves the package" in why(m.build_dir, pkg, other) and "leaves" in why(m.package_root, pkg, "../pkg-andere"))
if os.name == "posix":
    os.symlink(other, os.path.join(pkg, "tor"))
    ok("a link to the outside too", "leaves the package" in why(m.build_dir, pkg, "tor"))
    os.makedirs(os.path.join(pkg, "l"))
    os.symlink(os.path.join(other, "Dockerfile"), os.path.join(pkg, "l", "Dockerfile"))
    ok("and a Dockerfile that is one", "leaves the package" in why(m.build_dir, pkg, "l"))
for line in ("FROM oaap-inst/bb-y:1", "from --platform=linux/arm64 docker.io/oaap-app/x:1 as z",
             "FROM scratch\nCOPY --chown=1:1 --from=oaap-prev/bb-y:prev / /",
             "FROM alpine\nRUN --mount=type=bind,from=oaap-inst/bb-y:1,target=/m ls",
             "FROM alpine\nONBUILD COPY --from=oaap-inst/x:1 / /"):
    with open(os.path.join(pkg, "sub", "Dockerfile"), "w") as f:
        f.write(line + "\n")
    ok(f"refused: {line.splitlines()[-1][:60]}", "the image of an instance" in why(m.build_dir, pkg, "sub"),
       why(m.build_dir, pkg, "sub"))
src = open(m.__file__, encoding="utf-8").read()
ok("every build asks build_dir", src.count("with readable_context(build_dir(pkg,") == 2
   and "ctx = build_dir(pkg, s.get(\"build\"))" in src and 'os.path.join(pkg, s.get("build") or ".")) as' not in src)

print("\n=== the policy docker itself enforces ===")
pol = os.environ["EXPERIMENTAL_BUILDKIT_SOURCE_POLICY"]
rules = [x["selector"]["identifier"] for x in json.load(open(pol))["rules"] if x["action"] == "DENY"]
ok("the file lies beside appctl.py and names every prefix of an instance's image",
   os.environ["DOCKER_BUILDKIT"] == "1" and sorted(rules)
   == sorted(f"docker-image://docker.io/{p}*" for p in m.BUILT_IMAGE_PREFIXES + ("oaap-prev/",)), rules)
if not shutil.which("docker") or subprocess.run(["docker", "version"], capture_output=True).returncode:
    print("SKIP  real builds: no docker here")
else:
    ctx = tempfile.mkdtemp()
    with open(os.path.join(ctx, "s"), "w") as f:
        f.write("x")

    def build(tag, text, policy=True):
        with open(os.path.join(ctx, "Dockerfile"), "w") as f:
            f.write(text)
        env = dict(os.environ)
        if not policy:
            env.pop("EXPERIMENTAL_BUILDKIT_SOURCE_POLICY")
        return subprocess.run(["docker", "build", "-q", "--no-cache", "-t", tag, ctx], env=env,
                              capture_output=True, text=True).returncode == 0
    made = [f"{p}reach-test:1" for p in m.BUILT_IMAGE_PREFIXES + ("oaap-prev/",)]
    try:
        for t in made:
            ok(f"building {t} itself still works", build(t, "FROM scratch\nCOPY s /s\n"))
            v = f"ARG A={t[:6]}\nARG B={t[6:]}\nFROM ${{A}}${{B}}\nCOPY s /t\n"
            ok("control: without the policy a variable reaches it", build("reach-out:1", v, policy=False))
            ok("with it, it does not", not build("reach-out:1", v))
            ok("nor does COPY --from", not build("reach-out:1", f"FROM scratch\nCOPY --from={t} /s /t\n"))
        build("reach-on:1", f"FROM scratch\nCOPY s /q\nONBUILD COPY --from={made[0]} /s /t\n")
        ok("nor a base image's ONBUILD", not build("reach-out:1", "FROM reach-on:1\n"))
    finally:
        subprocess.run(["docker", "rmi", "-f", "reach-out:1", "reach-on:1", *made], capture_output=True)

print(f"\n{'ALL PASS' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)

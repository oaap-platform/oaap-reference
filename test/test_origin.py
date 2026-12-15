#!/usr/bin/env python3
"""A movable origin (RFC-0148 stages 1+2).

Covers: the address forms of both forge kinds, the fallback order, the
shipped store sources built from origin.json, the store list read from
another forge when its own does not answer, and the re-pointing of the
platform source in real git working copies -- the https addresses are
mapped onto local bare repositories with git's `insteadOf`, so the test
needs no network.

Run: python3 test/test_origin.py
"""
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = tempfile.mkdtemp(prefix="oaap-test-")
os.environ["OAAP_DATA_DIR"] = DATA
sys.path.insert(0, os.path.join(HERE, "..", "platform"))
sys.path.insert(0, os.path.join(HERE, "..", "platform", "services"))

import origin  # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {detail}")


def write_origin(forges):
    p = os.path.join(DATA, "origin.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"format": "oaap.origin/0.1", "forges": forges}, f)
    return p


print("=== the shipped origin.json ===")
shipped = origin.load()
ok("loads, primary first", shipped[0]["role"] == "primary", str(shipped))
ok("since the move the primary is oaap-platform",
   shipped[0]["base"] == "https://github.com/oaap-platform")
ok("MDJoerg stays known as the previous home",
   any(f["base"] == "https://github.com/MDJoerg" and f["role"] == "previous"
       for f in shipped), str(shipped))

print("\n=== address forms (§4.1) ===")
gh = {"id": "g", "kind": "github", "base": "https://github.com/acme", "role": "primary"}
fj = {"id": "f", "kind": "forgejo", "base": "https://git.example.org/oaap", "role": "mirror"}
ok("github raw", origin.url(gh, "raw", "oaap-store", "main", "oaap-store.json")
   == "https://raw.githubusercontent.com/acme/oaap-store/main/oaap-store.json")
ok("github archive", origin.url(gh, "archive", "oaap-docs")
   == "https://codeload.github.com/acme/oaap-docs/tar.gz/main")
ok("forgejo raw", origin.url(fj, "raw", "oaap-store", "main", "x.json")
   == "https://git.example.org/oaap/oaap-store/raw/branch/main/x.json")
ok("forgejo archive", origin.url(fj, "archive", "oaap-docs")
   == "https://git.example.org/oaap/oaap-docs/archive/main.tar.gz")
ok("same repository despite .git, slash and case",
   origin.same_repo("https://github.com/MDJoerg/oaap-reference.git",
                    "https://github.com/mdjoerg/oaap-reference/"))

print("\n=== order and checks ===")
p = write_origin([
    {"id": "old", "kind": "github", "base": "https://github.com/old", "role": "previous"},
    {"id": "nx", "kind": "github", "base": "https://github.com/nx", "role": "next"},
    {"id": "new", "kind": "github", "base": "https://github.com/new", "role": "primary"},
])
ok("fallback order primary, next, previous",
   [f["id"] for f in origin.load(p)] == ["new", "nx", "old"])
bad = write_origin([{"id": "a", "kind": "github", "base": "https://x/a", "role": "mirror"}])
try:
    origin.load(bad)
    ok("a set without primary is refused", False)
except origin.OriginError:
    ok("a set without primary is refused", True)
os.remove(bad)
missing = os.path.join(DATA, "nope.json")
ok("a missing file falls back to the built-in pair, new home first",
   [f["base"] for f in origin.load(missing)]
   == ["https://github.com/oaap-platform", "https://github.com/MDJoerg"])

print("\n=== an address at the previous home follows (stage 3) ===")
moved = write_origin([
    {"id": "new", "kind": "github", "base": "https://github.com/new", "role": "primary"},
    {"id": "old", "kind": "github", "base": "https://github.com/old", "role": "previous"},
])
fs = origin.load(moved)
there = lambda u: u in ("https://github.com/new/oaap-docs", "https://github.com/new/oaap-store")
ok("codeload follows",
   origin.follow("https://codeload.github.com/old/oaap-docs", fs, there)
   == "https://codeload.github.com/new/oaap-docs")
ok("raw follows with its path",
   origin.follow("https://raw.githubusercontent.com/old/oaap-store/main/x.json", fs, there)
   == "https://raw.githubusercontent.com/new/oaap-store/main/x.json")
ok("a repository that stayed behind keeps its address",
   origin.follow("https://codeload.github.com/old/oaap-root", fs, there) is None)
ok("a foreign address is left alone",
   origin.follow("https://codeload.github.com/acme/oaap-docs", fs, there) is None)
ok("an address already at the primary is left alone",
   origin.follow("https://codeload.github.com/new/oaap-docs", fs, there) is None)

print("\n=== shipped store sources come from origin.json ===")
import appctl  # noqa: E402
plat = next(s for s in appctl.SHIPPED_SOURCES if s["id"] == "oaap.platform")
ok("url is the list at the primary",
   plat["url"] == "https://raw.githubusercontent.com/oaap-platform/oaap-apps/main/oaap-store.json",
   plat["url"])
ok("urls name the previous home too",
   "https://raw.githubusercontent.com/MDJoerg/oaap-apps/main/oaap-store.json"
   in plat["urls"], str(plat["urls"]))
src, _ = appctl.migrate_source(
    {"url": "https://raw.githubusercontent.com/MDJoerg/oaap-store/main/oaap-store.json"})
ok("a pre-RFC-0012 entry at the old home is still recognised",
   src["id"] == "oaap.community", src["id"])

print("\n=== a store list read from another forge (§4.3) ===")
LIST = {"apps": [{"id": "demo", "package": {"git": "x"}}]}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/good.json":
            body = json.dumps(LIST).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{srv.server_address[1]}"
ship = {"id": "oaap.platform", "url": B + "/gone.json", "shipped": True,
        "shipped_url": B + "/gone.json",
        "shipped_urls": [B + "/gone.json", B + "/good.json"]}
ok("a shipped source falls back to its other address",
   appctl.read_source_list(ship) == LIST)
mine = dict(ship, url=B + "/my-own.json")
ok("an address the operator chose gets no fallback",
   appctl.read_source_list(mine) is None)
foreign = {"id": "x", "url": B + "/gone.json", "shipped_urls": [B + "/good.json"]}
ok("a source we did not ship gets no fallback",
   appctl.read_source_list(foreign) is None)
srv.shutdown()

print("\n=== reconcile keeps the address history ===")
os.makedirs(os.path.dirname(appctl.STORE_SOURCES), exist_ok=True)
appctl.save_sources([], [])
appctl.reconcile_shipped_sources()
cur = {s["id"]: s for s in appctl.load_sources()[0]}
ok("a new node records every shipped address",
   cur["oaap.platform"].get("shipped_urls") == plat["urls"],
   str(cur["oaap.platform"].get("shipped_urls")))
ok("reconcile is idempotent", appctl.reconcile_shipped_sources() == [])
# the move: a node that recorded the list at the old home (0.1.509/510)
old = "https://raw.githubusercontent.com/MDJoerg/oaap-apps/main/oaap-store.json"
srcs = appctl.load_sources()[0]
for s in srcs:
    if s["id"] == "oaap.platform":
        s.update(url=old, shipped_url=old, shipped_urls=[old], origin="MDJoerg / oaap-apps")
appctl.save_sources(srcs, [])
lines = appctl.reconcile_shipped_sources()
cur = {s["id"]: s for s in appctl.load_sources()[0]}
ok("after the move the stored URL follows to the new primary",
   cur["oaap.platform"]["url"].startswith(
       "https://raw.githubusercontent.com/oaap-platform/"), str(lines))
ok("and the old address stays in the history",
   old in cur["oaap.platform"].get("shipped_urls", []))
ok("the origin label follows too",
   cur["oaap.platform"].get("origin") == "oaap-platform / oaap-apps",
   str(cur["oaap.platform"].get("origin")))
srcs = appctl.load_sources()[0]
for s in srcs:
    if s["id"] == "oaap.platform":
        s["origin"] = "MDJoerg / oaap-apps"   # a node that moved with 0.1.511
appctl.save_sources(srcs, [])
appctl.reconcile_shipped_sources()
cur = {s["id"]: s for s in appctl.load_sources()[0]}
ok("a label left behind after the URL moved is caught up",
   cur["oaap.platform"].get("origin") == "oaap-platform / oaap-apps")
srcs = appctl.load_sources()[0]
for s in srcs:
    if s["id"] == "oaap.platform":
        s["origin"] = "Unser Team"
appctl.save_sources(srcs, [])
appctl.reconcile_shipped_sources()
cur = {s["id"]: s for s in appctl.load_sources()[0]}
ok("a label the operator wrote stays", cur["oaap.platform"].get("origin") == "Unser Team")

print("\n=== a destination at the previous home follows (stage 3) ===")
appctl.save_destinations({"t1": {
    "docs-origin": {"kind": "http", "target": {"direct": "https://codeload.github.com/MDJoerg/oaap-docs"},
                    "auth": {"type": "none"}},
    "own": {"kind": "http", "target": {"direct": "https://codeload.github.com/MDJoerg/oaap-root"},
            "auth": {"type": "none"}}}})
yes = lambda u: u == "https://github.com/oaap-platform/oaap-docs"
lines = appctl.follow_origin_targets(exists=yes)
d = appctl.load_destinations()["t1"]
ok("the help archive follows to oaap-platform",
   d["docs-origin"]["target"]["direct"] == "https://codeload.github.com/oaap-platform/oaap-docs",
   str(lines))
ok("a repository that stayed at MDJoerg keeps its target",
   d["own"]["target"]["direct"] == "https://codeload.github.com/MDJoerg/oaap-root")
ok("the transcript names the change", len(lines) == 1 and "docs-origin" in lines[0], str(lines))
ok("following is idempotent", appctl.follow_origin_targets(exists=yes) == [])

print("\n=== a package source at the previous home follows (stage 3) ===")
appctl.save_registry({"instances": {
    "studio": {"source": {"kind": "git", "url": "https://github.com/MDJoerg/oaap-apps",
                          "path": "apps/studio"}},
    "lokal": {"source": {"kind": "git", "url": "/home/oaap-admin/paket"}},
    "root": {"source": {"kind": "git", "url": "https://github.com/MDJoerg/oaap-root"}}},
    "retained": {}})
yes = lambda u: u == "https://github.com/oaap-platform/oaap-apps"
lines = appctl.follow_origin_targets(exists=yes)
inst = appctl.load_registry()["instances"]
ok("the instance's package source follows",
   inst["studio"]["source"]["url"] == "https://github.com/oaap-platform/oaap-apps", str(lines))
ok("its path stays", inst["studio"]["source"]["path"] == "apps/studio")
ok("a local package and a repository that stayed are left alone",
   inst["lokal"]["source"]["url"] == "/home/oaap-admin/paket"
   and inst["root"]["source"]["url"] == "https://github.com/MDJoerg/oaap-root")
ok("following package sources is idempotent",
   appctl.follow_origin_targets(exists=yes) == [])

print("\n=== re-pointing the platform source (§4.2) ===")
W = os.path.join(DATA, "git")
os.makedirs(W)


def git(*a, cwd=None):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True,
                          text=True, check=True).stdout.strip()


seed = os.path.join(W, "seed")
os.makedirs(seed)
git("init", "-q", "-b", "main", cwd=seed)
git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
    "--allow-empty", "-m", "one", cwd=seed)
rev = git("rev-parse", "--short", "HEAD", cwd=seed)
for owner in ("old", "new"):
    os.makedirs(os.path.join(W, owner))
    git("clone", "-q", "--bare", seed, os.path.join(W, owner, "oaap-reference"))
# map https://forge.test/<owner>/ onto the bare repositories
gitcfg = os.path.join(DATA, "gitconfig")
with open(gitcfg, "w") as f:
    f.write(f'[url "{W}/"]\n\tinsteadOf = https://forge.test/\n'
            f'[safe]\n\tdirectory = *\n')
os.environ["GIT_CONFIG_GLOBAL"] = gitcfg
src = os.path.join(W, "src")
git("clone", "-q", "https://forge.test/old/oaap-reference", src)
envf = os.path.join(DATA, ".env")
with open(envf, "w") as f:
    f.write("OAAP_PLATFORM_REPO=https://forge.test/old/oaap-reference\nX=1\n")

os.environ["OAAP_ORIGIN"] = write_origin([
    {"id": "old", "kind": "github", "base": "https://forge.test/old", "role": "primary"},
    {"id": "new", "kind": "github", "base": "https://forge.test/new", "role": "next"},
])
ok("while old is primary nothing moves",
   origin.repoint(src, envf, "main", rev) == [])

os.environ["OAAP_ORIGIN"] = write_origin([
    {"id": "new", "kind": "github", "base": "https://forge.test/new", "role": "primary"},
    {"id": "old", "kind": "github", "base": "https://forge.test/old", "role": "previous"},
])
lines = origin.repoint(src, envf, "main", rev)
ok("origin moves to the primary once it answers with the revision",
   git("config", "--get", "remote.origin.url", cwd=src)
   == "https://forge.test/new/oaap-reference", str(lines))
env = open(envf).read()
ok("OAAP_PLATFORM_REPO follows, other keys stay",
   "OAAP_PLATFORM_REPO=https://forge.test/new/oaap-reference" in env
   and "X=1" in env, env)
ok("and the transcript says so", any("moved" in ln for ln in lines), str(lines))
ok("a second run is quiet", origin.repoint(src, envf, "main", rev) == [])

# a primary that does not hold the installed revision is not taken
git("remote", "set-url", "origin", "https://forge.test/old/oaap-reference", cwd=src)
shutil.rmtree(os.path.join(W, "new", "oaap-reference"))
other = os.path.join(W, "other")
os.makedirs(other)
git("init", "-q", "-b", "main", cwd=other)
git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
    "--allow-empty", "-m", "elsewhere", cwd=other)
git("clone", "-q", "--bare", other, os.path.join(W, "new", "oaap-reference"))
lines = origin.repoint(src, envf, "main", rev)
ok("a primary without the installed revision is not taken",
   git("config", "--get", "remote.origin.url", cwd=src)
   == "https://forge.test/old/oaap-reference", str(lines))

shutil.rmtree(os.path.join(W, "new", "oaap-reference"))
lines = origin.repoint(src, envf, "main", rev)
ok("a primary that does not answer leaves origin alone and says so",
   git("config", "--get", "remote.origin.url", cwd=src)
   == "https://forge.test/old/oaap-reference"
   and any("does not answer" in ln for ln in lines), str(lines))

git("remote", "set-url", "origin", "https://mine.test/fork/oaap-reference", cwd=src)
lines = origin.repoint(src, envf, "main", rev)
ok("an operator's own address is left alone",
   git("config", "--get", "remote.origin.url", cwd=src)
   == "https://mine.test/fork/oaap-reference"
   and any("left alone" in ln for ln in lines), str(lines))

shutil.rmtree(DATA, ignore_errors=True)
print(f"\n{'ALL PASS' if not fails else str(fails) + ' FAILURES'}")
sys.exit(1 if fails else 0)

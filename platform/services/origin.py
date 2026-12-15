"""Where our repositories live -- one place for the address (RFC-0148).

Before this file, `github.com/MDJoerg` stood in update.sh, install.sh,
appctl.py's shipped store sources and a recipe. A move of the
repositories would have meant finding every copy, and a node only ever
fetched from the `origin` of its working copy: a new default in the code
never reached it (RFC-0148 §2).

Now `platform/origin.json` names the forges, ordered by role, and every
address is built here from a forge, a repository name, a ref and a path.
Read on the host (update.sh, migrate.sh, install.sh, appctl.py) with
nothing but the standard library: update.sh calls it before anything
else of the new version is trusted.

Roles:
  primary   where we push; the address a node should use
  mirror    carries the same repositories now
  next      announced target of a move; may not answer yet
  previous  carried them before; a node still pointing there is
            re-pointed to the primary once the primary answers

CLI (host side, no third-party modules):
  origin.py url <form> <repo> [ref] [path]    address at the primary
  origin.py urls <form> <repo> [ref] [path]   one per forge, fallback order
  origin.py repoint <working-copy> <env-file> <ref> [revision]
"""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_FILE = os.path.join(os.path.dirname(HERE), "origin.json")

# What a node falls back to if origin.json is missing (an older layout,
# a damaged copy): the home since the move (RFC-0148 stage 3), and the
# one before it, so a node still pointing there is recognised as ours.
BUILTIN = {
    "format": "oaap.origin/0.1",
    "forges": [{"id": "gh-oaap-platform", "kind": "github",
                "base": "https://github.com/oaap-platform", "role": "primary"},
               {"id": "gh-mdjoerg", "kind": "github",
                "base": "https://github.com/MDJoerg", "role": "previous"}],
}

ROLES = ("primary", "mirror", "next", "previous")
KINDS = ("github", "forgejo")
FORMS = ("repo", "raw", "archive", "browse")


class OriginError(ValueError):
    pass


def _check(doc):
    forges = doc.get("forges") if isinstance(doc, dict) else None
    if not isinstance(forges, list) or not forges:
        raise OriginError("origin: no forges")
    out, ids = [], set()
    for f in forges:
        if not isinstance(f, dict):
            raise OriginError("origin: a forge is not an object")
        fid, kind = str(f.get("id") or ""), f.get("kind")
        base = str(f.get("base") or "").rstrip("/")
        role = f.get("role")
        if not fid or fid in ids:
            raise OriginError(f"origin: forge id missing or twice: {fid!r}")
        if kind not in KINDS or role not in ROLES:
            raise OriginError(f"origin: forge {fid}: kind/role unknown")
        if not base.startswith("https://"):
            raise OriginError(f"origin: forge {fid}: base must be https")
        ids.add(fid)
        out.append({"id": fid, "kind": kind, "base": base, "role": role})
    if sum(1 for f in out if f["role"] == "primary") != 1:
        raise OriginError("origin: exactly one forge must be primary")
    return out


def load(path=None):
    """The forges, in fallback order: primary, mirror, next, previous.

    `OAAP_ORIGIN` (environment) names another file -- an operator's
    override for one node; it wins and no update moves it (§4.1).
    """
    path = path or os.environ.get("OAAP_ORIGIN") or DEFAULT_FILE
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        doc = BUILTIN
    forges = _check(doc)
    return sorted(forges, key=lambda f: ROLES.index(f["role"]))


def primary(forges=None):
    return next(f for f in (forges or load()) if f["role"] == "primary")


def _owner(forge):
    return forge["base"].rsplit("/", 1)[-1]


def _host(forge):
    return forge["base"].split("/", 3)[2]


def url(forge, form, repo, ref="main", path=""):
    """One address (RFC-0148 §4.1 table)."""
    base, path = forge["base"], path.lstrip("/")
    if form == "repo":
        return f"{base}/{repo}"
    if forge["kind"] == "github":
        own = _owner(forge)
        if form == "raw":
            return f"https://raw.githubusercontent.com/{own}/{repo}/{ref}/{path}"
        if form == "archive":
            return f"https://codeload.github.com/{own}/{repo}/tar.gz/{ref}"
        if form == "browse":
            return f"{base}/{repo}/blob/{ref}/{path}"
    else:
        if form == "raw":
            return f"{base}/{repo}/raw/branch/{ref}/{path}"
        if form == "archive":
            return f"{base}/{repo}/archive/{ref}.tar.gz"
        if form == "browse":
            return f"{base}/{repo}/src/branch/{ref}/{path}"
    raise OriginError(f"origin: unknown form {form!r}")


def raw_prefix(forge, repo):
    """What every raw file of `repo` at `forge` starts with, any ref."""
    if forge["kind"] == "github":
        return f"https://raw.githubusercontent.com/{_owner(forge)}/{repo}/"
    return f"{forge['base']}/{repo}/raw/"


def urls(form, repo, ref="main", path="", forges=None):
    """The address at every forge, primary first, no repeats."""
    out = []
    for f in forges or load():
        u = url(f, form, repo, ref, path)
        if u not in out:
            out.append(u)
    return out


def _prefixes(forge):
    """The address beginnings a forge hands out, each with the repo next."""
    if forge["kind"] == "github":
        own = _owner(forge)
        return [f"https://codeload.github.com/{own}/",
                f"https://raw.githubusercontent.com/{own}/",
                forge["base"] + "/"]
    return [forge["base"] + "/"]


def _answers(url, timeout=10):
    import urllib.request
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200 <= r.status < 400
    except Exception:
        return False


def follow(address, forges=None, exists=_answers):
    """An address at a `previous` forge, written for the primary -- or None.

    Only between forges of the same kind (the address forms differ
    otherwise), and only when the repository answers at the primary: a
    repository that stayed behind (oaap-root, a private one) keeps its
    old address.
    """
    forges = forges or load()
    prim = primary(forges)
    for f in forges:
        if f["role"] != "previous" or f["kind"] != prim["kind"]:
            continue
        for old, new in zip(_prefixes(f), _prefixes(prim)):
            if not address.startswith(old):
                continue
            rest = address[len(old):]
            repo = rest.split("/", 1)[0]
            if repo.endswith(".git"):
                repo = repo[:-4]
            if not repo or not exists(url(prim, "repo", repo)):
                return None
            return new + rest
    return None


def same_repo(a, b):
    """Two clone addresses name the same repository (case, .git, slash)."""
    def norm(u):
        u = str(u or "").strip().rstrip("/")
        if u.endswith(".git"):
            u = u[:-4]
        return u.lower()
    return bool(a) and norm(a) == norm(b)


def forge_of(clone_url, repo, forges=None):
    """The forge whose address for `repo` is `clone_url`, or None."""
    for f in forges or load():
        if same_repo(clone_url, url(f, "repo", repo)):
            return f
    return None


# ------------------------------------------------- re-pointing (§4.2)

def _git(src, *args, check=True):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    return subprocess.run(
        ["git", "-c", f"safe.directory={src}", "-C", src, *args],
        capture_output=True, text=True, env=env, check=check, timeout=120)


def _set_env(env_file, key, value):
    try:
        with open(env_file, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return False
    hit = False
    for i, line in enumerate(lines):
        if line.startswith(key + "="):
            lines[i], hit = f"{key}={value}", True
    if not hit:
        lines.append(f"{key}={value}")
    tmp = env_file + ".origin-tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(tmp, os.stat(env_file).st_mode & 0o7777)
    os.replace(tmp, env_file)
    return True


def repoint(src, env_file, ref="main", revision="", repo="oaap-reference"):
    """Move the platform's recorded source away from a `previous` forge.

    Only when (a) the working copy's `origin` is the address of a forge
    this version marks `previous`, and (b) the primary answers and holds
    the installed revision -- the fast-forward rule that already governs
    every update (oaap.core.updates §2.2). An `origin` that is in no
    forge of the set was chosen by the operator and is left alone.
    Returns lines for the update transcript; quiet when nothing to do.
    """
    forges = load()
    prim = primary(forges)
    target = url(prim, "repo", repo)
    if not os.path.isdir(os.path.join(src, ".git")):
        return []
    # the stored value, not `remote get-url` (that applies insteadOf)
    cur = _git(src, "config", "--get", "remote.origin.url", check=False).stdout.strip()
    if not cur or same_repo(cur, target):
        return []
    was = forge_of(cur, repo, forges)
    if was is None:
        return [f"Platform source {cur} is not one of our addresses -- "
                "left alone (chosen on this node)."]
    if was["role"] != "previous":
        return []
    probe = f"refs/oaap-origin/{ref}"
    got = _git(src, "fetch", "--quiet", target, f"+{ref}:{probe}", check=False)
    if got.returncode != 0:
        return [f"Platform source still {cur}; the new address {target} "
                "does not answer yet -- trying again at the next update."]
    if revision:
        anc = _git(src, "merge-base", "--is-ancestor", revision, probe,
                   check=False)
        if anc.returncode != 0:
            _git(src, "update-ref", "-d", probe, check=False)
            return [f"Platform source still {cur}: {target} does not hold "
                    f"the installed revision {revision} -- left alone."]
    _git(src, "update-ref", "-d", probe, check=False)
    _git(src, "remote", "set-url", "origin", target)
    _set_env(env_file, "OAAP_PLATFORM_REPO", target)
    return [f"Platform source moved: {cur} -> {target} (RFC-0148)."]


def main(argv):
    if len(argv) >= 3 and argv[0] in ("url", "urls"):
        form, repo = argv[1], argv[2]
        ref = argv[3] if len(argv) > 3 else "main"
        path = argv[4] if len(argv) > 4 else ""
        if argv[0] == "url":
            print(url(primary(), form, repo, ref, path))
        else:
            print("\n".join(urls(form, repo, ref, path)))
        return 0
    if len(argv) >= 4 and argv[0] == "repoint":
        rev = argv[4] if len(argv) > 4 else ""
        for line in repoint(argv[1], argv[2], argv[3], rev):
            print(line)
        return 0
    print(__doc__.split("CLI", 1)[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

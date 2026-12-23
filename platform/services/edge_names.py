"""Which names get a certificate (oaap.core.gateway 0.2.38, 0.1.549).

An edge obtains certificates per requested name. Until 0.1.548 it said yes
to EVERY name below a routed host, so a scanner asking for invented names
could use up the CA's weekly quota (Let's Encrypt: 50 new certificates per
registered domain in 168 h) and a real new address got none -- measured on
oaap-demo 2026-12-23. Now the edge asks the node behind it: does this name
exist with you?

Shared by the host (writes the name lists, measures) and the portal
(answers and asks). Pure rules plus the few commands named here; no Flask.
"""
import glob
import ipaddress
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

SERVED_FILE = "served-names.json"        # apps/: names this node's gateway serves
CERTS_FILE = "edge-certs.json"           # apps/: names the edge holds a certificate for
ASK_PATH = "/edge/serves"
ASK_TIMEOUT = 3
WEEK = 168 * 3600
QUOTA = 50                               # Let's Encrypt, per registered domain and WEEK
QUOTA_WARN = 40
MISSING_MAX = 40                         # refused names looked at per domain
GATEWAY_CONTAINER = "oaap-gateway-1"
# A site this node forwards elsewhere is not one it serves.
NOT_SERVED = ("edge.caddy",)

NAME_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+"
                     r"[a-z]([a-z0-9-]{0,61}[a-z0-9])?$")


def clean(domain):
    """The name in lower case, or '' when it is none we would ever ask for."""
    d = (domain or "").strip().lower().rstrip(".")
    return d if NAME_RE.match(d) else ""


# --- the node behind the edge: what do I serve? ----------------------------

def site_names(text):
    """Host names in the site headers of one generated gateway file. No
    wildcard: an exposure's name is decided by the live exposure."""
    out = set()
    for line in (text or "").splitlines():
        if not line.endswith("{") or line[:1] in ("\t", " ", "#", "@", "(", "{"):
            continue
        for part in line[:-1].split(","):
            host = re.sub(r"^https?://", "", part.strip()).split("/")[0]
            host = clean(re.sub(r":\d+$", "", host))
            if host:
                out.add(host)
    return out


def served_names(sites_dir):
    names = set()
    for path in sorted(glob.glob(os.path.join(sites_dir, "*.caddy"))):
        if os.path.basename(path) in NOT_SERVED:
            continue
        try:
            with open(path, encoding="utf-8") as f:
                names |= site_names(f.read())
        except OSError:
            continue
    return sorted(names)


def _write(path, data):
    try:
        with open(path, encoding="utf-8") as f:
            if json.load(f) == data:
                return False
    except (OSError, ValueError):
        pass
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)
    return True


def write_served(sites_dir, apps_dir):
    """The list the portal answers from. Read from the very files the
    gateway runs with, so it cannot say anything else than the gateway."""
    if not os.path.isdir(apps_dir):
        return False
    return _write(os.path.join(apps_dir, SERVED_FILE), {"names": served_names(sites_dir)})


def load_names(apps_dir, file_name):
    """The names, or None when there is no readable list."""
    try:
        with open(os.path.join(apps_dir, file_name), encoding="utf-8") as f:
            names = json.load(f)["names"]
        return set(names) if isinstance(names, list) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def is_edge(peer, edge):
    """Is this peer the configured edge? Same reading as Caddy's
    `remote_ip`: an address or a range."""
    try:
        return ipaddress.ip_address(peer or "") in ipaddress.ip_network(edge or "", strict=False)
    except ValueError:
        return False


# --- the edge: ask, then decide --------------------------------------------

def route_for(domain, routes):
    """The most specific route this name lies under, or None."""
    best = None
    for r in routes or []:
        h = (r.get("host") or "").lower()
        if h and (domain == h or domain.endswith("." + h)):
            if best is None or len(h) > len(best["host"]):
                best = r
    return best


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def ask_target(route, domain, timeout=ASK_TIMEOUT):
    """(answer, why): True / False as the node behind says, None when it
    gave no usable answer -- `silent` (not reached, or cannot tell) or
    `old` (it answered, but does not know the question: before 0.1.549)."""
    url = (f"http://{route['target']}:{route.get('port', 80)}{ASK_PATH}?"
           + urllib.parse.urlencode({"domain": domain}))
    try:
        with _opener.open(url, timeout=timeout) as r:
            body = json.loads(r.read(4096).decode("utf-8"))
        if isinstance(body, dict) and isinstance(body.get("serves"), bool):
            return body["serves"], "answered"
        return None, "old"
    except urllib.error.HTTPError as e:
        return None, "silent" if e.code >= 500 else "old"
    except (OSError, ValueError) as e:
        return None, "old" if isinstance(e, ValueError) else "silent"


def approve(domain, routes, held, ask=ask_target):
    """May a certificate be used or fetched for this name? -> (bool, why).

    The gateway also asks before it LOADS a certificate it already has, so
    a node that is briefly away must not take its addresses' certificates
    with it: with no answer, a name that has one keeps it. A NEW name
    without an answer gets none.
    """
    name = clean(domain)
    route = route_for(name, routes) if name else None
    if route is None:
        return False, "not an edge-routed name"
    answer, why = ask(route, name)
    if answer is None:
        if name in (held or ()):
            return True, f"{route['host']}: no answer ({why}), certificate exists"
        return False, f"{route['host']}: no answer ({why}), no new certificate"
    return (True, "served") if answer else (False, "no such name there")


# --- what the host measures (oaap status) ----------------------------------

def _sh(cmd, timeout=60):
    """stdout and stderr (a container's log uses both), '' on failure."""
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""


def cert_births(data_dir, run=_sh):
    """{name: when its first certificate came}. The folder is made once and
    renewals write into it, so its birth is the NEW certificate -- the only
    kind the quota counts. 0 where the file system does not know."""
    dirs = [d for d in glob.glob(os.path.join(
        data_dir, "data/gateway/caddy-data/caddy/certificates/*acme-v02*/*"))
        if os.path.isdir(d)]
    out = {}
    for i in range(0, len(dirs), 500):
        for line in run(["stat", "-c", "%W %n"] + dirs[i:i + 500]).splitlines():
            birth, _, path = line.partition(" ")
            if path:
                out[os.path.basename(path)] = int(birth) if birth.isdigit() else 0
    return out


REFUSED_RE = re.compile(r'too many certificates \(\d+\) already issued for \\*"([a-z0-9.-]+)')


def refusals(log):
    """What the CA refused for the quota: {registered domain: [names]}."""
    out = {}
    for line in (log or "").splitlines():
        m = REFUSED_RE.search(line)
        if not m:
            continue
        try:
            name = json.loads(line).get("identifier") or ""
        except (ValueError, AttributeError):
            name = ""
        names = out.setdefault(m.group(1), set())
        if name:
            names.add(name)
    return {k: sorted(v) for k, v in out.items()}


def facts(data_dir, external, routes, run=_sh, ask=ask_target, now=None):
    """The block `certificates` of the care file, and on an edge the list
    of names that hold a certificate. None on a node that fetches none."""
    apps_dir = os.path.join(data_dir, "apps")
    births = cert_births(data_dir, run)
    if not births and not routes:
        return None
    now = now or time.time()
    if routes and os.path.isdir(apps_dir):
        _write(os.path.join(apps_dir, CERTS_FILE), {"names": sorted(births)})
    bases = {r["host"].lower() for r in routes or []} | ({external.lower()} if external else set())
    # one group per outermost configured host: a routed name below the
    # node's own shares its registered domain, so it shares the quota
    outer = {b for b in bases if not any(b != o and b.endswith("." + o) for o in bases)}
    fresh = {b: 0 for b in sorted(outer)}
    for name, birth in births.items():
        if birth and now - birth < WEEK:
            for b in outer:
                if name == b or name.endswith("." + b):
                    fresh[b] += 1
    targets = {r["host"]: ask(r, r["host"])[1] for r in routes or []}

    def missing(name):
        """Still without a certificate, and not a name nobody serves."""
        r = route_for(name, routes)
        if name in births:
            return False
        return not (r and targets[r["host"]] == "answered" and ask(r, name)[0] is False)

    ref = {}
    for dom, names in refusals(
            run(["docker", "logs", "--since", "24h", GATEWAY_CONTAINER])).items():
        names = [n for n in names[:MISSING_MAX] if missing(n)]
        if names:
            ref[dom] = names
    return {"new": fresh,
            "countable": not births or any(births.values()),
            "refused": {k: {"count": len(v), "names": v[:3]} for k, v in ref.items()},
            "targets": targets}


def lines(block, de=False):
    """[(state, text)] for `oaap status` and the portal; [] when none."""
    if not block:
        return []
    out = []
    for dom, r in sorted((block.get("refused") or {}).items()):
        names = ", ".join(r.get("names") or [])
        more = r.get("count", 0) - len(r.get("names") or [])
        names += (f" (+{more})" if more > 0 else "")
        out.append(("warn", (
            f"Zertifikate: Let's Encrypt lehnte in den letzten 24 Stunden neue für {dom} ab "
            f"(Wochengrenze {QUOTA}). Ohne Zertifikat: {names or 'siehe Log'}. "
            "Es wird von selbst weiter versucht, vorhandene Adressen sind nicht betroffen.") if de else (
            f"Certificates: Let's Encrypt REFUSED new ones for {dom} in the last 24 h "
            f"(weekly limit {QUOTA}). Without one: {names or 'see the log'}. "
            "Retried by itself; existing addresses are not affected.")))
    for host, st in sorted((block.get("targets") or {}).items()):
        if st == "answered":
            continue
        why = (("kennt die Frage nicht, dort bitte: sudo oaap update" if de else
                "does not know the question; there: sudo oaap update") if st == "old" else
               ("antwortet nicht" if de else "does not answer"))
        out.append(("warn", (
            f"Zertifikate: Der Knoten hinter {host} {why}. Bis dahin gibt es dort keine neuen.") if de else (
            f"Certificates: the node behind {host} {why}. Until then no new ones there.")))
    new = block.get("new") or {}
    if new and block.get("countable", True):
        full = max(new.values()) >= QUOTA_WARN
        text = ", ".join(f"{n}/{QUOTA} {h}" for h, n in sorted(new.items()))
        out.append(("warn" if full else "ok", (
            f"Zertifikate: neu in 7 Tagen {text}" if de else
            f"Certificates: new in 7 days {text}")))
    return out

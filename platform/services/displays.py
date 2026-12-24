"""A display: a screen that reaches one address of one app (RFC-0159 §14).

Shared: appctl checks the manifest block `display` (0.36) and writes the
site header, identity keeps the open pairings and judges the session, the
portal shows the page that pairs. Pure apart from `Pairings`, which holds
the open pairings of one node in one small file every worker shares.
"""
import hashlib
import hmac
import re
import secrets
import sqlite3
import threading

import app_apis

PREFIX = "display:"                  # display:<instance>.<key id>, a machine principal
SITE_HEADER = "X-OAAP-Site-Display"  # the gateway's word to identity, on /auth/* only
HEADER = "X-OAAP-Terminal"           # what an app learns: display:<id> | workplace:<id>
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"   # as devices.py (identity 2.17)
CODE_LEN = 8
CODE_TTL = 300                       # one code, five minutes
SCREEN_WAIT = 1800                   # then the page waits for a tap
COLLECT_TTL = 300                    # a paired screen has this long to collect
TRIES = 3
PER_CLIENT, PER_NODE = 10, 200
PLACE_MAX = 80
DAYS_DEFAULT, DAYS_MAX = 365, 365
INSTANCE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
ORIGIN_RE = re.compile(r"^https?://[a-z0-9.-]{1,253}(:[0-9]{1,5})?$")


# ---- the manifest (appctl) ---------------------------------------------------

def declaration_error(m):
    """One sentence for what is wrong with `display:`, '' when nothing is."""
    if "display" not in m:
        return ""
    d = m.get("display")
    if not isinstance(d, dict) or set(d) != {"path", "choose"}:
        return "display: an object with 'path' and 'choose'"
    for k in ("path", "choose"):
        why = app_apis.path_error(d[k])
        if why:
            return f"display.{k}: {why}"
        r = app_apis.route_of(m.get("routes"), d[k])
        roles = r.get("roles") if r else None
        if not isinstance(roles, list) or "user" not in roles or "public" in roles \
                or r.get("may_be_public"):
            return f"display.{k}: '{d[k]}' must lie under a route that asks for the role user"
    if app_apis.under(d["choose"], d["path"]):
        return "display.choose lies below display.path: a person picks the view, a display does not"
    return ""


def display_of(m):
    """The block for the instance record, {} without a (valid) one."""
    if declaration_error(m) or not m.get("display"):
        return {}
    return {"path": m["display"]["path"], "choose": m["display"]["choose"]}


def site_value(instance, d):
    """The value of SITE_HEADER for one instance, '' when it has no displays."""
    if not isinstance(d, dict) or not INSTANCE_RE.match(str(instance or "")) \
            or app_apis.path_error(d.get("path")) or app_apis.path_error(d.get("choose")):
        return ""
    return f"{instance} {d['path']} {d['choose']}"


def site_parse(value):
    """{instance, path, choose} from SITE_HEADER, or None."""
    p = str(value or "").split(" ")
    if len(p) != 3 or site_value(p[0], {"path": p[1], "choose": p[2]}) != value:
        return None
    return {"instance": p[0], "path": p[1], "choose": p[2]}


def view_error(view, prefix):
    """'' when a display may be given `view`: an address BELOW the prefix."""
    if app_apis.path_error(view):
        return "Diese Ansicht hat keine gültige Adresse."
    if view == prefix or not app_apis.under(view, prefix):
        return "Diese Ansicht ist nicht für Bildschirme vorgesehen."
    return ""


# ---- the open pairings (identity) --------------------------------------------

def normal_code(code):
    return "".join(ch for ch in str(code or "").upper() if ch in CODE_ALPHABET)


class TooMany(Exception):
    pass


class Pairings:
    """The open pairings of this node. In shared memory, so a restart forgets
    them; hashes only, keyed with the session secret: three digits have no
    strength of their own."""

    COLS = ("sid", "code", "digits", "instance", "tenant", "path", "choose",
            "origin", "ip", "created", "expires", "tries", "kid")

    def __init__(self, path, secret):
        self.path = path
        self._key = hashlib.sha256(b"oaap-display|" + (
            secret if isinstance(secret, bytes) else str(secret).encode())).digest()
        self._lock = threading.Lock()

    def _h(self, *parts):
        return hmac.new(self._key, "|".join(parts).encode(), hashlib.sha256).hexdigest()

    def _tx(self, fn):
        """One transaction on a connection of its own: no fork, no thread
        ever shares one, and pairing is rare."""
        with self._lock:
            db = sqlite3.connect(self.path, timeout=3, isolation_level=None)
            try:
                db.execute("CREATE TABLE IF NOT EXISTS pairing (sid TEXT PRIMARY KEY, "
                           "code TEXT UNIQUE, digits TEXT, instance TEXT, tenant TEXT, path TEXT, "
                           "choose TEXT, origin TEXT, ip TEXT, created REAL, expires REAL, "
                           "tries INTEGER, kid TEXT)")
                db.execute("BEGIN IMMEDIATE")
                try:
                    out = fn(db)
                except BaseException:
                    db.execute("ROLLBACK")
                    raise
                db.execute("COMMIT")
                return out
            finally:
                db.close()

    def _row(self, db, where, arg, now):
        r = db.execute(f"SELECT {', '.join(self.COLS)} FROM pairing WHERE {where} = ? "
                       "AND expires > ?", (arg, now)).fetchone()
        return dict(zip(self.COLS, r)) if r else None

    def start(self, site, tenant, origin, ip, now, old=""):
        """(sid, code, digits) of a new pairing; `old` is the one it replaces."""
        sid, digits = secrets.token_urlsafe(32), f"{secrets.randbelow(1000):03d}"
        # the digits are checked by whoever knows the code, not the secret:
        # their hash is bound to the row, whose key is the hashed secret
        row = self._h("sid", sid)

        def tx(db):
            db.execute("DELETE FROM pairing WHERE expires <= ? OR sid = ?",
                       (now, self._h("sid", old)))
            n = db.execute("SELECT COUNT(*) FROM pairing").fetchone()[0]
            mine = db.execute("SELECT COUNT(*) FROM pairing WHERE ip = ?", (ip,)).fetchone()[0]
            if n >= PER_NODE or mine >= PER_CLIENT:
                raise TooMany()
            while True:
                code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
                try:
                    db.execute("INSERT INTO pairing VALUES (?,?,?,?,?,?,?,?,?,?,?,0,'')", (
                        row, self._h("code", code), self._h("digits", row, digits),
                        site["instance"], tenant, site["path"], site["choose"], origin, ip,
                        now, now + CODE_TTL))
                    return code
                except sqlite3.IntegrityError:
                    continue
        return sid, self._tx(tx), digits

    def by_code(self, code, now):
        """The open pairing of a code, or None (used, expired, unknown)."""
        h = self._h("code", normal_code(code))
        r = self._tx(lambda db: self._row(db, "code", h, now))
        return r if r and not r["kid"] else None

    def claim(self, code, digits, now):
        """(row, 0) and the pairing is ours; (None, tries left) for wrong
        digits; (None, 0) when there is no such open pairing (any more)."""
        h = self._h("code", normal_code(code))

        def tx(db):
            r = self._row(db, "code", h, now)
            if not r or r["kid"]:
                return None, 0
            if not hmac.compare_digest(r["digits"], self._h("digits", r["sid"], str(digits))):
                left = TRIES - r["tries"] - 1
                if left <= 0:
                    db.execute("DELETE FROM pairing WHERE sid = ?", (r["sid"],))
                    return None, 0
                db.execute("UPDATE pairing SET tries = tries + 1 WHERE sid = ?", (r["sid"],))
                return None, left
            db.execute("UPDATE pairing SET kid = '?', expires = ? WHERE sid = ?",
                       (now + COLLECT_TTL, r["sid"]))
            return r, 0
        return self._tx(tx)

    def finish(self, row, kid):
        """The key of a claimed pairing; '' gives the pairing up."""
        if kid:
            self._tx(lambda db: db.execute("UPDATE pairing SET kid = ? WHERE sid = ?",
                                           (kid, row["sid"])))
        else:
            self._tx(lambda db: db.execute("DELETE FROM pairing WHERE sid = ?", (row["sid"],)))

    def collect(self, sid, now):
        """What the screen gets: ('open', ''), ('paired', key id) ONCE, or
        ('gone', '')."""
        h = self._h("sid", str(sid or ""))

        def tx(db):
            r = self._row(db, "sid", h, now)
            if not r:
                return "gone", ""
            if r["kid"] in ("", "?"):
                return "open", ""
            db.execute("DELETE FROM pairing WHERE sid = ?", (h,))
            return "paired", r["kid"]
        return self._tx(tx)

    def drop(self, sid):
        self._tx(lambda db: db.execute("DELETE FROM pairing WHERE sid = ?",
                                       (self._h("sid", str(sid or "")),)))

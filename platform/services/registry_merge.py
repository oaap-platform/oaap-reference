"""Two writers, one registry: save what I changed, not what I read.

appctl reads registry.json, works -- an install builds an image in
between, minutes even -- and writes it back. Until 0.1.577 it wrote the
WHOLE copy it had read, so whatever another process had saved meanwhile
was undone without a word: on oaap-test (2026-12-28) a restriction to a
group, set during another app's install, was gone afterwards, and an app
installed at the same time ran without a record.

A lock around the work would make every portal click wait for a build.
So the copy remembers what it looked like when it was read (Reg.base),
and saving is a three-way merge under a short lock: my changes against
that base, applied to what the file says NOW.

  * I did not touch it        -> what the file says now stays
  * I changed it              -> mine
  * both changed it           -> dicts key by key, anything else: mine
  * I deleted it              -> gone
  * somebody else removed the instance I changed
                              -> it stays removed, except when I just
                                 installed it (`owner`): its container runs

An instance is followed by its id, not by its key: a rename moves the
record, and what others changed under the old key moves along. The same
key with ANOTHER id is another instance; my change does not reach it.

Pure functions, no I/O: appctl holds the lock and writes the file.
"""
import copy

_NO = object()


class Reg(dict):
    """The registry as read. `base` is a private copy of that moment; a
    plain dict (a test, a restore) has none and is written as it is."""
    base = None


def loaded(doc):
    reg = Reg(doc)
    reg.base = copy.deepcopy(doc)
    return reg


# Lists that are switches: every act puts one entry in or takes one out, so
# two acts at once are both meant (0.1.580: a right taken from an app came
# back because another one was given in the same moment). Everything under
# `granted` is one too. Any other list is ONE decision -- the groups an app
# is shown to -- and a union of two would be nobody's.
SWITCHES = {"tenant_admin_may", "app_templates_blocked", "aliases", "instance_rights",
            "links", "disk_grants"}


def _switches(base, mine, now):
    """My entries put in and taken out, on top of what is there now."""
    b = [] if base is _NO else base
    out = [x for x in now if x in mine or x not in b]
    out += [x for x in mine if x not in b and x not in now]
    if all(isinstance(x, str) for x in [*mine, *now]) \
            and mine == sorted(mine) and now == sorted(now):
        out.sort()
    return out


def _ident(rows):
    """{identity: row} of a list of records, or None when it is not one."""
    for f in ("id", "slug", "host", "name", "label"):
        if all(isinstance(r, dict) and isinstance(r.get(f), str) for r in rows):
            got = {r[f]: r for r in rows}
            if len(got) == len(rows):
                return got
    return None


def three(base, mine, now, rows=False, switch=False):
    """One value. _NO stands for 'not there'. `rows`: a list of records
    (each with an id, slug, name ...) is merged record by record, and a
    part somebody else took away stays away. Not for the registry, where
    a missing part can mean "open" (visibility)."""
    if mine is _NO and base is _NO:
        return now
    if mine is not _NO and base is not _NO and mine == base:
        return now
    if switch and isinstance(mine, list) and isinstance(now, list) \
            and (base is _NO or isinstance(base, list)):
        return _switches(base, mine, now)
    if isinstance(mine, dict) and isinstance(now, dict):
        b = base if isinstance(base, dict) else {}
        out = {}
        for k in [*now, *(k for k in mine if k not in now)]:
            v = three(b.get(k, _NO), mine.get(k, _NO), now.get(k, _NO), rows,
                      "granted" if "granted" in (switch, k) else k in SWITCHES)
            if v is not _NO:
                out[k] = v
        return out
    if rows and now is _NO and isinstance(base, dict) and isinstance(mine, dict):
        return _NO             # withdrawn meanwhile (a permission, a domain): it stays so
    if rows and mine != now and all(isinstance(x, list) for x in (base, mine, now)):
        f = [_ident(x) for x in (base, mine, now)]
        if None not in f:
            return list(store(*f, 1).values())
    return mine


def store(base, mine, now, depth):
    """A file of records (0.1.578: tenants, destinations, keys, ...). They
    lie `depth` keys deep: tenants 1 ({id: record}), destinations 2
    ({tenant: {name: record}}); 0 means the file itself is one record.

    Other than in the registry, one key is one record: whoever removed it
    meanwhile is right (a daily check never brings back a tenant), and one
    both sides made new is the later one whole, never a mixture."""
    if depth <= 0:
        return three(base, mine, now, True)
    out = {}
    for k in [*now, *(k for k in mine if k not in now)]:
        b, m, n = (d.get(k, _NO) for d in (base, mine, now))
        inner = depth > 1 and all(isinstance(x, dict) or x is _NO for x in (b, m, n))
        if m == b:                                   # not mine to say
            v = n
        elif inner:
            v = store(*({} if x is _NO else x for x in (b, m, n)), depth - 1)
            if not v and (m is _NO or n is _NO):
                v = _NO
        elif m is _NO or b is _NO:                   # I removed it / I made it
            v = m
        elif n is _NO:                               # somebody else removed it
            v = _NO if isinstance(m, dict) else m
        else:
            v = three(b, m, n, True)
        if v is not _NO:
            out[k] = v
    return out


def _find(instances, key, iid):
    """The record of this instance: under its key, else wherever its id is."""
    rec = instances.get(key)
    if rec is not None and (not iid or not rec.get("id") or rec.get("id") == iid):
        return key, rec
    if iid:
        for k, r in instances.items():
            if r.get("id") == iid:
                return k, r
    return key, _NO


def _instances(base, mine, now, owner):
    out, taken = {}, set()
    for key, rec in mine.items():
        iid = rec.get("id")
        bkey, b = _find(base, key, iid)
        nkey, n = _find(now, key, iid)
        if n is not _NO:
            taken.add(nkey)
            # renamed by me: my key; renamed by somebody else: theirs
            out[key if key != bkey else nkey] = three(b, rec, n)
        elif key == owner or b is _NO:
            out[key] = rec                 # new, or just installed by me
        # else: removed by somebody else meanwhile -- it stays removed
    for key, rec in now.items():
        if key in taken:
            continue
        bkey, b = _find(base, key, rec.get("id"))
        if b is _NO:
            out.setdefault(key, rec)       # came while I worked
        # else: it was there when I read and is not in mine: I removed it
    return out


def merge(base, mine, now, owner=None):
    """What to write: my changes since `base` on top of `now`."""
    rest = lambda d: {k: v for k, v in d.items() if k != "instances"}  # noqa: E731
    out = three(rest(base), rest(mine), rest(now))
    inst = _instances(base.get("instances") or {}, mine.get("instances") or {},
                      now.get("instances") or {}, owner)
    # the order people know from `oaap app list`: the file's, new ones last
    order = [k for k in (now.get("instances") or {}) if k in inst]
    merged = {k: inst[k] for k in [*order, *(k for k in inst if k not in order)]}
    return {"instances": merged, **out}


def into(dst, src):
    """Make dst say what src says, keeping dst's own dicts: callers hold
    `inst = reg["instances"][name]` across a save and change it again."""
    for k in [k for k in dst if k not in src]:
        del dst[k]
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            if dst[k] is not v:
                into(dst[k], v)
        elif k not in dst or dst[k] != v:
            dst[k] = copy.deepcopy(v)
    return dst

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


def three(base, mine, now):
    """One value. _NO stands for 'not there'."""
    if mine is _NO and base is _NO:
        return now
    if mine is not _NO and base is not _NO and mine == base:
        return now
    if isinstance(mine, dict) and isinstance(now, dict):
        b = base if isinstance(base, dict) else {}
        out = {}
        for k in [*now, *(k for k in mine if k not in now)]:
            v = three(b.get(k, _NO), mine.get(k, _NO), now.get(k, _NO))
            if v is not _NO:
                out[k] = v
        return out
    return mine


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

"""A tenant's own content (RFC-0161 stage 2, oaap.apps.runtime 2.55.1).

What a tenant uploaded or saved from one of its apps ("Als Vorlage
speichern"). Pure functions over one folder per tenant, no registry and no
Docker:

    read_file(raw)              an uploaded file -> (doc, sentence)
    from_piece(piece, ...)      what a receiver handed out -> (doc, sentence)
    put(root, doc, by, now, origin, grow)
                                store it -> (doc, sentence); never silently over another
    listing(root) / load(root, cid) / delete(root, cid)
    recipe_id(cid) / recipe(doc, app_id, app_title)
                                the one-step recipe that sets it up
    read_package(raw)           an uploaded ZIP -> (package, contents, sentence) (stage 3)
    put_package(...) / load_package(root, pid) / packages(root) / delete_package(root, pid)
    package_recipe(pkg, parts)  one recipe for all contents of a package

The file format, its limits and the check against secrets are those of an
app's content (app_content); only the origin differs, and with it who may
use it (section 7.3) -- that is judged in appctl.
"""
import io
import json
import os
import re
import zipfile
import zlib

import app_content as ac
import tenant_build as tb

INDEX = "index.json"
MAX_OWN = 50
ORIGIN_ID = "eigen"              # the origin a receiver sees: <id>@eigen
PREFIX = "eigen-"                # the generated recipe's id
ID_MAX = 41 - len(PREFIX)        # a recipe id has at most 41 characters
NEED = "ziel"
CHANGED = "geaendert"
# this one is set up on the page Assistenten: it names a template of the
# node and the values for it, and the template brings the rest
WIZARD_TYPE = "assistant-template"
WIZARD_MAX = 64 * 1024
# stage 3: a content package, and the recipe the node makes for it
PACK_FORMAT = "oaap.content-package/1"
PACK_FILE = "oaap-content.json"
PACK_INDEX = "packages.json"
PACK_PREFIX = "eigenpaket-"
PACK_ID_MAX = 41 - len(PACK_PREFIX)
PACK_MAX_BYTES = 4 * 1024 * 1024
PACK_ALLOWED = ("README.md", "LICENSE")
# a content is stored as <id>.json beside these two lists: with one of their
# names it would be written over them (CS 1357)
RESERVED = frozenset(n[:-len(".json")] for n in (INDEX, PACK_INDEX))
_AT = re.compile(r"^body(?:\.nodes|\.configs|\.assistants)?\[([^\]]*)\]\.?(.*)$")


def secret_sentences(body):
    """Where a secret stands, for the person who has to take it out."""
    out = []
    for at in ac.secrets_in(body):
        m = _AT.match(at)
        out.append(f"In „{m.group(1)}“ (Feld {m.group(2) or '?'})" if m else f"An der Stelle {at}")
    return out


def judge(doc):
    """'' or the sentence that says why this is no own content."""
    if not isinstance(doc, dict) or doc.get("content") != ac.FORMAT:
        return f"Das ist keine Inhaltsdatei ({ac.FORMAT})."
    if ac.too_deep(doc):
        return f"Der Inhalt ist tiefer verschachtelt als {ac.MAX_DEPTH} Ebenen."
    where = secret_sentences(doc.get("body"))
    if where:
        return (" · ".join(where[:3]) + " steht ein Kennwort oder ein Schlüssel. Ein Inhalt trägt keine Geheimnisse; "
                "bitte dort entfernen, zum Beispiel als Zugangsdaten des Knotens oder als Umgebungsvariable.")
    bad = ac.problems(doc, None)
    if bad:
        return "Die Datei ist kein gültiger Inhalt: " + "; ".join(bad[:3])
    if doc["id"] in RESERVED:
        return f"Die Kennung {doc['id']} braucht die Plattform selbst. Bitte eine andere wählen."
    if len(doc["id"]) > ID_MAX:
        return f"Die Kennung hat höchstens {ID_MAX} Zeichen."
    size = len(encode(doc))
    if size > ac.MAX_BYTES:
        return f"Der Inhalt ist größer als {ac.MAX_BYTES // 1024} KB."
    if doc["type"] == WIZARD_TYPE:
        rows = (doc["body"] or {}).get("assistants") if isinstance(doc["body"], dict) else None
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            return "Eine Vorlage für Assistenten enthält genau einen Assistenten."
        if size > WIZARD_MAX:
            return f"Eine Vorlage für Assistenten hat höchstens {WIZARD_MAX // 1024} KB."
    return ""


def encode(doc):
    return json.dumps(doc, ensure_ascii=False, indent=1).encode("utf-8")


def read_file(raw):
    if isinstance(raw, str):
        raw = raw.encode("utf-8", "replace")
    if len(raw) > ac.MAX_BYTES:
        return None, f"Die Datei ist größer als {ac.MAX_BYTES // 1024} KB."
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None, "Die Datei ist kein JSON in UTF-8."
    why = judge(doc)
    return (None, why) if why else (doc, "")


def from_piece(piece, typ, cid, title, summary=""):
    """`piece`: the receiver's answer {title, params, body}; id and title are
    the person's. The version is set when it is stored."""
    if not isinstance(piece, dict) or not piece.get("body"):
        return None, "Die App hat das Stück nicht herausgegeben."
    cid = str(cid or "").strip().lower()
    if not tb.ID_RE.match(cid):
        return None, "Kennung: klein geschrieben, Buchstaben, Ziffern und Bindestrich, zum Beispiel boden-anzeige."
    doc = {"content": ac.FORMAT, "type": typ, "id": cid, "version": "1.0.0",
           "title": str(title or piece.get("title") or cid).strip()[:120],
           "summary": str(summary or "").strip()[:400],
           "params": piece.get("params") or {}, "body": piece["body"]}
    why = judge(doc)
    return (None, why) if why else (doc, "")


def _list_file(path):
    """{key: record}; anything in the file that is no record is left out, so
    a damaged list costs its own entries and not the page (CS 1357)."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError, RecursionError):
        return {}
    return {k: v for k, v in d.items() if isinstance(v, dict)} if isinstance(d, dict) else {}


def _index(root):
    return _list_file(os.path.join(root, INDEX))


def _write(path, raw):
    with open(path + ".new", "wb") as f:
        f.write(raw)
    os.chmod(path + ".new", 0o640)
    os.replace(path + ".new", path)


def _vkey(v):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", str(v or ""))
    return tuple(int(x) for x in m.groups()) if m else (-1, -1, -1)


def load(root, cid):
    if not tb.ID_RE.match(str(cid or "")):
        return None
    try:
        with open(os.path.join(root, cid + ".json"), "rb") as f:
            raw = f.read(ac.MAX_BYTES * 2)
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    # judged when it was stored; judging a megabyte again for every page costs seconds
    return doc if isinstance(doc, dict) and doc.get("id") == cid and doc.get("content") == ac.FORMAT else None


def put(root, doc, by, now, origin="", grow=False):
    """-> (doc, sentence); doc None = refused. `grow` (saved from an app): the
    next version is counted here. An upload brings its own version and only
    a higher one replaces what is there."""
    have, idx = load(root, doc["id"]), _index(root)
    if (idx.get(doc["id"]) or {}).get("package"):
        return None, (f"„{(have or doc)['title']}“ gehört zum Paket {idx[doc['id']]['package']} und ändert sich nur mit ihm. "
                      "Bitte eine andere Kennung wählen.")
    if have:
        if have["type"] != doc["type"]:
            return None, f"Die Kennung {doc['id']} trägt schon ein Inhalt einer anderen Art. Bitte eine andere wählen."
        if {**have, "version": ""} == {**doc, "version": ""}:
            return have, f"„{have['title']}“ {have['version']} liegt schon unverändert da."
        if grow:
            a, b, c = _vkey(have["version"])
            doc = dict(doc, version=f"{a}.{b}.{c + 1}")
        elif _vkey(doc["version"]) <= _vkey(have["version"]):
            return None, (f"„{have['title']}“ liegt schon in Fassung {have['version']} da. Eine geänderte Datei braucht "
                          "eine höhere Fassung, oder die vorhandene wird vorher gelöscht.")
    elif len(idx) >= MAX_OWN:
        return None, f"Höchstens {MAX_OWN} eigene Inhalte je Mandant."
    os.makedirs(root, mode=0o750, exist_ok=True)
    _write(os.path.join(root, doc["id"] + ".json"), encode(doc))
    idx[doc["id"]] = {"by": by, "at": now, "origin": origin}
    _write(os.path.join(root, INDEX), json.dumps(idx, ensure_ascii=False, indent=1).encode("utf-8"))
    return doc, f"„{doc['title']}“ {doc['version']} ist gespeichert."


def package_of(root, cid):
    """The package a content came with, or ''."""
    return str((_index(root).get(cid) or {}).get("package") or "")


def delete(root, cid):
    doc = load(root, cid)
    idx = _index(root)
    if cid not in idx or not tb.ID_RE.match(str(cid)):
        return None
    try:
        os.remove(os.path.join(root, cid + ".json"))
    except FileNotFoundError:
        pass
    idx.pop(cid)
    _write(os.path.join(root, INDEX), json.dumps(idx, ensure_ascii=False, indent=1).encode("utf-8"))
    return doc or {"id": cid, "title": cid, "version": ""}


def listing(root):
    out = []
    for cid, m in sorted(_index(root).items()):
        doc = load(root, cid)
        row = {"id": cid, "by": m.get("by", ""), "at": m.get("at", ""), "origin": m.get("origin", ""),
               "package": m.get("package", "")}
        out.append(dict(row, doc=doc, type=(doc or {}).get("type", ""), version=(doc or {}).get("version", ""),
                        title=(doc or {}).get("title", cid), summary=(doc or {}).get("summary", "")))
    return out


def recipe_id(cid):
    return PREFIX + str(cid)


def recipe(doc, app_id, app_title=""):
    """The recipe with one step for this content; None for a type that is not
    set up this way. Deterministic: the same content gives the same recipe,
    so a run can be told apart from a changed content by its digest."""
    if doc["type"] == WIZARD_TYPE or not app_id:
        return None
    return _recipe(recipe_id(doc["id"]), doc, [(NEED, "inhalt", doc)], {NEED: {"app": app_id, "label": app_title or app_id}})


def package_recipe(pkg, parts):
    """`parts`: [(content, app_id, app_title)] in the order of the package.
    One need per app, one step per content; a value two contents name alike is
    asked once (read_package saw to it that both mean the same). None when no
    content is set up by a step or one has no app."""
    needs, rows = {}, []
    for doc, app_id, title in parts:
        if doc["type"] == WIZARD_TYPE:
            continue
        need = "ziel_" + re.sub(r"[^a-z0-9]", "_", str(app_id))[:26]
        if not app_id or needs.get(need, {}).get("app", app_id) != app_id:
            return None
        needs[need] = {"app": app_id, "label": title or app_id}
        rows.append((need, f"inhalt-{len(rows) + 1}", doc))
    return _recipe(PACK_PREFIX + pkg["id"], pkg, rows, needs) if rows else None


def _recipe(rid, head, rows, needs):
    taken = {CHANGED, "label", "tenant", "selection"} | set(needs) | {n + "_key" for n in needs}
    params, names, steps = {}, {}, []
    wanted = {n: sp for _need, _sid, doc in rows for n, sp in (doc.get("params") or {}).items()}
    for i, (name, sp) in enumerate(sorted(wanted.items())):
        if sp["kind"] == "text" and sp.get("default") == "":
            continue                     # may stay empty: a recipe's text may not, so the content's default counts
        p = name.lower()
        if not tb.PARAM_RE.match(p) or p in taken or p.endswith("_key"):
            p = f"wert_{i + 1}"
        taken.add(p)
        spec = {"kind": sp["kind"], "label": sp.get("label") or name}
        if sp["kind"] == "text":
            spec["max"] = 500
        if sp.get("default"):
            spec["default"] = sp["default"]
        elif sp["kind"] != "bool":
            spec["required"] = True
        params[p], names[name] = spec, "{" + p + "}"
    params[CHANGED] = {"kind": "word", "default": "stop",
                       "label": "Wenn jemand das Eingerichtete von Hand geändert hat: stop (anhalten), keep (so lassen) "
                                "oder beside (die neue Fassung ausgeschaltet daneben legen)"}
    for need, sid, doc in rows:
        steps.append({"id": sid, "type": "app.setup", "name": "{" + need + "}",
                      "items": [{"kind": "content", "type": doc["type"], "id": doc["id"],
                                 "params": {n: names[n] for n in sorted(doc.get("params") or {}) if n in names},
                                 "changed": "{" + CHANGED + "}"}]})
    out = {"recipe": "oaap.tenant-recipe/1", "id": rid, "version": head["version"], "title": head["title"],
           "needs": needs, "params": params, "steps": steps}
    if head.get("summary"):
        out["description"] = head["summary"]
    return out


# --- content packages (stage 3) ----------------------------------------------

def is_package(raw):
    return raw[:4] == b"PK\x03\x04"


def _member(z, info, limit):
    """At most `limit` bytes, whatever the entry says about its size."""
    with z.open(info) as f:
        data = f.read(limit + 1)
    return data if len(data) <= limit else None


# Python bounds one read of a member for deflate only (before 3.13.18 and 3.12.16):
# 374 bytes of bzip2 took 600 MB of the worker's memory (CS 1363).
ZIP_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)


def _pack_names(z):
    """-> ({name inside the package: entry}, sentence)."""
    infos = [i for i in z.infolist() if not i.is_dir()]
    if len(infos) > ac.MAX_CONTENTS + 1 + len(PACK_ALLOWED):
        return None, f"Ein Inhaltspaket hat höchstens {ac.MAX_CONTENTS} Inhalte."
    names = [i.filename for i in infos]
    top = names[0].split("/", 1)[0] + "/" if names else ""
    root = top if PACK_FILE not in names and all(n.startswith(top) for n in names) else ""
    out = {}
    for i in infos:
        n = i.filename[len(root):]
        if i.compress_type not in ZIP_METHODS:
            return None, "Das ZIP ist mit einem Verfahren gepackt, das hier nicht geht. Bitte normal packen (Deflate)."
        if i.flag_bits & 1 or (i.external_attr >> 28) == 0xA:
            return None, "Verschlüsselte Dateien und Verknüpfungen nimmt ein Inhaltspaket nicht an."
        if n in out:
            return None, f"Die Datei {n[:80]} steht zweimal im Paket."
        if n not in (PACK_FILE,) + PACK_ALLOWED and not re.match(r"^content/[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.json$", n):
            return None, (f"Die Datei „{n[:80]}“ gehört nicht in ein Inhaltspaket: {PACK_FILE}, content/<name>.json, "
                          "README.md, LICENSE. Eine eigene Einrichtung bringt nur eine App mit.")
        out[n] = i
    return (out, "") if PACK_FILE in out else (None, f"Im Archiv fehlt {PACK_FILE}.")


def read_package(raw):
    """-> (package, [contents in order], sentence). Read in memory, nothing is
    unpacked. The package is data; its bodies are judged by their receivers."""
    no = lambda why: (None, [], why)                                                                  # noqa: E731
    if len(raw) > PACK_MAX_BYTES:
        return no(f"Das Paket ist größer als {PACK_MAX_BYTES // (1024 * 1024)} MB.")
    docs = []
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            names, why = _pack_names(z)
            if why:
                return no(why)
            head = _member(z, names[PACK_FILE], 64 * 1024)
            pkg = json.loads((head or b"").decode("utf-8-sig"))
            for n in sorted(x for x in names if x.startswith("content/")):
                data = _member(z, names[n], ac.MAX_BYTES)
                doc, why = read_file(data) if data is not None else (None, f"größer als {ac.MAX_BYTES // 1024} KB.")
                if why:
                    return no(f"{n}: {why}")
                docs.append(doc)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError, EOFError, zlib.error):
        return no("Das ZIP-Archiv ist nicht lesbar.")
    except (ValueError, UnicodeDecodeError, RecursionError):
        return no(f"{PACK_FILE} ist kein JSON in UTF-8.")
    if not isinstance(pkg, dict) or pkg.get("package") != PACK_FORMAT:
        return no(f"Das ist kein Inhaltspaket ({PACK_FORMAT}).")
    if ac.too_deep(pkg):
        return no(f"{PACK_FILE} ist tiefer verschachtelt als {ac.MAX_DEPTH} Ebenen.")
    extra = sorted(set(pkg) - {"package", "id", "version", "title", "summary"})
    if extra:
        return no(f"{PACK_FILE}: das Feld „{str(extra[0])[:40]}“ gibt es nicht.")
    if not tb.ID_RE.match(str(pkg.get("id") or "")) or len(pkg["id"]) > PACK_ID_MAX:
        return no(f"{PACK_FILE}: „id“ ist eine kurze klein geschriebene Kennung (höchstens {PACK_ID_MAX} Zeichen).")
    if not tb.VERSION_RE.match(str(pkg.get("version") or "")):
        return no(f"{PACK_FILE}: „version“ hat die Form 1.0.0.")
    if not isinstance(pkg.get("title"), str) or not 1 <= len(pkg["title"].strip()) <= 120:
        return no(f"{PACK_FILE}: „title“ hat 1 bis 120 Zeichen.")
    if not isinstance(pkg.get("summary", ""), str) or len(pkg.get("summary", "")) > 400:
        return no(f"{PACK_FILE}: „summary“ hat höchstens 400 Zeichen.")
    if ac.secrets_in(pkg):
        return no(f"In {PACK_FILE} steht ein Kennwort oder ein Schlüssel. Ein Inhalt trägt keine Geheimnisse.")
    if not docs:
        return no("Das Paket enthält keinen Inhalt (content/<name>.json).")
    seen, values = set(), {}
    for d in docs:
        if d["id"] in seen:
            return no(f"Die Kennung {d['id']} steht zweimal im Paket.")
        seen.add(d["id"])
        for n, sp in (d.get("params") or {}).items():
            if values.setdefault(n, (sp["kind"], sp.get("default"))) != (sp["kind"], sp.get("default")):
                return no(f"Der Wert {n} steht in zwei Inhalten mit verschiedener Art oder Vorgabe. "
                          "Gleiche Namen meinen dasselbe; bitte einen umbenennen.")
    if len(values) > 30:
        return no("Ein Paket fragt höchstens 30 Werte.")
    return dict({k: pkg[k] for k in ("id", "version")}, title=pkg["title"].strip(),
                summary=pkg.get("summary", "").strip()), docs, ""


def _packs(root):
    return {k: p for k, p in _list_file(os.path.join(root, PACK_INDEX)).items()
            if isinstance(p.get("contents"), list)}


def packages(root):
    return [dict(p, id=pid) for pid, p in sorted(_packs(root).items())]


def load_package(root, pid):
    """-> (package, its contents in order); (None, []) when a part is gone."""
    p = _packs(root).get(str(pid or ""))
    if not isinstance(p, dict):
        return None, []
    docs = [load(root, c) for c in p.get("contents") or []]
    return (dict(p, id=pid), docs) if docs and all(docs) else (None, [])


def put_package(root, pkg, docs, by, now, origin=""):
    """Store a package and its contents, all or nothing -> (package, sentence)."""
    pid, idx, packs = pkg["id"], _index(root), _packs(root)
    have, old = load_package(root, pid)
    was = {d["id"]: d for d in old}
    if have:
        same = all(have.get(k) == pkg.get(k) for k in ("title", "summary")) and old == docs
        if same and have["version"] == pkg["version"]:
            return have, f"Das Paket „{have['title']}“ {have['version']} liegt schon unverändert da."
        if _vkey(pkg["version"]) <= _vkey(have["version"]):
            return None, (f"Das Paket „{have['title']}“ liegt schon in Fassung {have['version']} da. Ein geändertes Paket "
                          "braucht eine höhere Fassung, oder das vorhandene wird vorher gelöscht.")
    for d in docs:
        if d["id"] in idx and idx[d["id"]].get("package") != pid:
            return None, (f"Die Kennung {d['id']} trägt schon ein anderer eigener Inhalt. Bitte ihn vorher löschen "
                          "oder das Paket mit anderen Kennungen bauen.")
        w = was.get(d["id"])
        if w and w["type"] != d["type"]:
            return None, f"Der Inhalt {d['id']} hat in der neuen Fassung eine andere Art."
        if w and w != d and _vkey(d["version"]) <= _vkey(w["version"]):
            return None, f"Der Inhalt „{d['title']}“ ist geändert, trägt aber keine höhere Fassung als {w['version']}."
    gone = [c for c, m in idx.items() if m.get("package") == pid and c not in {d["id"] for d in docs}]
    if len(idx) - len(gone) + sum(d["id"] not in idx for d in docs) > MAX_OWN:
        return None, f"Höchstens {MAX_OWN} eigene Inhalte je Mandant."
    os.makedirs(root, mode=0o750, exist_ok=True)
    for d in docs:
        _write(os.path.join(root, d["id"] + ".json"), encode(d))
        idx[d["id"]] = {"by": by, "at": now, "origin": origin, "package": pid}
    for c in gone:
        idx.pop(c)
    packs[pid] = {"version": pkg["version"], "title": pkg["title"], "summary": pkg["summary"],
                  "contents": [d["id"] for d in docs], "by": by, "at": now, "origin": origin}
    _write(os.path.join(root, INDEX), json.dumps(idx, ensure_ascii=False, indent=1).encode("utf-8"))
    _write(os.path.join(root, PACK_INDEX), json.dumps(packs, ensure_ascii=False, indent=1).encode("utf-8"))
    for c in gone:
        _unlink(os.path.join(root, c + ".json"))
    return dict(packs[pid], id=pid), (f"Das Paket „{pkg['title']}“ {pkg['version']} ist gespeichert, mit {len(docs)} "
                                      f"{'Inhalt' if len(docs) == 1 else 'Inhalten'}.")


def _unlink(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def delete_package(root, pid):
    packs, idx = _packs(root), _index(root)
    p = packs.pop(str(pid or ""), None)
    if p is None:
        return None
    mine = [c for c, m in idx.items() if m.get("package") == pid]
    for c in mine:
        idx.pop(c)
    _write(os.path.join(root, PACK_INDEX), json.dumps(packs, ensure_ascii=False, indent=1).encode("utf-8"))
    _write(os.path.join(root, INDEX), json.dumps(idx, ensure_ascii=False, indent=1).encode("utf-8"))
    for c in mine:
        _unlink(os.path.join(root, c + ".json"))
    return dict(p, id=pid, contents=mine)

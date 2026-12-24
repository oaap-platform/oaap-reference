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

The file format, its limits and the check against secrets are those of an
app's content (app_content); only the origin differs, and with it who may
use it (section 7.3) -- that is judged in appctl.
"""
import json
import os
import re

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
    where = secret_sentences(doc.get("body"))
    if where:
        return (" · ".join(where[:3]) + " steht ein Kennwort oder ein Schlüssel. Ein Inhalt trägt keine Geheimnisse; "
                "bitte dort entfernen, zum Beispiel als Zugangsdaten des Knotens oder als Umgebungsvariable.")
    bad = ac.problems(doc, None)
    if bad:
        return "Die Datei ist kein gültiger Inhalt: " + "; ".join(bad[:3])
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


def _index(root):
    try:
        with open(os.path.join(root, INDEX), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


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
        row = {"id": cid, "by": m.get("by", ""), "at": m.get("at", ""), "origin": m.get("origin", "")}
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
    params, given, taken = {}, {}, {NEED, NEED + "_key", CHANGED, "label", "tenant", "selection"}
    for i, (name, sp) in enumerate(sorted((doc.get("params") or {}).items())):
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
        params[p], given[name] = spec, "{" + p + "}"
    params[CHANGED] = {"kind": "word", "default": "stop",
                       "label": "Wenn jemand das Eingerichtete von Hand geändert hat: stop (anhalten), keep (so lassen) "
                                "oder beside (die neue Fassung ausgeschaltet daneben legen)"}
    out = {"recipe": "oaap.tenant-recipe/1", "id": recipe_id(doc["id"]), "version": doc["version"],
           "title": doc["title"], "needs": {NEED: {"app": app_id, "label": app_title or app_id}}, "params": params,
           "steps": [{"id": "inhalt", "type": "app.setup", "name": "{" + NEED + "}",
                      "items": [{"kind": "content", "type": doc["type"], "id": doc["id"], "params": given,
                                 "changed": "{" + CHANGED + "}"}]}]}
    if doc.get("summary"):
        out["description"] = doc["summary"]
    return out

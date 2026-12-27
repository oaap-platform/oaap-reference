"""Content an app brings along (RFC-0161 stage 1, oaap.apps.runtime 2.55).

Pure functions, no registry and no Docker:

    declaration_errors(m)       sentences for `content`, `content_types`, `setup_recipes`
    problems(doc, app_id)       why this content may not come from the app
    extract(pkg, folder, app_id, dest)
                                copy the valid contents into dest/ -> (published, dropped)
    load(root, iid, cid)        one content of an instance, or None
    fill(doc, given)            the values of a use -> ({name: text}, problem)
    door_item(doc, iid, ...)    what the receiver's setup door is asked

A content is data for the node: it reads the header, stores the file and
passes it on. Only the receiver knows its type (section 5.1), so nothing
here looks into a body -- except for secrets, which belong in none.
"""
import json
import os
import re
import stat

import tenant_build as tb

FORMAT = "oaap.content/1"
META = "content.json"
MAX_BYTES = 1024 * 1024
MAX_CONTENTS = 20
MAX_DEPTH = 50                   # objects and lists inside one another
TOP_KEYS = ("content", "type", "id", "version", "title", "summary", "params", "body")
PARAM_KINDS = ("text", "word", "bool")
PARAM_KEYS = ("kind", "label", "default")
CHANGED = ("stop", "keep", "beside")
# section 5.2: {type: app}. These names are the spec's, any other type begins with its
# app's id. Data and not code (stage 3): the platform knows no type by its name.
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "content-types.json"), encoding="utf-8") as _f:
    NAMED_TYPES = json.load(_f)
TYPE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,30}$")
_ENV_REF = re.compile(r"^\$\{[A-Za-z_][A-Za-z0-9_]*\}$")
SECRET_FIELDS = frozenset(("password", "passwd", "passwort", "kennwort", "token", "secret",
                           "apikey", "api_key", "access_token", "client_secret", "private_key"))
_SECRET_TEXT = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\boaap_[a-z0-9]{6,}_[A-Za-z0-9_-]{16,}|"
                          r"\bsk-[A-Za-z0-9_-]{20,}|\bgh[pousr]_[A-Za-z0-9]{30,}")
# in a program: password = "x", "token": 'y' -- not an empty text and not a variable
_SECRET_CODE = re.compile(r"(?i)\b(password|passwd|passwort|kennwort|apikey|api_key|client_secret|"
                          r"access_token)[\"']?\s*[:=]\s*([\"'])(?!\$\{)[^\"'\s]{4,}\2")


def _local_folder(p):
    if not isinstance(p, str) or not p.strip():
        return False
    p = p.strip()
    if p.startswith("/") or "\\" in p or "\x00" in p:
        return False
    return all(x not in ("", ".", "..") for x in p.rstrip("/").split("/"))


def folder_of(m, block):
    d = (m or {}).get(block)
    if isinstance(d, dict) and _local_folder(d.get("path")):
        return d["path"].strip().rstrip("/")
    return ""


def types_of(m):
    """The content types the app accepts, as the registry keeps them."""
    if declaration_errors(m):
        return []
    return [{"type": t["type"], "title": t.get("title") or t["type"],
             "runs_code": t.get("runs_code") is True} for t in (m or {}).get("content_types") or []]


def declaration_errors(m):
    out = []
    for block in ("content", "setup_recipes"):
        if block not in m:
            continue
        d = m.get(block)
        if not isinstance(d, dict) or set(d) != {"path"} or not _local_folder(d.get("path")):
            out.append(f"{block}: {{path: <a folder inside the package>}} (no /, no ..) (RFC-0161)")
    if "content_types" not in m:
        return out
    ts = m.get("content_types")
    if not isinstance(ts, list) or not ts:
        return out + ["content_types: a list of {type, title, runs_code}"]
    app_id = str((m.get("app") or {}).get("id") or "")
    setup = m.get("setup")
    if not (isinstance(setup, dict) and setup.get("path")):
        out.append("content_types: only for an app with a setup door (setup.path)")
    seen = set()
    for t in ts:
        name = t.get("type") if isinstance(t, dict) else None
        if not isinstance(name, str) or not TYPE_RE.match(name) or set(t) - {"type", "title", "runs_code"}:
            out.append("content_types: each entry is {type, title, runs_code}")
            continue
        if name in seen:
            out.append(f"content_types: '{name}' twice")
        seen.add(name)
        if NAMED_TYPES.get(name, app_id) != app_id or (
                name not in NAMED_TYPES and not name.startswith(app_id + "-")):
            out.append(f"content_types: '{name}' is not this app's type -- a type begins with the app's id "
                       f"('{app_id}-…') unless the spec names it (RFC-0161 section 5.2)")
        if "title" in t and not isinstance(t["title"], str):
            out.append(f"content_types '{name}': title is a text")
        if "runs_code" in t and not isinstance(t["runs_code"], bool):
            out.append(f"content_types '{name}': runs_code is true or false")
    return out


def too_deep(doc):
    """More than MAX_DEPTH levels? Counted without recursion, and asked first:
    written with an indent, a small file nested 850 deep grew 450 times (CS 1350)."""
    level = [doc]
    for _ in range(MAX_DEPTH + 1):
        level = [x for v in level if isinstance(v, (dict, list))
                 for x in (v.values() if isinstance(v, dict) else v)]
        if not level:
            return False
    return any(isinstance(v, (dict, list)) for v in level)


def secrets_in(value, where="body"):
    """The places in a body that hold a secret; the value itself is never named."""
    out = []
    if isinstance(value, dict):
        for k, v in value.items():
            at = f"{where}.{k}"
            if str(k).lower() in SECRET_FIELDS and isinstance(v, str) and v and not _ENV_REF.match(v):
                out.append(at)
            else:
                out += secrets_in(v, at)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            name = v.get("name") or v.get("id") if isinstance(v, dict) else None
            out += secrets_in(v, f"{where}[{name if isinstance(name, str) else i}]")
    elif isinstance(value, str) and (_SECRET_TEXT.search(value) or _SECRET_CODE.search(value)):
        out.append(where)
    return out


def problems(doc, app_id):
    """Why this content may not come from the app `app_id` -> sentences.
    None = a tenant's own content (stage 2): its id belongs to no app."""
    if not isinstance(doc, dict):
        return ["a content is a JSON object"]
    out = []
    if doc.get("content") != FORMAT:
        out.append(f"'content' must say {FORMAT}")
    for k in doc:
        if k not in TOP_KEYS:
            out.append(f"'{k}' is not a field of a content")
    if not TYPE_RE.match(str(doc.get("type") or "")):
        out.append("'type' is a content type (lowercase letters, digits, dashes)")
    cid = str(doc.get("id") or "")
    if not tb.ID_RE.match(cid):
        out.append("'id' is a short lowercase word")
    elif app_id is not None and (not cid.startswith(app_id + "-") or len(cid) <= len(app_id) + 1):
        out.append(f"the id must begin with '{app_id}-' (RFC-0161 section 4)")
    if not tb.VERSION_RE.match(str(doc.get("version") or "")):
        out.append("'version' is x.y.z (e.g. 1.0.0)")
    if not isinstance(doc.get("title"), str) or not 1 <= len(doc["title"].strip()) <= 120:
        out.append("'title' is a text of 1 to 120 characters")
    if "summary" in doc and (not isinstance(doc["summary"], str) or len(doc["summary"]) > 400):
        out.append("'summary' is a text of at most 400 characters")
    ps = doc.get("params", {})
    if not isinstance(ps, dict) or len(ps) > 30:
        out.append("'params' is an object of at most 30 values")
        ps = {}
    for n, sp in ps.items():
        if not NAME_RE.match(str(n)) or not isinstance(sp, dict) or set(sp) - set(PARAM_KEYS) \
                or sp.get("kind") not in PARAM_KINDS \
                or not isinstance(sp.get("label", ""), str) or not isinstance(sp.get("default", ""), str):
            out.append(f"parameter '{n}': {{kind: {'/'.join(PARAM_KINDS)}, label, default}}")
    if not isinstance(doc.get("body"), (dict, str)) or not doc.get("body"):
        out.append("'body' is an object or a text")
    else:
        for at in secrets_in(doc["body"])[:3]:
            out.append(f"{at} holds a secret -- a content carries none (RFC-0161 section 4)")
    return out


def _check(raw, app_id):
    if len(raw) > MAX_BYTES:
        return None, f"larger than {MAX_BYTES // 1024} KB"
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None, "not valid JSON"
    if too_deep(doc):
        return None, f"more than {MAX_DEPTH} levels inside one another"
    bad = problems(doc, app_id)
    if bad:
        return None, "; ".join(bad[:3]) + (f" (and {len(bad) - 3} more)" if len(bad) > 3 else "")
    return doc, ""


def extract(pkg, folder, app_id, dest):
    """Copy the valid contents of `pkg/folder` into `dest` (created) ->
    (published [{id, type, version, title, summary}], dropped [{file, reason}]).
    The package is data: only `*.json` directly inside, no link is followed."""
    published, dropped = [], []
    src = os.path.join(pkg, folder)
    try:
        if not stat.S_ISDIR(os.lstat(src).st_mode):
            return [], [{"file": folder, "reason": "not a folder (a link is not followed)"}]
    except OSError:
        return [], [{"file": folder, "reason": "the folder is not in the package"}]
    os.makedirs(dest, mode=0o755, exist_ok=True)
    seen = set()
    for n in sorted(x for x in os.listdir(src) if x.endswith(".json")):
        p = os.path.join(src, n)
        try:
            if not stat.S_ISREG(os.lstat(p).st_mode):
                dropped.append({"file": n, "reason": "not a plain file (a link is not followed)"})
                continue
            with open(p, "rb") as f:
                raw = f.read(MAX_BYTES + 1)
        except OSError as exc:
            dropped.append({"file": n, "reason": type(exc).__name__})
            continue
        doc, why = _check(raw, app_id)
        if doc is None:
            dropped.append({"file": n, "reason": why})
        elif doc["id"] in seen:
            dropped.append({"file": n, "reason": f"the id '{doc['id']}' twice in the package"})
        elif len(published) >= MAX_CONTENTS:
            dropped.append({"file": n, "reason": f"more than {MAX_CONTENTS} contents"})
        else:
            seen.add(doc["id"])
            out = os.path.join(dest, doc["id"] + ".json")
            with open(out, "wb") as f:
                f.write(raw)
            os.chmod(out, 0o644)
            published.append({"id": doc["id"], "type": doc["type"], "version": doc["version"],
                              "title": doc["title"].strip(), "summary": str(doc.get("summary") or "")})
    return published, dropped


def load(root, iid, cid):
    """The content `cid` the instance `iid` brought, or None."""
    if not iid or not re.match(r"^[A-Za-z0-9._-]+$", str(iid)) or str(iid).startswith(".") \
            or not tb.ID_RE.match(str(cid or "")):
        return None
    try:
        with open(os.path.join(root, iid, cid + ".json"), "rb") as f:
            raw = f.read(MAX_BYTES + 1)
        doc = json.loads(raw.decode("utf-8")) if len(raw) <= MAX_BYTES else None
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return doc if isinstance(doc, dict) and doc.get("id") == cid else None


def fill(doc, given):
    """-> (values, '') or (None, sentence for a person)."""
    ps, given = doc.get("params") or {}, dict(given or {})
    for n in given:
        if n not in ps:
            return None, f"der Inhalt {doc['id']} kennt keinen Wert '{n}'"
    out = {}
    for n, sp in ps.items():
        v = given.get(n, sp.get("default"))
        if v is None or v == "" and "default" not in sp:
            return None, f"dem Inhalt {doc['id']} fehlt der Wert '{sp.get('label') or n}'"
        v = str(v)
        if sp["kind"] == "word" and not tb.WORD_RE.match(v):
            return None, f"{sp.get('label') or n}: ein kurzes klein geschriebenes Wort"
        if sp["kind"] == "bool" and v not in ("true", "false"):
            return None, f"{sp.get('label') or n}: true oder false"
        if len(v) > 500 or any(ord(c) < 32 for c in v):
            return None, f"{sp.get('label') or n}: höchstens 500 Zeichen in einer Zeile"
        out[n] = v
    return out, ""


def item_problems(it, at="item"):
    """A recipe's `content` item: {kind, type, id, params, changed} -> sentences."""
    out = [f"{at}: '{k}' is not a field of a content item" for k in it
           if k not in ("kind", "type", "id", "params", "changed")]
    if not TYPE_RE.match(str(it.get("type") or "")):
        out.append(f"{at}: a content names its type")
    if not tb.ID_RE.match(str(it.get("id") or "")):
        out.append(f"{at}: a content is named by its id, not by a parameter")
    if "params" in it and not isinstance(it["params"], dict):
        out.append(f"{at}: 'params' is an object of text")
    return out


def use_id(cid, iid):
    """One use at the receiver: the content and the instance it came from, so
    two instances of one app never share a flow (section 4)."""
    return f"{cid}@{iid}"


def door_item(doc, iid, given, changed=""):
    """-> (item for the receiver's door, '') or (None, sentence)."""
    values, why = fill(doc, given)
    if why:
        return None, why
    if changed and changed not in CHANGED:
        return None, "changed: " + ", ".join(CHANGED)
    item = {"kind": "content", "type": doc["type"], "id": use_id(doc["id"], iid),
            "version": doc["version"], "title": doc["title"], "params": values, "body": doc["body"]}
    if changed:
        item["changed"] = changed
    return item, ""

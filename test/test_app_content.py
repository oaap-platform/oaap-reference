#!/usr/bin/env python3
"""Apps bringen Inhalte und ihre eigene Einrichtung mit (RFC-0161 Stufe 1).

Gemessen mit der echten App Workshop-Halle aus oaap-apps, einer Registry und
nachgestellten Einrichtungstüren:

  * Manifest 0.38 `content`, `content_types`, `setup_recipes`;
  * was der Knoten je Mandant kopiert, und was er fallen lässt;
  * die Einrichtung einer App ist NIE frei: der Betreiber gibt sie je Mandant frei;
  * ein ganzer Lauf: Rechte, Flow, Adresse, Assistent; zweiter Lauf „vorhanden“;
    Rückbau; ein geänderter Reiter hält an;
  * KÖDER §11: fremde Inhalts-ID; Rezept ohne Freigabe; ein Typ, den im
    Mandanten niemand nimmt; geänderter Reiter bei einem Update; Körper über
    1 MB; ein Feld mit Geheimnis.

Aufruf: python3 test/test_app_content.py
"""
import copy
import json
import os
import sys
import tempfile

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-app-content-")
for p in ("", "services", "services/portal"):
    sys.path.insert(0, os.path.join(HERE, "..", "platform", p))

import appctl as a                                            # noqa: E402
import app_content as ac                                      # noqa: E402
import app_templates as at                                    # noqa: E402
import recipe_view as rv                                      # noqa: E402
import tenant_build as tb                                     # noqa: E402
import tenant_recipe as tr                                    # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail != "":
        print(f"      {str(detail)[:900]}")


APPS = os.environ.get("OAAP_APPS_DIR") or os.path.join(HERE, "..", "..", "oaap-apps", "apps")
HALLE = os.path.join(APPS, "halle")


def load(*p):
    with open(os.path.join(HALLE, *p), encoding="utf-8") as f:
        return json.load(f) if p[-1].endswith(".json") else yaml.safe_load(f)


BODEN, REZEPT, MAN = load("content", "halle-boden.json"), load("setup", "halle-einrichten.json"), load("oaap-app.yaml")
with open(os.path.join(APPS, "node-red", "oaap-app.yaml"), encoding="utf-8") as f:
    NR = yaml.safe_load(f)



def gilt(m):
    try:
        a.validate_manifest(m)
        return True
    except SystemExit:
        return False


print("=== Manifest 0.38 ===")
ok("Halle und Node-RED sind gültig", gilt(MAN) and gilt(NR), a.LAST_DIE)
ok("KÖDER ein ungültiger Ordner fällt bei der Prüfung des Manifests auf", not gilt(dict(MAN, content={"path": "/etc"})))
ok("Halle nennt ihre Ordner, Node-RED seinen Typ",
   (ac.folder_of(MAN, "content"), ac.folder_of(MAN, "setup_recipes")) == ("content", "setup")
   and ac.types_of(NR) == [{"type": "nodered-flow", "title": NR["content_types"][0]["title"], "runs_code": True}])


def man(base, word, label, **kw):
    e = ac.declaration_errors(dict(copy.deepcopy(base), **kw))
    ok(f"KÖDER {label}: abgelehnt", any(word in x for x in e), e)


man(MAN, "content:", "Ordner außerhalb des Pakets", content={"path": "../x"})
man(MAN, "setup_recipes:", "fremdes Feld", setup_recipes={"path": "setup", "free": True})
man(MAN, "setup door", "Typ ohne Einrichtungstür", content_types=[{"type": "halle-x"}])
man(NR, "not this app's type", "fremder Typname", content_types=[{"type": "vorgaenge-x"}])
man(NR, "not this app's type", "der Typ der Vorgänge", content_types=[{"type": "case-process"}])
man(NR, "runs_code", "runs_code als Text", content_types=[{"type": "nodered-flow", "runs_code": "ja"}])

print("=== die Inhaltsdatei ===")
ok("der Flow der Halle hält die Regeln", ac.problems(BODEN, "halle") == [], ac.problems(BODEN, "halle"))


def inhalt(change, word, label):
    d = copy.deepcopy(BODEN)
    change(d)
    p = ac.problems(d, "halle")
    ok(f"KÖDER {label}: abgelehnt", any(word in x for x in p), p)
    return p


inhalt(lambda d: d.update(id="boden"), "must begin with 'halle-'", "fremde Inhalts-ID")
inhalt(lambda d: d.update(id="node-red-boden"), "must begin with", "ID einer anderen App")
inhalt(lambda d: d.update(version="1"), "x.y.z", "keine Version")
inhalt(lambda d: d.update(rechte=["alles"]), "not a field", "unbekanntes Feld")
inhalt(lambda d: d["params"].update(X={"kind": "secret"}), "parameter 'X'", "Wert der Art Geheimnis")
p = inhalt(lambda d: d["body"]["nodes"][0].update(password="hunter2-geheim"), "holds a secret", "Feld mit Kennwort")
ok("... mit der Stelle, ohne den Wert", "password" in p[0] and "hunter2" not in " ".join(p), p)
p = inhalt(lambda d: d["body"]["nodes"][1].update(func='const passwort = "hunter2-geheim";'), "holds a secret",
           "Kennwort im Programm")
ok("... auch hier ohne den Wert", "hunter2" not in " ".join(p), p)
inhalt(lambda d: d["body"]["nodes"][1].update(func="x = 'oaap_abcdef12_ABCDEFGHIJKLMNOPQRST'"), "holds a secret",
       "ein Schlüssel der Plattform")
ok("ein Verweis auf die Umgebung ist kein Geheimnis",
   ac.secrets_in({"password": "${OAAP_MQTT_PASSWORD}", "token": ""}) == [])

print("=== die Einrichtung einer App ===")
ok("das Rezept der Halle ist gültig und hält §7.2",
   tr.recipe_problems(REZEPT) == [] and at.setup_recipe_problems(REZEPT, "halle") == [],
   tr.recipe_problems(REZEPT) + at.setup_recipe_problems(REZEPT, "halle"))


def step(d, sid):
    return next(s for s in d["steps"] if s["id"] == sid)


def rezept(change, word, label):
    d = copy.deepcopy(REZEPT)
    change(d)
    p = at.setup_recipe_problems(d, "halle")
    ok(f"KÖDER {label}: abgelehnt", any(word in x for x in p), p)


rezept(lambda d: d.update(id="einrichten"), "must begin with", "fremde Kennung")
rezept(lambda d: d.update(offers="assistant"), "offers no assistant", "gibt sich als freie Vorlage aus")
rezept(lambda d: d["needs"]["source"].update(app="vorgaenge"), "must name the app itself", "andere Quelle")
rezept(lambda d: step(d, "freigabe").update(grants="mqtt-write {chat}"), "own topic tree only", "Rechte auf einen fremden Baum")
rezept(lambda d: step(d, "boden")["items"][0].update(id="vorgaenge-prozess"), "not this app's", "Inhalt einer anderen App")
rezept(lambda d: step(d, "boden")["items"].append({"kind": "group", "id": "admins"}), "contents only", "anderes als Inhalte")
rezept(lambda d: step(d, "anzeige").update(name="{chat}"), "of the app itself only", "Wert einer fremden App")
rezept(lambda d: d["steps"].append({"id": "x", "type": "destination.ensure", "name": "y", "instance": "{flows}",
                                    "target": "https://x"}), "is not a step", "eine Destination")
rezept(lambda d: d["params"]["darf_maschine_starten"].update(default="true"), "not ticked beforehand", "Häkchen vorab gesetzt")
rezept(lambda d: step(d, "assistent")["items"][3].update(max_effect="execute"), "the profile reads, or writes", "Profil bis execute")
P0 = {"steps": [{"id": "c", "type": "app.config", "name": "x", "key": "K", "value": "1", "address_of": "y/z"}]}
ok("KÖDER app.config mit zwei Quellen: abgelehnt",
   any("exactly one" in x for x in tr.recipe_problems(dict(copy.deepcopy(REZEPT), steps=P0["steps"]))))
ok("KÖDER ein Recht, das es nicht gibt", tb.rights_of_text("read asset")[1] != [] and tb.rights_of_text("")[1] != [])
ok("KÖDER Geheimnis im Panel", tb._panel_problems("x", {"forms": [{"token": "a"}]}) != []
   and tb._panel_problems("x", {"t": "x" * 20000}) != [] and tb._panel_problems("x", {"satz": "Rüste {auftrag}"}) == [])

print("=== ein Assistent, der einen Ort verlangt (RFC-0164) ===")
KARTEN = load("setup", "halle-maschinenkarten.json")
ok("das zweite Rezept der Halle ist gültig", tr.recipe_problems(KARTEN) == [] and at.setup_recipe_problems(KARTEN, "halle") == [],
   tr.recipe_problems(KARTEN) + at.setup_recipe_problems(KARTEN, "halle"))
ort = KARTEN["steps"][0]["items"][4]
ok("context geht unverändert durch", tb.render_items([ort], {k: "x" for k in ("tools_key", "model")}, "s")[0]["context"] == ort["context"])
ok("board (RFC-0165) geht unverändert durch", "board" in ort and tb.render_items([ort], {k: "x" for k in ("tools_key", "model")}, "s")[0]["board"] == ort["board"])
alt = copy.deepcopy(KARTEN)
alt["needs"]["tools"]["min_version"] = "0.64.0"
ok("KÖDER ein Gateway, das board nicht kennt: abgelehnt", any("needs the MCP gateway 0.65.0" in x for x in at.setup_recipe_problems(alt, "halle")))
alt["needs"]["tools"]["min_version"] = "0.63.0"
ok("KÖDER ein Gateway, das context nicht kennt: abgelehnt", any("needs the MCP gateway 0.64.0" in x for x in at.setup_recipe_problems(alt, "halle")))
ok("KÖDER Geheimnis oder Übergröße im context", any("context.token" in x for x in tb._setup_items_problems(
    "step 1", "s", [dict(ort, context={"bind": {"x": {"token": "a"}}})], {"tools_key": {}, "model": {}}))
   and tb._panel_problems("x", {"t": "x" * 20000}, "context") != [])
ok("KÖDER Geheimnis in board, board nur am Assistenten", tb._panel_problems("x", {"key": "a"}, "context") != [] and any("board.token" in x for x in tb._setup_items_problems(
    "step 1", "s", [dict(ort, board={"token": "a"})], {"tools_key": {}, "model": {}}))
   and tb._setup_items_problems("step 1", "s", [{"kind": "view", "id": "v", "board": {"a": {"b": "c"}}}], {}) != [])
ok("KÖDER context nur am Assistenten", tb._setup_items_problems("step 1", "s", [{"kind": "view", "id": "v", "context": {"a": {"b": "c"}}}], {}) != [])

print("=== der Knoten kopiert je Mandant ===")
tenants = a.load_tenants()
tenants.update({"t-kunde": {"label": "kunde", "name": "Kunde"}, "t-pxx": {"label": "pxx", "name": "PXX"}})
a.save_tenants(tenants)
pkg = tempfile.mkdtemp(prefix="oaap-pkg-")


def put(folder, name, doc):
    os.makedirs(os.path.join(pkg, folder), exist_ok=True)
    with open(os.path.join(pkg, folder, name), "w", encoding="utf-8") as f_:
        json.dump(doc, f_, ensure_ascii=False)


put("content", "halle-boden.json", BODEN)
put("content", "fremd.json", dict(BODEN, id="fremd"))
put("content", "gross.json", dict(BODEN, id="halle-gross", body={"t": "x" * (1024 * 1024)}))
put("setup", "halle-einrichten.json", REZEPT)
put("setup", "fremd.json", dict(REZEPT, id="fremd"))
G = {"mqtt": [], "reads": [], "writes": [], "groups": {}, "publishes": [], "subscribes": []}
REG = {"instances": {
    "kunde-halle": {"tenant": "t-kunde", "id": "i-h1", "app_id": "halle", "app_name": "Workshop-Halle", "name": "halle",
                    "version": MAN["app"]["version"], "content": "content", "setup_recipes": "setup", "mqtt": True, "port": 8101,
                    "config": [{"key": "HALLE_ANZEIGE", "label": "x"}, {"key": "HALLE_ASSISTENT", "label": "y"}]},
    "kunde-flows": {"tenant": "t-kunde", "id": "i-f1", "app_id": "node-red", "name": "flows", "version": "0.7.0", "port": 8102,
                    "setup": {"path": "/oaap/setup"}, "instance_rights": ["mqtt"], "granted": copy.deepcopy(G),
                    "content_types": ac.types_of(NR)},
    "kunde-werkzeuge": {"tenant": "t-kunde", "id": "i-w1", "app_id": "mcp-gateway", "name": "werkzeuge", "version": "0.68.1",
                        "setup": {"path": "/oaap/setup"}},
    "kunde-chat": {"tenant": "t-kunde", "id": "i-c1", "app_id": "chat", "name": "chat", "version": "0.54.0"}}}
a.save_registry(REG)
metas = a.app_content_publish_instance("kunde-halle", REG["instances"]["kunde-halle"], pkg)
c, s = metas
ok("Inhalt und Rezept liegen beim Mandanten", [x["id"] for x in c["contents"]] == ["halle-boden"]
   and [x["id"] for x in s["templates"]] == ["halle-einrichten"], metas)
why = {x["file"]: x["reason"] for x in c["dropped"] + s["dropped"]}
ok("KÖDER fremde ID und Körper über 1 MB sind gefallen, mit Grund",
   "must begin" in why.get("fremd.json", "") and "larger than 1024 KB" in why.get("gross.json", ""), why)
ok("im anderen Mandanten nichts", at.listing(a.app_recipes_root("t-pxx")) == []
   and ac.load(a.app_content_root("t-pxx"), "i-h1", "halle-boden") is None)
ok("KÖDER Pfad statt Kennung", ac.load(a.app_content_root("t-kunde"), "../x", "halle-boden") is None
   and ac.load(a.app_content_root("t-kunde"), "i-h1", "../../x") is None)

print("=== nie frei, Freigabe je Mandant ===")
GIVEN = {"quelle_ampel": "green", "ceiling": "yellow", **{k: "false" for k in REZEPT["params"] if k.startswith("darf_")},
         "darf_maschine_starten": "true"}
calls, door, wert = [], {}, {}


def fake_setup(key, inst, method, body=None, query="", actor="root", recipe=""):
    """Eine Tür, die sich merkt, was sie hat -- wie node-red und mcp-gateway."""
    calls.append((key, method, body))
    if method == "GET":
        return {"items": []}, ""
    out = []
    for it in body.get("items") or []:
        k = (key, it["kind"], it["id"])
        have = door.get(k)
        res = ("present" if have == it else "conflict" if have == "von Hand" else "outdated" if have and body["dry"]
               else "would_make" if body["dry"] else "made")
        if not body["dry"] and res == "made":
            door[k] = it
        out.append({"kind": it["kind"], "id": it["id"], "result": res})
    for it in body.get("remove") or []:
        out.append({"kind": it["kind"], "id": it["id"], "result": "conflict" if door.get((key, it["kind"], it["id"])) == "von Hand"
                    else "removed" if door.pop((key, it["kind"], it["id"]), None) else "gone", "note": "von Hand geändert"})
    return {"results": out}, ""


a.setup_call = fake_setup
a.setup_door = lambda i: str(((i or {}).get("setup") or {}).get("path") or "")
a.has_profile = lambda n: True
a.instance_rights_apply = lambda name, reg=None: a.save_registry(reg) or []
a.lan_address = lambda: "10.0.0.5"
a.apply_config = lambda key, inst, v: wert.update(v) or "changed"
real_entries = a.config_entries
a.config_entries = lambda key, inst: [dict(e, value=wert.get(e["key"], "")) if key == "kunde-halle" else e
                                       for e in real_entries(key, inst)]


def lauf(role="tenant_admin", tid="t-kunde", given=None):
    try:
        return a.tenant_recipe_run("halle-einrichten", "kunde", given or GIVEN, "kim", role, actor_tid=tid)
    except tb.Refusal as exc:
        return str(exc)


def zeile(label="kunde", role="tenant_admin"):
    a.tenant_recipe_view_write()
    with open(a.RECIPE_VIEW, encoding="utf-8") as f_:
        v = json.load(f_)
    return v, next((r for r in v["recipes"] if r["id"] == "halle-einrichten"), None)


r = lauf()
ok("KÖDER ohne Freigabe: der tenant_admin wird abgelehnt, nichts geschah", isinstance(r, str) and "not released" in r and not door, r)
v, row = zeile()
ok("die Sicht: nicht frei, keine Assistentenvorlage, mit App und Inhalt samt Hinweis auf Programmcode",
   row and row["free"] is False and row["offers"] == "" and row["app"]["name"] == "Workshop-Halle" and row["released_for"] == []
   and row["needs"]["flows"]["install"] is True
   and [(x["id"], x["runs_code"]) for x in row["contents"]] == [("halle-boden", True)], row)
ok("„Einrichten“: nur für den Betreiber, und nicht im anderen Mandanten",
   not rv.find_recipe(v, "halle-einrichten", "kunde", "tenant_admin")
   and rv.find_recipe(v, "halle-einrichten", "kunde", "server_admin")
   and not rv.find_recipe(v, "halle-einrichten", "pxx", "server_admin"))
ok("nicht unter „Assistenten“", not any(x["id"] == "halle-einrichten" for x in rv.templates_for(v, "kunde", "server_admin")))
ok("KÖDER „Beim Betreiber anfragen“ nennt das Rezept nur im Mandanten der App",
   "halle-einrichten" in {x["id"] for x in rv.requestable(v, "kunde")}
   and "halle-einrichten" not in {x["id"] for x in rv.requestable(v, "pxx")}
   and rv.request_form({"recipe": "halle-einrichten"}, v, "pxx")[0] is None)
good, msg = a.tenant_recipe_release("t-pxx", "recipe:halle-einrichten", True)
ok("KÖDER Freigabe in einem Mandanten ohne die App: abgelehnt", not good, msg)
ok("KÖDER der tenant_admin gibt nicht selbst frei",
   not a.tenant_recipe_release("t-kunde", "recipe:halle-einrichten", True, role="tenant_admin")[0])
good, msg = a.tenant_recipe_release("t-kunde", "recipe:halle-einrichten", True)
v, row = zeile()
ok("der Betreiber gibt frei; jetzt sieht es der tenant_admin", good and row["released_for"] == ["kunde"]
   and rv.find_recipe(v, "halle-einrichten", "kunde", "tenant_admin"), msg)

print("=== ein ganzer Lauf ===")
P = a.tenant_recipe_preview("halle-einrichten", "kunde", GIVEN, "kim", "tenant_admin", actor_tid="t-kunde")
ok("die Vorschau tut nichts und hält nirgends an",
   [x["verdict"] for x in P["rows"]] == ["present"] * 3 + ["absent"] * 5 and not door and not wert
   and all((c_[2] or {}).get("dry", True) for c_ in calls), P["rows"])
r = lauf()
ok("durchgelaufen", isinstance(r, dict) and r["state"] == "done", r if isinstance(r, str) else [(x["id"], x["state"], x.get("note")) for x in r["steps"]])
got = door.get(("kunde-flows", "content", "halle-boden@i-h1")) or {}
ok("der Flow kam mit Körper, Werten und Herkunft an",
   got.get("body") == BODEN["body"] and got.get("params", {}).get("THEMA") == "kunde-halle"
   and got.get("version") == BODEN["version"] and got.get("changed") == "stop", {k: v_ for k, v_ in got.items() if k != "body"})
ok("die Rechte stehen am Datensatz von Node-RED",
   a.granted_of(a.load_registry()["instances"]["kunde-flows"])["mqtt"]
   == [{"access": "read", "what": "kunde-halle"}, {"access": "write", "what": "kunde-halle"}])
ok("die Halle kennt die Adresse ihrer Anzeige", wert.get("HALLE_ANZEIGE") == "http://10.0.0.5:8102/dashboard/halle", wert)
ass = door.get(("kunde-werkzeuge", "assistant", "halle")) or {}
ok("der Assistent mit seinen Kacheln, die Klammern des Chats unberührt",
   ass.get("panel") == step(REZEPT, "assistent")["items"][4]["panel"], str(ass)[:300])
sicht = next(it for (k, kind, _i), it in door.items() if kind == "view")
ok("nur das angehakte Werkzeug schreibt", [k for k, x in sicht["writes"].items() if x == "true"] == ["maschine_starten"], sicht)
ok("der Lauf merkt sich App und Instanz", r["app"]["id"] == "halle" and r["app"]["origin"] == {"id": "i-h1", "key": "kunde-halle"}, r["app"])
P = a.tenant_recipe_preview("halle-einrichten", "kunde", GIVEN, "kim", "tenant_admin", actor_tid="t-kunde")
ok("zweiter Lauf: alles vorhanden", [x["verdict"] for x in P["rows"]] == ["present"] * 8, P["rows"])

print("=== neuer Stand, geänderter Reiter ===")
key = ("kunde-flows", "content", "halle-boden@i-h1")
put("content", "halle-boden.json", dict(BODEN, version="99.0.0"))
a.app_content_publish_instance("kunde-halle", a.load_registry()["instances"]["kunde-halle"], pkg)
P = a.tenant_recipe_preview("halle-einrichten", "kunde", GIVEN, "kim", "tenant_admin", actor_tid="t-kunde")
ok("nach einem Update der App ist der Flow „noch einzurichten“, von selbst geschah nichts",
   P["rows"][4]["verdict"] == "absent" and "outdated" in P["rows"][4]["note"] and door[key]["version"] == BODEN["version"], P["rows"][4])
was, door[key] = door[key], "von Hand"
r2 = lauf()
ok("KÖDER der Reiter wurde von Hand geändert: der Lauf hält vorher an, der Reiter bleibt",
   isinstance(r2, str) and "nothing was done" in r2 and door[key] == "von Hand", r2)
door[key] = was

print("=== Köder am Empfänger ===")


def mit(change):
    reg = a.load_registry()
    keep = copy.deepcopy(reg)
    change(reg["instances"])
    a.save_registry(reg)
    p_ = a.tenant_recipe_preview("halle-einrichten", "kunde", GIVEN, "kim", "tenant_admin", actor_tid="t-kunde")
    a.save_registry(dict(keep))      # a plain dict: put back whole, not merged (0.1.577)
    return p_["rows"][3:]


n = len(calls)
rows = mit(lambda i: i["kunde-flows"].pop("content_types"))
ok("KÖDER niemand nimmt den Typ: Konflikt mit Satz, die Tür wird nicht gefragt",
   rows[1]["verdict"] == "conflict" and "nimmt keine Inhalte vom Typ nodered-flow" in rows[1]["note"]
   and not any(c_[0] == "kunde-flows" for c_ in calls[n:]), rows[1])
rows = mit(lambda i: i["kunde-flows"].update(instance_rights=[]))
ok("KÖDER Node-RED ohne MQTT-Rechte: Konflikt", rows[0]["verdict"] == "conflict", rows[0])
a.has_profile = lambda n_: False
rows = mit(lambda i: i["kunde-flows"].update(granted=copy.deepcopy(G)))
ok("kein Broker auf dem Knoten: gesagt, bevor etwas geschieht", rows[0]["verdict"] == "conflict" and "Broker" in rows[0]["note"], rows[0])
a.has_profile = lambda n_: True
dr = a._BuildDrivers("kunde")
ok("KÖDER ein Rezept ohne App bringt keinen Inhalt mit",
   dr.check("app.setup", {"name": "flows", "items": [{"kind": "content", "type": "nodered-flow", "id": "halle-boden"}]}, {})[0] == "conflict")

print("=== Rückbau und Abgang ===")
back = a.tenant_recipe_rollback(r["id"], "kim", "tenant_admin", actor_tid="t-kunde")
ok("der Rückbau nimmt Flow, Assistent und Rechte zurück", back["state"] == "rolled-back" and key not in door
   and not a.granted_of(a.load_registry()["instances"]["kunde-flows"])["mqtt"], [(x["id"], x.get("note")) for x in back["steps"]])
r = lauf()
door[key] = "von Hand"
back = a.tenant_recipe_rollback(r["id"], "kim", "tenant_admin", actor_tid="t-kunde")
b_ = next(x for x in back["steps"] if x["id"] == "boden")
ok("ein von Hand geänderter Reiter bleibt beim Rückbau, und der Schritt sagt es",
   door.get(key) == "von Hand" and b_["note"].startswith("zurückgebaut; ") and " bleibt: " in b_["note"], b_)
door.pop(key)
r = lauf()
a.app_content_retire_instance("kunde-halle", a.load_registry()["instances"]["kunde-halle"])
v, row = zeile()
ok("App entfernt: Dateien und Rezept weg, der Flow bleibt", row is None and key in door
   and not os.path.isdir(os.path.join(a.app_content_root("t-kunde"), "i-h1")))
runs = rv.runs_for(v, "kunde")
ok("der Lauf sagt „Vorlage nicht mehr da“", any(x["id"] == r["id"] and x.get("gone") for x in runs), runs[:1])

print("alle grün" if not fails else f"{fails} Fehlschlag/Fehlschläge")
sys.exit(1 if fails else 0)

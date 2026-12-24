#!/usr/bin/env python3
"""Eigene Inhalte eines Mandanten (RFC-0161 Stufe 2), der Teil auf dem Host.

  * speichern aus einer App („Als Vorlage speichern“), hochladen, holen, löschen;
  * ein Flow aus einem Mandanten läuft in einem zweiten;
  * D6: ein Programm richtet der tenant_admin erst ein, wenn der Betreiber die
    ART einmal erlaubt hat; die Freigabe einer einzelnen Datei gibt es nicht;
  * KÖDER: ein Kennwort in einem Funktionsknoten wird mit der Stelle abgelehnt und
    nie wiederholt; fremder Mandant; Datei über 1 MB; Pfad statt Kennung; ein Stück
    einer Art, die der App nicht gehört; ein geänderter Inhalt nach der Vorschau.

Aufruf: python3 test/test_own_content.py
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-own-content-")
for p in ("", "services", "services/portal"):
    sys.path.insert(0, os.path.join(HERE, "..", "platform", p))

import appctl as a                                            # noqa: E402
import own_content as oc                                      # noqa: E402
import recipe_view as rv                                      # noqa: E402
import tenant_recipe as tr                                    # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail != "":
        print(f"      {str(detail)[:900]}")


FLOW = {"kind": "x", "title": "Boden", "params": {
    "THEMA": {"kind": "text", "label": "Instanz der App"}, "GRENZE": {"kind": "text", "label": "GRENZE", "default": "5"},
    "LEER": {"kind": "text", "label": "LEER", "default": ""}},
    "body": {"label": "Boden", "info": "", "nodes": [{"id": "a", "type": "function", "name": "Rechnen", "func": "return msg;", "wires": [[]]}],
             "configs": [], "mqtt_trees": {"THEMA": ["read"]}}}
FLOW.pop("kind")
KENNWORT = "sehr-geheim-4711"
BOESE = json.loads(json.dumps(FLOW))
BOESE["body"]["nodes"][0]["func"] = f'const password = "{KENNWORT}"; return msg;'
ASSI = {"title": "Werkstatt", "params": {}, "body": {"v": 1, "assistants": [
    {"id": "werkstatt", "title": "Werkstatt", "greeting": "Moin", "system": "Kurz.", "owner": "-", "from": "recipe:leer@1"}]}}

TEN = {"t-default": {"label": "node"}, "t-eins": {"label": "eins"}, "t-zwei": {"label": "zwei"}}
a.load_tenants = lambda: json.loads(json.dumps(TEN))
a.save_tenants = lambda t: (TEN.clear(), TEN.update(json.loads(json.dumps(t))))
a.default_tenant_id = lambda: "t-default"
a.ensure_default_tenant = lambda: "t-default"
LOG = []
a.audit_tenant = lambda what, tid, **kw: LOG.append((what, tid, kw))


def inst(tid, name, app, **kw):
    return dict({"tenant": tid, "id": f"i-{tid[2:]}-{name}", "app_id": app, "name": name, "version": "0.8.0", "port": 8100,
                 "setup": {"path": "/oaap/setup"}}, **kw)


NR = {"content_types": [{"type": "nodered-flow", "title": "Flow für Node-RED", "runs_code": True}]}
REG = {"instances": {"eins-flows": inst("t-eins", "flows", "node-red", **NR), "eins-werkzeuge": inst("t-eins", "werkzeuge", "mcp-gateway"),
                     "eins-hilfe": inst("t-eins", "hilfe", "help"), "zwei-nr": inst("t-zwei", "nr", "node-red", **NR)}}
a.save_registry(REG)
calls, door, stuecke = [], {}, {"tab1": FLOW, "boese": BOESE}


def fake_setup(key, i, method, body=None, query="", actor="root", recipe=""):
    calls.append((key, method, query, body))
    q = dict(a.urllib.parse.parse_qsl(query))
    if method == "GET":
        if q.get("kind") != "content-export":
            return {"items": []}, ""
        if i["app_id"] == "mcp-gateway":
            return ({"piece": ASSI, "notes": []} if q.get("id") else
                    {"items": [{"id": "werkstatt", "type": "assistant-template", "title": "Werkstatt", "can": True},
                               {"id": "x", "type": "nodered-flow", "title": "nicht meine Art"}]}), ""
        if q.get("id"):
            return ({"piece": stuecke[q["id"]], "notes": ["Hinweis der App"]} if q["id"] in stuecke else {"note": "weg"}), ""
        return {"items": [{"id": k, "type": "nodered-flow", "title": v["title"], "can": True} for k, v in stuecke.items()]}, ""
    out = []
    for it in body.get("items") or []:
        have = door.get((key, it["id"]))
        res = "present" if have == it else "would_make" if body["dry"] else "made"
        if res == "made":
            door[(key, it["id"])] = it
        out.append({"kind": it["kind"], "id": it["id"], "result": res})
    for it in body.get("remove") or []:
        out.append({"kind": it["kind"], "id": it["id"], "result": "removed" if door.pop((key, it["id"]), None) else "gone"})
    return {"results": out}, ""


a.setup_call = fake_setup


def job(op, tenant="eins", tid="t-eins", role="tenant_admin", **args):
    return a.tenant_recipe_job({"op": op, "args": dict(args, tenant=tenant)}, tid, role, "kim")


def sicht():
    a.tenant_recipe_view_write()
    with open(a.RECIPE_VIEW, encoding="utf-8") as f:
        return json.load(f)


print("=== speichern, hochladen, holen ===")
good, msg, ex = job("content-pieces")
ok("die Apps des Mandanten nennen ihre Stücke, jede nur ihre eigene Art", good and [(p["instance"], p["piece"]) for p in ex["pieces"]]
   == [("flows", "tab1"), ("flows", "boese"), ("werkzeuge", "werkstatt")], (msg, ex))
save = dict(instance="flows", type="nodered-flow", piece="tab1", id="boden", title="Unser Boden", summary="zeigt den Boden")
good, msg, _ = job("content-save", **save)
ok("gespeichert, mit dem Hinweis der App", good and "1.0.0 ist gespeichert" in msg and "Hinweis der App" in msg, msg)
good, msg, _ = job("content-save", **save)
ok("noch einmal unverändert: keine neue Fassung", good and "unverändert" in msg, msg)
stuecke["tab1"] = json.loads(json.dumps(FLOW))
stuecke["tab1"]["body"]["nodes"][0]["func"] = "return null;"
good, msg, _ = job("content-save", **save)
ok("geändert: die nächste Fassung von selbst", good and "1.0.1" in msg, msg)
good, msg, _ = job("content-save", **dict(save, piece="boese", id="boese"))
ok("KÖDER Kennwort im Funktionsknoten: abgelehnt mit der Stelle, nie mit dem Wert",
   not good and "„Rechnen“" in msg and "func" in msg and KENNWORT not in msg and KENNWORT not in json.dumps(LOG), msg)
ok("KÖDER eine Art, die der App nicht gehört", not job("content-save", **dict(save, instance="werkzeuge"))[0]
   and not job("content-save", **dict(save, instance="hilfe"))[0])
ok("KÖDER eine Instanz eines anderen Mandanten", not job("content-save", **dict(save, instance="nr"))[0])
for bad in ("../x", "Groß", "", "x" * 60):
    ok(f"KÖDER Kennung {bad[:8]!r}", not job("content-save", **dict(save, id=bad))[0])
good, msg, ex = job("content-read", id="boden")
DATEI = json.dumps(ex.get("content"), ensure_ascii=False)
ok("geholt: die ganze Datei", good and ex["content"]["version"] == "1.0.1" and ex["content"]["params"] == FLOW["params"], ex)
ok("KÖDER Pfad statt Kennung", not job("content-read", id="../boden")[0] and not job("content-delete", id="../boden")[0])
for op in ("content-pieces", "content-save", "content-upload", "content-read", "content-delete"):
    n = len(calls)
    ok(f"KÖDER {op} im fremden Mandanten", not job(op, tid="t-zwei", **dict(save, file=DATEI))[0] and len(calls) == n)

print("=== in den zweiten Mandanten ===")
Z = dict(tenant="zwei", tid="t-zwei")
ok("hochgeladen", job("content-upload", file=DATEI, **Z)[0])
ok("dieselbe Datei noch einmal: unverändert", job("content-upload", file=DATEI, **Z)[0])
anders = json.loads(DATEI)
anders["title"] = "Anders"
good, msg, _ = job("content-upload", file=json.dumps(anders), **Z)
ok("geändert, aber gleiche Fassung: abgelehnt statt still ersetzt", not good and "höhere Fassung" in msg, msg)
for label, file, want in (("kein JSON", "{", "kein JSON"), ("über 1 MB", "x" * (1024 * 1024 + 1), "größer als"),
                          ("andere Datei", "{}", "keine Inhaltsdatei"),
                          ("Kennwort", DATEI.replace("return null;", f"password='{KENNWORT}'"), "Rechnen")):
    good, msg, _ = job("content-upload", file=file, **Z)
    ok(f"KÖDER hochladen, {label}", not good and want in msg and KENNWORT not in msg, msg)

v = sicht()
row = rv.own_contents(v, "zwei", "tenant_admin")[0]
ok("D6: noch nicht erlaubt, mit dem Weg zum Betreiber", not row["usable"] and "Programmcode" in row["why"] and row.get("ask"), row)
ok("… der tenant_admin findet das Rezept nicht, der Betreiber schon", not rv.find_recipe(v, "eigen-boden", "zwei", "tenant_admin")
   and rv.find_recipe(v, "eigen-boden", "zwei", "server_admin"))
ok("… nichts davon im anderen Mandanten oder in der Anfrageliste",
   {c["id"] for c in rv.own_contents(v, "eins", "tenant_admin")} == {"boden"}
   and "eigen-boden" not in {r["id"] for r in rv.requestable(v, "zwei")})
W = {"params": {"ziel": "nr", "thema": "saal"}, "recipe": "eigen-boden"}
good, msg, _ = job("run", **W, **Z)
ok("KÖDER ohne Erlaubnis: abgelehnt, nichts geschah", not good and "erlaubt" in msg and not door, msg)
ok("KÖDER die Freigabe der einzelnen Datei gibt es nicht", not a.tenant_recipe_release("t-zwei", "recipe:eigen-boden", True)[0])
TEN["t-zwei"]["tenant_admin_may"] = ["recipe:eigen-boden@1"]
ok("… und zählt auch nicht, wenn sie im Datensatz steht", not job("run", **W, **Z)[0] and not door)
TEN["t-zwei"].pop("tenant_admin_may")
ok("KÖDER der tenant_admin erlaubt sich die Art nicht selbst", not job("content-allow", type="nodered-flow", **Z)[0])
good, msg, _ = job("content-allow", tenant="zwei", tid="t-default", role="server_admin", type="nodered-flow")
ok("der Betreiber erlaubt die Art, nur hier", good and TEN["t-zwei"]["tenant_admin_may"] == ["content:nodered-flow"]
   and "tenant_admin_may" not in TEN["t-eins"], msg)
v = sicht()
ok("jetzt benutzbar; der Betreiber sieht, für wen", rv.own_contents(v, "zwei", "tenant_admin")[0]["usable"]
   and rv.programs(v) == [{"type": "nodered-flow", "title": "Flow für Node-RED", "allowed": ["zwei"]}], v["content_types"])
rdoc = json.load(open(a.tenant_recipe_path("eigen-boden", "t-zwei"), encoding="utf-8"))
ok("das erzeugte Rezept hält alle Regeln; ein leerer Wert fragt nicht", tr.recipe_problems(rdoc) == []
   and set(rdoc["params"]) == {"thema", "grenze", "geaendert"} and "default" not in rdoc["params"]["thema"], rdoc["params"])
good, msg, ex = job("preview", **W, **Z)
ok("Vorschau: wird angelegt, nichts geschah", good and [r["verdict"] for r in ex["preview"]["rows"]] == ["absent"] and not door, (msg, ex))
good, msg, ex = job("run", **W, **Z)
it = door.get(("zwei-nr", "boden@eigen")) or {}
ok("eingerichtet, mit den Werten dieses Mandanten und der Vorgabe", good and it.get("params") == {"THEMA": "saal", "GRENZE": "5", "LEER": ""}
   and it["version"] == "1.0.1" and it["body"]["nodes"][0]["func"] == "return null;", (msg, it))
run = ex.get("run")
ok("zweiter Lauf: vorhanden", "nichts zu tun" in job("preview", **W, **Z)[1])
neu = dict(json.loads(DATEI), version="1.1.0", summary="neu")
ok("höhere Fassung ersetzt", job("content-upload", file=json.dumps(neu), **Z)[0])
ok("„neuer Stand vorhanden“ am Lauf", any("1.1.0" in (r.get("newer") or "") for r in rv.runs_for(sicht(), "zwei")), rv.runs_for(sicht(), "zwei"))
good, msg, _ = job("content-delete", id="boden", **Z)
ok("gelöscht; Eingerichtetes bleibt und der Lauf behauptet keine entfernte App", good and door
   and not any(r.get("gone") for r in rv.runs_for(sicht(), "zwei")), msg)
ok("… und lässt sich trotzdem noch zurücknehmen", job("rollback", run=run, **Z)[0] and not door, door)
ok("ein gelöschter Inhalt hat kein Rezept mehr", a.own_recipe_file("t-zwei", "eigen-boden") is None
   and not rv.own_contents(sicht(), "zwei", "tenant_admin"))

print("=== Assistent als Vorlage ===")
S = dict(instance="werkzeuge", type="assistant-template", piece="werkstatt", id="werkstatt", title="", summary="")
ok("gespeichert, Titel aus der App", job("content-save", **S)[0] and job("content-read", id="werkstatt")[2]["content"]["title"] == "Werkstatt")
v = sicht()
LEER = {"id": "leer", "title": "Leer", "version": "1.2.0", "major": 1, "problem": "", "offers": "assistant", "free": True,
        "card": {"title": "Leer"}, "needs": {}, "params": {}, "steps": [], "assistant_map": {"title": "titel", "system": "anweisung"}}
v["recipes"].append(LEER)
own = rv.own_assistants(v, "eins", "tenant_admin")
ok("öffnet die Vorlage vorausgefüllt", len(own) == 1 and own[0]["rid"] == "leer"
   and own[0]["prefill"] == {"titel": "Werkstatt", "anweisung": "Kurz."}, own)
ok("… ohne Erlaubnis des Betreibers (kein Programm) und ohne eigenes Rezept",
   not any(r["id"] == "eigen-werkstatt" for r in v["recipes"]) and not next(
       c for c in rv.own_contents(v, "eins", "tenant_admin") if c["id"] == "werkstatt").get("ask"))
zu_viele = json.loads(json.dumps(job("content-read", id="werkstatt")[2]["content"]))
zu_viele.update(id="zwei-auf-einmal", body={"v": 1, "assistants": ASSI["body"]["assistants"] * 2})
ok("KÖDER zwei Assistenten in einer Vorlage", not job("content-upload", file=json.dumps(zu_viele))[0])

print("=== Grenzen ===")
klein = {"content": oc.ac.FORMAT, "type": "nodered-flow", "version": "1.0.0", "title": "k", "body": {"label": "k"}}
voll = tempfile.mkdtemp()
got = [oc.put(voll, dict(klein, id=f"k{n}"), "kim", "jetzt")[0] is not None for n in range(oc.MAX_OWN + 1)]
ok("höchstens 50 je Mandant", got == [True] * oc.MAX_OWN + [False])
ok("die Kennung trägt nur eine Art", oc.put(voll, dict(klein, id="k1", type="case-process", version="2.0.0"), "kim", "jetzt")[0] is None)
ok("Speichern und Löschen stehen im Log des Mandanten", {("tenant.content.save", "t-eins"), ("tenant.content.delete", "t-zwei"),
   ("tenant.content.allow", "t-zwei")} <= {(w, t) for w, t, _k in LOG})

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)

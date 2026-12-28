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
import base64
import io
import json
import os
import sys
import tempfile
import zipfile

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

print("=== Inhaltspaket (Stufe 3) ===")
KOPF = {"package": "oaap.content-package/1", "id": "werkstatt", "version": "1.0.0", "title": "Werkstattpaket", "summary": "Flow und Prozess"}
PFLOW = dict(json.loads(DATEI), id="p-boden", version="1.0.0", title="Paketboden")
PROZ = {"content": oc.ac.FORMAT, "type": "case-process", "id": "p-ablauf", "version": "1.0.0", "title": "Ablauf",
        "params": {"THEMA": {"kind": "text", "label": "Instanz der App"}}, "body": "<bpmn/>"}


def zipped(files=None, kopf=None, top="", raw=()):
    m = {"oaap-content.json": json.dumps(dict(KOPF, **(kopf or {}))), "content/01-flow.json": json.dumps(PFLOW),
         "content/02-prozess.json": json.dumps(PROZ), "README.md": "x"}
    m.update(files or {})
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for k, t in m.items():
            if t is not None:
                z.writestr(top + k, t)
        for i, t in raw:
            z.writestr(i, t)
    return b.getvalue()


def lade(raw, **kw):
    return job("content-upload", zip=base64.b64encode(raw).decode(), **dict(Z, **kw))


VG = {"content_types": [{"type": "case-process", "title": "Prozess für Vorgänge", "runs_code": False}]}
good, msg, _ = lade(zipped())
ok("hochgeladen: zwei Inhalte und ein Paket", good and "2 Inhalten" in msg and {c["id"] for c in oc.listing(a.own_content_root("t-zwei"))}
   == {"p-boden", "p-ablauf"}, msg)
ok("dasselbe noch einmal: unverändert", "unverändert" in lade(zipped())[1])
p = rv.own_packages(sicht(), "zwei", "tenant_admin")[0]
ok("ohne empfangende App: nicht benutzbar, mit dem Namen der Art", not p["usable"] and "case-process" in p["why"], p)
r = a.load_registry()
r["instances"]["zwei-faelle"] = inst("t-zwei", "faelle", "vorgaenge", **VG)
a.save_registry(r)
v = sicht()
p = rv.own_packages(v, "zwei", "tenant_admin")[0]
ok("mit ihr: benutzbar, und nichts davon im anderen Mandanten", p["usable"] and p["recipe"] == "eigenpaket-werkstatt"
   and not rv.own_packages(v, "eins", "server_admin"), p)
rdoc = json.load(open(a.tenant_recipe_path("eigenpaket-werkstatt", "t-zwei"), encoding="utf-8"))
ok("das Rezept macht der Knoten: je App ein Bedarf, je Inhalt ein Schritt, gleiche Werte einmal", tr.recipe_problems(rdoc) == []
   and set(rdoc["needs"]) == {"ziel_node_red", "ziel_vorgaenge"} and set(rdoc["params"]) == {"thema", "grenze", "geaendert"}
   and [s["items"][0]["id"] for s in rdoc["steps"]] == ["p-boden", "p-ablauf"], rdoc)
PW = {"params": {"ziel_node_red": "nr", "ziel_vorgaenge": "faelle", "thema": "saal"}, "recipe": "eigenpaket-werkstatt"}
TEN["t-zwei"]["tenant_admin_may"] = []
good, msg, _ = job("run", **PW, **Z)
ok("KÖDER eine der Arten ist ein Programm und nicht erlaubt: nichts geschah", not good and "Flow für Node-RED" in msg and not door, msg)
ok("KÖDER die Freigabe des einzelnen Pakets gibt es nicht", not a.tenant_recipe_release("t-zwei", "recipe:eigenpaket-werkstatt", True)[0])
TEN["t-zwei"]["tenant_admin_may"] = ["content:nodered-flow"]
good, msg, ex = job("run", **PW, **Z)
ok("erlaubt: beide Apps bekommen ihren Teil", good and set(door) == {("zwei-nr", "p-boden@eigen"), ("zwei-faelle", "p-ablauf@eigen")}
   and door[("zwei-faelle", "p-ablauf@eigen")]["params"] == {"THEMA": "saal"}, (msg, door))
lauf = ex.get("run")
ok("KÖDER ein Inhalt eines Pakets geht nicht allein und wird nicht einzeln ersetzt", not job("content-delete", id="p-boden", **Z)[0]
   and not job("content-upload", file=json.dumps(dict(PFLOW, version="9.0.0")), **Z)[0])
good, msg, _ = lade(zipped({"content/01-flow.json": json.dumps(dict(PFLOW, title="Anders"))}, {"version": "1.1.0"}))
ok("KÖDER ein geänderter Inhalt ohne höhere Fassung", not good and "Anders" in msg, msg)
neu = zipped({"content/01-flow.json": json.dumps(dict(PFLOW, title="Anders", version="1.1.0")), "content/02-prozess.json": None}, {"version": "1.1.0"})
ok("neue Fassung ersetzt das Ganze", lade(neu)[0] and {c["id"] for c in oc.listing(a.own_content_root("t-zwei"))} == {"p-boden"})
ok("„neuer Stand vorhanden“ am Lauf", any("1.1.0" in (x.get("newer") or "") for x in rv.runs_for(sicht(), "zwei")))
ok("KÖDER das alte Paket danach", not lade(zipped())[0])
ok("zurücknehmen nimmt aus beiden Apps", job("rollback", run=lauf, **Z)[0] and not door, door)
ok("löschen nimmt die Inhalte mit; im fremden Mandanten nicht", not job("package-delete", id="werkstatt")[0]
   and job("package-delete", id="werkstatt", **Z)[0] and not oc.listing(a.own_content_root("t-zwei"))
   and a.own_recipe_file("t-zwei", "eigenpaket-werkstatt") is None)
ok("ein Ordner um alles ist erlaubt", oc.read_package(zipped(top="paket/"))[2] == "")
job("content-upload", file=json.dumps(dict(PFLOW)), **Z)
good, msg, _ = lade(zipped())
ok("KÖDER die Kennung trägt schon ein eigener Inhalt: nichts vom Paket bleibt", not good and "p-boden" in msg
   and {c["id"] for c in oc.listing(a.own_content_root("t-zwei"))} == {"p-boden"} and not oc.packages(a.own_content_root("t-zwei")), msg)
job("content-delete", id="p-boden", **Z)


def other_method(method):
    """CS 1363: diese Verfahren entpackt Python bis 3.13.17 ohne Grenze in den Speicher."""
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(zipped())) as src, zipfile.ZipFile(buf, "w", method) as z:
        for n in src.namelist():
            z.writestr(n, src.read(n))
    return buf.getvalue()


LINK = zipfile.ZipInfo("content/09.json")
LINK.external_attr = 0o120777 << 16
for label, raw, want in (
        ("mit eigenem Rezept", zipped({"setup/x.json": "{}"}), "gehört nicht"), ("Pfad nach außen", zipped({"content/../../x.json": "{}"}), "gehört nicht"),
        ("Rückstrich", zipped({"content/..\\x.json": "{}"}), "gehört nicht"), ("Verknüpfung", zipped(raw=[(LINK, "/etc/passwd")]), "Verknüpfung"),
        ("mit bzip2 gepackt", other_method(zipfile.ZIP_BZIP2), "Verfahren"), ("mit LZMA gepackt", other_method(zipfile.ZIP_LZMA), "Verfahren"),
        ("ohne Kopf", zipped({"oaap-content.json": None}), "fehlt"), ("kaputt", b"PK\x03\x04" + b"x" * 40, "nicht lesbar"),
        ("Bombe", zipped({"content/03.json": "0" * (30 * 1024 * 1024)}), "größer"), ("kein Inhalt", zipped({"content/01-flow.json": None, "content/02-prozess.json": None}), "keinen Inhalt"),
        ("Kennwort", zipped({"content/01-flow.json": json.dumps(PFLOW).replace("return null;", f"password='{KENNWORT}'")}), "Rechnen"),
        ("gleicher Name, andere Vorgabe", zipped({"content/02-prozess.json": json.dumps(dict(PROZ, params={"THEMA": {"kind": "text", "label": "x", "default": "y"}}))}), "THEMA"),
        ("doppelte Kennung", zipped({"content/03.json": json.dumps(PROZ)}), "zweimal"), ("lange Kennung", zipped(kopf={"id": "a" * 31}), "Kennung"),
        ("fremdes Feld", zipped(kopf={"recipe": {}}), "recipe"), ("21 Inhalte", zipped({f"content/z{n}.json": "{}" for n in range(24)}), "höchstens")):
    good, msg, _ = lade(raw)
    ok(f"KÖDER Paket {label}", not good and want in msg and KENNWORT not in msg and not oc.packages(a.own_content_root("t-zwei")), msg)
quelle = "".join(open(os.path.join(HERE, "..", "platform", f), encoding="utf-8").read()
                 for f in ("appctl.py", "services/app_content.py", "services/own_content.py", "services/tenant_recipe.py",
                           "services/portal/app.py", "services/portal/recipe_view.py"))
ok("der Code der Plattform nennt keine der beiden Arten", '"nodered-flow"' not in quelle and "case-process" not in quelle)

print("=== Grenzen ===")
klein = {"content": oc.ac.FORMAT, "type": "nodered-flow", "version": "1.0.0", "title": "k", "body": {"label": "k"}}
voll = tempfile.mkdtemp()
got = [oc.put(voll, dict(klein, id=f"k{n}"), "kim", "jetzt")[0] is not None for n in range(oc.MAX_OWN + 1)]
ok("höchstens 50 je Mandant", got == [True] * oc.MAX_OWN + [False])
ok("die Kennung trägt nur eine Art", oc.put(voll, dict(klein, id="k1", type="case-process", version="2.0.0"), "kim", "jetzt")[0] is None)

print("=== Die Namen der beiden Listen (CS 1357) ===")
P7 = dict(klein, title="Störer")
for cid in ("packages", "index"):
    good, msg, _ = job("content-upload", file=json.dumps(dict(P7, id=cid)), **Z)
    ok(f"KÖDER die Kennung {cid} gehört der Plattform", not good and cid in msg, msg)
    ok(f"KÖDER {cid} beim Speichern aus einer App", oc.from_piece({"body": {"label": "k"}}, "nodered-flow", cid, "x")[0] is None)
    good, msg, _ = lade(zipped({"content/03.json": json.dumps(dict(P7, id=cid))}))
    ok(f"KÖDER {cid} in einem Paket", not good and cid in msg, msg)
# ein Knoten, auf dem es vor der Prüfung geschah
job("content-upload", file=json.dumps(PFLOW), **Z)
liste = os.path.join(a.own_content_root("t-zwei"), "packages.json")
oc._write(liste, oc.encode(dict(P7, id="packages")))
ok("eine überschriebene Paketliste kostet nur sich selbst", oc.packages(a.own_content_root("t-zwei")) == []
   and a.tenant_recipe_view_write() and "p-boden" in json.dumps(sicht()["own_contents"]["zwei"]))
os.remove(liste)
echt = oc.listing


def kaputt(root):
    if root == a.own_content_root("t-eins"):
        raise ValueError("beschädigt")
    return echt(root)


oc.listing = kaputt
ok("KÖDER ein beschädigter Mandant hält die Seite der anderen nicht auf", a.tenant_recipe_view_write()
   and "p-boden" in json.dumps(sicht()["own_contents"].get("zwei")))
oc.listing = echt
job("content-delete", id="p-boden", **Z)

ok("Speichern und Löschen stehen im Log des Mandanten", {("tenant.content.save", "t-eins"), ("tenant.content.delete", "t-zwei"),
   ("tenant.content.allow", "t-zwei")} <= {(w, t) for w, t, _k in LOG})

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)

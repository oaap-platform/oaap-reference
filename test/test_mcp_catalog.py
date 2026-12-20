"""Katalog einer App fuer das Gateway (RFC-0073 §16 D15a, Manifest 0.34, CS 1236).

    py -3 -W ignore test/test_mcp_catalog.py

Anlass: an oaap-demo bekam das MCP-Gateway beim Lesen des Katalogs der
Flottenansicht 403 -- deren Route verlangt admin/support, die Maschinen-
kennung des Gateways traegt nur user (D15). Mit `mcp_catalog: {roles: [user]}`
oeffnet eine App ihren Katalog dieser Kennung, und nur den Katalog.

Was hier gehalten wird (jede Zeile hat einen Koeder):

1. Manifest: `mcp_catalog` nur als Objekt mit `roles`, nur Rollennamen,
   nie public oder server_admin, nur neben einer MCP-Tuer.
2. Der Registry-Eintrag traegt die Rollen, neu gelesen bei jeder Installation.
3. Die Erkundungs-Tuer fragt Routenrollen UND Katalogrollen; die Tuer fuer
   Aufrufe mit Person (Verfahren I) fragt weiter nur die Routenrollen.
4. Ohne das Feld bleibt alles wie vorher (D15 unveraendert).
5. Aendern sich die Katalogrollen, ist die Site des Gateways hinter.
"""
import contextlib
import io as _io
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = tempfile.mkdtemp(prefix="oaap-mcp-catalog-test-")
os.environ["OAAP_DATA_DIR"] = DATA
sys.path.insert(0, os.path.join(HERE, "..", "platform"))

import appctl as m                                            # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:600]}")


# ------------------------------------------------------------- 1. Manifest
print("1. Manifest 0.34")
ok("der Knoten liest Manifest 0.34", m.MANIFEST_MINOR >= 34)
base = {"oaap_manifest": "0.34",
        "app": {"id": "probe", "version": "1.0.0", "name": "Probe", "type": "native"},
        "services": {"web": {"build": ".", "port": 8000}},
        "health": {"path": "/healthz"},
        "routes": [{"path": "/", "roles": ["admin", "support"]}],
        "mcp": {"path": "/mcp"}}


def man_errs(extra, drop=()):
    doc = dict(base, **extra)
    for k in drop:
        doc.pop(k, None)
    out, err = _io.StringIO(), _io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            m.validate_manifest(doc)
    except SystemExit:
        pass
    return [ln for ln in (out.getvalue() + err.getvalue()).splitlines()
            if ln.strip().startswith("- ")]


ok("mcp_catalog: {roles: [user]} neben einer Tuer gilt",
   man_errs({"mcp_catalog": {"roles": ["user"]}}) == [],
   man_errs({"mcp_catalog": {"roles": ["user"]}}))
for label, extra, drop, word in (
        ("kein Objekt", {"mcp_catalog": ["user"]}, (), "object expected"),
        ("unbekannter Schluessel", {"mcp_catalog": {"roles": ["user"], "x": 1}}, (),
         "only 'roles'"),
        ("leere Liste", {"mcp_catalog": {"roles": []}}, (), "at least one role"),
        ("kein Rollenname", {"mcp_catalog": {"roles": ["User!"]}}, (), "not a role name"),
        ("public", {"mcp_catalog": {"roles": ["public"]}}, (), "opens nothing"),
        ("server_admin", {"mcp_catalog": {"roles": ["server_admin"]}}, (), "opens nothing"),
        ("ohne MCP-Tuer", {"mcp_catalog": {"roles": ["user"]}}, ("mcp",),
         "only for an app that declares an MCP door")):
    errs = man_errs(extra, drop)
    ok(f"abgelehnt: {label}", any(word in e for e in errs), errs)

# ----------------------------------------------------- 2. Registry-Eintrag
print("2. Registry")
ok("mcp_catalog_roles liest das Manifest, sortiert und ohne Doppel",
   m.mcp_catalog_roles(dict(base, mcp_catalog={"roles": ["user", "operator", "user"]}))
   == ["operator", "user"])
ok("… und den Registry-Eintrag (eine Liste)",
   m.mcp_catalog_roles({"mcp": {"path": "/mcp"}, "mcp_catalog": ["user"]}) == ["user"])
ok("… nichts ohne Tuer",
   m.mcp_catalog_roles({"mcp": {}, "mcp_catalog": ["user"]}) == [])
ok("… nichts bei einer verbotenen Rolle im Eintrag (von Hand geaendert)",
   m.mcp_catalog_roles({"mcp": {"path": "/mcp"}, "mcp_catalog": ["user", "public"]}) == [])
src = open(os.path.join(HERE, "..", "platform", "appctl.py"), encoding="utf-8").read()
ok("die Installation schreibt mcp_catalog in den Eintrag",
   '"mcp_catalog": mcp_catalog_roles(m),' in src)

# ---------------------------------------------------- 3./4. Die zwei Tueren
print("3. Erkundungs-Tuer und Tuer mit Person")


def rec(name, port, mcp="", sources=False, roles=("user",), catalog=None):
    c = f"oaap-app-{name}"
    r = {"app_id": name, "app_name": name, "version": "1.0.0", "channel": "production",
         "port": port, "container": c, "svc_port": 8000, "tenant": "t1",
         "id": name.ljust(12, "x")[:12], "name": name,
         "services": [{"service": "", "container": c, "image": "", "build": "", "port": 8000}],
         "routes": [{"path": "/", "roles": list(roles)}], "visibility": {},
         "mcp": {"path": mcp} if mcp else {}, "mcp_sources": sources}
    if catalog is not None:
        r["mcp_catalog"] = catalog
    return r


def insts(catalog):
    return {"gw": rec("gw", 8120, mcp="/mcp", sources=True),
            "fv": rec("fv", 8121, mcp="/mcp", roles=("admin", "support"), catalog=catalog)}


def uri_of(lines, door):
    for i, ln in enumerate(lines):
        if ln.strip() == f"handle {door} {{":
            for x in lines[i:i + 20]:
                if x.strip().startswith("uri /verify?"):
                    return x.strip()
    return ""


with_cat = insts(["user"])
disc = uri_of(m.mcp_discover_lines(with_cat, "gw"), "/platform/mcp/discover/fv")
act = uri_of(m.mcp_door_lines(with_cat, "gw"), "/platform/mcp/to/fv")
ok("die Erkundungs-Tuer fragt admin, support UND user",
   disc.startswith("uri /verify?roles=admin,support,user&"), disc)
ok("… und bleibt die Erkundungs-Tuer (discover=)",
   "&instance=fv&discover=oaap.mcp.sources:gw" in disc, disc)
ok("die Tuer mit Person fragt weiter nur admin, support",
   act.startswith("uri /verify?roles=admin,support&"), act)

without = insts(None)
disc0 = uri_of(m.mcp_discover_lines(without, "gw"), "/platform/mcp/discover/fv")
ok("ohne mcp_catalog fragt die Erkundungs-Tuer nur die Routenrollen (D15)",
   disc0.startswith("uri /verify?roles=admin,support&"), disc0)
spec0 = [d for d in m.mcp_door_specs(without, "gw") if d["name"] == "fv"]
ok("… und die Beschreibung der Tuer traegt kein discover_roles",
   spec0 and "discover_roles" not in spec0[0], spec0)

open_route = insts(["user"])
open_route["fv"]["routes"] = [{"path": "/", "roles": ["public"]}]
spec1 = [d for d in m.mcp_door_specs(open_route, "gw") if d["name"] == "fv"]
ok("eine offene Route bleibt offen: Katalogrollen machen sie nicht enger",
   spec1 and spec1[0]["roles"] == [] and "discover_roles" not in spec1[0], spec1)

# -------------------------------------------------------- 5. Marker der Site
print("4. Marker")
ok("aendern sich die Katalogrollen, aendert sich der Marker der Gateway-Site",
   m.mcp_sources_digest(with_cat, "gw") != m.mcp_sources_digest(without, "gw"))

print()
print("ALLE PRUEFUNGEN BESTANDEN" if not fails else f"{fails} PRUEFUNG(EN) FEHLGESCHLAGEN")
sys.exit(1 if fails else 0)

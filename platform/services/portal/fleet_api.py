"""RFC-0089 §12 (L8): a tenant owner's commands for integrators and the chat.

The card „Service auf anderen Knoten“ (stage 4) as a second and third
door: REST under the management API (`oaap.core.management` 0.2) and an
MCP face beside it, with the same key from „Zugänge“. Neither does more
than the card: it reads the caller's own links from the view file and
hands a request `op: service` to the host through the spool -- the host
(`appctl._fleet_command_service`) finds the link of the ACTOR's tenant
again and fixes the scope to it. The spool is data, not trust.

Only a tenant_admin calls these routes. The hub's server_admin sends from
the page „Flotte“ or with `oaap fleet command send`: a key never sends a
node verb.

0.1.533 (CS 1234): the same MCP face as a SOURCE of the tenant's MCP
gateway. The platform names it `fleet-service` for a gateway whose tenant
has a link on this hub (appctl fleet_mcp_source); its door carries the
signed-in person and SETS the gateway's tenant in TENANT_HEADER. So the
chat reaches the two tools with the person's own login -- no key. The
door's tenant only narrows: a tool runs for a tenant owner of exactly
that tenant, never for anyone else.

The pure parts (`service_view`, `check_send`, `mcp_answer`,
`door_refusal`) are plain functions, tested without a running portal."""
import json
import os
import time

from flask import Blueprint, jsonify, request

TENANT_VERBS = ("backup.tenant", "instance.restart", "instance.standby", "instance.wake")
PATH = "/api/v1/tenant/fleet-commands"
MCP_PATH = "/api/v1/tenant/mcp"
DOOR_PATH = "/fleet-service/mcp"          # appctl FLEET_MCP_PATH
TENANT_HEADER = "X-OAAP-Fleet-Tenant"     # appctl FLEET_TENANT_HEADER
ROWS = 30
WAITING_MAX = 10        # commands still „wartet“ per hub tenant before a new one is refused
SEND_WAIT = 12          # seconds the MCP face waits for the host's sentence
MCP_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
SERVER = "oaap-fleet-service"
VERSION = "0.1"
INSTRUCTIONS = ("Service für die Instanzen dieses Mandanten auf anderen Knoten der Flotte: "
                "Mandant sichern, Instanz neu starten, schlafen legen oder wecken. Erst "
                "fleet_service_list (was verknüpft und freigegeben ist, die letzten Kommandos), "
                "dann fleet_service_send. Jeder Aufruf von fleet_service_send wird bestätigt; "
                "sag vorher, an welchen Knoten und welche Instanz er geht. Die Antwort des "
                "Knotens kommt meist binnen ein bis zwei Minuten und steht dann in "
                "fleet_service_list.")

bp = Blueprint("fleet_api", __name__)
CTX = {}          # filled by init()


# ------------------------------------------------------------------ pure

def service_view(cv, mine, rows=ROWS):
    """What the tenant owner may see and send -- only this tenant's links
    and only the commands sent for this tenant. The view file holds every
    tenant's; the filter is here, on the server. The card on the page
    „Flotte“ reads the same function. None: nothing linked."""
    hub = (cv or {}).get("hub") if isinstance(cv, dict) else None
    if not mine or not isinstance(hub, dict):
        return None
    nodes = {n.get("name"): n for n in hub.get("nodes") or [] if isinstance(n, dict)}
    links = []
    for x in hub.get("links") or []:
        if not isinstance(x, dict) or x.get("for") != mine:
            continue
        n = nodes.get(x.get("node")) or {}
        acc = n.get("accepts")
        fr = (n.get("tenants") or {}).get(x.get("tenant")) or []
        links.append({"node": x.get("node"), "tenant": x.get("tenant"), "seen": acc,
                      "verbs": [v for v in TENANT_VERBS if v in fr and v in (acc or [])],
                      "instances": [str(i) for i in ((n.get("instances") or {})
                                                     .get(x.get("tenant")) or [])]})
    if not links:
        return None
    got = [r for r in hub.get("rows") or [] if isinstance(r, dict) and r.get("for") == mine]
    return {"links": links, "rows": got[:rows]}


# The hub's rows mix the node's English answer words with the hub's own
# German „wartet“ / „keine Antwort“. Programs read the API: one set of
# English codes there; the tool texts say what each means.
API_STATE = {"wartet": "waiting", "keine Antwort": "no_answer", "accepted": "accepted",
             "done": "done", "failed": "failed", "refused": "refused", "ignored": "ignored"}


def api_state(st):
    return API_STATE.get(st, "unknown")


def public(svc):
    """The API's answer: no `for` (the caller's own tenant id), the
    sender's line, the args and the node's answer -- nothing else."""
    svc = svc or {"links": [], "rows": []}
    return {"links": [{"node": x["node"], "tenant": x["tenant"], "verbs": x["verbs"],
                       "instances": x["instances"]} for x in svc["links"]],
            "commands": [{**{k: r.get(k) for k in ("id", "node", "verb", "args", "scope", "by",
                                                   "issued", "expires", "text", "at")},
                          "state": api_state(r.get("state"))}
                         for r in svc["rows"]]}


def check_send(body, svc):
    """A request to send -> (args for the spool, None) or (None, sentence).
    Checked here for a clear answer; the host checks all of it again."""
    if not isinstance(body, dict):
        return None, "Der Aufruf braucht node, tenant und verb."
    extra = set(body) - {"node", "tenant", "verb", "instance"}
    if extra:
        return None, f"Unbekannte Felder: {', '.join(sorted(extra))}."
    node = str(body.get("node") or "").strip().lower()[:40]
    tenant = str(body.get("tenant") or "").strip().lower()[:31]
    verb = str(body.get("verb") or "").strip()
    inst = str(body.get("instance") or "").strip()[:100]
    if verb not in TENANT_VERBS:
        return None, f"verb ist eines von: {', '.join(TENANT_VERBS)}."
    link = next((x for x in (svc or {}).get("links") or []
                 if x["node"] == node and x["tenant"] == tenant), None)
    if not link:
        return None, "Dieser Mandant ist mit diesem Knoten nicht verknüpft."
    if verb not in link["verbs"]:
        return None, (f"{verb} ist auf {node} für {tenant} nicht freigegeben "
                      f"(freigegeben: {', '.join(link['verbs']) or 'nichts'}).")
    if verb == "backup.tenant":
        if inst:
            return None, "backup.tenant nimmt keine Instanz."
    elif not inst:
        return None, f"{verb} braucht instance."
    waiting = sum(1 for r in (svc or {}).get("rows") or [] if r.get("state") == "wartet")
    if waiting >= WAITING_MAX:
        return None, (f"Schon {waiting} Kommandos warten auf Antwort -- erst die abwarten.")
    return {"node": node, "verb": verb, "tenant": tenant,
            "instance": "" if verb == "backup.tenant" else inst}, None


def _tool(name, title, description, properties=None, required=(), writes=False):
    ann = {"title": title, "readOnlyHint": not writes, "destructiveHint": False,
           "openWorldHint": False}
    if writes:
        ann["idempotentHint"] = False
    return {"name": name, "title": title, "description": description,
            "inputSchema": {"type": "object", "properties": properties or {},
                            **({"required": list(required)} if required else {}),
                            "additionalProperties": False},
            "annotations": ann}


TOOLS = [
    _tool("fleet_service_list", "Service auf anderen Knoten",
          "Nennt die Knoten, mit denen dieser Mandant verknüpft ist, je Knoten den Mandanten "
          "dort, die freigegebenen Kommandos und die Instanzen, dazu die letzten Kommandos "
          "dieses Mandanten mit ihrem Stand im Feld state: waiting = wartet auf Antwort, "
          "accepted = angenommen, läuft noch, done = erledigt, failed = fehlgeschlagen, "
          "refused = vom Knoten abgelehnt, ignored = übergangen, no_answer = keine Antwort "
          "bis zum Ablauf (niemand hat abgelehnt)."),
    _tool("fleet_service_send", "Service-Kommando senden",
          "Sendet ein Kommando an einen verknüpften Knoten: backup.tenant sichert den "
          "Mandanten dort, instance.restart / instance.standby / instance.wake wirken auf eine "
          "Instanz. Nur was fleet_service_list als freigegeben nennt. Antwortet mit der "
          "Nummer des Kommandos; das Ergebnis steht danach in fleet_service_list.",
          {"node": {"type": "string", "description": "Name des Knotens"},
           "tenant": {"type": "string", "description": "Mandant auf dem Knoten"},
           "verb": {"type": "string", "enum": list(TENANT_VERBS)},
           "instance": {"type": "string", "description": "Instanz (nicht bei backup.tenant)"}},
          ("node", "tenant", "verb"), writes=True),
]
TOOL_NAMES = frozenset(t["name"] for t in TOOLS)


def door_refusal(user, role, mine, door_tid, tenants):
    """'' when the caller behind the gateway's door may call a tool, else
    the sentence. Only a person (the discovery door carries the gateway's
    machine principal: it gets the catalogue, never a tool), only a
    tenant owner, and only of the door's own tenant."""
    user = str(user or "")
    if not door_tid or door_tid not in (tenants or {}):
        return "Diese Tür nennt keinen Mandanten dieses Knotens."
    if not user or user.startswith(("instance:", "remote:", "client:", "device:")):
        return ("Die Kommandos antworten nur einer angemeldeten Person -- ohne Person gibt "
                "es nur den Katalog.")
    if role != "tenant_admin":
        return ("Service-Kommandos sendet der Besitzer des Mandanten (tenant_admin); "
                "der server_admin der Zentrale nimmt die Seite „Flotte“.")
    if mine != door_tid:
        return "Diese Person gehört nicht zum Mandanten dieses Gateways."
    return ""


def mcp_answer(msg, ctx):
    """The answer to one JSON-RPC message; None for a notification.
    `ctx` gives `svc()` -> service_view of the caller and
    `send(args)` -> (ok, sentence, command id); `refuse`, when set, is
    the sentence every tool call gets (the catalogue stays open)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not msg.get("method"):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600,
                                                         "message": "Invalid Request"}}
    if "id" not in msg:
        return None
    method = msg["method"]
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    def ok(result):
        return {"jsonrpc": "2.0", "id": msg["id"], "result": result}

    def said(text, error=True):
        return ok({"content": [{"type": "text", "text": text}], "isError": error})

    if method == "initialize":
        asked = params.get("protocolVersion")
        return ok({"protocolVersion": asked if asked in MCP_VERSIONS else MCP_VERSIONS[0],
                   "capabilities": {"tools": {}},
                   "serverInfo": {"name": SERVER, "version": VERSION},
                   "instructions": INSTRUCTIONS})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method in ("prompts/list", "resources/list"):
        return ok({method.split("/")[0]: []})
    if method != "tools/call":
        return {"jsonrpc": "2.0", "id": msg["id"],
                "error": {"code": -32601, "message": "Method not found"}}
    name = params.get("name")
    args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
    if ctx.get("refuse") and name in TOOL_NAMES:
        return said(ctx["refuse"])
    try:
        if name == "fleet_service_list":
            return said(json.dumps(public(ctx["svc"]()), ensure_ascii=False), error=False)
        if name == "fleet_service_send":
            cargs, why = check_send(args, ctx["svc"]())
            if why:
                return said(why)
            done, text, cid = ctx["send"](cargs)
            return said(json.dumps({"ok": done, "message": text, "command": cid},
                                   ensure_ascii=False), error=not done)
    except Exception as e:  # noqa: BLE001 -- a sentence, never a crash of the door
        return said(f"Das ging nicht ({type(e).__name__}).")
    return {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32602,
                                                          "message": "Unknown tool"}}


# ------------------------------------------------------------------ doors

def _err(code, text):
    return jsonify({"error": text}), code


def _owner(write=False):
    """-> (hub tenant id, None) or (None, error). Only a tenant owner."""
    tid, role, bad = CTX["gate"](write)
    if bad:
        return None, bad
    if role != "tenant_admin":
        return None, _err(403, "only a tenant owner (tenant_admin) sends service commands "
                               "here; the server_admin uses the page Flotte or "
                               "'oaap fleet command send'")
    return tid, None


def _svc(tid):
    return service_view(CTX["read_view"](), tid)


def _enqueue(tid, args):
    return CTX["enqueue"](tid, "tenant_admin", "service", args, action="fleet-command")


def _result(rid, wait):
    """(ok, sentence, command id) once the host has answered, or
    (None, '', '') after `wait` seconds."""
    path = os.path.join(CTX["spool"], "jobs", rid, "result.json")
    end = time.monotonic() + wait
    while True:
        res = CTX["read_json"](path)
        if res:
            return bool(res.get("ok")), str(res.get("message") or ""), str(res.get("command") or "")
        if time.monotonic() >= end:
            return None, "", ""
        time.sleep(0.5)


@bp.get(PATH)
def fleet_list():
    tid, bad = _owner()
    if bad:
        return bad
    return jsonify(public(_svc(tid)))


@bp.post(PATH)
def fleet_send():
    tid, bad = _owner(write=True)
    if bad:
        return bad
    try:
        body = json.loads(request.data.decode("utf-8")) if request.data else {}
    except (ValueError, UnicodeDecodeError):
        return _err(400, "the body is not JSON")
    args, why = check_send(body, _svc(tid))
    if why:
        return _err(429 if why.startswith("Schon ") else 400, why)
    rid = _enqueue(tid, args)
    return jsonify({"job": rid, "status_url": f"/api/v1/tenant/jobs/{rid}"}), 202


@bp.post(MCP_PATH)
def fleet_mcp():
    # a call with a key needs no extra header; one with a session does
    # (management 0.1 §2.1) -- tools/call can write
    tid, bad = _owner(write=True)
    if bad:
        return bad
    if not (request.content_type or "").startswith("application/json"):
        return _err(415, "MCP speaks JSON (Content-Type: application/json)")
    if (request.content_length or 0) > 64 * 1024:
        return _err(413, "body too large (64 KB)")
    try:
        msg = json.loads(request.get_data(cache=False) or b"{}")
    except ValueError:
        return jsonify({"jsonrpc": "2.0", "id": None,
                        "error": {"code": -32700, "message": "Parse error"}})

    return _mcp_reply(mcp_answer(msg, _mcp_ctx(tid)))


def _mcp_ctx(tid, refuse=""):
    def send(args):
        rid = _enqueue(tid, args)
        done, text, cid = _result(rid, SEND_WAIT)
        if done is None:
            return True, (f"Übergeben (Auftrag {rid}); der Knotendienst hat noch nicht "
                          "geantwortet. Das Kommando steht gleich in fleet_service_list."), ""
        return done, text, cid
    return {"svc": lambda: _svc(tid), "send": send, "refuse": refuse}


def _mcp_reply(out):
    if out is None:
        return "", 202
    resp = jsonify(out)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.post(DOOR_PATH)
def fleet_door():
    """The source `fleet-service` behind an MCP gateway's door (CS 1234).
    Only with the door's header; JSON only (no simple cross-site form)."""
    door_tid = (request.headers.get(TENANT_HEADER) or "").strip()
    tenants = CTX["tenants"]() if CTX.get("tenants") else {}
    if not door_tid or door_tid not in tenants:
        return _err(403, "Die Kommandos als MCP-Quelle erreicht man nur durch die Tür "
                         "eines MCP-Gateways.")
    if not (request.content_type or "").startswith("application/json"):
        return _err(415, "MCP speaks JSON (Content-Type: application/json)")
    if (request.content_length or 0) > 64 * 1024:
        return _err(413, "body too large (64 KB)")
    try:
        msg = json.loads(request.get_data(cache=False) or b"{}")
    except ValueError:
        return jsonify({"jsonrpc": "2.0", "id": None,
                        "error": {"code": -32700, "message": "Parse error"}})
    role, mine = CTX["scope"]()
    why = door_refusal(request.headers.get("X-OAAP-User", ""), role, mine, door_tid, tenants)
    return _mcp_reply(mcp_answer(msg, _mcp_ctx(door_tid, refuse=why)))


@bp.get(DOOR_PATH)
def fleet_door_get():
    return "", 405, {"Allow": "POST"}


@bp.get(MCP_PATH)
def fleet_mcp_get():
    # Streamable HTTP without a server stream: JSON answers only, no session
    _tid, bad = _owner()
    if bad:
        return bad
    return _err(405, "POST JSON-RPC here; this door keeps no stream")


def init(app, gate, enqueue, read_view, read_json, spool, scope=None, tenants=None):
    CTX.update(gate=gate, enqueue=enqueue, read_view=read_view, read_json=read_json,
               spool=spool, scope=scope, tenants=tenants)
    app.register_blueprint(bp)

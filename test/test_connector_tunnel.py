#!/usr/bin/env python3
"""Der Tunnel, Stufe 2 (oaap.net.connector 0.1, RFC-0033).

Zwei echte Prozesse des Verbindungsdienstes -- aussen und innen -- und
ein Backend in diesem Prozess. Das Gateway wird gespielt: der Test ruft
`/via/...` so, wie das Gateway es tut, mit dessen Schluessel.

Festgehalten werden die Regeln der Spec, nicht das heutige Verhalten:

- der Schluessel ist die einzige Tuer, und ein unbekannter und ein
  widerrufener Schluessel bekommen dieselbe Antwort (2.2, 2.4);
- aussen stehen die NAMEN der Angebote, nie die Adressen (2.4, T10);
- die Pruefung passiert innen, vor dem Backend, gegen die aktuelle
  Liste -- und was abgelehnt wird, erreicht das Backend nicht (2.6);
- ein Angebot entfernen, pausieren, widerrufen: jedes schneidet sofort,
  und aussen kann niemand wieder aufmachen (2.3);
- `/via` ohne den Schluessel des Gateways und mit fremdem Mandanten
  wird abgelehnt (2.5);
- derselbe Schluessel ein zweites Mal ersetzt die alte Verbindung (2.4).

Braucht aiohttp (wie der Dienst selbst).
Aufruf: python3 test/test_connector_tunnel.py
"""
import asyncio
import calendar
import contextlib
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

import aiohttp
from aiohttp import web
from yarl import URL

HERE = os.path.dirname(os.path.abspath(__file__))
SERVICE = os.path.join(HERE, "..", "platform", "services", "connect", "app.py")
sys.path.insert(0, os.path.dirname(SERVICE))
import app as connect                                          # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(SERVICE)))
import connect_fresh                                           # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:700]}")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f)
    os.replace(tmp, path)
    # mtime granularity on some file systems -- make every write visible
    global _writes
    _writes += 1
    t = time.time() + _writes * 0.001
    os.utime(path, (t, t))


_writes = 0


def lan_ip():
    """An address of this machine that is not loopback -- the service
    refuses loopback offers on purpose (spec 2.3), so the backend must
    listen somewhere else. Nothing is sent: a UDP connect only picks
    the interface."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def read_state(side):
    try:
        with open(os.path.join(side["state"], "state.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def side(root, name):
    d = {k: os.path.join(root, name, k) for k in ("apps", "secrets", "state")}
    for p in d.values():
        os.makedirs(p, exist_ok=True)
    d["port"] = free_port()
    return d


def start(s):
    env = dict(os.environ, CONNECT_APPS=s["apps"], CONNECT_SECRETS=s["secrets"],
               CONNECT_STATE=s["state"], CONNECT_PORT=str(s["port"]),
               CONNECT_STATE_BEAT="1", PYTHONUNBUFFERED="1")
    s["log"] = open(os.path.join(s["state"], "..", "stderr.txt"), "w")
    s["proc"] = subprocess.Popen([sys.executable, SERVICE], env=env,
                                 stdout=s["log"], stderr=subprocess.STDOUT)


async def until(pred, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        await asyncio.sleep(0.1)
    return pred()


# --- das Backend hinter dem inneren Knoten ---------------------------------
SEEN = []
HUGE = 480                      # chunks of 64 KiB: 30 MiB, more than any buffer


async def backend_handler(request):
    body = await request.read()
    SEEN.append({"method": request.method, "path": request.raw_path,
                 "headers": dict(request.headers), "len": len(body),
                 "sha": hashlib.sha256(body).hexdigest()})
    if request.path.endswith("/big"):
        return web.Response(body=b"x" * (3 * 1024 * 1024 + 7))
    if request.path.endswith("/huge"):
        resp = web.StreamResponse()
        await resp.prepare(request)
        try:
            for _ in range(HUGE):
                await resp.write(b"h" * 65536)
        except ConnectionError:
            pass
        return resp
    return web.json_response(SEEN[-1])


async def old_peer(http, base, key, gw):
    """An inner node from before CS 1369 names no window and cannot be told
    to stop: beyond its buffer its call ends, and ends visibly."""
    async with http.ws_connect(base + "/connect/tunnel", protocols=(connect.SUBPROTOCOL,),
                               headers={"Authorization": "Bearer " + key}) as ws:
        await ws.send_json({"t": "hello", "connector": "old", "version": 1,
                            "offers": [{"name": "erp", "kind": "http"}]})
        await asyncio.sleep(0.3)

        async def call(path):
            async with http.get(base + "/via/x01/erp" + path, headers=gw()) as r:
                return r.status, await r.read()

        async def opened():
            while True:
                msg = await ws.receive(timeout=10)
                if msg.type == aiohttp.WSMsgType.TEXT and json.loads(msg.data)["t"] == "open":
                    return json.loads(msg.data)
        t = asyncio.ensure_future(call("/a"))
        m = await opened()
        ok("CS 1369: an old inner node is not promised a window", "window" not in m, m)
        await ws.send_json({"t": "head", "id": m["id"], "status": 200, "headers": []})
        await ws.send_bytes(connect.frame(connect.DATA, m["id"], b"old"))
        await ws.send_bytes(connect.frame(connect.END, m["id"]))
        ok("CS 1369: an old inner node still answers", await t == (200, b"old"))

        t = asyncio.ensure_future(call("/cut"))
        m = await opened()
        await ws.send_json({"t": "head", "id": m["id"], "status": 200, "headers": []})
        await ws.send_bytes(connect.frame(connect.DATA, m["id"], b"half"))
        await ws.send_json({"t": "cancel", "id": m["id"]})
        try:
            whole = await asyncio.wait_for(t, 5)
        except (aiohttp.ClientError, ConnectionError):
            whole = None
        ok("CS 1369: an answer cut off is an error for the caller, not a short answer",
           whole is None, whole)

        # many calls nobody takes from (no head yet, so not even a socket
        # swallows some of it): together no more than 64 MiB, and a call that
        # hoards nothing is not the one that pays for it
        async def sleeper():
            async with http.get(base + "/via/x01/erp/s", headers=gw()) as r:
                await asyncio.sleep(60)
        tasks = [asyncio.ensure_future(sleeper()) for _ in range(6)]
        ids = [(await opened())["id"] for _ in tasks]
        t = asyncio.ensure_future(call("/klein"))
        small = (await opened())["id"]
        await ws.send_json({"t": "head", "id": small, "status": 200, "headers": []})
        for _ in range(230):
            for i in ids:
                await ws.send_bytes(connect.frame(connect.DATA, i, b"s" * connect.CHUNK))
        await ws.send_bytes(connect.frame(connect.DATA, small, b"da"))
        await ws.send_bytes(connect.frame(connect.END, small))
        ok("CS 1369: beside six hoarders a small call is answered", await t == (200, b"da"))
        cut = 0
        with contextlib.suppress(asyncio.TimeoutError):
            while True:
                msg = await asyncio.wait_for(ws.receive(), 1)
                if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED):
                    break
                cut += msg.type == aiohttp.WSMsgType.TEXT and json.loads(msg.data)["t"] == "cancel"
        ok("CS 1369: only as many hoarders are cut off as needed", cut == 2, (cut,))
        for x in tasks:
            x.cancel()

        s = connect.Stream(connect.OLD_PEER_BUFFER)
        n = 0
        while s.put(b"x" * connect.CHUNK):
            n += 1
        ok("CS 1369: the buffer for an old inner node ends at 16 MiB",
           n * connect.CHUNK == connect.OLD_PEER_BUFFER, n)


async def main():
    root = tempfile.mkdtemp(prefix="oaap-connector-test-")
    outer, inner = side(root, "outer"), side(root, "inner")
    bport = free_port()
    bapp = web.Application(client_max_size=64 * 1024 ** 2)
    bapp.router.add_route("*", "/{tail:.*}", backend_handler)
    brunner = web.AppRunner(bapp)
    await brunner.setup()
    bhost = lan_ip()
    await web.TCPSite(brunner, bhost, bport).start()

    KEY = "oaapc_" + "k" * 43
    GW = "gw-" + "g" * 40
    key_rec = {"hash": hashlib.sha256(KEY.encode()).hexdigest(), "tenant": "t1"}
    write_json(os.path.join(outer["apps"], "connect.json"),
               {"schema": "0.1", "keys": {"x01": key_rec}})
    with open(os.path.join(outer["secrets"], "gateway.key"), "w") as f:
        f.write(GW)
    backend = f"http://{bhost}:{bport}/base"
    inner_conf = {"schema": "0.1", "connectors": {"x01": {
        "endpoint": f"http://127.0.0.1:{outer['port']}", "plain": True,
        "paused": False,
        "offers": {"erp": {"to": backend, "path": "/api", "methods": ["GET", "POST", "HEAD"]},
                   "all": {"to": backend}}}}}
    write_json(os.path.join(inner["apps"], "connect.json"), inner_conf)
    write_json(os.path.join(inner["secrets"], "connector-keys.json"), {"keys": {"x01": KEY}})

    # the offer check is pure -- judged before anything runs
    ok("offer: portal refused", connect.offer_refusal("http://portal:8000/") != "")
    ok("offer: identity refused, by its full name too", connect.offer_refusal("http://identity:8000/") != ""
       and connect.offer_refusal("http://identity.oaap_default:8000/") != "")
    ok("offer: localhost refused", connect.offer_refusal("http://localhost:9000/") != "")
    ok("offer: 127.0.0.2 refused", connect.offer_refusal("http://127.0.0.2/") != "")
    ok("offer: gateway on 8098 refused",
       connect.offer_refusal("http://oaap-gateway-1:8098/") != "")
    ok("offer: another platform container refused",
       connect.offer_refusal("http://oaap-portal-1:8000/") != "")
    ok("offer: gateway front door accepted",
       connect.offer_refusal("http://gateway:80/twin/") == "")
    ok("offer: a LAN backend accepted",
       connect.offer_refusal("https://erp.lan:8443/api") == "")
    ok("offer: user info refused", connect.offer_refusal("http://u:p@erp.lan/") != "")
    ok("path: %2e%2e is a segment", connect.clean_path("/api/%2e%2e/x")[1] != "")
    ok("path: backslash refused", connect.clean_path("/api\\..\\x")[1] != "")
    ok("prefix: /api does not cover /apix", not connect.under_prefix("/apix", "/api"))
    ok("prefix: /api covers /api/x", connect.under_prefix("/api/x", "/api"))

    start(outer)
    start(inner)
    base = f"http://127.0.0.1:{outer['port']}"
    try:
        async with aiohttp.ClientSession(auto_decompress=False) as http:
            async def up():
                try:
                    async with http.get(base + "/healthz") as r:
                        return r.status == 200
                except aiohttp.ClientError:
                    return False
            for _ in range(80):
                if await up():
                    break
                await asyncio.sleep(0.1)

            # 1 -- the key is the only door
            async with http.get(base + "/connect/tunnel",
                                headers={"Authorization": "Bearer nope"}) as r:
                ok("T1 unknown key -> 401", r.status == 401, r.status)

            # connected AND announced: the hello follows the handshake
            connected = await until(lambda: (read_state(outer).get("tunnels", {})
                                             .get("x01", {}).get("connected"))
                                    and read_state(outer)["tunnels"]["x01"]["offers"])
            ok("the inner node dials out and the tunnel stands", connected,
               open(os.path.join(root, "inner", "stderr.txt")).read()[-800:]
               if not connected else "")
            st = read_state(outer)
            names = [o["name"] for o in st["tunnels"]["x01"]["offers"]]
            ok("T10 outer state names the offers", names == ["all", "erp"], names)
            ok("T10 outer state carries no address",
               str(bport) not in json.dumps(st) and bhost not in json.dumps(st))
            # the state file follows a change within about a second -- poll it,
            # do not read it once (the one flaky line of this test)
            ok("inner state: connected", await until(
                lambda: read_state(inner).get("connectors", {}).get("x01", {}).get("connected"), 5))
            # 0.1.286: the file is rewritten on a beat even when nothing
            # changes -- so a file that stops changing means a dead service
            t_before = read_state(inner).get("time")
            beat = await until(lambda: read_state(inner).get("time") != t_before, 4)
            ok("heartbeat: state.json rewritten without a change, beat named",
               beat and read_state(inner).get("beat") == 1, read_state(inner).get("time"))
            ok("heartbeat: a live file is believed",
               connect_fresh.judge(read_state(inner))[0] is not None)

            def gw(tenant="t1", key=GW):
                h = {connect.GW_CALLER: "orders", connect.GW_DEST: f"{tenant}/erp",
                     "Authorization": "Bearer dest-credential",
                     "X-Forwarded-For": "10.9.9.9"}
                if key:
                    h[connect.GW_KEY] = key
                return h

            # 2 -- a call arrives as sent, with the credential and its own Host
            SEEN.clear()
            # encoded=True: the client must not normalise %2F itself, or
            # the test would prove nothing about the service
            async with http.get(URL(base + "/via/x01/erp/api/orders/42?q=1&x=%2F",
                                    encoded=True), headers=gw()) as r:
                body = await r.json() if r.status == 200 else await r.text()
            ok("T2 a call through the tunnel -> 200", r.status == 200, body)
            if r.status == 200:
                ok("T2 path and query intact below the base",
                   body["path"] == "/base/api/orders/42?q=1&x=%2F", body["path"])
                ok("T2 the credential arrives", body["headers"].get("Authorization")
                   == "Bearer dest-credential", body["headers"])
                ok("T2 Host is the backend's", body["headers"].get("Host")
                   == f"{bhost}:{bport}", body["headers"].get("Host"))
                leaked = [h for h in body["headers"] if h.lower().startswith("x-oaap-connect")
                          or h.lower() == "x-forwarded-for"]
                ok("T2 none of the gateway's headers, no X-Forwarded-For", not leaked, leaked)

            # bodies both ways
            blob = os.urandom(1024 * 1024 + 13)
            async with http.post(base + "/via/x01/erp/api/upload", data=blob,
                                 headers=gw()) as r:
                b = await r.json() if r.status == 200 else {}
            ok("a 1 MiB request body arrives whole",
               b.get("len") == len(blob) and b.get("sha") == hashlib.sha256(blob).hexdigest(), b)
            # oaap-test 2026-09-25: an Expect passed on hung every large
            # upload for 120 s -- the backend here would answer it, a
            # plain http.server does not, so the rule is: it never arrives
            async with http.post(base + "/via/x01/erp/api/upload", data=blob,
                                 headers={**gw(), "Expect": "100-continue"}) as r:
                b = await r.json() if r.status == 200 else {}
            ok("Expect: 100-continue is answered here, never passed to the backend",
               r.status == 200 and "Expect" not in (b.get("headers") or {}), (r.status, b))
            async with http.get(base + "/via/x01/erp/api/big", headers=gw()) as r:
                big = await r.read()
            ok("a 3 MiB answer arrives whole", len(big) == 3 * 1024 * 1024 + 7, len(big))
            # 1369 -- a caller that does not read holds up nobody but itself
            async def asleep(path):
                rd_, wr_ = await asyncio.open_connection("127.0.0.1", outer["port"], limit=1024)
                head = "".join(f"{k}: {v}\r\n" for k, v in gw().items())
                wr_.write(f"GET {path} HTTP/1.1\r\nHost: x\r\n{head}\r\n".encode())
                await wr_.drain()
                wr_.transport.pause_reading()
                return wr_
            sleepers = [await asleep("/via/x01/erp/api/huge") for _ in range(3)]
            await asyncio.sleep(1.5)
            t0 = time.monotonic()
            async with http.get(base + "/via/x01/erp/api/orders", headers=gw()) as r:
                await r.read()
            took = time.monotonic() - t0
            ok("CS 1369: three callers asleep, the next call goes through at once",
               r.status == 200 and took < 1.5, (r.status, round(took, 2)))
            got = 0
            async with http.get(base + "/via/x01/erp/api/huge", headers=gw()) as r:
                async for chunk in r.content.iter_chunked(65536):
                    got += len(chunk)
                    if got < 40 * 65536:
                        await asyncio.sleep(0.02)
            ok("CS 1369: a slow reader still gets 30 MiB whole", got == HUGE * 65536, got)
            blob30 = os.urandom(1024 * 1024) * 30
            async with http.post(base + "/via/x01/erp/api/upload", data=blob30,
                                 headers=gw()) as r:
                b = await r.json() if r.status == 200 else {}
            ok("CS 1369: a 30 MiB request body arrives whole",
               b.get("sha") == hashlib.sha256(blob30).hexdigest(), b.get("len"))
            for w_ in sleepers:
                w_.transport.abort()

            async with http.head(base + "/via/x01/erp/api/orders", headers=gw()) as r:
                ok("HEAD passes", r.status == 200, r.status)

            # 3 -- refused inside, and the backend receives nothing
            SEEN.clear()
            async with http.get(base + "/via/x01/nope/x", headers=gw()) as r:
                ok("T3 an offer not announced -> 404", r.status == 404, r.status)
            async with http.delete(base + "/via/x01/erp/api/orders/1", headers=gw()) as r:
                ok("T3 a method not allowed -> 405", r.status == 405, r.status)
            async with http.get(base + "/via/x01/erp/api/%2e%2e/secret", headers=gw()) as r:
                ok("T3 %2e%2e escaping the prefix -> 403", r.status == 403, r.status)
            async with http.get(base + "/via/x01/erp/apix", headers=gw()) as r:
                ok("T3 outside the prefix -> 403", r.status == 403, r.status)
            ok("T3 the backend received none of them", SEEN == [], SEEN)

            # 7 -- only the gateway, only the tunnel's own tenant
            async with http.get(base + "/via/x01/erp/api/x", headers=gw(key="")) as r:
                ok("T7 /via without the gateway's key -> 403", r.status == 403, r.status)
            async with http.get(base + "/via/x01/erp/api/x", headers=gw(key="wrong")) as r:
                ok("T7 /via with a wrong key -> 403", r.status == 403, r.status)
            async with http.get(base + "/via/x01/erp/api/x", headers=gw(tenant="t2")) as r:
                other_tenant = (r.status, await r.text())
            ok("T6 a destination of another tenant -> refused", other_tenant[0] == 502,
               other_tenant)
            ok("T6/T7 the backend received none of them", SEEN == [], SEEN)

            # the stream log: one line per call, no header value, no query
            logf = os.path.join(inner["state"], "log", "connector-x01.jsonl")
            lines = [json.loads(x) for x in open(logf, encoding="utf-8")]
            ok("inner stream log: one line per call that reached the inner side",
               len(lines) >= 6, len(lines))
            txt = open(logf, encoding="utf-8").read()
            ok("stream log holds no credential and no query",
               "dest-credential" not in txt and "q=1" not in txt)
            ok("stream log names caller and destination",
               lines[0].get("caller") == "orders" and lines[0].get("destination") == "t1/erp",
               lines[0])

            # 4 -- removing an offer cuts at once, the outer side unchanged
            del inner_conf["connectors"]["x01"]["offers"]["all"]
            write_json(os.path.join(inner["apps"], "connect.json"), inner_conf)
            gone = await until(lambda: [o["name"] for o in read_state(outer)["tunnels"]["x01"]["offers"]]
                               == ["erp"])
            ok("T4 removing an offer re-announces the list", gone)
            async with http.get(base + "/via/x01/all/x", headers=gw()) as r:
                ok("T4 a call to the removed offer -> 404", r.status == 404, r.status)

            # 8 -- the same key a second time replaces the first
            async with http.ws_connect(base + "/connect/tunnel", protocols=(connect.SUBPROTOCOL,),
                                       headers={"Authorization": "Bearer " + KEY}) as ghost:
                await ghost.send_str(json.dumps({"t": "hello", "connector": "ghost",
                                                 "offers": [], "version": 1}))
                took = await until(lambda: read_state(outer)["tunnels"]["x01"].get("connector")
                                   == "ghost", 5)
                ok("T8 a second connection with the same key takes the tunnel", took)
                replaced = await until(lambda: "replaced" in (read_state(inner)["connectors"]
                                                              ["x01"].get("last_error") or ""), 5)
                ok("T8 the first one is told it was replaced", replaced,
                   read_state(inner)["connectors"]["x01"])
            back = await until(lambda: read_state(outer)["tunnels"]["x01"].get("connector")
                               == "x01" and read_state(outer)["tunnels"]["x01"]["connected"], 10)
            ok("the connector comes back after its ghost left", back)

            # 5 -- pause: closed, 502, and the outer side cannot reopen
            inner_conf["connectors"]["x01"]["paused"] = True
            write_json(os.path.join(inner["apps"], "connect.json"), inner_conf)
            t0 = time.monotonic()
            down = await until(lambda: not read_state(outer)["tunnels"]["x01"]["connected"], 6)
            ok("T5 pause closes the tunnel within 5 s", down and time.monotonic() - t0 < 5.5,
               round(time.monotonic() - t0, 2))
            async with http.get(base + "/via/x01/erp/api/x", headers=gw()) as r:
                t = await r.text()
                ok("T5 a call while paused -> 502 with a sentence",
                   r.status == 502 and "not connected" in t, (r.status, t))
            await asyncio.sleep(3)
            ok("T5 a paused connector does not reconnect",
               not read_state(outer)["tunnels"]["x01"]["connected"])
            await old_peer(http, base, KEY, gw)     # now, while the real one keeps away
            await until(lambda: not read_state(outer)["tunnels"]["x01"]["connected"], 6)
            inner_conf["connectors"]["x01"]["paused"] = False
            write_json(os.path.join(inner["apps"], "connect.json"), inner_conf)
            ok("resume reconnects", await until(
                lambda: read_state(outer)["tunnels"]["x01"]["connected"], 8))

            # backend down -> 502 with a sentence
            await brunner.cleanup()
            async with http.get(base + "/via/x01/erp/api/x", headers=gw()) as r:
                t = await r.text()
                ok("a backend that is down -> 502 with a sentence",
                   r.status == 502 and "not reachable" in t, (r.status, t))

            # 1 -- revoke: the same answer as unknown, and the tunnel closes
            write_json(os.path.join(outer["apps"], "connect.json"),
                       {"schema": "0.1", "keys": {}})
            t0 = time.monotonic()
            closed = await until(lambda: not (read_state(outer).get("tunnels") or {})
                                 .get("x01", {}).get("connected"), 6)
            ok("T1 revoking closes a connected tunnel within 5 s",
               closed and time.monotonic() - t0 < 5.5, round(time.monotonic() - t0, 2))
            async with http.get(base + "/connect/tunnel",
                                headers={"Authorization": "Bearer " + KEY}) as r:
                ok("T1 a revoked key gets the same 401 as an unknown one", r.status == 401,
                   r.status)
            async with http.get(base + "/via/x01/erp/api/x", headers=gw()) as r:
                revoked = (r.status, await r.text())
            ok("T6 a revoked tunnel and another tenant's get the SAME answer",
               revoked == other_tenant, (revoked, other_tenant))
            told = await until(lambda: "401" in (read_state(inner)["connectors"]["x01"]
                                                 .get("last_error") or "")
                               or "revoked" in (read_state(inner)["connectors"]["x01"]
                                                .get("last_error") or ""), 6)
            ok("the inner side says why", told, read_state(inner)["connectors"]["x01"])
    finally:
        for s in (outer, inner):
            if s.get("proc"):
                s["proc"].terminate()
                try:
                    s["proc"].wait(5)
                except subprocess.TimeoutExpired:
                    s["proc"].kill()
                s["log"].close()

    # the service is gone: its file stops, and judged two minutes later
    # it is no state at all -- nothing connected (portal, CLI, hub)
    last = read_state(inner)
    await asyncio.sleep(2.5)
    ok("stopped service: state.json no longer rewritten", read_state(inner).get("time") == last.get("time"))
    at = calendar.timegm(time.strptime(last["time"], "%Y-%m-%dT%H:%M:%SZ"))
    ok("stopped service: judged stale after two minutes",
       connect_fresh.judge(last, now=at + 121) == (None, last["time"])
       and connect_fresh.judge(last, now=at + 60)[0] is not None)


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
    print("")
    print("OK" if not fails else f"{fails} FAILED")
    sys.exit(1 if fails else 0)

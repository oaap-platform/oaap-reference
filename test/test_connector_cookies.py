#!/usr/bin/env python3
"""Der Verbindungsdienst behaelt keine Cookies (CS 1285).

aiohttps ClientSession fuehrt ohne Angabe einen Cookie-Speicher, und EINE
Sitzung traegt hier alle Besucher. Setzte das Ziel bei Annas Anmeldung ein
Cookie, kam der naechste Besucher als Anna an; erneuerte die Anmeldung des
Knotens die Sitzung eines Terminals, kam danach ein Fremder ohne Anmeldung
durch eine geschuetzte Freigabe. Echte Prozesse: aussen, innen und der
Laptop-Client; Ziel und Anmeldung sind gespielt.

KOEDER: alle Adressen tragen einen NAMEN. Fuer IP-Adressen behaelt aiohttp
keine Cookies -- mit 127.0.0.1 waere dieser Test auch ohne die Korrektur gruen.

Aufruf: python3 test/test_connector_cookies.py
"""
import asyncio
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time

import aiohttp
from aiohttp import web

HERE = os.path.dirname(os.path.abspath(__file__))
CONNECT = os.path.join(HERE, "..", "platform", "services", "connect")
SERVICE = os.path.join(CONNECT, "app.py")
CLIENT = os.path.join(CONNECT, "client", "oaap-expose.py")
NAME = socket.gethostname()
KEY, GW, ZONE = "oaapc_" + "k" * 43, "gw-" + "g" * 40, "t.example.org"
fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:700]}")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f)


def state_of(side):
    try:
        with open(os.path.join(side["state"], "state.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


async def target(request):
    r = web.json_response({"cookie": request.headers.get("Cookie", "")})
    if request.path == "/login":
        r.headers["Set-Cookie"] = f"sid={request.query['who']}; Path=/"
    return r


async def ident_verify(request):
    """Wie identity bei einem Terminal: jede Antwort erneuert die Sitzung."""
    if request.headers.get("Authorization") == "Bearer oaapk_admin":
        return web.Response(status=204, headers={"X-OAAP-User": "jm", "X-OAAP-Roles": "tenant_admin,user"})
    if request.cookies.get("oaap_session") != "kiosk":
        return web.Response(status=303, headers={"Location": "/auth/login"})
    return web.Response(status=204, headers={
        "X-OAAP-User": "kiosk", "X-OAAP-Roles": "user", "Set-Cookie": "oaap_session=kiosk; Path=/"})


async def main():
    root = tempfile.mkdtemp(prefix="oaap-cookies-test-")
    procs, sides = [], {}
    for n in ("outer", "inner"):
        sides[n] = {k: os.path.join(root, n, k) for k in ("apps", "secrets", "state")}
        for p in sides[n].values():
            os.makedirs(p)
        sides[n]["port"] = free_port()
    outer, inner = sides["outer"], sides["inner"]
    ports = []
    for handler in (target, ident_verify):
        a = web.Application()
        a.router.add_route("*", "/{tail:.*}", handler)
        r = web.AppRunner(a)
        await r.setup()
        ports.append(free_port())
        await web.TCPSite(r, "0.0.0.0", ports[-1]).start()
    to = f"http://{NAME}:{ports[0]}"
    base = f"http://127.0.0.1:{outer['port']}"
    write_json(os.path.join(outer["apps"], "tenants.json"), {"tenants": {"t1": {"label": "club"}}})
    write_json(os.path.join(outer["apps"], "connect.json"), {
        "schema": "0.2", "exposure": {"zone": ZONE, "scheme": "https"},
        "keys": {"x01": {"hash": hashlib.sha256(KEY.encode()).hexdigest(), "tenant": "t1"}}})
    with open(os.path.join(outer["secrets"], "gateway.key"), "w") as f:
        f.write(GW)
    write_json(os.path.join(inner["apps"], "connect.json"), {"schema": "0.2", "connectors": {"x01": {
        "endpoint": base, "plain": True, "paused": False, "offers": {"crm": {"to": to}},
        "exposures": {"x-1": {"target": to, "public": False, "expires_at": time.time() + 3600}}}}})
    write_json(os.path.join(inner["secrets"], "connector-keys.json"), {"keys": {"x01": KEY}})
    log = open(os.path.join(root, "log.txt"), "w")
    for s in (outer, inner):
        procs.append(subprocess.Popen([sys.executable, SERVICE], stdout=log, stderr=log, env=dict(
            os.environ, CONNECT_APPS=s["apps"], CONNECT_SECRETS=s["secrets"], CONNECT_STATE=s["state"],
            CONNECT_PORT=str(s["port"]), CONNECT_IDENTITY=f"http://{NAME}:{ports[1]}",
            CONNECT_AUDIT=os.path.join(root, "audit", "log.jsonl"), CONNECT_CLIENT_FILE=CLIENT)))
    try:
        host = ""
        for _ in range(200):
            host = ((state_of(inner).get("connectors", {}).get("x01", {}).get("exposures") or {})
                    .get("x-1") or {}).get("host", "")
            if host:
                break
            await asyncio.sleep(0.1)
        ok("Tunnel und Freigabe stehen", bool(host), state_of(inner))
        laptop = await asyncio.create_subprocess_exec(
            sys.executable, CLIENT, "expose", to, "--server", base, "--tenant", "club", "--ttl", "1h",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            env=dict(os.environ, OAAP_KEY="oaapk_admin", PYTHONUNBUFFERED="1"))
        procs.append(laptop)
        said, lhost = b"", ""
        try:
            while not lhost:
                line = await asyncio.wait_for(laptop.stdout.readline(), 15)
                if not line:
                    break
                said += line
                m = re.search(rb"https://([a-z0-9]{10}\.t\.example\.org)", said)
                lhost = m.group(1).decode() if m else ""
        except asyncio.TimeoutError:
            pass
        ok("die Freigabe des Laptop-Clients steht", bool(lhost), said)

        async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as http:
            async def get(path, **h):
                async with http.get(base + path, allow_redirects=False,
                                    headers=h) as r:
                    return r.status, await r.text()

            import importlib
            sys.path.insert(0, CONNECT)
            c = importlib.import_module("app")
            for what, path, head in (
                    ("Freigabe", "/exposed", {c.GW_HOST: host}),
                    ("Laptop-Freigabe", "/exposed", {c.GW_HOST: lhost}),
                    ("Angebot", "/via/x01/crm", {c.GW_DEST: "t1/crm", c.GW_CALLER: "app"})):
                head = {c.GW_KEY: GW, **head}
                st, _ = await get(path + "/login?who=anna", **head)
                st2, own = await get(path + "/seite", Cookie="sid=bernd", **head)
                st3, none = await get(path + "/seite", **head)
                ok(f"{what}: die drei Aufrufe erreichen das Ziel", (st, st2, st3) == (200,) * 3, (st, st2, st3))
                ok(f"{what}: der naechste Besucher traegt nicht Annas Cookie", "anna" not in none + own, (own, none))
                ok(f"{what}: ein eigenes Cookie kommt weiter an", "sid=bernd" in own, own)
            head = {c.GW_KEY: GW, c.GW_HOST: host}
            st, _ = await get("/exposure/verify", Cookie="oaap_session=kiosk", **head)
            ok("ein Terminal kommt mit seinem Cookie durch", st == 204, st)
            st, _ = await get("/exposure/verify", **head)
            ok("danach wird ein Fremder ohne Cookie zur Anmeldung geschickt", st == 303, st)
    finally:
        for p in procs:
            try:
                p.terminate()
            except ProcessLookupError:
                pass


asyncio.run(main())
print("")
print("OK" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)

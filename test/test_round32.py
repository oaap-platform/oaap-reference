#!/usr/bin/env python3
"""Suchrunde 32 (CS 1413, 0.1.592).

  A  Eine WebSocket, die eine Seite einer anderen Adresse öffnet, bekommt an
     der Tür keine Person: Der Browser schickt das Cookie an jede App unter
     dem Namen des Knotens mit, und keine CORS-Regel hielte die Seite auf.
  B  Ein unbrauchbares Push-Abo wird nicht angenommen, und eines von früher
     kostet kein anderes Handy seine Meldung.

Braucht flask und cryptography; fehlen sie: SKIP.
Aufruf: python3 test/test_round32.py
"""
import http.client
import importlib
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SERVICES = os.path.join(HERE, "..", "platform", "services")
sys.path[:0] = [os.path.join(SERVICES, "identity"), SERVICES]
fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}" + ("" if cond else f"  -- {str(detail)[:400]}"))


try:
    import flask  # noqa: F401
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
except ImportError as e:
    print("SKIP  flask/cryptography fehlen:", e)
    sys.exit(2)

DATA = tempfile.mkdtemp(prefix="oaap-r32-")
os.environ.update(SESSION_SECRET="s", SETUP_TOKEN="t", INTERNAL_API_KEY="k",
                  OAAP_IDENTITY_DATA_DIR=DATA, OAAP_IDENTITY_BUS_LOOP="0")
m = importlib.import_module("app")
import webpush  # noqa: E402
for k, v in {"USERS_FILE": "users.json", "KEYS_FILE": "api-keys.json", "THROTTLE_FILE": "thr.json",
             "AUDIT_LOG": "audit.jsonl", "TENANTS_FILE": "tenants.json", "DEVICES_FILE": "devices.json",
             "DEVICES_LOCK_FILE": "devices.lock", "VAPID_FILE": "vapid.json"}.items():
    setattr(m, k, os.path.join(DATA, v))
m.app.config["PROPAGATE_EXCEPTIONS"] = False


def user(name, roles, tenant):
    return {"username": name, "display_name": name, "password_hash": "", "kind": "human", "roles": roles,
            "groups": [], "tenant": tenant, "active": True, "session_epoch": 0}


with open(m.TENANTS_FILE, "w", encoding="utf-8") as f:
    json.dump({"tenants": {"t-default": {"label": "default"}, "t-bec": {"label": "bec"}}}, f)
with open(m.USERS_FILE, "w", encoding="utf-8") as f:
    json.dump([user("joerg", ["server_admin", "admin", "user"], "t-default"),
               user("vera", ["tenant_admin", "user"], "t-bec"), user("bert", ["user"], "t-bec")], f)

# ---------------------------------------------------------------- A
print("=== A. WebSocket einer fremden Seite ===")
OWN = "desk.bec.oaap.example"
w = m.app.test_client()
with w.session_transaction() as s:
    s["accounts"], s["last"] = {"t-bec": {"user": "bert", "epoch": 0, "at": int(time.time())}}, "t-bec"
H1 = {"Sec-WebSocket-Key": "x", "Sec-WebSocket-Version": "13"}
H2 = {"Sec-WebSocket-Version": "13"}                 # HTTP/2 kennt den Schlüssel nicht


def ask(headers, host=OWN, proto="https", client=w):
    r = client.get("/verify?tenant=t-bec&instance=desk&roles=user",
                   headers={"X-Forwarded-Host": host, "X-Forwarded-Proto": proto, **headers})
    return r.status_code, r.headers.get("X-OAAP-User")


def page(origin, site=None, up=H1):
    return {**up, "Origin": origin, **({"Sec-Fetch-Site": site, "Sec-Fetch-Mode": "websocket"} if site else {})}


IN = (204, "bert")
ok("A1 die eigene Seite: durch", ask(page("https://" + OWN, "same-origin")) == IN)
ok("A2 KÖDER: App eines anderen Mandanten (same-site): 403",
   ask(page("https://app.anderer.oaap.example", "same-site")) == (403, None))
ok("A3 fremde Seite (cross-site): 403", ask(page("https://fremd.example", "cross-site")) == (403, None))
ok("A4 KÖDER: über HTTP/2, ohne Sec-WebSocket-Key: 403",
   ask(page("https://app.anderer.oaap.example", "same-site", H2)) == (403, None))
ok("A5 nur Sec-Fetch-Mode sagt es: 403",
   ask(page("https://app.anderer.oaap.example", "same-site", {})) == (403, None))
ok("A6 alter Browser ohne Sec-Fetch: die eigene Seite durch, der Nachbar nicht",
   ask(page("https://" + OWN)) == IN and ask(page("https://app.bec.oaap.example"))[0] == 403)
ok("A7 undurchsichtige Herkunft (null): 403", ask(page("null"))[0] == 403)
ok("A8 unlesbare Herkunft: 403", ask(page("https://[x"))[0] == 403 and ask(page(f"http://{OWN}:x"), OWN + ":8115")[0] == 403)
LAN = "10.0.0.5:8115"
ok("A9 http im LAN: derselbe Port durch", ask(page("http://" + LAN), LAN, "http") == IN)
ok("A10 KÖDER: http im LAN, eine andere App ist ein anderer Port: 403",
   ask(page("http://10.0.0.5:8120"), LAN, "http")[0] == 403 and ask(page("http://10.0.0.5"), LAN, "http")[0] == 403)
ok("A11 ohne Herkunft (ein Programm mit Sitzung): durch", ask(dict(H1)) == IN)
ok("A12 eine gewöhnliche Anfrage einer Nachbarseite bleibt, wie sie war",
   ask({"Origin": "https://app.bec.oaap.example", "Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "cors"}) == IN)
none = m.app.test_client()
ok("A13 ohne Sitzung: abgewiesen wie bisher", ask(page("https://" + OWN, "same-origin"), client=none)[0] in (303, 401))
_rec, key = m.issue_key(m.load_users(), "bert", ["user"], "desk", "ws", 5, "test")
ok("A14 ein Schlüssel ist kein Cookie: durch, woher auch immer",
   ask({**page("https://fremd.example", "cross-site"), "Authorization": "Bearer " + key}, client=none) == IN)

# ---------------------------------------------------------------- B
print("=== B. Push-Abos ===")
b64u = webpush.b64u


def point():
    return b64u(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))


def sub(name, **keys):
    return {"endpoint": "https://fcm.googleapis.com/fcm/send/" + name, "keys": {"p256dh": point(), "auth": b64u(b"a" * 16), **keys}}


BAD = b64u(b"\x04" + b"\x01" * 64)
why = webpush.subscription_refusal
ok("B1 ein gutes Abo: angenommen", why(sub("GUT")) == "")
ok("B2 KÖDER: 65 Bytes, aber kein Punkt der Kurve: abgelehnt", "P-256" in why(sub("X", p256dh=BAD)))


def told(x):
    try:
        return bool(why(x))
    except Exception as e:                          # noqa: BLE001
        return repr(e)


for name, x in (("krummer Port", dict(sub("X"), endpoint="https://fcm.googleapis.com:abc/x")),
                ("Leerzeichen", sub("a b")), ("Zeilenumbruch", sub("a\r\nX: y")), ("Umlaut", sub("ä")),
                ("Schlüssel als Liste", dict(sub("X"), keys=[1]))):
    ok("B3 abgelehnt mit einem Satz: " + name, told(x) is True, told(x))

c = m.app.test_client()
IK = {"X-OAAP-Internal-Key": "k"}


def pair(actor):
    code = c.post("/internal/devices/code", json={"actor": actor, "host": "n.example"}, headers=IK).get_json()["code"]
    return c.post("/auth/device/pair", json={"code": code, "name": "Handy", "key": point()},
                  base_url="https://n.example").get_json()


def push_on(p, s, types):
    return c.post("/auth/device/push", headers={"Authorization": "Bearer " + p["token"]}, json={"sub": s, "types": types}).status_code


pv, pj = pair("vera"), pair("joerg")
ok("B4 beide Handys an", push_on(pv, sub("VERA"), ["instance.down"]) == 200
   and push_on(pj, sub("JOERG"), ["backup.failed"]) == 200)
ok("B5 das defekte Abo über die Tür: 400", push_on(pv, sub("VERA", p256dh=BAD), None) == 400)
sent = []


class Answer:
    status = 201

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


class Opener:
    def open(self, req, timeout=0):
        if req.full_url.endswith("WIRFT"):
            raise http.client.InvalidURL("x")
        sent.append(req.full_url.rsplit("/", 1)[-1])
        return Answer()


webpush.urllib.request.build_opener = lambda *a: Opener()
MSG = [{"type": "instance.down", "title": "aus", "users": ["vera"]},
       {"type": "backup.failed", "title": "Backup", "users": ["joerg"]}]


def send():
    sent.clear()
    r = c.post("/internal/devices/push", json={"messages": MSG}, headers=IK)
    return r.status_code, [x["failed"] for x in (r.get_json(silent=True) or {}).get("results", [])], list(sent)


ok("B6 gesund: beide", send() == (200, [0, 0], ["VERA", "JOERG"]), send())
for name, change in (("kein Punkt", {"p256dh": BAD}), ("Schlüssel fehlt", {"p256dh": None}),
                     ("Versand wirft", {"endpoint": "https://fcm.googleapis.com/fcm/send/WIRFT"})):
    with m.devices_rw() as store:
        d = m.devices.find(store, pv["device"])
        keep = dict(d["push"])
        d["push"].update(change)
    got = send()
    ok(f"B7 KÖDER: Abo von früher ({name}): die anderen bekommen ihre Meldung", got == (200, [1, 0], ["JOERG"]), got)
    with m.devices_rw() as store:
        m.devices.find(store, pv["device"])["push"] = keep

print("\nALLES GRÜN" if not fails else f"\n{fails} FEHLER")
sys.exit(bool(fails))

"""MQTT for app instances -- the pure rules (RFC-0162, oaap.apps.runtime 2.54).

What a manifest may say, what a grant means as a topic filter, and which
environment an instance gets. No Docker, no files: appctl.py does those.
Who may touch a topic is decided in services/mqtt_acl.py and nowhere else.
"""
import json
import re

ROOT = "oaap-app"                       # = services/mqtt_acl.py APP_ROOT
HOST, PORT = "oaap-mqtt", "1883"        # the broker's name inside an instance network
ENV = ("OAAP_MQTT_HOST", "OAAP_MQTT_PORT", "OAAP_MQTT_USER", "OAAP_MQTT_PASSWORD",
       "OAAP_MQTT_TREE", "OAAP_MQTT_GRANTS")
KEY_VAR = "OAAP_MQTT_PASSWORD"
KINDS = {"mqtt-read": "read", "mqtt-write": "write"}
MAX_GRANTS = 40

# The names of the platform's services (docker-compose.yml). A service name of
# an app is a DNS name in its network, the gateway and the broker are in it:
# an app's `identity` answers for the real one while that is recreated
# (measured 2026-12-24).
RESERVED_SERVICES = frozenset(("broker", "bus", "connect", "fleet", "gateway", "hooks",
                               "identity", "portal", "relay", "store", "twin", HOST))
_LEVEL = re.compile(r"^(\+|[A-Za-z0-9][A-Za-z0-9._-]{0,63})$")


def manifest_errors(m):
    if "mqtt" in m and not isinstance(m["mqtt"], bool):
        return ["mqtt: true or false"]
    return []


def service_name_error(name):
    # `oaap-…` (0.1.556): the containers' own names -- `oaap-app-<other>` took
    # that app's calls at the gateway, running or not.
    if name in RESERVED_SERVICES or name.startswith("oaap-"):
        return (f"service name '{name}' is one of the platform's own services -- it would answer "
                "for it inside the instance's network; choose another")
    return ""


def tree(tenant_id, name):
    return f"{ROOT}/{tenant_id}/{name}"


def split(what):
    """'halle/+/befehl' -> ('halle', '+/befehl'); ValueError with the sentence."""
    parts = str(what or "").strip().split("/")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", parts[0]):
        raise ValueError(f"'{what}': <instance>[/part], e.g. halle or halle/+/zustand")
    if len(parts) > 8 or not all(_LEVEL.match(p) for p in parts[1:]):
        raise ValueError(f"'{what}': a part is topic levels of letters, digits, '.', '_', '-', or '+' for one "
                         "whole level; '#' is not written, a grant always covers everything below")
    return parts[0], "/".join(parts[1:])


def grants_of(granted):
    """The well-formed MQTT grants of a record's `granted`."""
    out = []
    for g in (granted or {}).get("mqtt") or []:
        if isinstance(g, dict) and g.get("access") in ("read", "write") and isinstance(g.get("what"), str):
            try:
                split(g["what"])
            except ValueError:
                continue
            out.append({"access": g["access"], "what": g["what"]})
    return out


def rights_of(inst):
    """(own tree?, grants) that apply to this record; nothing for a rehearsal."""
    inst = inst or {}
    if inst.get("rehearsal"):
        return False, []
    return (inst.get("mqtt") is True,
            grants_of(inst.get("granted")) if "mqtt" in (inst.get("instance_rights") or []) else [])


def filters(grants, tenant_id):
    out = []
    for g in grants:
        name, part = split(g["what"])
        out.append({"filter": tree(tenant_id, name) + (f"/{part}" if part else "") + "/#",
                    "access": g["access"]})
    return out


def env_of(own, fs, tenant_id, name, token):
    parts = str(token).split("_")
    return {"OAAP_MQTT_HOST": HOST, "OAAP_MQTT_PORT": PORT,
            "OAAP_MQTT_USER": parts[1] if len(parts) >= 3 else "", KEY_VAR: token,
            "OAAP_MQTT_TREE": tree(tenant_id, name) if own else "",
            "OAAP_MQTT_GRANTS": json.dumps(fs, separators=(",", ":"))}


def retarget(granted, old, new):
    """Grants into `old` point at `new` (a rename), or go (new is None).
    Returns True when something changed; `granted` is changed in place."""
    kept, changed = [], False
    for g in (granted or {}).get("mqtt") or []:
        head, sep, rest = str(g.get("what", "")).partition("/")
        if head == old:
            changed = True
            if new is None:
                continue
            g = dict(g, what=new + sep + rest)
        kept.append(g)
    if changed:
        granted["mqtt"] = kept
    return changed

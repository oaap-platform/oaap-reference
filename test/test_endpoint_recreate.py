#!/usr/bin/env python3
"""A granted endpoint survives every door that recreates (0.1.520).

Measured 2026-12-15 on oaapx03: the LiveKit instance `bdt-media` had port
8280 GRANTED (udp+tcp). A key change in the portal saved the config and
recreated the containers -- without `-p 8280`, because apply_config (like
restart, wake and the login switches) passed no endpoints. The registry
still said GRANTED, the port was closed, WebRTC failed at ICE.

recreate_instance_containers() now asks the registry when the caller
passes none; an explicit [] still closes the port (deny, restore).

Run: python3 test/test_endpoint_recreate.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OAAP_DATA_DIR"] = tempfile.mkdtemp(prefix="oaap-ep-recreate-")
sys.path.insert(0, os.path.join(HERE, "..", "platform"))

import appctl as m                                            # noqa: E402

fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:600]}")


EP = {"name": "media", "protocol": "both", "container_port": 8280,
      "host_port": 8280, "service": "livekit", "fixed": True}
SERVICES = [{"service": "livekit", "container": "oaap-app-bdt-media-livekit",
             "image": "oaap-inst/bdt-media-livekit:0.2.0", "port": 7880},
            {"service": "redis", "container": "oaap-app-bdt-media-redis",
             "image": "redis:7-alpine", "port": 6379}]
REG = {"instances": {"bdt-media": {"services": SERVICES, "endpoints": [EP],
                                   "storage": []}}}

runs = []


class Done:
    stderr = ""
    stdout = ""
    returncode = 0


m.load_registry = lambda: REG
m.instance_egress_closed = lambda rec: False
m.egress_tell = lambda *a, **k: None
m.ensure_app_network = lambda name, closed=False: "oaap-inst-bdt-media"
m.connect_gateway = lambda net: None
m.resource_args = lambda res: []
m.disk_grants_of = lambda stored, inst: ([], None)
m.restart_record = lambda *a, **k: None
m.stale_containers = lambda stored, services: []
m.image_uid = lambda image: None
m.docs_mount_of = lambda *a: None
m.shm_args = lambda s: []
m.tun_args = lambda s, rehearsal=False: []
m.socket_args = lambda s, rehearsal=False: []
m.restore_links = lambda name: None
m.env_path = lambda name, inst=None: "/dev/null"
m.subprocess.run = lambda *a, **k: Done()
m.run = lambda cmd, *a, **k: runs.append(cmd) or Done()


def published(cmd):
    return [cmd[i + 1] for i, x in enumerate(cmd) if x == "-p"]


def run_of(container):
    return next(c for c in runs if container in c)


# 1. the doors that pass no endpoints (config save, restart, wake, login switch)
runs.clear()
m.recreate_instance_containers("bdt-media", SERVICES, [], cause="config",
                               detail="LIVEKIT_API_KEY")
lk = run_of("oaap-app-bdt-media-livekit")
ok("ohne Endpunkte vom Aufrufer: 8280 udp+tcp bleibt veröffentlicht",
   sorted(published(lk)) == ["8280:8280/tcp", "8280:8280/udp"], lk)
ok("ohne Endpunkte vom Aufrufer: die App erfährt ihren Port",
   "OAAP_ENDPOINT_PORT=8280" in lk, lk)
ok("redis bekommt keinen Port (Endpunkt gehört dem Dienst livekit)",
   published(run_of("oaap-app-bdt-media-redis")) == [])

# 2. an explicit empty list closes the port (deny, restore elsewhere)
runs.clear()
m.recreate_instance_containers("bdt-media", SERVICES, [], [], cause="setting")
ok("ausdrücklich []: kein Port", published(run_of("oaap-app-bdt-media-livekit")) == [])

# 3. the real config door goes through recreate without endpoints
src = open(os.path.join(HERE, "..", "platform", "appctl.py"), encoding="utf-8").read()
ok("Wiederherstellung schließt den Port ausdrücklich ([])",
   'inst.get("storage") or [], [],\n                                 cause="restore"' in src
   or 'inst.get("storage") or [], [],\r\n                                 cause="restore"' in src)

print(f"\n{'OK' if not fails else f'{fails} FAIL'}")
sys.exit(1 if fails else 0)

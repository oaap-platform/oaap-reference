#!/usr/bin/env python3
"""A package's manifest cannot fill the memory with a few aliases (CS 1369).

The reader itself is tested in oaap-apps/lib/test_safeyaml.py; here: every
place of the platform that reads YAML goes through it, and an announced
manifest of that kind is refused with a sentence, at once.
Run: python3 test/test_safeyaml.py
"""
import glob
import os
import re
import sys
import time

PLAT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "platform")
sys.path[:0] = [PLAT, os.path.join(PLAT, "services")]
import appctl  # noqa: E402

appctl.load_registry = lambda: {"instances": {"probe": {"channel": "test"}}}
fails = 0


def ok(name, cond, info=""):
    global fails
    fails += not cond
    print(("PASS  " if cond else "FAIL  ") + name + ("" if cond else f"  {str(info)[:300]}"))


left = [f"{os.path.basename(f)}:{i}"
        for f in glob.glob(os.path.join(PLAT, "**", "*.py"), recursive=True)
        if os.path.basename(f) != "safeyaml.py"
        for i, z in enumerate(open(f, encoding="utf-8", errors="replace"), 1)
        if re.search(r"\byaml\.(safe_load|load|full_load|unsafe_load)\b", z)]
ok("no other YAML reader in the platform", not left, left)

for name, line in (("aliases in lists", "[%s]"), ("aliases in merges", "{<<: [%s]}")):
    text = "a0: &a0 {x: 1}\n" + "".join(
        f"a{i}: &a{i} " + line % ", ".join([f"*a{i - 1}"] * 8) + "\n" for i in range(1, 30))
    t0, said = time.monotonic(), ""
    try:
        appctl.announce_artifact("probe", text + "app: {id: p, name: P, version: 1.0.0}\n",
                                 "0" * 64, 1000, "x")
    except appctl.ArtifactRejected as e:
        said = str(e)
    except (Exception, SystemExit) as e:  # noqa: BLE001
        said = repr(e)
    ok(f"announced manifest with {name}: refused at once",
       "not valid YAML" in said and time.monotonic() - t0 < 2, said)
print("OK" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)

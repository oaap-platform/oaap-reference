#!/usr/bin/env python3
"""A choice in the filter bar of a list applies at once (0.1.589).

`lib/appframe` sends the form with an `onchange` attribute. An app whose
Content-Security-Policy allows no inline script never runs it; measured in
Chrome with marketplace, recherche and studio: the choice did nothing. The
frame script `platform/static/app.js` does it for every app now. Here the
real file runs in node against a small stand-in for the page.

    python3 test/test_app_choice.py
"""
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SCRIPT = os.path.join(ROOT, "platform", "static", "app.js")
fails = 0


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}")
    if not cond and detail:
        print(f"      {str(detail)[:400]}")


node = shutil.which("node")
if not node:
    print("SKIP  node is not here")
    sys.exit(0)

PAGE = """
const on = {}; let sent = 0;
global.window = global;
global.document = {readyState: "complete", querySelector: () => null, addEventListener: (k, f) => { (on[k] = on[k] || []).push(f); }};
require(process.argv[1]);
const form = c => ({classList: {contains: x => x === c}, submit: () => { sent++; }});
const at = (tag, f, attr) => { sent = 0; (on.change || []).forEach(h => h({target: {tagName: tag, form: f, getAttribute: () => attr}})); return sent; };
const S = "this.form.submit()";
console.log(JSON.stringify({choice: at("SELECT", form("oaap-filter"), S), search: at("INPUT", form("oaap-filter"), null),
  other: at("SELECT", form("oaap-form"), S), quiet: at("SELECT", form("oaap-filter"), null), loose: at("SELECT", null, S)}));
"""
r = subprocess.run([node, "-e", PAGE, os.path.abspath(SCRIPT)], capture_output=True, text=True, timeout=30)
ok("the frame script runs on a page without a frame", r.returncode == 0, r.stderr)
got = json.loads(r.stdout) if r.returncode == 0 else {}
ok("a choice in the filter bar sends the form, once", got.get("choice") == 1, got)
ok("typing in the search does not", got.get("search") == 0, got)
ok("a form that saves something is left alone", got.get("other") == 0, got)
ok("a choice that never meant to send stays quiet", got.get("quiet") == 0, got)
ok("a select without a form is no error", got.get("loose") == 0, got)
print(f"\n{'ALL GREEN' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)

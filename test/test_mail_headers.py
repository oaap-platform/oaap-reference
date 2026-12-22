"""Kopfzeilen der Plattform-Mails (0.1.538).

Befund 22.12.: Weder `oaap mail test` noch die Benachrichtigungen setzten `Date`.
RFC 5322 §3.6 verlangt die Zeile; Strato ergänzt sie, andere Server müssen das
nicht, und Spam-Filter werten ihr Fehlen ab.

Aufruf: python3 test/test_mail_headers.py
"""
import importlib.util
import os
import smtplib
import sys
import time
from email.utils import parsedate_to_datetime

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("appctl", os.path.join(HERE, "..", "platform", "appctl.py"))
appctl = importlib.util.module_from_spec(spec)
sys.path.insert(0, os.path.join(HERE, "..", "platform"))
spec.loader.exec_module(appctl)

fails, SENT = 0, []


def ok(label, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'PASS' if cond else 'FAIL'}  {label}" + (f"  {detail}" if not cond else ""))


class Server:
    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def ehlo(self):
        return 250, b""

    def send_message(self, msg, to_addrs=None):
        SENT.append(msg)
        return {}


smtplib.SMTP_SSL = Server
appctl.node_mail_name = lambda: "probe"
MAIL = {"host": "h", "port": 465, "tls": "tls", "from": "knoten@probe.test", "from_name": "Probe"}
appctl.mail_test("wer@probe.test", MAIL)
appctl.notify_smtp(MAIL, "Probe", {"to": ["wer@probe.test"], "cc": [], "bcc": []}, "Betreff", "Text", html="<p>Text</p>")
ok("beide Wege haben gesendet", len(SENT) == 2, len(SENT))
for name, m in zip(("oaap mail test", "Benachrichtigung"), SENT):
    d = parsedate_to_datetime(m["Date"]) if m["Date"] else None
    ok(f"{name}: genau eine Datumszeile, mit Zeitzone, von jetzt",
       len(m.get_all("Date") or []) == 1 and d.tzinfo is not None and abs(d.timestamp() - time.time()) < 60, m["Date"])
    ok(f"{name}: Absender, Betreff und Message-ID der Absenderdomain",
       bool(m["From"] and m["Subject"]) and m["Message-ID"].endswith("@probe.test>"), m.items())

print("\nALLE PASS" if not fails else f"\n{fails} FAIL")
sys.exit(1 if fails else 0)

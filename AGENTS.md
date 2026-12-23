# Repository AGENT

Lies zuerst:
- ../VISION.md
- ../MANIFEST.md
- ../CURRENT_STATE.md

Arbeite nur innerhalb dieses Repositories.
Jede Implementierung folgt einer Spezifikation.
Dokumentation ist Teil der Arbeit.
Bernd und Lars sind Referenz-Personas.

Versionierung: VERSION zählt bei jeder Änderungsrunde die Patch-Ziffer
hoch (0.1.x), damit `oaap update` echte Versionssprünge anzeigt —
kein "-dev"-Dauerstand (Jörgs Feedback 2026-08-06).

Adressen messen, ohne Zertifikate zu verbrauchen: Der erste HTTPS-Aufruf
eines Namens hinter `oaap-demo` holt ein Zertifikat, und Let's Encrypt gibt
je Domain nur 50 neue in 7 Tagen. Prüfläufe über viele Adressen nehmen
deshalb nur Namen, die in `/var/lib/oaap/apps/edge-certs.json` des Edge
stehen. Kurzlebige Probe-Instanzen über den LAN-Port messen. Den Stand
zeigt `oaap status` am Edge (Zeile „Certificates“).

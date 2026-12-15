"""Das Knotenprotokoll (oaap.core.tenant 1.36, Vorprüfung V12, Jörg 15.12.).

Ein Ereignis, das den ganzen Knoten betrifft -- heute die Neustartplanung,
`reboot.*` --, steht im Protokoll JEDES Mandanten: Der Mandant soll den
Neustart bei sich sehen (1.7). Für den Betreiber hieß das 18 gleiche Zeilen
für einen Plan. Hier wird daraus wieder EIN Ereignis:

- `node_log` -- jedes knotenweite Ereignis genau einmal, neueste zuerst; der
  Abschnitt „Knotenprotokoll“ auf der Gesundheitsseite des Knotens.
- `collapse` -- die Gesamtsicht des server_admin: die Zeilen eines
  knotenweiten Ereignisses werden eine Zeile „alle Mandanten (18)“.

Die Datei schreibt nichts um: Das Protokoll bleibt, wie es ist (append-only),
die Mandanten behalten ihren Eintrag. Zusammengefasst wird nur beim Lesen.

Erkannt wird ein knotenweites Ereignis an `scope: "node"` und seiner Kennung
`event` (ab Referenz 0.1.519). Ältere Zeilen tragen beides nicht; für
`reboot.*` gilt dann: gleiche Zeit, gleiche Aktion, gleicher Gegenstand,
gleicher Text, gleicher Absender = dasselbe Ereignis. Die beiden
`instance.*`-Einträge der Neustartplanung gehören einem Mandanten und werden
nie zusammengefasst.
"""


def _key(e):
    """Die Kennung des knotenweiten Ereignisses einer Zeile, sonst None."""
    if e.get("scope") == "node" and e.get("event"):
        return ("event", e["event"])
    if str(e.get("action", "")).startswith("reboot.") and not e.get("event"):
        return ("legacy", e.get("when"), e.get("action"), e.get("subject"),
                e.get("detail", ""), e.get("who"))
    return None


def is_node_wide(e):
    return _key(e) is not None


def collapse(entries, tenant_count=None):
    """Die Zeilen in der gegebenen Reihenfolge; die eines knotenweiten
    Ereignisses an der Stelle seiner ersten als EINE Zeile, deren Mandant
    „alle Mandanten (n)“ heißt -- n die Zahl der Mandanten, in deren
    Protokoll es steht. Steht es nur in einem (ein Knoten mit einem
    Mandanten), bleibt die Zeile, wie sie ist."""
    groups, order = {}, []
    for e in entries:
        k = _key(e)
        if k is None:
            order.append(("one", e))
            continue
        if k not in groups:
            groups[k] = []
            order.append(("group", k))
        groups[k].append(e)
    out = []
    for kind, v in order:
        if kind == "one":
            out.append(v)
            continue
        rows = groups[v]
        tenants = {r.get("tenant") for r in rows}
        if len(tenants) < 2:
            out.extend(rows)
            continue
        row = dict(rows[0])
        row["tenant_label"] = f"alle Mandanten ({len(tenants)})"
        row["tenant_count"] = len(tenants)
        row["collapsed"] = True
        out.append(row)
    return out


def node_log(entries, limit=30):
    """Jedes knotenweite Ereignis genau einmal, in der gegebenen
    Reihenfolge (der Portal-Leser liefert neueste zuerst), höchstens
    `limit` Ereignisse. Der Mandant fällt weg: Es betrifft den Knoten."""
    seen, out = set(), []
    for e in entries:
        k = _key(e)
        if k is None or k in seen:
            continue
        seen.add(k)
        row = {f: e.get(f, "") for f in ("when", "who", "role", "action",
                                          "subject", "result", "detail")}
        out.append(row)
        if limit and len(out) >= limit:
            break
    return out

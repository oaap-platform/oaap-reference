"""YAML fremder Hand lesen, mit einer Grenze (CS 1369).

`yaml.safe_load` führt keinen Code aus, aber es rechnet Verweise aus: Neun
Zeilen, von denen jede achtmal auf die vorige zeigt (`*a` oder `<<: [*a, *a]`),
werden beim Lesen oder beim ersten `str()` zu Milliarden Einträgen. Gemessen:
ein Paket von 621 Byte brauchte 20 Sekunden und 290 MB.

Hier wird zuerst nur die Gestalt gelesen (jeder Verweis bleibt EIN Knoten),
dann gezählt, wie groß das Ausgeschriebene würde, und erst dann gebaut.
Alles, was sich nicht lesen lässt, ist ein `yaml.YAMLError` -- auch eine Zahl
mit 5000 Ziffern, ein 99. Monat oder tausend ineinander geschachtelte Listen,
an denen `safe_load` mit einem anderen Fehler abbricht.

Dieselbe Datei liegt in jeder App, die sie braucht, und als
`platform/services/safeyaml.py` in der Referenz. Quelle: `lib/safeyaml`.
"""
import yaml

MAX_SIZE = 4 * 1024 * 1024      # Zeichen und Knoten, ausgeschrieben
MAX_DEPTH = 100


class _Loader(yaml.SafeLoader):
    """SafeLoader, der bei zu vielen Ebenen aufhört statt erst nach dem Lesen:
    tausend offene Klammern kosten den Leser schon Sekunden."""

    def _deep(self, n):
        if n >= MAX_DEPTH:
            raise yaml.YAMLError(f"mehr als {MAX_DEPTH} Ebenen tief verschachtelt")

    def fetch_flow_collection_start(self, token):
        self._deep(self.flow_level)
        super().fetch_flow_collection_start(token)

    def add_indent(self, column):
        self._deep(len(self.indents))
        return super().add_indent(column)


def _size(node, known, open_):
    """(Größe, Ebenen) dieses Knotens, ausgeschrieben. `known` merkt sich, was
    schon gezählt ist; so kostet das Zählen nie mehr als die Datei selbst."""
    if id(node) in known:
        return known[id(node)]
    if id(node) in open_:
        raise yaml.YAMLError("ein Verweis zeigt auf sich selbst")
    if isinstance(node, yaml.ScalarNode):
        n, deep = 1 + len(node.value), 0
    else:
        open_.add(id(node))
        parts = (x for pair in node.value for x in pair) \
            if isinstance(node, yaml.MappingNode) else node.value
        sizes = [_size(x, known, open_) for x in parts]
        n, deep = 1 + sum(s for s, _ in sizes), 1 + max((d for _, d in sizes), default=0)
        open_.discard(id(node))
    if n > MAX_SIZE:
        raise yaml.YAMLError("ausgeschrieben zu groß: zu viele Verweise (*) aufeinander")
    if deep > MAX_DEPTH + 1:            # auch Verweise schachteln
        raise yaml.YAMLError(f"mehr als {MAX_DEPTH} Ebenen tief verschachtelt")
    known[id(node)] = n, deep
    return n, deep


def load(source):
    """Wie `yaml.safe_load`, für Text, Bytes oder eine offene Datei."""
    loader = None
    try:
        loader = _Loader(source)
        node = loader.get_single_node()
        if node is None:
            return None
        _size(node, {}, set())
        return loader.construct_document(node)
    except yaml.YAMLError:
        raise
    except (ValueError, TypeError, OverflowError, RecursionError) as e:
        raise yaml.YAMLError(f"nicht lesbar: {type(e).__name__}") from None
    finally:
        if loader is not None:
            loader.dispose()

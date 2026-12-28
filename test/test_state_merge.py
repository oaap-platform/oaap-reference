#!/usr/bin/env python3
"""Two writers, one state file (0.1.578): tenants, destinations, keys, an
app's settings. The merge, then appctl's own functions with real processes."""
import contextlib, importlib.util, io, json, multiprocessing as mp, os, sys, tempfile, time, types
HERE = os.path.dirname(os.path.abspath(__file__)); PLAT = os.path.join(HERE, "..", "platform")
sys.path[:0] = [PLAT, os.path.join(PLAT, "services")]
import registry_merge as rm  # noqa: E402
BAD = []


def ok(what, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + what, "" if cond else extra)
    if not cond:
        BAD.append(what)


def quiet(f, *a, **k):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            return f(*a, **k), out.getvalue()
        except SystemExit:
            return "ENDED", out.getvalue()


print("the merge")
b = {"a": {"x": 1}, "b": {"x": 1}, "c": {"x": 1}}
ok("my change and theirs both stand", rm.store(b, {**b, "a": {"x": 2}}, {**b, "b": {"x": 3}, "n": {}}, 1)
   == {"a": {"x": 2}, "b": {"x": 3}, "c": {"x": 1}, "n": {}})
ok("removed by others stays removed", "a" not in rm.store(b, {**b, "a": {"x": 2}}, {"b": {"x": 1}}, 1))
ok("removed by me is gone, even changed by others", "a" not in rm.store(b, {"b": b["b"], "c": b["c"]}, {**b, "a": {"x": 9}}, 1))
ok("two fields of one record", rm.store({"a": {"x": 1, "y": 1}}, {"a": {"x": 2, "y": 1}}, {"a": {"x": 1, "y": 2}}, 1) == {"a": {"x": 2, "y": 2}})
ok("made new by both: the later one whole", rm.store({}, {"a": {"p": 1}}, {"a": {"q": 1}}, 1) == {"a": {"p": 1}})
ok("depth 2: the last of a tenant removed, another one added meanwhile",
   rm.store({"t": {"a": {}}}, {}, {"t": {"a": {}, "b": {"v": 1}}}, 2) == {"t": {"b": {"v": 1}}})
ok("depth 2: added while the others emptied the tenant",
   rm.store({"t": {"a": {}}}, {"t": {"a": {}, "b": {"v": 1}}}, {}, 2) == {"t": {"b": {"v": 1}}})
ok("a permission withdrawn while its details were read again stays withdrawn",
   rm.store({"t": {"a": {"u": 1, "may": {"r": 1}}}}, {"t": {"a": {"u": 1, "may": {"r": 2}}}}, {"t": {"a": {"u": 1}}}, 2) == {"t": {"a": {"u": 1}}})
E = lambda *n: {"p": {"exposures": [dict(name=x, network=w) for x, w in n]}}  # noqa: E731
ok("an exposure closed while the minute's healing ran stays closed",
   rm.store(E(("a", 1), ("b", 1)), E(("a", 2), ("b", 2)), E(("b", 1)), 1) == E(("b", 2)))
T = lambda *s: {"o": {"teams": [{"slug": x, "n": n} for x, n in s]}}  # noqa: E731
ok("lists of records: two teams at once", [x["slug"] for x in rm.store(T(("a", 1)), T(("a", 1), ("b", 1)), T(("a", 2), ("c", 1)), 1)["o"]["teams"]] == ["a", "c", "b"])
ok("lists of words: the later one, never a mixture", rm.store({"a": {"g": []}}, {"a": {"g": ["x"]}}, {"a": {"g": ["y"]}}, 1) == {"a": {"g": ["x"]}})

W = lambda k, *w: {"t": {k: list(w)}}  # noqa: E731
ok("a list of switches: one right taken, another given at once",
   rm.store(W("tenant_admin_may", "a", "b"), W("tenant_admin_may", "b"), W("tenant_admin_may", "a", "b", "c"), 1) == W("tenant_admin_may", "b", "c")
   and rm.store(W("tenant_admin_may", "a", "b"), W("tenant_admin_may", "a", "b", "c"), W("tenant_admin_may", "b"), 1) == W("tenant_admin_may", "b", "c"))
G = lambda *w: {"instances": {"x": {"granted": {"mcp": {"reads": list(w)}}, "visibility": {"groups": list(w)}}}}  # noqa: E731
g = rm.merge(G("a", "b"), G("a"), G("a", "b", "c"))["instances"]["x"]
ok("an app's rights are switches, the groups it is shown to are one decision",
   g["granted"]["mcp"]["reads"] == ["a", "c"] and g["visibility"]["groups"] == ["a"], g)
ok("the first switch thrown by both", rm.store({"t": {}}, W("tenant_admin_may", "a"), W("tenant_admin_may", "b"), 1) == W("tenant_admin_may", "a", "b"))

TMP = tempfile.mkdtemp(); os.environ["OAAP_DATA_DIR"] = TMP
spec = importlib.util.spec_from_file_location("appctl_state", os.path.join(PLAT, "appctl.py"))
a = importlib.util.module_from_spec(spec); spec.loader.exec_module(a); os.makedirs(a.APPS_DIR, exist_ok=True)
a.audit_tenant = a.refresh_generated_sites = a.reload_gateway = a.refresh_place_assets = lambda *x, **k: None
a.config_view_write = lambda *x, **k: None
IDS = ["%08d-0000-4000-8000-000000000000" % i for i in range(8)]


def seed():
    a.save_tenants({t: {"label": "t%d" % i} for i, t in enumerate(IDS)})


print("one process, every file")
STORES = [("load_tenants", "save_tenants", "TENANTS_FILE", 1), ("load_destinations", "save_destinations", "DESTINATIONS_FILE", 2),
          ("load_dest_secrets", "save_dest_secrets", "DEST_SECRETS_FILE", 2), ("load_connector_keys", "save_connector_keys", "CONNECTOR_KEYS_FILE", 1),
          ("load_twin_clients", "save_twin_clients", "TWIN_CLIENTS_FILE", 1), ("load_twin_readers", "save_twin_readers", "TWIN_READERS_FILE", 1),
          ("load_stacks", "save_stacks", "STACKS_FILE", 1), ("load_idp_secrets", "save_idp_secrets", "IDP_SECRETS_FILE", 1),
          ("load_idp_connectors", "save_idp_connectors", "IDP_CONNECTORS_FILE", 1), ("load_access", "save_access", "ACCESS_FILE", 1),
          ("load_cohort_secrets", "save_cohort_secrets", "COHORT_SECRETS_FILE", 2), ("load_tokens", "save_tokens", "DEPLOY_TOKENS", 1),
          ("load_fleet_keys", "save_fleet_keys", "FLEET_KEYS", 1), ("load_grants", "save_grants", "ARTIFACT_GRANTS", 1),
          ("load_backup_exclusions", "save_backup_exclusions", "BACKUP_EXCLUSIONS", 1), ("_twin_secrets_load", "_twin_secrets_save", "TWIN_SECRETS_FILE", 1),
          ("notify_load", "notify_save", "NOTIFY_FILE", 2), ("load_connect", "save_connect", "CONNECT_FILE", 2), ("load_gates", "save_gates", "GATES_FILE", 2)]
SEC = {"DEST_SECRETS_FILE", "CONNECTOR_KEYS_FILE", "IDP_SECRETS_FILE", "IDP_CONNECTORS_FILE", "COHORT_SECRETS_FILE", "TWIN_SECRETS_FILE"}
for ld, sv, pf, depth in STORES:
    L, V, P = getattr(a, ld), getattr(a, sv), getattr(a, pf)
    sub = {"NOTIFY_FILE": "scopes", "CONNECT_FILE": "keys", "GATES_FILE": "gates"}.get(pf, "t")
    put = (lambda d, k: d.__setitem__(k, {"v": 1})) if depth == 1 else (lambda d, k: d.setdefault(sub, {}).__setitem__(k, {"v": 1}))
    has = (lambda d, k: k in d) if depth == 1 else (lambda d, k: k in d.get(sub, {}))
    x = L(); put(x, "0"); V(x)
    x, y = L(), L(); put(x, "a"); put(y, "b"); V(x); V(y); z = L()
    good = all(has(z, k) for k in "0ab") and all(has(y, k) for k in "0ab")
    mode = os.name == "nt" or pf not in SEC or os.stat(P).st_mode & 0o777 == 0o600
    open(P, "w").write('{"half'); y2 = quiet(L)[0]
    if y2 != "ENDED":
        put(y2, "c"); y2 = quiet(V, y2)[0]
    ok(ld.strip("_"), good and mode and y2 == "ENDED" and open(P).read() == '{"half', (good, mode, y2)); os.remove(P)

print("lists")
r1, r2 = a.load_edge(), a.load_edge(); r1.append({"host": "a.x", "target": "1"}); r2.append({"host": "b.x", "target": "2"})
a.save_edge(r1); a.save_edge(r2); ok("edge routes", [r["host"] for r in a.load_edge()] == ["a.x", "b.x"], a.load_edge())
(s1, g1, _), (s2, g2, _) = a.load_sources(), a.load_sources()
a.source_add(s1, g1, "https://one.example/i.json", name="one", sid="one"); a.source_add(s2, g2, "https://two.example/i.json", name="two", sid="two")
g2.append("gone"); a.save_sources(s1, g1); a.save_sources(s2, g2); s, g, _ = a.load_sources()
ok("store sources", {x["id"] for x in s} >= {"one", "two"} and "gone" in g, (s, g))
p = sorted(a.PROFILES)[:2]; a.save_profiles([p[0]]); a._profile_switch(p[1], True); a._profile_switch(p[0], False)
ok("profiles", a.load_profiles() == [p[1]])
e = a.load_env("x", {"id": "i"}); e.update(A="1", B="1"); a.save_env("x", e, {"id": "i"})
e, f = a.load_env("x", {"id": "i"}), a.load_env("x", {"id": "i"}); e["A"] = "2"; f["B"] = "2"
a.save_env("x", e, {"id": "i"}); a.save_env("x", f, {"id": "i"}); ok("an app's settings", dict(a.load_env("x", {"id": "i"})) == {"A": "2", "B": "2"})
a.save_env("y", e, {"id": "j"}); ok("a copy for another instance is written whole", dict(a.load_env("y", {"id": "j"})) == dict(e))
seed(); ok("a label is taken once", quiet(a.tenant_create, "t1")[0] == "ENDED" and len(a.load_tenants()) == 8)
ok("nothing left behind", not [x for x in os.listdir(a.APPS_DIR) if x.endswith(".tmp")])


def par(*fs):
    ps = [mp.get_context("fork").Process(target=f) for f in fs]
    [x.start() for x in ps]; [x.join() for x in ps]
    return [x.exitcode for x in ps]


def later(f):
    def go():
        time.sleep(.3); quiet(f)
    return go


if hasattr(os, "fork"):
    print("several processes")
    seed(); t = a.load_tenants(); t[IDS[1]]["domain"] = {"name": "x.example", "state": "active"}; a.save_tenants(t)
    a.load_external = lambda: "n.example"; a.domain_dns_check = lambda *x, **k: (time.sleep(.8), (True, "ok"))[1]
    par(lambda: quiet(a._tenant_domains_sweep, a.load_tenants()), later(lambda: a.tenant_set_policy(IDS[2], first_login="role", default_role="user")))
    t = a.load_tenants(); ok("daily domain check: a sign-in rule set meanwhile stands, and so does the check",
                             "idp_policy" in t[IDS[2]] and t[IDS[1]]["domain"].get("said") == "ok", t)
    a.tenant_holdings = a._retired_twin_principals = lambda *x: []; a._read_identity_users = lambda: []
    a._tenant_twin = lambda t: ("twin_x", [], []); a._store_psql = lambda *x, **k: types.SimpleNamespace(stdout="f")
    a._store_drop_role_schema = lambda *x: time.sleep(.8)
    par(lambda: quiet(a._tenant_remove, types.SimpleNamespace(name="t3", yes=True), a.load_tenants()), later(lambda: a.tenant_create("neu")))
    t = a.load_tenants(); ok("a tenant made while another is removed", IDS[3] not in t and any(x["label"] == "neu" for x in t.values()))
    V = a.INSTANCE_KEY_VARS[0]; inst = {"id": "i1", "tenant": IDS[0], "app_id": "x"}
    a.save_registry({"instances": {"x": inst}, "retained": {}}); a.save_env("x", {V: "k_old", "SECRET": "old"}, inst)
    a._identity_key_records = lambda *x: []; a._authz_instance_record = lambda n: {}; a.mode_keys = lambda *x: (set(), set())
    a.is_rehearsal = lambda i: False; a.instance_keys_issue = lambda *x, **k: (time.sleep(.8), {V: "k_new"})[1]
    a.recreate_instance_containers = lambda *x, **k: None; a._identity_exec = lambda *x, **k: ""; a.instance_services = lambda i: []
    a.config_entries = lambda n, i: [{"key": "SECRET", "secret": True}]
    par(lambda: quiet(a.renew_instance_keys), later(lambda: a.apply_config("x", inst, {"SECRET": "new"})))
    e = a.load_env("x", inst); ok("nightly key renewal: a password changed meanwhile stands", (e[V], e["SECRET"]) == ("k_new", "new"), dict(e))

    seed(); N = 150
    def writer(i):
        for n in range(N):
            t = a.load_tenants()
            if len(t) < len(IDS):
                os._exit(3)
            t["w%d-%d" % (i, n)] = {"label": "w"}; a.save_tenants(t)
    def reader():
        end = time.time() + 2
        while time.time() < end:
            json.load(open(a.TENANTS_FILE))
    x = par(*[lambda i=i: writer(i) for i in range(4)], reader); t = a.load_tenants()
    ok("4 writers x 150: none lost, no reader sees half a file", x == [0] * 5 and len(t) == 8 + 4 * N, (x, len(t)))
    R = 200; ctx = mp.get_context("fork"); q, bar = ctx.Queue(), ctx.Barrier(2)
    a.save_grants({"d%d" % n: {"kind": "k", "instance": "i", "expires": a._now() + 999, "payload": {"x": 1}} for n in range(R)})
    def spend():
        got = []
        for n in range(R):
            bar.wait(); got.append(a.grant_spend("k", "i", "d%d" % n) is not None)
        q.put(got)
    ps = [ctx.Process(target=spend) for _ in range(2)]; [x.start() for x in ps]; g = [q.get() for _ in ps]; [x.join() for x in ps]
    ok("a single-use grant is spent once", all(x + y == 1 for x, y in zip(*g)), sum(x + y == 2 for x, y in zip(*g)))
    par(*[lambda: quiet(a.tenant_create, "twice")] * 4)
    ok("one label at once: one tenant", sum(x["label"] == "twice" for x in a.load_tenants().values()) == 1)
    a.TENANT_ADMIN_MAY = {"one": "x", "two": "y"}; may = ["one", "two"]; keep = a.default_tenant_id; a.default_tenant_id = lambda *x: IDS[7]
    lost, bar = 0, ctx.Barrier(2)
    def flip(what, on):
        bar.wait(); a.tenant_set_admin_may(IDS[0], what, on)
    for n in range(60):
        t = a.load_tenants(); t[IDS[0]]["tenant_admin_may"] = [may[0]]; a.save_tenants(t)
        par(lambda: flip(may[0], False), lambda: flip(may[1], True))
        lost += a.load_tenants()[IDS[0]]["tenant_admin_may"] != [may[1]]
    ok("one right taken, another given at once, 60 times", lost == 0, lost)
    a.default_tenant_id = keep
    a.find_cohort = lambda *x: {"tenant": "t", "name": "kurs"}; a.COHORT_CMD_WAIT = .1
    act = a._cohort_alone(lambda args: (time.sleep(.8), open(os.path.join(TMP, args.w), "w").close()))
    par(lambda: act(types.SimpleNamespace(target="k", tenant="", w="first")), later(lambda: act(types.SimpleNamespace(target="k", tenant="", w="second"))))
    ok("two at one cohort: the second is told, and does nothing", os.path.exists(os.path.join(TMP, "first")) and not os.path.exists(os.path.join(TMP, "second")))
    act(types.SimpleNamespace(target="k", tenant="", w="third")); ok("and free again afterwards", os.path.exists(os.path.join(TMP, "third")))
    os.remove(a.TENANTS_FILE); par(*[lambda: quiet(a.ensure_default_tenant)] * 4); ok("one default tenant", len(a.load_tenants()) == 1)
else:
    print("  (no fork here: the process cases run on Linux)")
print("all passed" if not BAD else f"{len(BAD)} FAILED: {BAD}")
sys.exit(bool(BAD))

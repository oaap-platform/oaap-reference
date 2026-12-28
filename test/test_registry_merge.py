#!/usr/bin/env python3
"""Two writers, one registry (0.1.577): nobody's change is undone by a
process that read the file earlier -- the merge, and appctl's
load_registry/save_registry/port reservation with real processes."""
import copy, importlib.util, multiprocessing as mp, os, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); PLAT = os.path.join(HERE, "..", "platform")
sys.path.insert(0, os.path.join(PLAT, "services"))
import registry_merge as rm  # noqa: E402

BAD = []


def ok(what, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + what, "" if cond else extra)
    if not cond:
        BAD.append(what)


def doc(**inst):
    return {"instances": inst, "retained": {}}


def appctl(tmp):
    os.environ["OAAP_DATA_DIR"] = tmp
    spec = importlib.util.spec_from_file_location("appctl_reg", os.path.join(PLAT, "appctl.py"))
    m = importlib.util.module_from_spec(spec); sys.path.insert(0, PLAT); spec.loader.exec_module(m)
    os.makedirs(m.APPS_DIR, exist_ok=True)
    return m


def slow_install(m, name, go, hold):
    """What _install_from_dir does: read, build for a while, write a new record."""
    reg = m.load_registry(); go.set(); time.sleep(hold)
    old = reg["instances"].get(name) or {}
    reg["instances"][name] = {"id": old.get("id") or "id-" + name, "version": "2", "visibility": old.get("visibility", {})}
    m.save_registry(reg, owner=name)


def many(m, who, n):
    for i in range(n):
        reg = m.load_registry(); reg["instances"][who]["n"] = i + 1; m.save_registry(reg)


def take_port(m, name, q):
    reg = m.load_registry(); q.put((name, m.reserve_port(reg, name)))
    time.sleep(1)


def main():
    a, b = {"id": "1", "version": "1", "visibility": {}}, {"id": "2", "version": "1", "visibility": {}}
    base = doc(a=a, b=b)

    def case(change_mine, change_now, owner=None, b0=None):
        b_ = copy.deepcopy(b0 or base); mine, now = copy.deepcopy(b_), copy.deepcopy(b_)
        change_mine(mine["instances"]); change_now(now["instances"])
        return rm.merge(b_, mine, now, owner)["instances"]

    print("-- the merge")
    r = case(lambda i: i.update(a={"id": "1", "version": "2", "visibility": {}}), lambda i: i["b"].update(visibility={"groups": ["buero"]}), "a")
    ok("a restriction set during another app's install stays", r["b"]["visibility"] == {"groups": ["buero"]} and r["a"]["version"] == "2", r)
    r = case(lambda i: i.update(a={"id": "1", "version": "2", "visibility": {}}), lambda i: i["a"].update(visibility={"groups": ["buero"]}), "a")
    ok("... and on the very app that is being installed", r["a"] == {"id": "1", "version": "2", "visibility": {"groups": ["buero"]}}, r)
    r = case(lambda i: i.update(a={"id": "1", "version": "2", "visibility": {}}), lambda i: i["a"].update(maintenance={"by": "x"}), "a")
    ok("a field the installer never saw stays", r["a"].get("maintenance") == {"by": "x"}, r)
    r = case(lambda i: i["a"].update(version="2"), lambda i: i.update(c={"id": "3"}))
    ok("an app installed meanwhile stays", r.get("c") == {"id": "3"}, r)
    r = case(lambda i: i.update(c={"id": "3"}), lambda i: i.update(d={"id": "4"}))
    ok("two new apps: both", set(r) == set("abcd"), r)
    r = case(lambda i: i.pop("b"), lambda i: i["b"].update(tile="on"))
    ok("what I removed is gone", "b" not in r, r)
    r = case(lambda i: i["b"].update(tile="on"), lambda i: i.pop("b"))
    ok("what somebody removed does not come back by a setting", "b" not in r, r)
    r = case(lambda i: i.update(b={"id": "2", "version": "2"}), lambda i: i.pop("b"), "b")
    ok("... but by an install: its container runs", r.get("b") == {"id": "2", "version": "2"}, r)
    r = case(lambda i: i["b"].update(tile="on"), lambda i: i.update(b={"id": "9", "version": "1"}))
    ok("the same name with another id is another instance", r["b"] == {"id": "9", "version": "1"}, r)
    r = case(lambda i: i.update(neu=i.pop("b")), lambda i: i["b"].update(visibility={"groups": ["x"]}))
    ok("a rename takes the others' change along", "b" not in r and r["neu"]["visibility"] == {"groups": ["x"]}, r)
    r = case(lambda i: i["b"].update(tile="on"), lambda i: i.update(neu=i.pop("b")))
    ok("a setting follows an instance renamed meanwhile", "b" not in r and r["neu"]["tile"] == "on", r)
    lim = doc(a=dict(a, granted={"p": 1, "q": 2}))
    r = case(lambda i: i["a"]["granted"].pop("p"), lambda i: i["a"]["granted"].update(r=3), b0=lim)
    ok("a withdrawn grant stays withdrawn, a new one stays", r["a"]["granted"] == {"q": 2, "r": 3}, r)
    r = case(lambda i: i["a"].update(x=None), lambda i: None)
    ok("a value of null is a value", "x" in r["a"] and r["a"]["x"] is None, r)
    m = rm.merge({"instances": {}, "retained": {"k": 1}}, {"instances": {}, "retained": {}}, {"instances": {}, "retained": {"k": 1, "l": 2}})
    ok("retained notes merge too", m["retained"] == {"l": 2}, m)
    reg = rm.loaded(copy.deepcopy(base)); held = reg["instances"]["a"]; rm.into(reg, rm.merge(reg.base, reg, doc(a=dict(a, tile="on"), b=b)))
    ok("a record held across a save is still the registry's", held is reg["instances"]["a"] and held["tile"] == "on", held)

    print("-- appctl, one process")
    tmp = tempfile.mkdtemp(prefix="oaap-reg-"); m = appctl(tmp)
    m.save_registry(copy.deepcopy(base)); r1, r2 = m.load_registry(), m.load_registry()
    r1["instances"]["b"]["visibility"] = {"groups": ["buero"]}; m.save_registry(r1)
    r2["instances"]["a"]["version"] = "2"; m.save_registry(r2)
    now = m.load_registry()["instances"]
    ok("the older copy does not undo the newer change", now["b"]["visibility"] == {"groups": ["buero"]} and now["a"]["version"] == "2", now)
    ok("the saved copy knows the others' change", r2["instances"]["b"]["visibility"] == {"groups": ["buero"]})
    r2["instances"]["a"]["version"] = "3"; m.save_registry(r2); r1["instances"]["b"]["tile"] = "on"; m.save_registry(r1)
    now = m.load_registry()["instances"]
    ok("... and saves again from there", now["a"]["version"] == "3" and now["b"]["tile"] == "on", now)
    m.save_registry(doc(z={"id": "7"}))
    ok("a plain dict is written as it is", set(m.load_registry()["instances"]) == {"z"})
    if os.name == "nt":
        print("  (processes: only where fcntl exists)")
    else:
        print("-- appctl, several processes")
        m.save_registry(copy.deepcopy(base)); ev = mp.Event(); p = mp.Process(target=slow_install, args=(m, "a", ev, 1.5)); p.start(); ev.wait(20)
        r = m.load_registry(); r["instances"]["b"]["visibility"] = {"groups": ["buero"]}; r["instances"]["c"] = {"id": "3"}
        t = time.time(); m.save_registry(r); took = time.time() - t; p.join(30); now = m.load_registry()["instances"]
        ok("measured on oaap-test: the restriction and the new app survive the install", now["b"]["visibility"] == {"groups": ["buero"]} and "c" in now and now["a"]["version"] == "2", now)
        ok("nobody waits for the build", took < 1, took)
        m.save_registry(doc(**{f"w{i}": {"id": f"w{i}", "n": 0} for i in range(6)}))
        ps = [mp.Process(target=many, args=(m, f"w{i}", 40)) for i in range(6)]; [p.start() for p in ps]; [p.join(60) for p in ps]
        now = m.load_registry()["instances"]
        ok("six writers, 240 saves: none lost", all(p.exitcode == 0 for p in ps) and all(now[f"w{i}"]["n"] == 40 for i in range(6)), now)
        q = mp.Queue(); ps = [mp.Process(target=take_port, args=(m, f"p{i}", q)) for i in range(6)]; [p.start() for p in ps]; got = dict(q.get(timeout=30) for _ in ps); [p.join(30) for p in ps]
        ok("six new apps at once: six ports", len(set(got.values())) == 6, got)
        ok("a reservation ends with its process", m.reserve_port(m.load_registry(), "spaet") == min(m.PORT_RANGE), m.reserve_port(m.load_registry(), "spaet"))
    print(f"\n{len(BAD)} failed" if BAD else "\nall passed"); sys.exit(1 if BAD else 0)


if __name__ == "__main__":
    if os.name != "nt":
        mp.set_start_method("fork")
    main()

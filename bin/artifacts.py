#!/usr/bin/env python3
"""The artifact registry: everything the fleet built for the guildmaster, with a review status.

  artifacts.py                              open the war table page with every pending artifact
  artifacts.py add <url|path> --title T --kind K [--source S] [--ticket KEY]
  artifacts.py list [--all | --status S]    pending only by default
  artifacts.py open [id]                    the page, or one artifact
  artifacts.py approve|close <id> [reason]
  artifacts.py reject <id> "<reason>"       a reject always needs a reason

State: $GUILD_HOME/artifacts.json, written under a lock. Every status change is one line in
events.log, so the quartermaster hears it from `guild wait`.
"""
import datetime
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys

GUILD_HOME = os.environ.get("GUILD_HOME", os.path.expanduser("~/.guild"))
STORE = os.path.join(GUILD_HOME, "artifacts.json")
EVENTS = os.path.join(GUILD_HOME, "events.log")
KINDS = ("claude-artifact", "doc", "board", "wrapup", "plan", "report", "page", "other")
STATUSES = ("pending", "approved", "closed", "rejected")
LOCAL_URL = re.compile(r"^https?://127\.0\.0\.1:\d+/")


def now():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def make_id(location):
    return hashlib.sha1(location.encode("utf-8")).hexdigest()[:6]


class locked:
    def __enter__(self):
        os.makedirs(GUILD_HOME, exist_ok=True)
        self.f = open(STORE + ".lock", "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def load():
    """The entries. A store that does not parse is moved aside (artifacts.json.bad), never overwritten."""
    try:
        with open(STORE, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        pass
    try:
        os.replace(STORE, STORE + ".bad")
        print(f"guild artifact: {STORE} did not parse; kept as artifacts.json.bad", file=sys.stderr)
    except OSError:
        pass
    return []


def save(entries):
    tmp = STORE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(entries, f, indent=1)
    os.replace(tmp, STORE)


def one_line(text):
    return re.sub(r"[\t\r\n]+", " ", str(text)).strip()


def event(source, note):
    source, note = one_line(source) or "quartermaster", one_line(note)
    with open(EVENTS, "a", encoding="utf-8") as f:
        f.write(f"{now()}\t{source}\tartifact\t{note}\n")


def quest_ticket(slug):
    try:
        with open(os.path.join(GUILD_HOME, "quests", slug, "meta.json"), encoding="utf-8") as f:
            return json.load(f).get("ticket") or ""
    except (OSError, ValueError):
        return ""


def add(location, title, kind, source="", ticket="", check_path=True):
    """Register an artifact. Returns (entry, created). The same location never makes a second entry."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of: {', '.join(KINDS)}")
    location = str(location).strip()
    if not location:
        raise ValueError("a location (URL or file path) is required")
    if not re.match(r"^https?://", location):
        location = os.path.abspath(os.path.expanduser(location))
        if check_path and not os.path.exists(location.split("#")[0]):
            raise ValueError(f"no such file: {location}")
    source = one_line(source or os.environ.get("GUILD_QUEST") or "quartermaster")
    title = one_line(title)
    ticket = ticket or quest_ticket(source)
    with locked():
        entries = load()
        for e in entries:
            if e["location"] == location:
                return e, False
        eid = make_id(location)
        while any(e["id"] == eid for e in entries):     # a clash on 6 digits: take a longer id
            eid = hashlib.sha1((location + eid).encode("utf-8")).hexdigest()[:len(eid) + 1]
        entry = {"id": eid, "title": title or location, "kind": kind, "location": location, "source": source,
                 "ticket": ticket, "created_at": now(), "status": "pending", "status_at": "", "reason": ""}
        entries.append(entry)
        save(entries)
    return entry, True


def set_status(eid, status, reason=""):
    if status not in STATUSES:
        raise ValueError(f"status must be one of: {', '.join(STATUSES)}")
    reason = (reason or "").strip()
    if status == "rejected" and not reason:
        raise ValueError("a reject needs a reason")
    with locked():
        entries = load()
        e = next((x for x in entries if x["id"] == eid), None)
        if not e:
            raise ValueError(f"no artifact {eid}")
        e["status"], e["status_at"], e["reason"] = status, now(), reason
        save(entries)
    event(e["source"], f"{status} {e['id']} {e['title']}" + (f": {reason}" if reason else ""))
    return e


def find(eid):
    return next((e for e in load() if e["id"] == eid), None)


def listing(status="pending"):
    """status: one of STATUSES, or 'all'."""
    entries = load()
    return entries if status == "all" else [e for e in entries if e["status"] == status]


def register_quiet(location, title, kind, source, **kw):
    """For the hooks: never raises, never prints. A broken registry must not stop a quest from finishing."""
    try:
        return add(location, title, kind, source, **kw)
    except Exception:
        return None


def register_day(path, day):
    """The day page is one file overwritten each run: one entry per date, older pending ones closed."""
    try:
        add(f"{path}#{day}", f"The day {day}", "page", "guild", check_path=False)
        for e in listing("pending"):
            if e["source"] == "guild" and e["kind"] == "page" and e["location"].startswith(path + "#") \
                    and not e["location"].endswith("#" + day):
                set_status(e["id"], "closed", f"replaced by the day page of {day}")
    except Exception:
        pass


def register_done(slug, wrapup=True):
    """A quest reported done: its wrap-up page, scout findings and investigation report join the registry."""
    qdir = os.path.join(GUILD_HOME, "quests", slug)
    if wrapup:
        found = []
        root = os.path.join(qdir, "boards")
        for b in os.listdir(root) if os.path.isdir(root) else []:
            try:
                with open(os.path.join(root, b, "board.json"), encoding="utf-8") as f:
                    meta = json.load(f)
                if meta.get("wrapup"):
                    found.append((os.path.getmtime(os.path.join(root, b, "board.json")), b, meta.get("title") or b))
            except (OSError, ValueError):
                continue
        if found:
            _, b, title = max(found)
            try:
                with open(os.path.join(GUILD_HOME, ".wartable-port")) as f:
                    port = int(f.read().strip())
            except (OSError, ValueError):
                port = int(os.environ.get("GUILD_BOARD_PORT", "4711"))
            register_quiet(f"http://127.0.0.1:{port}/b/{slug}/{b}/", f"Wrap-up: {title}", "wrapup", slug)
    for name, label in (("findings.md", "Findings"), ("report.md", "Report")):
        path = os.path.join(qdir, name)
        if os.path.isfile(path):
            register_quiet(path, f"{label}: {slug}", "report", slug)


def file_path(entry):
    """The file behind a registered path. A closed quest's folder moved to _archive: follow it."""
    p = entry["location"].split("#")[0]
    if os.path.isfile(p):
        return p
    quests = os.path.join(GUILD_HOME, "quests")
    if p.startswith(quests + os.sep):
        rel = os.path.relpath(p, quests).split(os.sep)
        arch = os.path.join(quests, "_archive")
        if os.path.isdir(arch):
            hits = sorted(n for n in os.listdir(arch) if re.fullmatch(re.escape(rel[0]) + r"-\d{14}", n))
            if hits:
                q = os.path.join(arch, hits[-1], *rel[1:])
                if os.path.isfile(q):
                    return q
    return None


def page_data(port, status="pending"):
    out = []
    for e in listing(status):
        x = dict(e)
        loc = e["location"]
        x["href"] = f"/artifacts/open/{e['id']}" if not re.match(r"^https?://", loc) else \
            LOCAL_URL.sub(f"http://127.0.0.1:{port}/", loc)   # a wrap-up link survives a port change
        out.append(x)
    counts = {s: sum(1 for e in load() if e["status"] == s) for s in STATUSES}
    return {"items": out, "status": status, "counts": counts}


def _port():
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import wartable
    return wartable.ensure_server()


def _show(url):
    subprocess.run([os.path.join(os.path.dirname(os.path.realpath(__file__)), "opener.sh"), "open", url], check=False)
    print(url)


def _die(msg):
    sys.exit(f"guild artifact: {msg}")


def main(argv):
    cmd = argv[0] if argv else "open"
    rest = argv[1:]
    if cmd == "add":
        opts, pos, i = {}, [], 0
        while i < len(rest):
            if rest[i] in ("--title", "--kind", "--source", "--ticket") and i + 1 < len(rest):
                opts[rest[i][2:]] = rest[i + 1]
                i += 2
            else:
                pos.append(rest[i])
                i += 1
        if len(pos) != 1 or "kind" not in opts:
            _die("usage: guild artifact add <url|path> --title T --kind " + "|".join(KINDS) + " [--source S] [--ticket KEY]")
        try:
            e, created = add(pos[0], opts.get("title", ""), opts["kind"], opts.get("source", ""), opts.get("ticket", ""))
        except ValueError as err:
            _die(str(err))
        print(e["id"] + ("" if created else "  (already registered)"))
        return
    if cmd == "list":
        status = "pending"
        if "--all" in rest:
            status = "all"
        if "--status" in rest:
            status = rest[rest.index("--status") + 1] if rest.index("--status") + 1 < len(rest) else ""
            if status not in STATUSES:
                _die("--status is one of: " + ", ".join(STATUSES))
        rows = listing(status)
        if not rows:
            print("nothing " + ("pending" if status == "pending" else "registered"))
        for e in rows:
            print(f"{e['id']}  {e['status']:<8}  {e['kind']:<15}  {e['source']}  {e['title']}  {e['location']}")
        return
    if cmd in ("approve", "close", "reject"):
        if not rest:
            _die(f"usage: guild artifact {cmd} <id>" + (' "<reason>"' if cmd == "reject" else " [reason]"))
        try:
            e = set_status(rest[0], {"approve": "approved", "close": "closed", "reject": "rejected"}[cmd], " ".join(rest[1:]))
        except ValueError as err:
            _die(str(err))
        print(f"{e['id']} {e['status']}")
        return
    if cmd == "register-done":      # internal: guild status <slug> done
        register_done(rest[0], "--no-wrapup" not in rest)
        return
    if cmd == "open":
        if not rest:
            _show(f"http://127.0.0.1:{_port()}/artifacts")
            return
        e = find(rest[0])
        if not e:
            _die(f"no artifact {rest[0]}")
        loc = e["location"]
        if re.match(r"^https?://", loc):
            _show(LOCAL_URL.sub(f"http://127.0.0.1:{_port()}/", loc))
        else:
            _show(f"http://127.0.0.1:{_port()}/artifacts/open/{e['id']}")
        return
    _die("usage: guild artifact [add|list|open|approve|close|reject]")


if __name__ == "__main__":
    main(sys.argv[1:])

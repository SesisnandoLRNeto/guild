"""Boards of a closed quest: they open from quests/_archive, read-only. Prints "ok <name>" or "FAIL <name>".

Runs in its own GUILD_HOME with the war table's handler on a free port, no daemon, no browser.
Exits non-zero when a check fails, so it can stand alone as a repro.
"""
import http.server
import json
import os
import sys
import threading
import urllib.error
import urllib.request

REPO = sys.argv[1]
HOME = os.environ["GUILD_HOME"]
os.environ["GUILD_NO_NOTIFY"] = "1"
sys.path.insert(0, os.path.join(REPO, "bin"))
import wartable  # noqa: E402

QUESTS = os.path.join(HOME, "quests")
failed = 0


def check(name, cond):
    global failed
    failed += 0 if cond else 1
    print(("ok " if cond else "FAIL ") + name)


def board(qdir, bid, text, answered=False):
    d = os.path.join(qdir, "boards", bid)
    os.makedirs(d, exist_ok=True)
    json.dump({"id": bid, "quest": os.path.basename(qdir), "title": text, "wrapup": False, "created": "2026-12-03T16:06:00"},
              open(os.path.join(d, "board.json"), "w"))
    open(os.path.join(d, "content.html"), "w").write(f"<h1>{text}</h1><img src='after.png'>")
    open(os.path.join(d, "after.png"), "wb").write(b"\x89PNG fake")
    if answered:
        json.dump({"answers": {"grade": "merge"}, "message": "", "at": "2026-12-03T16:07:00"},
                  open(os.path.join(d, "decision.json"), "w"))
    return d


def files(root):
    return sorted((p, os.path.getsize(os.path.join(p, f))) for p, _, fs in os.walk(root) for f in fs)


arch = os.path.join(QUESTS, "_archive")
old = os.path.join(arch, "closed-20261201100000")
new = os.path.join(arch, "closed-20261203160751")
board(old, "160603", "old copy")
board(new, "160603", "Wrap-up of closed", answered=True)
board(os.path.join(arch, "closed-twin-20261209000000"), "160603", "another quest")   # a longer slug, never a match
board(os.path.join(QUESTS, "live"), "1", "live copy")
board(os.path.join(arch, "live-20261101000000"), "1", "archived copy")

srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), wartable.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"


def get(path, data=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(base + path, data=data), timeout=5) as r:
            return r.status, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")


code, body = get("/b/closed/160603/")
check("a closed quest's board opens at its old URL", code == 200 and "no such board" not in body)
code, body = get("/b/closed/160603/content.html")
check("with its content, from the newest archive", code == 200 and "Wrap-up of closed" in body)
check("never from an older archive or a longer slug", "old copy" not in body and "another quest" not in body)
code, body = get("/b/closed/160603/after.png")
check("its images load", code == 200 and "PNG" in body)
code, body = get("/b/closed/160603/state.json")
check("its state.json keeps the answer", code == 200 and json.loads(body).get("answered") is True)

code, body = get("/b/live/1/content.html")
check("a live quest's board still comes from the live dir", code == 200 and "live copy" in body)

before = files(arch)
code, body = get("/b/closed/160603/reply", json.dumps({"answers": {"grade": "fix"}}).encode())
check("an answer to an archived board is refused", code != 200 and "read-only" in body)
code, body = get("/b/closed/160603/upload", json.dumps({"name": "x.png", "data": "eA=="}).encode())
check("an upload to an archived board is refused", code != 200 and "read-only" in body)
code, body = get("/docket/rule", json.dumps({"quest": "closed", "board": "160603", "answers": {}}).encode())
check("a ruling from the docket is refused too", code != 200 and "read-only" in body)
check("and nothing is written into the archive", files(arch) == before)
check("nor a live dir brought back", not os.path.exists(os.path.join(QUESTS, "closed")))

code, body = get("/b/..%2F..%2Fetc/160603/")
check("a bad quest name is still refused", code != 200)
code, body = get("/b/closed/160603/..%2F..%2F..%2Fmeta.json")
check("no path escapes the board", code == 404)
code, body = get("/b/_archive/closed-20261203160751/")
check("the archive itself is not a quest", code != 200)
code, body = get("/b/nobody/1/")
check("a board that never existed is still 'no such board'", code == 404 and "no such board" in body)

import tidy  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402
recent = os.path.join(arch, "fresh-" + (datetime.now() - timedelta(days=3)).strftime("%Y%m%d%H%M%S"))
old_q = os.path.join(arch, "stale-" + (datetime.now() - timedelta(days=45)).strftime("%Y%m%d%H%M%S"))
board(recent, "7", "fresh page")
board(old_q, "7", "stale page")
open(os.path.join(old_q, "boards", "7", "content.html"), "w").write("<h1>stale page</h1>")
tidy.purge_quests()
check("tidy keeps a board page for 30 days after close", os.path.exists(os.path.join(recent, "boards", "7", "content.html")))
check("and deletes it after that", not os.path.exists(os.path.join(old_q, "boards", "7", "content.html")))

srv.shutdown()
sys.exit(1 if failed else 0)

"""The artifact registry: checks for test/run.sh. Prints "ok <name>" or "FAIL <name>" per check.

Runs in its own GUILD_HOME. The page is served by an in-process war table on a free port.
"""
import http.server
import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request

REPO = sys.argv[1]
HOME = os.environ["GUILD_HOME"]
os.makedirs(HOME, exist_ok=True)
sys.path.insert(0, os.path.join(REPO, "bin"))
import artifacts  # noqa: E402
import wartable   # noqa: E402


def check(name, cond):
    print(("ok " if cond else "FAIL ") + name)


def cli(*args):
    r = subprocess.run([sys.executable, os.path.join(REPO, "bin", "artifacts.py"), *args],
                       capture_output=True, text=True, env={**os.environ, "GUILD_BOARD_NO_OPEN": "1"})
    return r.returncode, (r.stdout + r.stderr).strip()


def events():
    return open(os.path.join(HOME, "events.log")).read() if os.path.exists(os.path.join(HOME, "events.log")) else ""


URL = "https://claude.ai/artifact/abc"
rep = os.path.join(HOME, "report.md")
open(rep, "w").write("# Root cause\n\nIt broke here.\n")

code, out = cli("add", URL, "--title", "Rate dashboard", "--kind", "claude-artifact", "--source", "alpha", "--ticket", "ABC-1")
eid = out.split()[0]
check("add prints a short id", code == 0 and len(eid) == 6)
code, out2 = cli("add", URL, "--title", "again", "--kind", "doc")
check("the same location twice gives the same id", code == 0 and out2.split()[0] == eid)
check("and creates no duplicate", len(artifacts.load()) == 1 and artifacts.load()[0]["title"] == "Rate dashboard")
e = artifacts.load()[0]
check("an entry holds every field", all(k in e for k in ("id", "title", "kind", "location", "source", "ticket", "created_at", "status", "status_at", "reason")))
check("a new entry is pending, with source and ticket", e["status"] == "pending" and e["source"] == "alpha" and e["ticket"] == "ABC-1")
check("a bad kind is refused", cli("add", "https://x.test/1", "--title", "t", "--kind", "banana")[0] != 0)
check("a missing file is refused", cli("add", "/no/such/file.md", "--title", "t", "--kind", "report")[0] != 0)
code, out = cli("add", rep, "--title", "Report: beta", "--kind", "report", "--source", "beta")
rid = out.split()[0]
check("a file path is stored absolute", code == 0 and artifacts.find(rid)["location"] == os.path.abspath(rep))
check("adding writes no event", "artifact" not in events())

code, out = cli("list")
check("list shows pending ones", code == 0 and eid in out and rid in out)
cli("close", rid, "not needed")
code, out = cli("list")
check("list hides what is not pending", eid in out and rid not in out)
check("list --all shows everything", rid in cli("list", "--all")[1] and eid in cli("list", "--all")[1])
check("list --status closed shows only closed", rid in cli("list", "--status", "closed")[1] and eid not in cli("list", "--status", "closed")[1])

code, out = cli("approve", eid)
check("approve sets the status", code == 0 and artifacts.find(eid)["status"] == "approved" and artifacts.find(eid)["status_at"])
check("close keeps its reason", artifacts.find(rid)["status"] == "closed" and artifacts.find(rid)["reason"] == "not needed")
code, out = cli("reject", eid)
check("reject without a reason is refused", code != 0 and artifacts.find(eid)["status"] == "approved")
code, out = cli("reject", eid, "   ")
check("a blank reason is refused too", code != 0 and artifacts.find(eid)["status"] == "approved")
code, out = cli("reject", eid, "numbers do not match the ticket")
check("reject with a reason stores it", code == 0 and artifacts.find(eid)["status"] == "rejected"
      and artifacts.find(eid)["reason"] == "numbers do not match the ticket")
check("an unknown id is refused", cli("approve", "zzzzzz")[0] != 0)
ev = events().splitlines()
check("every status change is an event under its source", any(l.split("\t")[1:3] == ["alpha", "artifact"] and "rejected " + eid in l and "numbers do not match" in l for l in ev)
      and any(l.split("\t")[1:3] == ["alpha", "artifact"] and "approved " + eid in l for l in ev))
check("a refused reject writes no event", sum(1 for l in ev if "rejected " + eid in l) == 1)

# done hook: a quest folder with findings and report
q = os.path.join(HOME, "quests", "gamma")
os.makedirs(os.path.join(q, "boards", "b1"), exist_ok=True)
json.dump({"id": "b1", "quest": "gamma", "title": "Shipped it", "wrapup": True}, open(os.path.join(q, "boards", "b1", "board.json"), "w"))
open(os.path.join(q, "findings.md"), "w").write("## Findings\n")
open(os.path.join(q, "report.md"), "w").write("# r\n")
check("register-done runs", cli("register-done", "gamma")[0] == 0)
rows = {x["kind"] + ":" + os.path.basename(x["location"].rstrip("/")): x for x in artifacts.load() if x["source"] == "gamma"}
check("done registers the wrap-up, findings and report", set(rows) == {"wrapup:b1", "report:findings.md", "report:report.md"})
cli("register-done", "gamma")
check("a repeated done adds nothing", len([x for x in artifacts.load() if x["source"] == "gamma"]) == 3)
before = len(artifacts.load())
cli("register-done", "gamma", "--no-wrapup")
check("--no-wrapup leaves the wrap-up out", len(artifacts.load()) == before)

# the day page: one entry per date, an older pending one is closed
day = os.path.join(HOME, "day.html")
artifacts.register_day(day, "2026-12-09")
artifacts.register_day(day, "2026-12-10")
d9 = artifacts.find(artifacts.make_id(day + "#2026-12-09"))
d10 = artifacts.find(artifacts.make_id(day + "#2026-12-10"))
check("the day page is one entry per date", d9 and d10 and d10["status"] == "pending")
check("an older pending day page is closed", d9["status"] == "closed" and "2026-12-10" in d9["reason"])

# one event is one line, whatever the title or reason holds
artifacts.add("https://x.test/nl", "two\nlines\ttab", "other", "epsilon")
nid = artifacts.make_id("https://x.test/nl")
cli("reject", nid, "bad\n2026-12-10T10:00:00\talpha\tneeds-decision\tfake")
forged = [l for l in events().splitlines() if l.split("\t")[2:3] == ["needs-decision"]]
check("a reason with newlines cannot forge an event line", not forged and "rejected " + nid in events())
check("a title is kept on one line", artifacts.find(nid)["title"] == "two lines tab")

# two writers at once keep every entry
procs = [subprocess.Popen([sys.executable, os.path.join(REPO, "bin", "artifacts.py"), "add", f"https://x.test/{i}",
                           "--title", f"t{i}", "--kind", "other", "--source", "par"], stdout=subprocess.DEVNULL) for i in range(8)]
for p in procs:
    p.wait()
check("parallel adds lose nothing", len([x for x in artifacts.load() if x["source"] == "par"]) == 8)

# the page
class H(wartable.Handler):
    pass

httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{httpd.server_address[1]}"


def get(path):
    with urllib.request.urlopen(base + path) as r:
        return r.status, r.read().decode()


def post(path, body, headers=None):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers=headers or {}, method="POST")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode()


hp = os.path.join(HOME, "p.html")
open(hp, "w").write("<script>1</script>")
hid = artifacts.add(hp, "A page", "page", "delta")[0]["id"]
artifacts.add("https://claude.ai/artifact/page-test", "Pending on the page", "doc", "delta")
page = get("/artifacts")[1]
check("the page is served with its actions", "Approve" in page and "Reject" in page and "Close" in page and "/artifacts.json" in page)
data = json.loads(get("/artifacts.json")[1])
titles = [i["title"] for i in data["items"]]
check("the page data lists pending entries", "Pending on the page" in titles and "Rate dashboard" not in titles)
check("each entry carries a link that opens it", all(i["href"] for i in data["items"]))
check("a file entry opens through the war table", any(i["href"].startswith("/artifacts/open/") for i in artifacts.page_data(1, "all")["items"] if i["id"] == rid))
check("the counts are there", data["counts"]["pending"] == len(data["items"]) and data["counts"]["rejected"] == 2)
check("?status=rejected lists the rejected", sorted(i["id"] for i in json.loads(get("/artifacts.json?status=rejected")[1])["items"]) == sorted([eid, nid]))
check("a registered html file is sandboxed",
      urllib.request.urlopen(base + "/artifacts/open/" + hid).headers.get("Content-Security-Policy") == "sandbox")
check("a registered file is shown, markdown rendered", "Root cause" in get(f"/artifacts/open/{rid}")[1])
try:
    get("/artifacts/open/zzzzzz")
    check("an unregistered id serves nothing", False)
except urllib.error.HTTPError as err:
    check("an unregistered id serves nothing", err.code == 404)
pid = artifacts.make_id("https://claude.ai/artifact/page-test")
check("the mark endpoint refuses a post without the header", post("/artifacts/mark", {"id": pid, "status": "approved"})[0] == 403
      and artifacts.find(pid)["status"] == "pending")
code, _ = post("/artifacts/mark", {"id": pid, "status": "rejected", "reason": ""}, {"X-Guild": "artifacts"})
check("the page cannot reject without a reason", code == 400 and artifacts.find(pid)["status"] == "pending")
code, _ = post("/artifacts/mark", {"id": pid, "status": "rejected", "reason": "wrong audience"}, {"X-Guild": "artifacts"})
check("a reject with a reason from the page is stored", code == 200 and artifacts.find(pid)["status"] == "rejected"
      and artifacts.find(pid)["reason"] == "wrong audience")
httpd.shutdown()

# a store that does not parse is kept, not overwritten
open(artifacts.STORE, "w").write("{not json")
code, out = cli("add", "https://x.test/after-corrupt", "--title", "t", "--kind", "other")
check("a corrupt store is moved aside", os.path.exists(artifacts.STORE + ".bad") and open(artifacts.STORE + ".bad").read() == "{not json")
check("and work goes on in a new one", code == 0 and len(artifacts.load()) == 1)

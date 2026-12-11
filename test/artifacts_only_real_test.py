"""Quest output is not an artifact: checks for the registry. Prints "ok <name>" or "FAIL <name>".

Runs in its own temp GUILD_HOME, with a store shaped like the real one.
"""
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = tempfile.mkdtemp(prefix="guild-aor-")
os.environ["GUILD_HOME"] = HOME
sys.path.insert(0, os.path.join(REPO, "bin"))
import artifacts  # noqa: E402
import wartable   # noqa: E402


def check(name, cond):
    print(("ok " if cond else "FAIL ") + name)


def cli(*args):
    r = subprocess.run([sys.executable, os.path.join(REPO, "bin", "artifacts.py"), *args],
                       capture_output=True, text=True, env={**os.environ, "GUILD_BOARD_NO_OPEN": "1"})
    return r.returncode, (r.stdout + r.stderr).strip()


def row(i, kind, status, title, source="q", loc=None):
    return {"id": i, "title": title, "kind": kind, "location": loc or f"http://127.0.0.1:4711/b/{source}/{i}/", "source": source,
            "ticket": "", "created_at": "2026-12-10T10:00:00", "status": status, "status_at": "", "reason": ""}


store = [row("e37099", "doc", "pending", "Retro Origin: propostas", "quartermaster", "https://claude.ai/doc/e"),
         row("53bf55", "doc", "pending", "Sprint 10 questions and plan", "quartermaster", "https://claude.ai/doc/s"),
         row("c1aaaa", "claude-artifact", "approved", "A claude artifact", "quartermaster", "https://claude.ai/artifact/c"),
         row("8771a8", "report", "pending", "Findings: scout"), row("6a501f", "wrapup", "pending", "Wrap-up: one"),
         row("fced13", "wrapup", "approved", "Wrap-up: two"), row("d1d2f3", "wrapup", "pending", "Wrap-up: three"),
         row("ffb561", "wrapup", "pending", "Wrap-up: four"), row("b0a0d1", "board", "pending", "A board"),
         row("9a9a9a", "plan", "rejected", "A plan"),
         row("94e614", "page", "closed", "The day 2026-12-10", "guild", "/x/day.html#2026-12-10"),
         row("7a7a7a", "page", "pending", "The day 2026-12-11", "guild", "/x/day.html#2026-12-11"),
         row("5e5e5e", "page", "pending", "A real page", "delta", "https://x.test/page")]
json.dump(store, open(artifacts.STORE, "w"))
real = {"e37099", "53bf55", "c1aaaa", "5e5e5e"}

# add refuses the quest kinds
for k in ("wrapup", "plan", "report", "board"):
    code, out = cli("add", "https://x.test/" + k, "--title", "t", "--kind", k)
    check(f"add refuses {k} in one line naming the allowed kinds",
          code != 0 and len(out.splitlines()) == 1 and "claude-artifact, doc, page, other" in out)
check("add still takes doc, page, other", all(cli("add", f"https://x.test/ok{k}", "--title", "t", "--kind", k)[0] == 0 for k in ("doc", "page", "other")))
check("refused kinds left nothing behind", not any(e["location"].startswith("https://x.test/wrapup") for e in artifacts.load()))

# the old rows: hidden everywhere, closed once, never deleted
ids = lambda out: {l.split()[0] for l in out.splitlines() if l.strip() and not l.startswith("nothing")}
check("list shows only real pending artifacts", ids(cli("list")[1]) >= {"e37099", "53bf55", "5e5e5e"} and not ids(cli("list")[1]) & {"8771a8", "6a501f", "7a7a7a", "b0a0d1"})
every = ids(cli("list", "--all")[1])
check("list --all shows none of the quest rows", real <= every and not every & {"8771a8", "6a501f", "fced13", "94e614", "9a9a9a", "7a7a7a", "b0a0d1"})
check("list --status closed hides them too", not ids(cli("list", "--status", "closed")[1]) & {"8771a8", "94e614", "6a501f", "fced13"})
check("list --status rejected hides a rejected plan", "9a9a9a" not in cli("list", "--status", "rejected")[1])
check("real entries keep their status", {e["id"]: e["status"] for e in artifacts.load()}["c1aaaa"] == "approved")
raw = {e["id"]: e for e in artifacts.load()}
quest = ("8771a8", "6a501f", "fced13", "d1d2f3", "ffb561", "b0a0d1", "94e614", "7a7a7a")
check("quest rows stay in the store, closed with the reason",
      all(i in raw and raw[i]["status"] == "closed" and raw[i]["reason"] == "quest output, not an artifact" for i in quest if i != "94e614"))
check("an already closed day page keeps its own record", raw["94e614"]["status"] == "closed")
check("a rejected quest row keeps its rejection", raw["9a9a9a"]["status"] == "rejected")
before = open(artifacts.STORE).read()
cli("list", "--all"); cli("list")
check("a second run changes nothing in the file", open(artifacts.STORE).read() == before)
snap = {i: raw[i]["status_at"] for i in quest}
artifacts.tidy()
check("tidy twice keeps the same times", {e["id"]: e["status_at"] for e in artifacts.load() if e["id"] in quest} == snap)

# the page
class H(wartable.Handler):
    pass

httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{httpd.server_address[1]}"
data = json.loads(urllib.request.urlopen(base + "/artifacts.json?status=all").read())
check("the page data holds only real artifacts", {i["id"] for i in data["items"]} >= real and not {i["id"] for i in data["items"]} & set(quest))
check("the page counts skip quest output", sum(data["counts"].values()) == len(data["items"]))
httpd.shutdown()

# no hook registers anything any more
check("artifacts has no register_done or register_day", not hasattr(artifacts, "register_done") and not hasattr(artifacts, "register_day"))
guild = open(os.path.join(REPO, "bin", "guild")).read()
day = open(os.path.join(REPO, "bin", "day.py")).read()
check("guild status done does not call the registry", "register-done" not in guild)
check("guild day does not register its page", "register_day" not in day)

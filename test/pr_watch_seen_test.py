#!/usr/bin/env python3
"""PR watch: what it already handled stays handled. Runs in its own GUILD_HOME; GitHub, tmux and the
guild CLI are stubbed, so nothing leaves the Mac. Prints "ok <name>" or "FAIL <name>"; exits 1 on a failure."""
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
HOME = tempfile.mkdtemp(prefix="guild-seen-")
os.environ["GUILD_HOME"] = HOME
os.environ["GUILD_SHEPHERD_QUIET"] = "300"
sys.path.insert(0, os.path.join(REPO, "bin"))
import prs        # noqa: E402
import shepherd   # noqa: E402

os.makedirs(os.path.join(HOME, "local"), exist_ok=True)
URL = "https://github.com/o/api/pull/7"
SLUG = "rates-export"
QD = os.path.join(HOME, "quests", SLUG)
WT = os.path.join(HOME, "wt")
os.makedirs(QD)
os.makedirs(WT)
subprocess.run(["git", "-C", WT, "init", "-q"], check=True)
subprocess.run(["git", "-C", WT, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
json.dump({"slug": SLUG, "worktree": WT, "repo": WT}, open(os.path.join(QD, "meta.json"), "w"))
open(os.path.join(QD, "launch.sh"), "w").write("true\n")
json.dump({"*": {"gh_user": "me2"}, "o": {"gh_user": "me"}}, open(os.path.join(HOME, "local", "identities.json"), "w"))
failed = []


def check(name, cond):
    print(("ok " if cond else "FAIL ") + name)
    if not cond:
        failed.append(name)


def status(s):
    open(os.path.join(QD, "status"), "w").write(f"{s}\tnote\t2026-11-16T10:00:00\n")


OLD = "2026-11-16T08:00:00Z"
GH = {"pr": {"state": "open", "merged": False, "user": {"login": "pr-author"}, "title": "t", "mergeable_state": "clean",
             "head": {"sha": "h1", "ref": "feat"}, "base": {"ref": "main"}},
      "issue": [], "review": [], "reviews": [], "runs": [], "down": False}
sent, revived, windows = [], [], []


def fake_gh(url, *args, body=None):
    if GH["down"]:
        raise RuntimeError("GitHub is not reachable")
    path = args[0]
    if "-X" in args:
        return {}
    if path.endswith("/pulls/7"):
        return GH["pr"]
    if "/issues/7/comments" in path:
        return GH["issue"]
    if "/pulls/7/comments" in path:
        return GH["review"]
    if "/pulls/7/reviews" in path:
        return GH["reviews"]
    if "/check-runs" in path:
        return {"check_runs": GH["runs"]}
    raise RuntimeError("unexpected " + path)


class R:
    returncode, stderr, stdout = 0, "", ""


def fake_guild(*args):
    if args[0] == "send":
        sent.append(args[2])
    if args[0] == "revive":
        revived.append(args[1])
    return R()


def stub():
    shepherd.gh = fake_gh
    shepherd.guild = fake_guild
    shepherd.quest_windows = lambda: list(windows)
    shepherd.free_memory = lambda: 80
    shepherd.unwatched = lambda urls: []
    prs.quest_prs = lambda days=7: {SLUG: URL}


def restart():
    """What a reboot does to the PR watch: a new process reads its state from disk."""
    global shepherd
    shepherd = importlib.reload(shepherd)
    stub()


def user(login, kind="User"):
    return {"login": login, "type": kind}


def state_rec():
    return json.load(open(shepherd.STATE))["prs"][URL]


stub()
status("done")
windows[:] = [SLUG]

# the reviews on the PR when the watch is turned on are history
GH["reviews"] = [{"id": 11, "user": user("lucas"), "submitted_at": OLD, "body": "needs a flag", "state": "CHANGES_REQUESTED"}]
shepherd.set_mode("on")
shepherd.once()
check("a review there when the watch is turned on is not sent", not sent)

# a new review by another person is handled once
GH["reviews"].append({"id": 12, "user": user("ana"), "submitted_at": OLD, "body": "rename it", "state": "COMMENTED"})
shepherd.once()
check("a new review by another person goes to the quest", len(sent) == 1 and "[rv12] ana" in sent[0])
check("and it is not sent again", (shepherd.once(), len(sent) == 1)[1])

# a GitHub error in one pass must not make the old reviews look new
GH["down"] = True
shepherd.once()
GH["down"] = False
check("a failed pass keeps what was handled", set(state_rec()["seen"]) >= {"rv11", "rv12"})
shepherd.once()
check("reviews handled before the failed pass are not sent after it", len(sent) == 1)

# a restart (Mac reboot, guild update) must not either, even when GitHub failed during the shutdown
GH["down"] = True
shepherd.once()
restart()
shepherd.once()
GH["down"] = False
restart()
shepherd.once()
check("handled reviews stay handled across restarts", len(sent) == 1)

# bots and your own accounts never wake the quest
GH["issue"] = [{"id": 21, "user": user("someapp", "Bot"), "created_at": OLD, "body": "coverage 80%"},
               {"id": 22, "user": user("me2"), "created_at": OLD, "body": "my reply from the other account"},
               {"id": 23, "user": user("me"), "created_at": OLD, "body": "my reply"},
               {"id": 24, "user": user("pr-author"), "created_at": OLD, "body": "the author's reply"},
               {"id": 25, "user": user("lucas"), "created_at": OLD, "body": "still blocking"}]
shepherd.once()
check("only the other person's comment is sent", len(sent) == 2 and "[ic25] lucas" in sent[1]
      and not any(w in sent[1] for w in ("coverage", "other account", "my reply", "author's reply")))

# a revived quest gets its work once, in a file, and no second message
windows[:] = []
status("done")
GH["issue"].append({"id": 26, "user": user("lucas"), "created_at": OLD, "body": "please add a test"})
shepherd.once()
note = open(os.path.join(QD, "status")).read()
work = os.path.join(QD, "pr-watch.md")
check("a closed quest is revived", revived == [SLUG] and note.startswith("working\t"))
check("its work is in pr-watch.md", os.path.isfile(work) and "please add a test" in open(work).read())
check("the status note says where to read it", "pr-watch.md" in note)
windows[:] = [SLUG]
status("working")
shepherd.once()
status("done")
shepherd.once()
check("nothing is sent a second time after the revive", len(sent) == 2 and len(revived) == 1)
check("no pending message is kept", "pending" not in state_rec())
restart()
shepherd.once()
check("and a restart after the revive does not revive again", len(sent) == 2 and len(revived) == 1)

# a merged PR drops its record
GH["pr"]["merged"], GH["pr"]["state"] = True, "closed"
shepherd.once()
check("a merged PR is forgotten", URL not in json.load(open(shepherd.STATE))["prs"])

shutil.rmtree(HOME, ignore_errors=True)
sys.exit(1 if failed else 0)

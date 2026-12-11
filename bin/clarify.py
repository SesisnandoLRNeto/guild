#!/usr/bin/env python3
"""Questions about code, from your editor, and file links from the chat.

  clarify.py ask              read {"file","start","end","lines","question","to"} as JSON on stdin
                              (sent by :GuildAsk in nvim): save the lines in ~/.guild/asks/ and type
                              the question into the quest or quartermaster tab
  clarify.py open-at LINE X CWD WINDOW CLIENT
                              a double-click at column X of LINE: if the word there is a file path
                              (path, path:12, path:12:3), open it in the guild find popup at that line.
                              Exit 1, silently, when it is not a file.
"""
import datetime
import json
import os
import re
import shlex
import subprocess
import sys

GUILD_HOME = os.environ.get("GUILD_HOME", os.path.expanduser("~/.guild"))
QUESTS = os.path.join(GUILD_HOME, "quests")
BIN = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, BIN)


def git(cwd, *args):
    try:
        r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def quest_worktree(name):
    try:
        return json.load(open(os.path.join(QUESTS, name, "meta.json"))).get("worktree", "")
    except (OSError, ValueError):
        return ""


def target(to):
    """The quest or quartermaster tab to ask: the one given if it is open, else the first qm."""
    import console
    open_tabs = console.windows()
    if to and to in open_tabs and (to == "qm" or to.startswith("qm-") or os.path.isdir(os.path.join(QUESTS, to))):
        return to
    return "qm" if "qm" in open_tabs else ""


def ask(data):
    path = os.path.realpath(str(data.get("file", "")))
    question = " ".join(str(data.get("question", "")).split())
    lines = [str(l) for l in data.get("lines") or []]
    start, end = int(data.get("start", 1)), int(data.get("end", 1))
    if not os.path.isfile(path) or not question:
        raise ValueError("need a saved file and a question")
    tab = target(str(data.get("to", "")))
    if not tab:
        raise ValueError("no quartermaster tab is open (guild up)")
    folder = os.path.dirname(path)
    root = git(folder, "rev-parse", "--show-toplevel")
    rel = os.path.relpath(path, root) if root else path
    branch, commit = git(folder, "branch", "--show-current"), git(folder, "rev-parse", "--short", "HEAD")
    os.makedirs(os.path.join(GUILD_HOME, "asks"), exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    note = os.path.join(GUILD_HOME, "asks", "%s-%s.md" % (stamp, re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(path))))
    width = len(str(end))
    body = "\n".join("%*d  %s" % (width, start + i, l) for i, l in enumerate(lines))
    where = "%s (repo %s, branch %s, commit %s)" % (rel, os.path.basename(root), branch or "?", commit or "?") if root else path
    with open(note, "w") as f:
        f.write("# Question from the guildmaster\n\n%s\n\n" % question)
        f.write("File: `%s`\nWhere: %s\nLines: %d-%d\n" % (path, where, start, end))
        if data.get("unsaved"):
            f.write("\nNote: the editor had unsaved changes; the lines below are what was on screen.\n")
        f.write("\n```%s\n%s\n```\n" % (data.get("filetype") or "", body))
    import console
    msg = "Question from the guildmaster about %s lines %d-%d: %s (the lines and where they are: %s)" % (
        rel, start, end, question, note)
    console.send(tab, msg)
    return "asked %s about %s:%d-%d" % (tab, rel, start, end)


# ── file links in the chat ────────────────────────────────────────────────────
TOKEN = re.compile(r"[A-Za-z0-9_./~@+\-:#]")


def token_at(line, x):
    """The path-like word around column x, without the brackets or quotes around it."""
    if not line or x < 0 or x >= len(line) or not TOKEN.match(line[x]):
        return ""
    a = b = x
    while a > 0 and TOKEN.match(line[a - 1]):
        a -= 1
    while b + 1 < len(line) and TOKEN.match(line[b + 1]):
        b += 1
    return line[a:b + 1].strip(".,:;")


def split_line(word):
    """path:12, path:12:3, path#L12 -> (path, 12). A path alone -> (path, 0)."""
    m = re.match(r"^(.+?)(?::(\d+)(?::\d+)?|#L(\d+)(?:-L?\d+)?)$", word)
    if m:
        return m.group(1), int(m.group(2) or m.group(3))
    return word, 0


def bases(cwd, window):
    out = [cwd]
    wt = quest_worktree(window)
    if wt:
        out.append(wt)
    root = git(cwd, "rev-parse", "--show-toplevel")
    if root:
        out.append(root)
    try:
        for name in sorted(os.listdir(QUESTS)):          # files the qm mentions often live in a quest
            wt = quest_worktree(name)
            if wt:
                out.append(wt)
    except OSError:
        pass
    ws = os.path.expanduser(os.environ.get("GUILD_EDIT_ROOT", "~/Workspace"))
    try:
        out += [os.path.join(ws, d) for d in sorted(os.listdir(ws)) if os.path.isdir(os.path.join(ws, d, ".git"))]
    except OSError:
        pass
    seen, uniq = set(), []
    for b in out:
        if b and b not in seen and os.path.isdir(b):
            seen.add(b)
            uniq.append(b)
    return uniq


def resolve(word, cwd, window):
    path, line = split_line(word)
    if "/" not in path and "." not in path:
        return "", 0                                     # a plain word, not a file
    path = os.path.expanduser(path)
    if path.startswith("a/") or path.startswith("b/"):   # a diff header
        path = path[2:]
    cands = [path] if os.path.isabs(path) else [os.path.join(b, path) for b in bases(cwd, window)]
    for c in cands:
        if os.path.isfile(c):
            return os.path.realpath(c), line
    return "", 0


def open_at(line, x, cwd, window, client):
    path, n = resolve(token_at(line, int(x)), cwd, window)
    if not path:
        return 1
    spec = "%s:%d" % (path, n) if n else path
    root = git(os.path.dirname(path), "rev-parse", "--show-toplevel") or os.path.dirname(path)
    cmd = "guild find --open %s --tab %s" % (shlex.quote(spec), shlex.quote(window))
    title = " %s · <space>aq on lines asks the qm · :q closes " % os.path.relpath(path, root)
    subprocess.run(["tmux", "display-popup", "-c", client, "-E", "-w", "95%", "-h", "95%", "-d", root, "-T", title, cmd])
    return 0


def main(argv):
    if argv[:1] == ["ask"]:
        try:
            print(ask(json.load(sys.stdin)))
            return 0
        except (ValueError, OSError) as e:
            print(e, file=sys.stderr)
            return 1
    if argv[:1] == ["open-at"] and len(argv) == 6:
        return open_at(*argv[1:])
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

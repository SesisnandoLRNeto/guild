#!/usr/bin/env python3
"""War table autostart: the launchd agent, and an older daemon on the port being replaced.
Own GUILD_HOME, own HOME and own port; launchctl is a recording stub, so nothing touches this Mac's agents.
Prints "ok <name>" or "FAIL <name>"; exits 1 on a failure."""
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
TMP = tempfile.mkdtemp(prefix="guild-autostart-")
HOME = os.path.join(TMP, "home")
GH = os.path.join(HOME, ".guild")
os.makedirs(GH)
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
os.environ.update({"HOME": HOME, "GUILD_HOME": GH, "GUILD_BOARD_PORT": str(PORT), "GUILD_NO_PR_SYNC": "1",
                   "GUILD_BOARD_NO_OPEN": "1", "GUILD_QM_HEAL": "0"})
sys.path.insert(0, os.path.join(REPO, "bin"))
import wartable  # noqa: E402

failed, spawned = [], []


def check(name, cond):
    print(("ok " if cond else "FAIL ") + name)
    if not cond:
        failed.append(name)


def alive(pid):
    try:
        if os.waitpid(pid, os.WNOHANG)[0] == pid:      # one of ours that has ended: reaped, not alive
            return False
    except ChildProcessError:
        pass                                           # not our child (the daemon ensure_server started)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def version(port):
    try:
        return json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/version", timeout=2))
    except Exception:
        return None


def wait_for(cond, secs=8):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


# a stand-in for a daemon of another guild version: it answers like a war table of its time
FAKE = os.path.join(TMP, "fake")
os.makedirs(FAKE)
open(os.path.join(FAKE, "wartable.py"), "w").write('''
import http.server, json, os, sys
port, mode, repo, home = int(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5]
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if mode != "old" and self.path == "/version":
            body = json.dumps({"stamp": 1 if mode == "stale" else 2, "repo": repo, "home": home, "pid": os.getpid()}).encode()
            self.send_response(200)
        else:
            body = b"Not found"
            self.send_response(404)
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):
        pass
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
''')
open(os.path.join(FAKE, "other.py"), "w").write('''
import http.server, sys
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), http.server.SimpleHTTPRequestHandler).serve_forever()
''')


def start_fake(mode, repo=REPO, home=GH):
    p = subprocess.Popen([sys.executable, os.path.join(FAKE, "wartable.py"), "daemon", str(PORT), mode, repo, home],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    spawned.append(p)
    assert wait_for(lambda: socket.socket().connect_ex(("127.0.0.1", PORT)) == 0), "fake daemon did not start"
    open(wartable.PORT_FILE, "w").write(str(PORT))
    return p


def current_daemon():
    v = version(PORT)
    if v:
        spawned.append(type("P", (), {"pid": v["pid"], "kill": lambda s: os.kill(v["pid"], signal.SIGKILL)})())
    return v


try:
    # the launchd user agent
    calls = []

    def fake_run(cmd, *a, **k):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    plist = os.path.join(HOME, "Library", "LaunchAgents", "com.guild.wartable.plist")
    wartable.agent("install", run=fake_run)
    text = open(plist).read() if os.path.isfile(plist) else ""
    check("install writes the user agent", os.path.isfile(plist))
    check("it runs the war table daemon of this repo", os.path.join(REPO, "bin", "wartable.py") in text and "<string>daemon</string>" in text)
    check("it starts at login and keeps GUILD_HOME", "<key>RunAtLoad</key><true/>" in text and GH in text)
    check("it is not kept alive after a clean exit", "<key>SuccessfulExit</key><false/>" in text)
    check("launchctl is asked to load it", any(c[:2] == ["launchctl", "bootstrap"] and c[-1] == plist for c in calls))
    wartable.agent("uninstall", run=fake_run)
    check("uninstall removes the agent and unloads it", not os.path.exists(plist) and any(c[:2] == ["launchctl", "bootout"] for c in calls))

    # an old daemon (no /version) holds the port: a start replaces it
    old = start_fake("old")
    check("an old daemon holds the port", version(PORT) is None and alive(old.pid))
    port = wartable.ensure_server()
    check("ensure_server replaces it", port == PORT and wait_for(lambda: not alive(old.pid)))
    v = current_daemon()
    check("the new daemon answers /version", bool(v) and v["repo"] == REPO and v["home"] == GH and v["stamp"] == wartable.code_stamp())

    # a current daemon is left alone, and a second start gives up quietly
    pid = v["pid"]
    check("a current daemon is reused", wartable.ensure_server() == PORT and version(PORT)["pid"] == pid)
    second = subprocess.run([sys.executable, os.path.join(REPO, "bin", "wartable.py"), "daemon"], timeout=20,
                            capture_output=True, text=True)
    check("a second daemon exits at once and leaves the first", second.returncode == 0 and alive(pid) and version(PORT)["pid"] == pid)
    os.kill(pid, signal.SIGKILL)
    wait_for(lambda: not alive(pid))

    # a daemon from the same repo with older code is replaced; one from another repo or home is not
    stale = start_fake("stale")
    check("ensure_server replaces a daemon with older code", wartable.ensure_server() == PORT and wait_for(lambda: not alive(stale.pid)))
    v = current_daemon()
    os.kill(v["pid"], signal.SIGKILL)
    wait_for(lambda: not alive(v["pid"]))
    elsewhere = start_fake("current", repo=os.path.join(TMP, "other-checkout"))
    check("a daemon of another checkout is left alone", wartable.ensure_server() == PORT and alive(elsewhere.pid))
    elsewhere.kill()
    elsewhere.wait()
    wait_for(lambda: socket.socket().connect_ex(("127.0.0.1", PORT)) != 0)

    # something that is not a war table is never stopped
    foreign = subprocess.Popen([sys.executable, os.path.join(FAKE, "other.py"), str(PORT)], cwd=TMP,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    spawned.append(foreign)
    wait_for(lambda: socket.socket().connect_ex(("127.0.0.1", PORT)) == 0)
    open(wartable.PORT_FILE, "w").write(str(PORT))
    wartable.ensure_server()
    check("a process that is not a war table is not stopped", alive(foreign.pid))
finally:
    for p in spawned:
        try:
            p.kill()
        except Exception:
            pass
    subprocess.run(["rm", "-rf", TMP])
sys.exit(1 if failed else 0)

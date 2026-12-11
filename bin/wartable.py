#!/usr/bin/env python3
"""War table: a local board where the guildmaster decides, and the quest resumes.

An adventurer writes an HTML page (analysis, variants, before/after, whatever reads best)
plus an optional decisions.json. This server wraps that page with a side panel for choices,
a message and images. The reply is written to decision.json in the board folder, which the
waiting adventurer reads with `guild board wait`.

Everything is local: 127.0.0.1 only, no network calls, no accounts.
"""
import base64
import html as _html
import datetime
import glob
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import sys
import threading
import time
import urllib.parse

GUILD_HOME = os.environ.get("GUILD_HOME", os.path.expanduser("~/.guild"))
QUESTS = os.path.join(GUILD_HOME, "quests")
EVENTS = os.path.join(GUILD_HOME, "events.log")
PORT_FILE = os.path.join(GUILD_HOME, ".wartable-port")
WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "web")
SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def code_stamp():
    """The newest change in this guild's code: a daemon started before an update reports an older one."""
    newest = 0
    for pattern in (os.path.join(REPO, "bin", "*.py"), os.path.join(REPO, "bin", "guild"), os.path.join(WEB, "*")):
        for f in glob.glob(pattern):
            try:
                newest = max(newest, int(os.stat(f).st_mtime))
            except OSError:
                pass
    return newest


STAMP = code_stamp()      # what this process loaded; a daemon keeps reporting it


def now():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


CLOSED = "quest {} is closed: its boards are read-only"


def quest_dir(quest, archived=False):
    """The quest's folder. For reads (archived=True) a closed quest resolves to its newest archive."""
    if not SAFE.match(quest):
        raise ValueError("bad name")
    live = os.path.join(QUESTS, quest)
    if os.path.isdir(live) or not archived:
        return live
    found = sorted(glob.glob(os.path.join(QUESTS, "_archive", quest + "-" + "[0-9]" * 14)))
    return found[-1] if found else live


def board_dir(quest, board, archived=False):
    if not SAFE.match(board):
        raise ValueError("bad name")
    return os.path.join(quest_dir(quest, archived), "boards", board)


def live_quest(quest):
    """Writes never go into an archive: a closed quest's boards are read-only."""
    if not os.path.isdir(os.path.join(QUESTS, quest)):
        raise ValueError(CLOSED.format(quest))


def record(quest, state, note):
    """Set the quest state and append an event, the same way the guild CLI does."""
    qdir = os.path.join(QUESTS, quest)
    if os.path.isdir(qdir):
        with open(os.path.join(qdir, "status"), "w") as f:
            f.write(f"{state}\t{note}\t{now()}\n")
    with open(EVENTS, "a") as f:
        f.write(f"{now()}\t{quest}\t{state}\t{note}\n")
    try:
        sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
        import notify
        threading.Thread(target=notify.on_event, args=(quest, state, note), daemon=True).start()
    except Exception:
        pass


def list_boards():
    out = []
    if not os.path.isdir(QUESTS):
        return out
    for quest in sorted(os.listdir(QUESTS)):
        bdir = os.path.join(QUESTS, quest, "boards")
        if not os.path.isdir(bdir):
            continue
        for board in sorted(os.listdir(bdir)):
            meta_path = os.path.join(bdir, board, "board.json")
            if not os.path.exists(meta_path):
                continue
            meta = json.load(open(meta_path))
            meta["answered"] = os.path.exists(os.path.join(bdir, board, "decision.json"))
            out.append(meta)
    out.sort(key=lambda m: (m["answered"], m.get("created", "")), reverse=False)
    return out


# Added to every board page: the parchment theme, after the page's own styles so it wins,
# and a light color scheme for Mermaid, so diagrams read on parchment.
THEME = (b'<meta name="color-scheme" content="light"><meta name="darkreader-lock">'   # dark-mode extensions leave the parchment alone
         b'<link rel="stylesheet" href="/icons.css"><link rel="stylesheet" href="/theme.css"><link rel="stylesheet" href="/realm.css">'
         b'<script>document.documentElement.classList.add("realm","rm-dark")</script>'
         b'<script src="/lightbox.js" defer></script>'   # click a picture to zoom it or go full screen
         b'<script>addEventListener("pageshow",function(e){if(e.persisted)location.reload()});</script>'   # Back shows fresh state
         b'<script>(function(){var m=window.matchMedia;window.matchMedia=function(q){'
         b'return /prefers-color-scheme:\\s*dark/.test(q)?{matches:false,media:q,addEventListener:function(){},'
         b'removeEventListener:function(){},addListener:function(){},removeListener:function(){}}:m.call(window,q);};})();</script>')


# ── "At a glance": a plain header the war table puts on top of every quest page ──
# A report is written for whoever reads the code; this strip is for anyone: where the work
# stands, in words and as a path of steps, and the few numbers that matter.

GLANCE_CSS = """<link rel="stylesheet" href="/icons.css"><link rel="stylesheet" href="/realm.css"><style>
.gg{font:14px/1.5 inherit;margin:0 0 28px;padding:18px 22px 16px;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:10px 26px;align-items:start;
  background:radial-gradient(ellipse 55% 90% at 85% 50%,rgba(255,122,26,.16),transparent 70%),linear-gradient(180deg,#241a2a,#15111a);color:#e9dcc0}
.gg-top{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:baseline;margin:0 0 10px}
.gg-top b{font-size:11px;letter-spacing:.22em;text-transform:uppercase;color:#d9a441}
.gg-say{font-size:19px;font-weight:700;font-variant:small-caps;letter-spacing:.03em;color:#f3cf6c}
.gg-say.bad{color:#f0a08f}.gg-say.turn{color:#f3cf6c}.gg-say.ok{color:#a9d88a}
.gg-say .gi-icon{width:18px;height:18px;margin-right:7px;vertical-align:-3px}
.gg-head{font-size:12px;color:#a8987a;display:flex;flex-wrap:wrap;gap:4px 10px;align-items:center;margin:0 0 12px}
.gg-seal{display:inline-flex;align-items:center;gap:7px;color:#e9dcc0;font-weight:600}
.gg-seal .gi-icon{width:16px;height:16px;color:#d9a441}.gg-seal small{font-weight:400;color:#a8987a}
.gg-say .race{margin-right:8px;vertical-align:-10px}
.gg-path{display:flex;list-style:none;margin:0 0 14px;padding:0}
.gg-path li{flex:1;position:relative;text-align:center;font-size:12px;color:#a8987a;padding-top:26px;min-width:0}
.gg-path li::before{content:"";position:absolute;top:4px;left:50%;width:16px;height:16px;margin-left:-8px;border-radius:50%;
  border:2px solid #4a3f52;background:#15111a;z-index:1}
.gg-path li::after{content:"";position:absolute;top:11px;left:-50%;width:100%;height:2px;background:#4a3f52}
.gg-path li:first-child::after{display:none}
.gg-path li.done{color:#e9dcc0}.gg-path li.done::before{background:#7fbf5a;border-color:#7fbf5a}
.gg-path li.done::after,.gg-path li.now::after{background:#7fbf5a}
.gg-path li.now{color:#f3cf6c;font-weight:700}.gg-path li.now::before{border-color:#d9a441;background:#2a2230;box-shadow:0 0 0 4px rgba(217,164,65,.3)}
.gg-path li.stuck::before{border-color:#e0573f;background:#3a1a1a}
.gg-path li.skip{opacity:.6;font-style:italic}
.gg-path li.skip::before{border-style:dashed;border-color:#8a6a1e;background:#15111a}
.gg-path li .gg-place{display:block}.gg-path li small{display:block;font-size:10px;opacity:.7;letter-spacing:.04em}
.gg-tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(118px,1fr));gap:8px}
.gg-tile{background:linear-gradient(180deg,#241d2b,#17121c);border:1px solid #4a3f52;border-radius:4px;padding:7px 10px;box-shadow:inset 0 0 0 1px #000}
.gg-tile span{display:block;font-size:10.5px;letter-spacing:.08em;text-transform:uppercase;color:#a8987a}
.gg-tile b{font-size:17px;color:#f3cf6c}.gg-go{text-decoration:none;color:inherit;border-color:#8a6a1e}
.gg-go:hover{background:linear-gradient(180deg,#2e2436,#1b151f)}.gg-tile i{display:block;font-size:11.5px;color:#a8987a;font-style:normal}
.gg>div:first-child{grid-column:1;grid-row:1;min-width:0}.gg-party{grid-column:2;grid-row:1;align-self:center}
.gg-party figure{width:104px}
.gw{grid-column:1/-1;margin-top:6px;border-top:1px dashed #4a3f52;padding-top:10px}
.gw-head{font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:#a8987a;margin-bottom:6px}
.gw-head i{text-transform:none;letter-spacing:0;font-style:italic}
.gw-row{display:grid;grid-template-columns:90px 1fr;gap:10px;font-size:14px;padding:2px 0}
.gw-row b{font-variant:small-caps;color:#d9a441}
@media (max-width:760px){.gg{grid-template-columns:1fr}.gg-party{grid-column:1;grid-row:auto}.gg-path li{font-size:10.5px}}
</style>"""


def race_html(key, cls=""):
    """A race portrait from races.svg in its ring, or "" for no race."""
    if not key:
        return ""
    return (f'<span class="race {cls}" title="{_html.escape(key)}"><svg aria-hidden="true"><use href="/races.svg#{_html.escape(key)}"/></svg></span>')


def figure_html(race, name, sub, tip):
    """A hero-banner figure, the same shape realm.js draws (the portrait, a name, a line, the hover)."""
    r = __import__("lore").race(race) or {}
    horde = " horde" if r.get("side") == "horde" else ""
    return (f'<figure data-tip="{_html.escape(tip)}" data-race="{race}" tabindex="0"><span class="race big{horde}"><svg aria-hidden="true"><use href="/races.svg#{race}"/></svg></span>'
            f'<figcaption>{_html.escape(name)}<small>{_html.escape(sub)}</small></figcaption></figure>')


def glance(quest):
    """The header's HTML for one quest, or "" when there is nothing to say."""
    qdir = os.path.join(QUESTS, quest)
    if not os.path.exists(os.path.join(qdir, "meta.json")):
        return ""
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import ledger
    import prs as prmod
    try:
        q = ledger.load(qdir)
    except (OSError, ValueError):
        return ""
    meta, state, note = q["meta"], q["state"], q["note"]
    pr = prmod.by_slug().get(quest) or {}
    if pr.get("error"):
        pr = {}
    grade = load_json_safe(os.path.join(qdir, "grade.json"))
    edd = q.get("edd") or {}
    planned = os.path.exists(os.path.join(qdir, "plan.md"))
    built = bool(edd.get("runs")) or state in ("done", "trial-pass", "trial-skip") or bool(pr)
    trial_ok = q.get("trial") in ("pass", "skip")
    # A step that was never run is not a step that passed. `None` means skipped, and `why` says what
    # was skipped and on whose word, so a green line always means the step really happened.
    plan_why = meta.get("no_plan") or ("" if meta.get("phase") or planned else "started without a plan phase")
    dagger = meta.get("dagger") or ""
    checks_why = "" if edd.get("checks") else f"epic dagger: {dagger}" if dagger else "no check: lines in the contract, so nothing was run"
    trial_why = ("the trial was skipped" if q.get("trial") == "skip"
                 else f"epic dagger: {dagger}" if dagger and not q.get("trial") else "")
    steps = [("Asked", True, ""),
             ("Plan", None if plan_why else planned, plan_why),
             ("Build", built, ""),
             ("Checks", None if (checks_why and built) else (bool(edd.get("last_green")) and built), checks_why),
             ("Trial", None if trial_why else trial_ok, trial_why),
             ("PR open", bool(pr), ""),
             ("Merged", pr.get("state") == "merged", "")]
    now = next((i for i, (_, ok, _) in enumerate(steps) if ok is False), None)
    stuck = state in ("blocked", "failed", "stopped", "checks-red")
    items = []
    import lore
    for i, (name, ok, why) in enumerate(steps):
        cls = "skip" if ok is None else "done" if ok and (now is None or i < now) else ""
        if i == now:
            cls = "now stuck" if stuck else "now"
        tip = f' title="skipped: {_html.escape(why)}"' if ok is None and why else ""
        place = lore.STEP.get(name, (name, ""))[0]
        items.append(f'<li class="{cls}"{tip}><span class="gg-place">{_html.escape(place)}</span>'
                     f'<small>{_html.escape(name.lower())}</small></li>')

    ticket = meta.get("ticket", "")
    if pr.get("state") == "merged":
        say, tone, icon = "Loot in the treasury: this work is in the main branch.", "ok", "chest"
    elif stuck:
        L = lore.lore(state)
        say, tone, icon = f"{L['line']} ({L['plain']})" + (f": {note}" if note else "."), "bad", L["icon"]
    elif state == "needs-decision":
        say, tone, icon = "The oracle awaits your word on the war table.", "turn", "crystal"
    elif state in ("done", "trial-pass", "trial-skip") and pr.get("state") in ("open", "draft"):
        say, tone, icon = f"At the castle gate: PR #{pr.get('number')} waits for review" + (" (changes requested)." if pr.get("review") == "changes requested" else "."), "turn", "gate"
    elif state in ("done", "trial-pass", "trial-skip"):
        say, tone, icon = "Back with the loot." + ("" if grade else " Grade it on the right."), "ok", "chest"
    elif state == "held":
        say, tone, icon = "Camped until the day you set.", "", "tent"
    else:
        say, tone, icon = "On the road: an agent is working on it now.", "", "map"

    say_icon = f'<i class="gi-icon gi-{icon}" aria-hidden="true"></i>'
    tiles = []
    cost = q.get("cost") or 0
    est = " (estimated)" if q.get("unknown") else ""
    tiles.append(("Cost", ledger.money(cost), f"API price{est}"))
    dur = ledger.duration(q)
    if dur:
        tiles.append(("Time open", dur, f"first to last reply, {q.get('messages', 0)} replies"))
    if edd.get("checks"):
        counts = f"{edd['checks']} automatic, {edd.get('manual', 0)} by review"
        if edd.get("last_green"):
            tiles.append(("Checks", "passing", counts))
        elif edd.get("runs"):
            tiles.append(("Checks", "Goblins in the tests", f"failing: {counts}"))
        else:
            tiles.append(("Checks", "not run", counts))
    if q.get("trial"):
        tiles.append(("Trial", {"pass": "passed", "skip": "skipped"}.get(q["trial"], q["trial"]),
                      "the elves read the diff before the gate"))
    if pr:
        tiles.append(("Pull request", f"#{pr.get('number')} {pr.get('state')}",
                      ", ".join(x for x in [pr.get("review", ""), ("NO CI RUN" if pr.get("checks") == "none" else f"checks {pr['checks']}") if pr.get("checks") else ""] if x)))
    v = scenarios_mod().summary(quest)
    # The gauntlet is the last step before the treasury: until the checks pass and the adventurer
    # reports done, the checklist is not a thing to open, only a thing that waits.
    if v.get("waived"):
        tiles.append(("Validation", "not needed", v["waived"][:90]))
    elif v["exists"] and steps[3][1] is False:
        tiles.append(("Validation", "not yet", "the gauntlet opens once the checks pass"))
    elif v["exists"] and state not in ("done", "failed") and not v["certified"]:
        tiles.append(("Validation", "not yet", "the gauntlet opens when the adventurer reports done"))
    elif v["exists"]:
        word = ("certified" if v["certified"] else "out of date, run again" if v["stale"]
                else f"{v['fail']} failed" if v["fail"] else f"{v['open']} to run")
        tiles.append(("Validation", f"{v['pass']}/{v['total']} passed", word + ": open the checklist",
                      f"/q/{quest}/validate"))
    try:                                   # the map room: every file the quest touched, readable with its diff
        import files as fmod
        fl = fmod.listing(quest)
        if not fl.get("error"):
            n = len(fl["changed"])
            tiles.append(("Files", f"{n} changed", "find any file, read what changed" if n else "nothing changed yet; find any file",
                          f"/q/{quest}/files"))
    except Exception:
        pass
    tiles.append(("Your grade", f"{grade['grade']}/5" if grade and grade.get("grade") else "not yet",
                  (grade or {}).get("verdict", "") or "on the right side"))
    model = meta.get("model") or ""
    k = lore.klass(model, meta.get("tier", ""))
    seal = (f'<span class="gg-seal">{race_html(k.get("race"), "small")}<i class="gi-icon gi-{k["icon"]}" aria-hidden="true"></i>{_html.escape(k["name"])}'
            + (f'<small>({_html.escape(model)})</small>' if model else "") + "</span>") if k else _html.escape(model)
    if stuck:
        say_race = race_html(lore.STATE_RACE.get(state, ""), "small horde")
        if say_race:
            say_icon = say_race + f'<i class="gi-icon gi-{icon}" aria-hidden="true"></i>'
    
    head = " · ".join(x for x in [_html.escape(ticket), seal, _html.escape(os.path.basename(meta.get("repo", "")))] if x)
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import why
    card = why.glance_html(quest)
    figures = []
    if k and k.get("race"):
        r = lore.race(k["race"]) or {}
        figures.append(figure_html(k["race"], k["name"], f'on {model}' if model else "the adventurer",
                                   f'{r.get("name", "")}: {r.get("blurb", "")}. {k["blurb"]}. This is the adventurer that did the work.'))
    if stuck and lore.STATE_RACE.get(state):
        r = lore.race(lore.STATE_RACE[state]) or {}
        L = lore.lore(state)
        figures.append(figure_html(lore.STATE_RACE[state], r.get("name", ""), L["plain"] if L else state,
                                   f'{r.get("blurb", "")}. ' + (f'{L["line"]} ({L["plain"]}). {L["quip"]}' if L else "") + (f" {note}" if note else "")))
    elif tone == "turn" or state in ("done", "trial-pass", "trial-skip"):
        figures.append(figure_html("human", "Guildmaster", "your word", "You. Grade it on the right, or send it back to the forge with a note."))
    party = f'<div class="gg-party rm-party" aria-label="Who is in this tale">{"".join(figures)}</div>' if figures else ""
    return (GLANCE_CSS + '<section class="gg rm-frame" aria-label="At a glance">'
            f'<div><div class="gg-top"><b>At a glance</b><span class="gg-say {tone}">{say_icon}{_html.escape(say)}</span></div>'
            f'<div class="gg-head">{head}</div>'
            f'<ol class="gg-path">{"".join(items)}</ol><div class="gg-tiles">'
            + "".join((f'<a class="gg-tile gg-go" href="{t[3]}" target="_top">' if len(t) > 3 else '<div class="gg-tile">')
                      + f'<span>{_html.escape(t[0])}</span><b>{_html.escape(str(t[1]))}</b><i>{_html.escape(t[2])}</i>'
                      + ("</a>" if len(t) > 3 else "</div>") for t in tiles)
            + "</div></div>" + party + card + "</section>")


def load_json_safe(path):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return None


def with_glance(body, quest, board=None):
    """Put the header right after <body>. A page can opt out with <meta name="guild-glance" content="off">.
    A wrap-up also gets where the quest stands: Needs you (every unanswered question), Underway, Next, Landed."""
    low = body.lower()
    if b'name="guild-glance" content="off"' in low:
        return body
    try:
        strip = glance(quest).encode()
        if board and (load_json_safe(os.path.join(board_dir(quest, board), "board.json")) or {}).get("wrapup"):
            sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
            import impactmap                        # what shipped, by business area, against the plan
            strip += impactmap.render(impactmap.load(quest), impactmap.planned(quest), "done").encode()
            import followups                        # review fixes, conflicts, CI: no wrap-up of their own
            strip += followups.render(quest).encode()
            strip += standing_html(quest).encode()
    except Exception:
        return body
    if not strip:
        return body
    i = low.find(b"<body")
    if i < 0:
        return strip + body
    j = low.find(b">", i) + 1
    return body[:j] + strip + body[j:]


def themed(html):
    low = html.lower()
    i = low.find(b"</head>")
    if i < 0:
        i = low.find(b"<body")
    return html[:i] + THEME + html[i:] if i >= 0 else THEME + html


# EDD on the result: every wrap-up asks the guildmaster for a grade and a verdict. The grades
# feed `guild retro`, which compares them by model, tier and harness.
GRADE_QUESTIONS = [
    {"id": "grade", "title": "Grade this work",
     "detail": "The result as delivered. Your grades teach the quartermaster which models to trust with what.",
     "type": "single", "options": [
         {"id": "5", "label": "5 · Legendary", "why": "excellent: merge as is, nothing to add"},
         {"id": "4", "label": "4 · Heroic", "why": "good: small notes, no rework"},
         {"id": "3", "label": "3 · Squire's work", "why": "fair: it works, but needs another pass"},
         {"id": "2", "label": "2 · Needs training", "why": "poor: misses part of the intent"},
         {"id": "1", "label": "1 · Cursed", "why": "wrong: not what was asked"}]},
    {"id": "verdict", "title": "What next?", "type": "single", "options": [
        {"id": "merge", "label": "To the treasury (ready to merge)", "why": "you review and merge the PR"},
        {"id": "changes", "label": "Back to the forge (needs changes)", "why": "your notes go back to the adventurer, who carries on"},
        {"id": "split", "label": "A new quest (split a follow-up)", "why": "this ships; the rest becomes a new quest"}]},
]


def waive_questions(quest):
    """The third path, shown only while the checklist is open: merge anyway, with a reason."""
    if not checklist_open(quest):
        return []
    return [{"id": "waive", "title": "Merge without the checklist", "type": "multi", "required": False,
             "options": [{"id": "waive", "label": "Merge without the checklist",
                          "why": "ticking it is enough: it picks \"ready to merge\" and skips the checklist; any reason is kept with the grade"}]},
            {"id": "waiver", "title": "Why can the checklist be skipped? (optional)", "type": "text", "required": False,
             "placeholder": "Optional: one line, kept with the grade"}]


def grade_wrapup(quest, board, meta, decision):
    """Keep the grade beside the quest (it moves to the archive with it), log it, and when
    you ask for changes, hand your notes back to the adventurer."""
    ans = decision.get("answers", {})
    grade, verdict, msg = str(ans.get("grade", "")), ans.get("verdict", ""), decision.get("message", "")
    qdir = os.path.join(QUESTS, quest)
    waived = decision.get("waived", "")
    if os.path.isdir(qdir):
        g = {"grade": int(grade) if grade.isdigit() else None, "verdict": verdict, "message": msg,
             "board": board, "title": meta.get("title", ""), "at": now()}
        if waived:
            g["waived"] = waived
        with open(os.path.join(qdir, "grade.json"), "w") as f:
            json.dump(g, f, indent=2)
    note = (f"{grade or '?'}/5" + (f", {verdict}" if verdict else "") + (f": {msg[:80]}" if msg else "")
            + (f" [checklist {waived}]" if waived else ""))
    with open(EVENTS, "a") as f:
        f.write(f"{now()}\t{quest}\tgraded\t{note}\n")
    if verdict in ("merge", "split"):
        threading.Thread(target=lambda: (time.sleep(3), sweep()), daemon=True).start()
    if verdict == "changes":
        send_back(quest, (f"The guildmaster reviewed your wrap-up ({meta.get('title', board)}): grade {grade}/5, "
                          f"changes needed. {msg or 'See the board for notes.'} Make the changes, run the trial again, "
                          f"post a new wrap-up, then report done."), f"changes asked on the wrap-up ({grade}/5)")


def send_back(quest, text, why):
    """Hand notes back to a quest's adventurer, bringing its session back first if its tab is closed."""
    guild = os.path.join(os.path.dirname(os.path.realpath(__file__)), "guild")
    record(quest, "working", why)
    revived = subprocess.run([guild, "revive", quest], capture_output=True, text=True).stdout
    if "revived" in revived:
        time.sleep(10)                      # let the session come up before typing into it
    subprocess.run([guild, "send", quest, text], capture_output=True)


def scenarios_mod():
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import scenarios
    return scenarios


def checklist_url(quest):
    """The full link to a quest's checklist, so the refusal can be clicked."""
    try:
        port = int(open(PORT_FILE).read().strip() or 0)
    except (OSError, ValueError):
        port = 0
    return f"http://127.0.0.1:{port}/q/{quest}/validate" if port else f"/q/{quest}/validate"


def checklist_open(quest):
    """True when the quest has a checklist that is not certified, so a merge is held back."""
    s = scenarios_mod().summary(quest)
    return bool(s["exists"] and not s["certified"])


def waived(answers):
    """True when the guildmaster ticked "Merge without the checklist"."""
    return "waive" in (answers.get("waive") or [])


def waive_reason(answers, message=""):
    """Why the checklist was skipped: the reason box, else the first line of the notes, else a plain default.
    "" when the guildmaster did not tick the box. The tick alone is enough to merge."""
    if not waived(answers):
        return ""
    first = (str(message or "").strip().splitlines() or [""])[0].strip()
    return str(answers.get("waiver", "")).strip() or first[:200] or "no reason given"


def merge_blocked(quest, answers):
    """Why a "ready to merge" verdict cannot be accepted yet, or "" when it can."""
    if answers.get("verdict") != "merge":
        return ""
    sc = scenarios_mod()
    s = sc.summary(quest)
    if not s["exists"] or s["certified"]:
        return ""
    if waived(answers):
        return ""
    link = checklist_url(quest)
    if s["stale"]:
        return (f"Not ready to merge yet: the validation certificate is for an older commit and the branch changed "
                f"since. Run the checklist again at {link} or tick \"Merge without the checklist\" and say why.")
    return (f"Not ready to merge yet: the validation checklist has {s['fail']} failed and {s['open']} not run "
            f"(of {s['total']}). Run it at {link}, tick \"Merge without the checklist\" and say why, or pick \"needs changes\".")


def waive_checklist(quest, answers, message=""):
    """Write scenarios.waived for a merge the guildmaster approved without the checklist. Returns the note."""
    reason = waive_reason(answers, message)
    if not reason or answers.get("verdict") != "merge" or not checklist_open(quest):
        return ""
    note = f"waived by the guildmaster {datetime.date.today().isoformat()}: {reason}"
    with open(os.path.join(QUESTS, quest, "scenarios.waived"), "w") as f:
        f.write(note + "\n")
    return note


def answer_board(quest, board, payload):
    """Write the guildmaster's answer; the waiting adventurer picks it up with `guild board wait`."""
    live_quest(quest)
    d = board_dir(quest, board)
    waived_note = ""
    if json.load(open(os.path.join(d, "board.json"))).get("wrapup"):
        ans = payload.setdefault("answers", {})
        if waived(ans) and not ans.get("verdict"):      # the tick means "merge it": no need to pick the verdict too
            ans["verdict"] = "merge"
        why = merge_blocked(quest, ans)
        if why:
            raise ValueError(why)
        waived_note = waive_checklist(quest, ans, payload.get("message", ""))
    decision = {
        "answers": payload.get("answers", {}),
        "message": payload.get("message", ""),
        "attachments": payload.get("attachments", []),
        "ended": bool(payload.get("ended")),
        "at": now(),
    }
    if waived_note:
        decision["waived"] = waived_note
    with open(os.path.join(d, "decision.json"), "w") as f:
        json.dump(decision, f, indent=2)
    meta = json.load(open(os.path.join(d, "board.json")))
    if meta.get("wrapup"):
        grade_wrapup(quest, board, meta, decision)
        return
    if meta.get("kind") == "sketch":          # a drawing from /sketch: one event wakes the quartermaster
        png = os.path.join(d, decision["attachments"][0])
        words = decision["message"]
        with open(EVENTS, "a") as f:
            f.write(f"{now()}\t{quest}\tsketch\tguildmaster sent {'an' if meta.get('sketch_kind') == 'architecture' else 'a'} {meta.get('sketch_kind')} sketch"
                    f"{': ' + words if words else ''} -> {png} (board /b/{quest}/{board}/)\n")
        return
    log_decision(quest, meta, decision, board_questions(d, meta))
    if meta.get("kind") == "why":             # the guildmaster's own words on why this quest exists
        sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
        import why
        card = why.save(quest, decision)
        with open(EVENTS, "a") as f:
            f.write(f"{now()}\t{quest}\twhy\t{card.get('rule', '')[:100]}\n")
        text = ("The guildmaster wrote the Why card for this quest (also in why.json):\n" + why.as_text(card)
                + "\nCheck it against the ticket, the spec and the code before you go on. Where something contradicts "
                  "it or is missing, raise up to three short challenges on the war table (guild ask), each quoting the "
                  "source. Your plan and your wrap-up answer this card.")
        guild = os.path.join(os.path.dirname(os.path.realpath(__file__)), "guild")
        threading.Thread(target=lambda: subprocess.run([guild, "send", quest, text], capture_output=True), daemon=True).start()
        return
    if meta.get("kind") == "lesson":         # accepted lessons reach lessons.md, rejected ones are kept apart
        sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
        import lessons
        status = lessons.decide(meta["lesson"], decision["answers"].get("lesson", "reject"), decision.get("message", ""))
        record(quest, "working", f"lesson {status}: {meta.get('title', board)}")
        return
    if meta.get("kind") == "lore-archive":   # the guildmaster's yes or no on archiving a pinned line
        sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
        import decay
        result = decay.decide(meta, decision)
        record(quest, "working", f"pinned line {result}: {meta.get('text', '').strip()[:80]}")
        return
    if meta.get("kind") == "budget":         # raise the cap, or stop the quest
        sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
        import budget
        what, cap = budget.apply(quest, decision["answers"].get("choice", "stop"))
        if what == "raised":
            record(quest, "working", f"budget raised to ${cap:g}")
            nudge(quest, f"The guildmaster raised your budget to ${cap:g}. Carry on.")
        else:
            record(quest, "failed", f"stopped at the ${cap:g} budget" + (f": {decision['message']}" if decision["message"] else ""))
            nudge(quest, "The guildmaster stopped this quest at its budget. Commit what is done, report "
                         "`guild status <slug> failed \"stopped at budget\"` if you have not, and end your turn.")
        return
    picked = ", ".join(f"{k}={v}" for k, v in decision["answers"].items()) or "message only"
    record_open(quest, "working", f"war table answered ({meta.get('title', board)}): {picked}")
    if meta.get("held_until") and quest_state(quest) not in FINISHED:   # it stopped waiting when you held it: wake it up
        nudge(quest, f"Your held decision '{meta.get('title', board)}' is answered. Read it with "
                     f"`guild board wait {board}` and carry on.")


def nudge(quest, text):
    guild = os.path.join(os.path.dirname(os.path.realpath(__file__)), "guild")
    subprocess.run([guild, "send", quest, text], capture_output=True)


def save_upload(d, name, data):
    """Write a picture the guildmaster sent into the board's uploads/. Returns its path inside the board."""
    name = os.path.basename(name or "attachment")
    if not SAFE.match(name):
        name = "attachment-%d" % int(time.time() * 1000)
    os.makedirs(os.path.join(d, "uploads"), exist_ok=True)
    rel = os.path.join("uploads", f"{int(time.time() * 1000)}-{name}")
    with open(os.path.join(d, rel), "wb") as f:
        f.write(data)
    return rel


# ── the sketch: a drawing from the tablet, for the quartermaster ──────────────
SKETCH_KINDS = ("task", "checklist", "architecture")
SKETCH_QUEST = "quartermaster"          # the quartermaster's own boards, like `guild ask` with no quest
SKETCH_MAX = 20 * 1024 * 1024
VOICE_MAX = 8 * 1024 * 1024   # about 8 minutes of browser audio
SKETCH_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>__TITLE__</title>
<style>body{margin:0;padding:24px;font:16px/1.5 Georgia,serif}img{max-width:100%;border:1px solid #8a6a1e;background:#f4ead5}</style>
</head><body><h1>__TITLE__</h1><p>__NOTE__</p><img src="__SRC__" alt="The guildmaster's sketch"></body></html>
"""


def ensure_pseudo_quest(slug, what):
    """The same small quest the guild CLI makes for boards that are not about a real quest."""
    qdir = os.path.join(QUESTS, slug)
    if os.path.isdir(qdir):
        return
    os.makedirs(qdir)
    with open(os.path.join(qdir, "meta.json"), "w") as f:
        json.dump({"slug": slug, "repo": what, "harness": "", "model": "", "pseudo": True}, f)
    with open(os.path.join(qdir, "status"), "w") as f:
        f.write(f"working\t{what}\t{now()}\n")


def save_sketch(payload):
    """A drawing becomes an answered board of the quartermaster: the PNG in uploads/, the kind and
    the note in decision.json, and one `sketch` event so `guild wait` wakes the quartermaster."""
    kind = str(payload.get("kind", "")).strip().lower()
    if kind not in SKETCH_KINDS:
        raise ValueError("pick what the sketch is: " + ", ".join(SKETCH_KINDS))
    note = " ".join(str(payload.get("note", "")).split())[:200]      # one line, whatever was typed
    try:
        png = base64.b64decode(str(payload.get("image", "")).split(",")[-1], validate=True)
    except ValueError:
        raise ValueError("the sketch is not a picture")
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("the sketch must be a PNG")
    ensure_pseudo_quest(SKETCH_QUEST, "the fleet")
    board, n = "sketch-" + time.strftime("%Y%m%d-%H%M%S"), 2
    base = board
    while os.path.exists(board_dir(SKETCH_QUEST, board)):
        board, n = f"{base}-{n}", n + 1
    d = board_dir(SKETCH_QUEST, board)
    os.makedirs(d)
    rel = save_upload(d, "sketch.png", png)
    title = f"Sketch: {kind}"
    with open(os.path.join(d, "content.html"), "w") as f:
        f.write(SKETCH_PAGE.replace("__TITLE__", title).replace("__NOTE__", _html.escape(note)).replace("__SRC__", rel))
    with open(os.path.join(d, "board.json"), "w") as f:
        json.dump({"id": board, "quest": SKETCH_QUEST, "title": title, "subtitle": note, "kind": "sketch",
                   "sketch_kind": kind, "wrapup": False, "created": now()}, f, indent=2)
    answer_board(SKETCH_QUEST, board, {"answers": {"kind": kind}, "message": note, "attachments": [rel]})
    return {"board": board, "image": os.path.join(d, rel)}


# ── the docket: every open decision on one page, one ruling per row ───────────
def quest_state(quest):
    try:
        return open(os.path.join(QUESTS, quest, "status")).read().split("\t")[0].strip()
    except OSError:
        return ""


FINISHED = ("done", "failed")


def record_open(quest, state, note):
    """record() for a question's answer, snooze or return. A finished quest stays finished: its
    leftover questions are settled before it closes, without reopening it. Only the event is logged."""
    if quest_state(quest) in FINISHED:
        with open(EVENTS, "a") as f:
            f.write(f"{now()}\t{quest}\tquestion\t{note}\n")
        return
    record(quest, state, note)


def board_questions(bdir, meta):
    qpath = os.path.join(bdir, "decisions.json")
    questions = json.load(open(qpath)).get("questions", []) if os.path.exists(qpath) else []
    return (GRADE_QUESTIONS + questions) if meta.get("wrapup") else questions


def drill_due():
    try:
        sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
        import rulebook
        d = rulebook.drill()
        w = rulebook.week()
        return {"due": d["due"], "count": sum(1 for i in d["items"] if not i["answered"]),
                "week_due": w["due"], "week_count": sum(1 for i in w["items"] if not i["mark"])}
    except Exception:
        return {"due": False, "count": 0}


def docket_items():
    today = datetime.date.today().isoformat()
    items, recent, quests = [], [], []
    if not os.path.isdir(QUESTS):
        return {"open": [], "held": [], "recent": [], "blocked": [], "underway": [], "landed": landed_list([])}
    for quest in sorted(os.listdir(QUESTS)):
        qdir = os.path.join(QUESTS, quest)
        bdir = os.path.join(qdir, "boards")
        qmeta = {}
        try:
            qmeta = json.load(open(os.path.join(qdir, "meta.json")))
        except (OSError, ValueError):
            pass
        try:
            qstate, qnote = (open(os.path.join(qdir, "status")).read().split("\t") + [""])[:2]
        except OSError:
            qstate, qnote = "", ""
        if qmeta and not qmeta.get("pseudo"):
            quests.append({"quest": quest, "state": qstate, "note": qnote.strip(), "model": qmeta.get("model", ""),
                           "ticket": qmeta.get("ticket", "")})
        if not os.path.isdir(bdir):
            continue
        for board in sorted(os.listdir(bdir)):
            d = os.path.join(bdir, board)
            try:
                meta = json.load(open(os.path.join(d, "board.json")))
            except (OSError, ValueError):
                continue
            base = {"quest": quest, "board": board, "title": meta.get("title", board), "subtitle": meta.get("subtitle", ""),
                    "created": meta.get("created", ""), "url": f"/b/{quest}/{board}/", "wrapup": bool(meta.get("wrapup")),
                    "ticket": qmeta.get("ticket", ""), "model": qmeta.get("model", ""), "pseudo": bool(qmeta.get("pseudo")),
                    "klass": __import__("lore").klass(qmeta.get("model", ""), qmeta.get("tier", ""))}
            dec = os.path.join(d, "decision.json")
            if meta.get("kind") == "budget" and not qmeta.get("budget") and not os.path.exists(dec):
                continue                                 # its cap was removed: nothing to raise any more
            if os.path.exists(dec):
                answer = json.load(open(dec))
                recent.append(dict(base, answers=answer.get("answers", {}), message=answer.get("message", ""), at=answer.get("at", "")))
                continue
            # an unanswered question of a finished quest stays: guild close refuses until it is answered or snoozed
            if meta.get("wrapup") and qstate not in ("done", "failed"):
                continue                     # the wrap-up waits for the end of the quest
            item = dict(base, questions=board_questions(d, meta), held_until=meta.get("held_until", ""),
                        held_note=meta.get("held_note", ""))
            items.append(item)
    held = [i for i in items if i["held_until"] and i["held_until"] > today]
    open_ = [i for i in items if i not in held]
    state_of = {q["quest"]: q["state"] for q in quests}
    # decisions first, then reviews; within each, the most urgent quest first, then the oldest
    open_.sort(key=lambda i: (i["wrapup"], URGENT.get(state_of.get(i["quest"], ""), 9), i["created"]))
    held.sort(key=lambda i: i["held_until"])
    recent.sort(key=lambda i: i["at"], reverse=True)
    waiting = {i["quest"] for i in open_}
    return {"open": open_, "held": held, "recent": recent[:12], "today": today, "drill": drill_due(), "alerts": alert_list(open_),
            "shepherd": shepherd_note(),
            # the rest of the status shape (Needs you, Underway, Next, Landed): quests, not boards
            "blocked": [q for q in quests if q["state"] in ("blocked", "failed") and q["quest"] not in waiting],
            "underway": [q for q in quests if q["state"] not in ("", "done", "failed", "stopped", "blocked")],
            "landed": landed_list(quests)}


# How urgent an open question is, by its quest's state: a stuck quest first, then one that cannot close.
URGENT = {"blocked": 0, "failed": 1, "done": 2, "needs-decision": 3, "held": 4}
LANDED_DAYS = 7


def landed_list(quests):
    """Quests that reported done, and quests closed in the last LANDED_DAYS days (from the events log)."""
    out = [{"quest": q["quest"], "note": q["note"], "when": ""} for q in quests if q["state"] == "done"]
    cut = (datetime.date.today() - datetime.timedelta(days=LANDED_DAYS)).isoformat()
    seen = {q["quest"] for q in out}
    try:
        lines = open(EVENTS).read().splitlines()
    except OSError:
        lines = []
    for line in reversed(lines):
        p = line.split("\t")
        if len(p) >= 3 and p[2] == "closed" and p[0][:10] >= cut and p[1] not in seen:
            seen.add(p[1])
            out.append({"quest": p[1], "note": "closed" + (f": {p[3]}" if len(p) > 3 and p[3] else ""), "when": p[0][:10]})
    return out


def open_questions(quest):
    """The questions of one quest nobody answered, as docket items. "due" is False while one is
    snoozed (held until a future date). A wrap-up is a report, not a question."""
    d = docket_items()
    out = [dict(i, due=True) for i in d["open"] if i["quest"] == quest and not i["wrapup"]]
    return out + [dict(i, due=False) for i in d["held"] if i["quest"] == quest and not i["wrapup"]]


def until_date(arg):
    """3d, 2w or YYYY-MM-DD, as a date string after today."""
    m = re.match(r"^(\d+)([dw])$", arg or "")
    if m:
        days = int(m.group(1)) * (7 if m.group(2) == "w" else 1)
        if days < 1:
            raise SystemExit("guild: a snooze date must be after today")
        return (datetime.date.today() + datetime.timedelta(days=days)).isoformat()
    try:
        day = datetime.date.fromisoformat(arg or "")
    except ValueError:
        raise SystemExit("guild: --until takes 3d, 2w or a date like 2026-12-01")
    if day <= datetime.date.today():
        raise SystemExit("guild: a snooze date must be after today")
    return day.isoformat()


STANDING = ("Needs you", "Underway", "Next", "Landed")


def standing(quest=None):
    """One status shape for the campfire, the docket and the wrap-up: four sections, always in this
    order, each with an empty sentence. A full snapshot every time, never what changed since the last.
    Returns [(title, [lines], empty sentence)]. Only a human decision goes under Needs you."""
    d = docket_items()
    if quest:
        qs = open_questions(quest)
        needs = [f"{i['title']} (#{i['board']}, waiting since {i['created'][:10] or '?'})" for i in qs if i["due"]]
        if not os.path.exists(os.path.join(QUESTS, quest, "grade.json")):
            needs.append("Grade this report and pick a verdict.")
        under = [f"{q['quest']}: {q['state']}" + (f", {q['note']}" if q["note"] else "") for q in d["underway"]
                 if q["quest"].startswith(quest + "-")]          # its helpers
        nxt = [f"{i['title']} (#{i['board']}): snoozed, back on {i['held_until']}" for i in qs if not i["due"]]
        try:
            landed = [l[2:].strip() for l in open(os.path.join(QUESTS, quest, "decisions.md")).read().splitlines()
                      if l.startswith("- ")]
        except OSError:
            landed = []
        trial = load_json_safe(os.path.join(QUESTS, quest, "trial.json")) or {}
        if trial.get("result"):
            landed.append(f"Trial {trial['result']} on {trial.get('sha', '')[:8]}" + (f": {trial['note']}" if trial.get("note") else ""))
        return list(zip(STANDING, (needs, under, nxt, landed),
                        ("Nothing needs you right now.", "Nothing else is running for this quest.",
                         "Nothing is snoozed.", "No decision or trial recorded yet.")))
    needs = [f"{i['quest']} #{i['board']}: {i['title']}" + (" (grade the wrap-up)" if i["wrapup"] else "")
             + (f" (snoozed until {i['held_until']}, due now)" if i["held_until"] else "") for i in d["open"]]
    needs += [f"{q['quest']}: {q['state']}" + (f", {q['note']}" if q["note"] else "") for q in d["blocked"]]
    under = [q["quest"] + (f" ({q['model']})" if q["model"] else "") + f": {q['state']}" + (f", {q['note']}" if q["note"] else "")
             for q in d["underway"]]
    nxt = [f"{i['quest']} #{i['board']}: {i['title']}, back on {i['held_until']}" for i in d["held"]]
    landed = [f"{q['quest']}: {q['note'] or 'done'}" + (f" ({q['when']})" if q["when"] else "") for q in d["landed"]]
    return list(zip(STANDING, (needs, under, nxt, landed),
                    ("Nothing needs you right now.", "Nothing is being worked on.", "Nothing is snoozed or queued.",
                     f"Nothing landed in the last {LANDED_DAYS} days.")))


def next_text():
    """guild next ("ahoy"): only the most urgent thing that needs the guildmaster, in full, with how to
    answer it, and how many wait behind it. Same order as the docket and guild sweep."""
    d = docket_items()
    stuck = [q for q in d["blocked"]]
    total = len(d["open"]) + len(stuck)
    if not total:
        return "Nothing needs you right now.\n"
    port = ""
    try:
        port = open(os.path.join(GUILD_HOME, ".wartable-port")).read().strip()
    except OSError:
        pass
    base = f"http://127.0.0.1:{port}" if port else ""
    more = f"{total - 1} more waiting after this one." if total > 1 else "This is the last one."
    if not d["open"]:
        q = stuck[0]
        return (f"1 of {total}: {q['quest']} is {q['state']}" + (f": {q['note']}" if q["note"] else "") + "\n"
                f"  look:  guild peek {q['quest']}     reply:  guild send {q['quest']} \"<your words>\"\n{more}\n")
    i = d["open"][0]
    head = f"1 of {total}: {i['quest']}" + (f" ({i['ticket']})" if i["ticket"] else "") + f" #{i['board']}"
    out = [head, f"  {i['title']}"]
    if i["subtitle"]:
        out.append(f"  {i['subtitle']}")
    if i["held_until"]:
        out.append(f"  (was snoozed until {i['held_until']}, due now)")
    if i["wrapup"]:
        out.append("  A wrap-up to grade: read it on the war table.")
    else:
        for q in i["questions"]:
            out.append(f"  ? {q.get('title') or q.get('id')}")
            for o in q.get("options") or []:
                star = "  (suggested)" if o.get("id") == q.get("recommended") else ""
                why = f": {o['why']}" if o.get("why") else ""
                out.append(f"      {o.get('id')}  {o.get('label', '')}{why}{star}")
    out.append(f"  page:    {base}{i['url']}")
    if not i["wrapup"]:
        out.append(f"  answer:  guild ask answer {i['quest']} {i['board']} \"<your words>\" [--pick OPTION]")
        out.append(f"  later:   guild ask snooze {i['quest']} {i['board']} --until 3d")
    out.append(more)
    return "\n".join(out) + "\n"


def standing_text(quest=None):
    out = []
    for title, rows, empty in standing(quest):
        out.append(title)
        out += [f"  {n}. {r}" if title == "Needs you" else f"  - {r}" for n, r in enumerate(rows, 1)] or [f"  {empty}"]
        out.append("")
    return "\n".join(out)


def standing_html(quest):
    """The four sections as a block under the At a glance strip of a wrap-up page."""
    parts = []
    for title, rows, empty in standing(quest):
        lis = "".join(f"<li>{_html.escape(r)}</li>" for r in rows) or f'<li class="gs-empty">{_html.escape(empty)}</li>'
        parts.append(f"<div><h3>{title}</h3><ul>{lis}</ul></div>")
    return ('<style>.gs{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px 22px;margin:0 0 28px;'
            'padding:14px 22px;border:1px solid #4a3f52;background:#17121c;color:#e9dcc0;font-size:14px}'
            '.gs h3{margin:0 0 4px;font-size:12px;letter-spacing:.1em;text-transform:uppercase;color:#d9a441}'
            '.gs ul{margin:0;padding-left:18px}.gs .gs-empty{list-style:none;margin-left:-18px;color:#a8987a;font-style:italic}</style>'
            '<section class="gs rm-frame" aria-label="Where it stands">' + "".join(parts) + "</section>")


def log_decision(quest, meta, decision, questions):
    """Every answer is a decision in the guildmaster's own words: one line in decisions.md beside
    the quest (it moves to the archive with it) and one event."""
    labels = {(q.get("id"), o.get("id")): o.get("label", "") for q in questions for o in q.get("options") or []}
    picked = ", ".join(labels.get((k, v)) or str(v) for k, v in decision.get("answers", {}).items()
                       if not isinstance(v, (dict, list)))
    words = " ".join((decision.get("message") or "").split())
    line = f"{meta.get('title', '')}: " + (picked or "no option picked") + (f'. In your words: "{words}"' if words else "")
    qdir = os.path.join(QUESTS, quest)
    if os.path.isdir(qdir):
        with open(os.path.join(qdir, "decisions.md"), "a") as f:
            f.write(f"- {decision.get('at', now())[:16].replace('T', ' ')} {line}\n")
    with open(EVENTS, "a") as f:
        f.write(f"{now()}\t{quest}\tdecided\t{line[:200]}\n")


def shepherd_note():
    """The PR watch on the docket: on or off, how many quest PRs it watches, and your PRs to adopt."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
        import shepherd
        if not shepherd.is_on():
            return {"on": False}
        s = shepherd.load_state()
        return {"on": True, "watching": len(s.get("prs", {})), "at": s.get("at", ""),
                "blocked": [{"slug": r["slug"], "why": r["blocked"]} for r in s.get("prs", {}).values() if r.get("blocked")],
                "adopt": [{k: p[k] for k in ("url", "title", "repo", "number")} for p in s.get("unwatched", [])]}
    except Exception:
        return {"on": False}


def alert_list(open_):
    try:
        sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
        import alerts
        return [{"text": a["text"], "url": a["url"]} for a in alerts.current(open_)
                if not a["key"].startswith("board:") and a.get("docket", True)]
    except Exception:
        return []


def hold_board(quest, board, until, note=""):
    """Park a decision until a date. The adventurer stops waiting; the quartermaster brings it
    back on the date (guild wait emits held-due)."""
    live_quest(quest)
    d = board_dir(quest, board)
    path = os.path.join(d, "board.json")
    meta = json.load(open(path))
    if until:
        datetime.date.fromisoformat(until)       # refuses anything that is not a date
        meta["held_until"], meta["held_note"] = until, note
        meta.pop("held_announced", None)
    else:
        for k in ("held_until", "held_note", "held_announced"):
            meta.pop(k, None)
    json.dump(meta, open(path, "w"), indent=2)
    title = meta.get("title", board)
    if until:
        record_open(quest, "held", f"held until {until}: {title}" + (f" ({note})" if note else ""))
        if quest_state(quest) not in FINISHED:
            nudge(quest, f"The guildmaster held the decision '{title}' until {until}"
                  + (f": {note}" if note else "") + ". Stop waiting on that board, park this part of the work, "
                  "and end your turn. You will be told when it is answered.")
    else:
        record_open(quest, "needs-decision", f"back on the docket: {title}")


def due_boards():
    """Held decisions whose date has come, each announced once. Prints one event line each."""
    today = datetime.date.today().isoformat()
    for item in docket_items()["open"]:
        if not item["held_until"]:
            continue
        path = os.path.join(board_dir(item["quest"], item["board"]), "board.json")
        meta = json.load(open(path))
        if meta.get("held_announced"):
            continue
        meta["held_announced"] = today
        json.dump(meta, open(path, "w"), indent=2)
        record_open(item["quest"], "needs-decision", f"held decision is due again: {item['title']}")


def fleet():
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import fleet as mod
    return mod


def campaign_action(action, body):
    """Buttons on the campaign board: jump to a tab, pin a card, add or finish a to-do."""
    f = fleet()
    socket_name = os.environ.get("GUILD_TMUX_SOCKET", "guild")
    if action == "story":                 # name the row these tickets sit in
        tickets = [t for t in body.get("tickets", []) if re.fullmatch(r"[A-Z][A-Z0-9]{1,9}-\d+", str(t))]
        if not tickets:
            raise ValueError("no tickets")
        f.name_story(str(body.get("name", ""))[:80].strip(), tickets)
        return {"ok": True, "did": "story named" if body.get("name") else "story name removed"}
    if action == "jump":
        tab, sid = body.get("tab", ""), body.get("session", "")
        if tab:
            if not SAFE.match(tab.replace(":", "-")):
                raise ValueError("bad tab")
            subprocess.run(["tmux", "-L", socket_name, "select-window", "-t", f"guild:{tab}"], check=True)
            return {"ok": True, "did": f"switched the cockpit to {tab}"}
        if sid and re.fullmatch(r"[0-9a-f-]{36}", sid):   # no tab: reopen the session in a new one
            guild = os.path.join(os.path.dirname(os.path.realpath(__file__)), "guild")
            subprocess.run([guild, "new", "--resume", sid], check=True, capture_output=True)
            return {"ok": True, "did": "reopened it in a new cockpit tab"}
        raise ValueError("nothing to jump to")
    if action == "close":                 # close the tab (the quest itself stays), or hide the card
        card_id, tab = body.get("id", ""), body.get("tab", "")
        if tab:
            wins = subprocess.run(["tmux", "-L", socket_name, "list-windows", "-t", "guild", "-F", "#{window_id}\t#W"],
                                  capture_output=True, text=True).stdout.splitlines()
            wid = [w.split("\t")[0] for w in wins if w.split("\t")[-1] == tab]
            if tab == "qm" or not wid:
                raise ValueError("that tab cannot be closed from here")
            subprocess.run(["tmux", "-L", socket_name, "kill-window", "-t", wid[0]], check=True)
            return {"ok": True, "did": f"closed the {tab} tab" + (" (the quest is kept: guild revive brings it back)" if card_id.startswith("quest:") else "")}
        f.hide(card_id)
        return {"ok": True, "did": "hidden from the board until it moves again"}
    if action == "pin":
        f.set_pin_key(body["id"], body.get("name", body["id"]), body.get("tab", ""), bool(body.get("on")))
        return {"ok": True}
    if action == "todo":
        items = f.todos()
        if body.get("add"):
            items.append({"text": str(body["add"])[:200], "done": False, "at": now()})
        elif body.get("done"):
            items[int(body["done"]) - 1]["done"] = True
        elif body.get("drop"):
            items.pop(int(body["drop"]) - 1)
        f.save_json(f.TODO, items)
        return {"ok": True}
    raise ValueError(action)


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "wartable"

    def log_message(self, *args):
        pass

    def send(self, code, body, ctype="text/html; charset=utf-8", extra=()):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if ctype.startswith(("text/html", "application/json", "text/css", "text/javascript")):   # states and styles change: never show a stale copy
            self.send_header("Cache-Control", "no-store")
        for k, v in extra:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_file_ranged(self, target, ctype):
        """A file, in byte ranges when asked: Safari on the phone will not play a video without them."""
        if not os.path.isfile(target):
            return self.send(404, "not found")
        size = os.path.getsize(target)
        m = re.match(r"bytes=(\d*)-(\d*)$", (self.headers.get("Range") or "").strip())
        start, end, code = 0, size - 1, 200
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start, end = int(m.group(1)), min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
            else:
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            code = 206
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(end - start + 1))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(target, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(left, 1 << 16))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            if path in ("/", "/index.html", "/docket"):     # the docket is the war table's front page
                return self.send(200, open(os.path.join(WEB, "docket.html")).read())
            if path == "/version":                       # who answers on this port: ensure_server replaces an older one
                return self.send(200, json.dumps({"stamp": STAMP, "repo": REPO, "home": GUILD_HOME, "pid": os.getpid()}),
                                 "application/json")
            if path == "/docket.json":
                return self.send(200, json.dumps(docket_items()), "application/json")
            if path == "/boards":
                return self.send(200, self.render_index())
            if path in ("/theme.css", "/icons.css", "/realm.css"):    # the guild look (and its icons) for every page
                with open(os.path.join(WEB, path.lstrip("/")), "rb") as f:
                    return self.send(200, f.read(), "text/css; charset=utf-8")
            if path == "/races.svg":                     # the races of the guild, one sprite for every page
                with open(os.path.join(WEB, "races.svg"), "rb") as f:
                    return self.send(200, f.read(), "image/svg+xml")
            if path in ("/lightbox.js", "/realm.js"):
                with open(os.path.join(WEB, path.lstrip("/")), "rb") as f:
                    return self.send(200, f.read(), "text/javascript; charset=utf-8")
            if path == "/remote/qr":       # the phone link as a big QR code; only on this Mac, never on the remote copy
                if isinstance(self, RemoteHandler):
                    return self.send(404, "not here")
                sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
                import notify, qr
                cfg = notify.config()
                if not (cfg.get("remote") and cfg.get("key")):
                    return self.send(200, "<p style='font:18px sans-serif;padding:24px'>Remote is off. Run <code>guild remote on</code> "
                                          "and <code>guild remote restart</code>, then reload.</p>")
                url = notify.console_url(cfg)
                return self.send(200, "<!doctype html><meta name=viewport content='width=device-width'><title>Phone Link</title>"
                                      "<body style='margin:0;min-height:100vh;display:grid;place-items:center;background:#fff;font:16px sans-serif'>"
                                      f"<div style='text-align:center'>{qr.svg(url, scale=10)}<p>Scan with the phone camera, Tailscale on.<br>"
                                      "Keep this link to yourself: it can type into your quests.</p></div>")
            if path in ("/console", "/console.json", "/console/screen"):   # the quest console, for the phone
                sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
                import console
                if path == "/console":
                    return self.send(200, open(os.path.join(WEB, "console.html")).read())
                if path == "/console.json":
                    return self.send(200, json.dumps({"tabs": console.tabs()}), "application/json")
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                try:
                    text = console.screen(q.get("tab", [""])[0], q.get("n", ["80"])[0])
                    return self.send(200, json.dumps({"screen": text}), "application/json")
                except ValueError as e:
                    return self.send(200, json.dumps({"error": str(e)}), "application/json")
            if path == "/library":         # the library: your notes as a graph; private, so never on the remote copy
                if isinstance(self, RemoteHandler):
                    return self.send(404, "not here")
                sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
                import library
                page = library.paths()["page"]
                if not os.path.isfile(page):
                    return self.send(404, "<!doctype html><title>The Library</title><p style='font:16px sans-serif;padding:24px'>"
                                          "No library page yet. Run <code>guild library refresh</code>.</p>")
                with open(page, encoding="utf-8") as f:
                    return self.send(200, f.read())
            if path in ("/artifacts", "/artifacts.json") or path.startswith("/artifacts/open/"):   # the review registry
                sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
                import artifacts
                if path == "/artifacts":
                    return self.send(200, open(os.path.join(WEB, "artifacts.html")).read())
                if path == "/artifacts.json":
                    st = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("status", ["pending"])[0]
                    if st not in artifacts.STATUSES + ("all",):
                        st = "pending"
                    return self.send(200, json.dumps(artifacts.page_data(self.server.server_address[1], st)), "application/json")
                if isinstance(self, RemoteHandler):         # files stay on this Mac
                    return self.send(404, "not here")
                entry = artifacts.find(path.rsplit("/", 1)[1])
                target = artifacts.file_path(entry) if entry and not entry["location"].startswith("http") else None
                if not target:
                    return self.send(404, "no such artifact, or its file is gone")
                with open(target, "rb") as f:
                    raw = f.read()
                if target.endswith(".md"):
                    body = ("<!doctype html><meta charset=utf-8><title>" + _html.escape(entry["title"]) + "</title><body>"
                            + md_to_html(raw.decode("utf-8", "replace")))
                    return self.send(200, themed(body.encode("utf-8")))
                if target.endswith(".html"):    # sandboxed: a registered page must not script the war table's own origin
                    return self.send(200, raw, extra=(("Content-Security-Policy", "sandbox"),))
                return self.send(200, raw, "text/plain; charset=utf-8")
            if path == "/sketch":          # draw on a tablet, send it to the quartermaster
                return self.send(200, open(os.path.join(WEB, "sketch.html")).read())
            if path == "/campaign":        # the campaign board: every agent and ticket, as a kanban
                return self.send(200, open(os.path.join(WEB, "campaign.html")).read())
            if path in ("/rules", "/drill"):   # the rule book, and the weekly drill
                return self.send(200, open(os.path.join(WEB, path.strip("/") + ".html")).read())
            if path == "/rules/week":           # this week's rule changes, for you to confirm
                return self.send(200, open(os.path.join(WEB, "rules-week.html")).read())
            if path == "/rules/week.json":
                sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
                import rulebook
                return self.send(200, json.dumps(rulebook.week()), "application/json")
            if path in ("/rules.json", "/drill.json"):
                sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
                import rulebook
                if path == "/drill.json":
                    return self.send(200, json.dumps(rulebook.drill()), "application/json")
                book = rulebook.collect()
                return self.send(200, json.dumps({"areas": book, "count": sum(len(v) for v in book.values())}), "application/json")
            if path == "/treasury":        # the treasury: what the work cost and what it was worth
                return self.send(200, open(os.path.join(WEB, "treasury.html")).read())
            if path == "/treasury.json":
                sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
                import treasury
                return self.send(200, json.dumps(treasury.data()), "application/json")
            if path == "/heroes":          # the hall of heroes: each model levels up with its quests
                return self.send(200, open(os.path.join(WEB, "heroes.html")).read())
            if path == "/heroes.json":
                sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
                import heroes
                return self.send(200, json.dumps(heroes.data()), "application/json")
            if path == "/campaign.json":
                return self.send(200, json.dumps(fleet().board()), "application/json")
            v = re.match(r"^/vendor/([A-Za-z0-9._-]+)$", path)
            if v:   # mermaid and friends, fetched once by install.sh, never from a CDN at view time
                target = os.path.join(GUILD_HOME, "vendor", v.group(1))
                if not os.path.isfile(target):
                    return self.send(404, "not installed: run install.sh")
                with open(target, "rb") as f:
                    return self.send(200, f.read(), "text/javascript; charset=utf-8")
            v = re.match(r"^/q/([A-Za-z0-9._-]+)/reel(\.json)?$", path)
            if v:
                if not os.path.isdir(os.path.join(QUESTS, v.group(1))):
                    return self.send(404, "no such quest")
                if not v.group(2):
                    return self.send(200, open(os.path.join(WEB, "reel.html")).read())
                sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
                import reel
                return self.send(200, json.dumps(reel.build(v.group(1))), "application/json")
            v = re.match(r"^/q/([A-Za-z0-9._-]+)/video\.(json|mp4)$", path)
            if v:                                   # the plan video: its state, and the file (in ranges, for phones)
                if not os.path.isdir(os.path.join(QUESTS, v.group(1))):
                    return self.send(404, "no such quest")
                sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
                import video
                if v.group(2) == "json":
                    st = video.status(v.group(1))
                    return self.send(200, json.dumps({k: st.get(k) for k in ("state", "hash", "error", "seconds") if k in st}),
                                     "application/json")
                return self.send_file_ranged(os.path.join(video.vdir(v.group(1)), "video.mp4"), "video/mp4")
            v = re.match(r"^/q/([A-Za-z0-9._-]+)/files(\.json|/show|/diff)?$", path)
            if v:
                return self.files_get(v.group(1), v.group(2) or "", urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query))
            v = re.match(r"^/q/([A-Za-z0-9._-]+)/(validate|validate\.json|validate/export|file/(.+))$", path)
            if v:
                return self.validation_get(v.group(1), v.group(2), v.group(3))
            m = re.match(r"^/b/([^/]+)/([^/]+)/?(.*)$", path)
            if not m:
                return self.send(404, "not found")
            quest, board, rest = m.group(1), m.group(2), m.group(3)
            d = board_dir(quest, board, archived=True)
            if not os.path.isdir(d):
                return self.send(404, "no such board")
            if rest in ("", "index.html"):
                return self.send(200, self.render_shell(quest, board, d))
            if rest == "state.json":
                dec = os.path.join(d, "decision.json")
                state = {"answered": os.path.exists(dec)}
                if state["answered"]:
                    state["decision"] = json.load(open(dec))
                return self.send(200, json.dumps(state), "application/json")
            target = os.path.realpath(os.path.join(d, rest))
            if not target.startswith(os.path.realpath(d)) or not os.path.isfile(target):
                return self.send(404, "not found")
            ctype = {
                ".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript",
                ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
                ".svg": "image/svg+xml", ".webp": "image/webp", ".json": "application/json",
                ".mp4": "video/mp4", ".webm": "video/webm",
            }.get(os.path.splitext(target)[1].lower(), "application/octet-stream")
            with open(target, "rb") as f:
                body = f.read()
            if target.endswith(".html"):
                body = themed(body)
                if rest == "content.html":
                    body = with_glance(body, quest, board)
            return self.send(200, body, ctype)
        except Exception as e:  # never take the server down for one bad request
            return self.send(500, f"error: {e}")

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/console/send":
            # Typing into a session is the most powerful thing this server does. A custom header is
            # something another web site cannot add without asking first (CORS), so a page you happen
            # to open elsewhere cannot type into your quests.
            if self.headers.get("X-Guild") != "console":
                return self.send(403, json.dumps({"error": "missing X-Guild header"}), "application/json")
            sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
            import console
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                did = console.send(str(body.get("tab", "")), str(body.get("text", "")), str(body.get("key", "")))
                return self.send(200, json.dumps({"did": did}), "application/json")
            except (ValueError, OSError, subprocess.SubprocessError) as e:
                return self.send(200, json.dumps({"error": str(e)}), "application/json")
        if path == "/voice":
            # Speech to English for the console. Same header guard as the console; the audio never
            # leaves this Mac (whisper.cpp), and the text is only returned, never sent anywhere.
            if self.headers.get("X-Guild") != "voice":
                return self.send(403, json.dumps({"error": "missing X-Guild header"}), "application/json")
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= VOICE_MAX:
                return self.send(413, json.dumps({"error": "the recording is empty or too long"}), "application/json")
            sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
            import voice
            fd, tmp = tempfile.mkstemp(prefix="guild-voice-", suffix=".audio")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(self.rfile.read(length))
                return self.send(200, json.dumps(voice.understand(tmp), ensure_ascii=False), "application/json")
            except (RuntimeError, OSError, subprocess.SubprocessError) as e:
                return self.send(200, json.dumps({"error": str(e)}), "application/json")
            finally:
                os.unlink(tmp)
        if path == "/sketch":
            # like the console: a header another web site cannot add, so a page elsewhere cannot post here
            if self.headers.get("X-Guild") != "sketch":
                return self.send(403, json.dumps({"error": "missing X-Guild header"}), "application/json")
            length = int(self.headers.get("Content-Length", 0))
            if length > SKETCH_MAX:
                return self.send(413, json.dumps({"error": "the sketch is too large"}), "application/json")
            try:
                out = save_sketch(json.loads(self.rfile.read(length) or b"{}"))
                return self.send(200, json.dumps(out), "application/json")
            except ValueError as e:
                return self.send(400, json.dumps({"error": str(e)}), "application/json")
            except Exception as e:
                return self.send(500, json.dumps({"error": str(e)}), "application/json")
        k = re.match(r"^/docket/(rule|hold)$", path)
        if k:
            length = int(self.headers.get("Content-Length", 0))
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                if not SAFE.match(body.get("quest", "")) or not SAFE.match(body.get("board", "")):
                    raise ValueError("bad board")
                if k.group(1) == "rule":
                    answer_board(body["quest"], body["board"], body)
                else:
                    hold_board(body["quest"], body["board"], body.get("until", ""), body.get("note", ""))
                return self.send(200, json.dumps({"ok": True}), "application/json")
            except Exception as e:
                return self.send(500, json.dumps({"error": str(e)}), "application/json")
        if path == "/artifacts/mark":
            # like the console: a header another web site cannot add, so a page elsewhere cannot change a status
            if self.headers.get("X-Guild") != "artifacts":
                return self.send(403, json.dumps({"error": "missing X-Guild header"}), "application/json")
            sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
            import artifacts
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                e = artifacts.set_status(str(body.get("id", "")), str(body.get("status", "")), str(body.get("reason", "")))
                return self.send(200, json.dumps({"ok": True, "status": e["status"]}), "application/json")
            except ValueError as err:
                return self.send(400, json.dumps({"error": str(err)}), "application/json")
            except OSError as err:
                return self.send(500, json.dumps({"error": str(err)}), "application/json")
        if path == "/shepherd/adopt":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
            sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
            import shepherd
            err = shepherd.adopt(str(body.get("url", "")))
            return self.send(400 if err else 200, json.dumps({"error": err} if err else {"ok": True}), "application/json")
        if path == "/rules/mark":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
            sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
            import rulebook
            out = rulebook.mark(str(body.get("key", "")), str(body.get("mark", "")), body.get("note", ""))
            return self.send(400 if out.get("error") else 200, json.dumps(out), "application/json")
        if path == "/drill/grade":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
            sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
            import rulebook
            return self.send(200, json.dumps(rulebook.grade(str(body.get("key", "")), bool(body.get("right")), body.get("answer", ""))),
                             "application/json")
        v = re.match(r"^/q/([A-Za-z0-9._-]+)/validate/(mark|markall|send)$", path)
        if v:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
            quest, sc = v.group(1), scenarios_mod()
            try:
                if v.group(2) == "mark":
                    out = sc.mark(quest, str(body.get("id", "")), str(body.get("status", "")), str(body.get("note", "")))
                    out = dict(out, stamp=sc.stamp(out, lore=True), certificate=None)
                elif v.group(2) == "markall":
                    out = sc.mark_all(quest)
                    out = dict(out, stamp=sc.stamp(out, lore=True), certificate=None)
                else:
                    failed = sc.failures_text(quest)
                    if not failed:
                        raise ValueError("nothing failed")
                    threading.Thread(target=send_back, daemon=True, args=(quest,
                        "The guildmaster ran your validation checklist and these scenarios failed:\n" + failed
                        + "\nFix them, update scenarios.json if a scenario itself was wrong, run the trial again, "
                          "post a new wrap-up, then report done.", "validation failed: back to the forge")).start()
                    out = {"did": "Sent to the adventurer"}
                return self.send(200, json.dumps(out), "application/json")
            except (ValueError, OSError) as e:
                return self.send(200, json.dumps({"error": str(e)}), "application/json")
        c = re.match(r"^/campaign/(jump|pin|todo|close|story)$", path)
        if c:
            length = int(self.headers.get("Content-Length", 0))
            try:
                return self.send(200, json.dumps(campaign_action(c.group(1), json.loads(self.rfile.read(length) or b"{}"))),
                                 "application/json")
            except Exception as e:
                return self.send(500, json.dumps({"error": str(e)}), "application/json")
        m = re.match(r"^/b/([^/]+)/([^/]+)/(reply|upload)$", path)
        if not m:
            return self.send(404, "not found")
        quest, board, action = m.group(1), m.group(2), m.group(3)
        if not os.path.isdir(os.path.join(QUESTS, quest)):
            return self.send(403, json.dumps({"error": CLOSED.format(quest)}), "application/json")
        d = board_dir(quest, board)
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        try:
            if action == "upload":
                rel = save_upload(d, payload.get("name", "attachment"), base64.b64decode(payload.get("data", "").split(",")[-1]))
                return self.send(200, json.dumps({"path": rel}), "application/json")

            answer_board(quest, board, payload)
            return self.send(200, json.dumps({"ok": True}), "application/json")
        except Exception as e:
            return self.send(500, json.dumps({"error": str(e)}), "application/json")

    def files_get(self, quest, what, qs):
        """The map room: the page, the file list, one file with its change marks, or a diff."""
        if what == "":
            return self.send(200, open(os.path.join(WEB, "files.html")).read())
        sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
        import files as fmod
        one = lambda k: (qs.get(k) or [""])[0]
        if what == ".json":
            d = fmod.listing(quest)
            if not d.get("error"):
                sc = scenarios_mod()
                d["report"] = sc.report_url(quest)
                d["validate"] = bool(sc.load(quest))
        elif what == "/show":
            d = fmod.show(quest, one("path"), one("rev"))
        else:
            d = fmod.diff(quest, one("path"), one("from"), one("to"))
        return self.send(404 if d.get("error") else 200, json.dumps(d), "application/json")

    def validation_get(self, quest, what, rel):
        sc = scenarios_mod()
        qd = os.path.join(QUESTS, quest)
        if not os.path.isdir(qd):
            return self.send(404, "no such quest")
        if rel:                                   # a screenshot from the quest folder
            target = os.path.realpath(os.path.join(qd, rel))
            if not target.startswith(os.path.realpath(qd) + os.sep) or not os.path.isfile(target):
                return self.send(404, "not found")
            import mimetypes
            with open(target, "rb") as f:
                return self.send(200, f.read(), mimetypes.guess_type(target)[0] or "application/octet-stream")
        if what == "validate.json":
            return self.send(200, json.dumps({"summary": sc.summary(quest), "marks": sc.state(quest)}, default=str), "application/json")
        if not sc.load(quest):
            return self.send(404, "this quest has no scenarios.json yet")
        meta = load_json_safe(os.path.join(qd, "meta.json")) or {}
        import prs as prmod
        pr = prmod.by_slug().get(quest)
        pr = pr if pr and not pr.get("error") else None
        if what == "validate/export":
            body = sc.export(quest, meta, pr).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{quest}-validation.html"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return None
        return self.send(200, sc.page(quest, meta, image=lambda r: "file/" + r, prs=pr))

    def render_index(self):
        rows = []
        for m in list_boards():
            title = m.get("title", m["id"])
            # what kind of notice it is, in the guild's words: a why card, a bard's tale (wrap-up) or a question
            why = str(title).startswith("Why card")
            icon, kind = (("scroll", "why card") if why else
                          ("chest", "the bard's tale") if m.get("wrapup") else ("crystal", "the oracle's question"))
            # a why card is a note you fill when you like, never a decision the quest waits on: no gold edge
            mark = "answered" if m["answered"] else "note" if why else "waiting"
            word = ("written" if why else "ruled") if m["answered"] else ("open, fill it when you like" if why else "awaits your word")
            rows.append(
                f'<li class="{mark}"><span class="gi-icon gi-{icon}" aria-hidden="true"></span><div>'
                f'<a href="/b/{m["quest"]}/{m["id"]}/">{_html.escape(str(title))}</a>'
                f'<span class="meta">{_html.escape(m["quest"])} · {kind} · <b>{word}</b> · {_html.escape(str(m.get("created", "")))}</span></div></li>'
            )
        body = "<ul class='boards'>" + ("".join(rows) or "<li class='empty'>No boards yet. The wall is clean.</li>") + "</ul>"
        return open(os.path.join(WEB, "index.html")).read().replace("<!--BOARDS-->", body)

    def render_shell(self, quest, board, d):
        meta = json.load(open(os.path.join(d, "board.json")))
        closed = not os.path.isdir(os.path.join(QUESTS, quest))
        questions = []
        qpath = os.path.join(d, "decisions.json")
        if os.path.exists(qpath):
            questions = json.load(open(qpath)).get("questions", [])
        waiting = ""
        if meta.get("wrapup"):                  # a finished piece of work: you grade it first
            questions = GRADE_QUESTIONS + waive_questions(quest) + questions
            if quest_state(quest) not in ("done", "failed"):
                questions, waiting = [], ("The adventurer has not reported done yet. Grading and the next "
                                          "step open here when the quest ends.")
        if closed:                              # the quest is archived: show the board, never take an answer
            questions, waiting = [], "This quest is closed: its boards are read-only. Its pages are kept for 30 days after close."
        shell = open(os.path.join(WEB, "shell.html")).read()
        qmeta = load_json_safe(os.path.join(QUESTS, quest, "meta.json")) or {}
        files_link = (f'<a class="hbtn" href="/q/{quest}/files"><i class="gi-icon gi-map" aria-hidden="true"></i>All the changes</a>'
                      if os.path.isdir(qmeta.get("worktree") or "") else "")
        if meta.get("wrapup") and not closed:     # the story of what was done, as a pixel-art reel
            files_link += f'<a class="hbtn" href="/q/{quest}/reel"><i class="gi-icon gi-scroll" aria-hidden="true"></i>Watch the reel</a>'
        return (shell
                .replace("{{TITLE}}", meta.get("title", board))
                .replace("{{FILES}}", files_link)
                .replace("{{QUEST}}", quest)
                .replace("{{BOARD}}", board)
                .replace("{{SUBTITLE}}", meta.get("subtitle", ""))
                .replace("{{QUESTIONS}}", json.dumps(questions))
                .replace("{{WAITING}}", json.dumps(waiting)))


class RemoteHandler(Handler):
    """The war table on your Tailscale address. Every request needs the key: once in the link
    (?k=...), after that from a cookie the link sets."""

    def allowed(self):
        cfg = remote_config()
        key = cfg.get("key", "")
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        cookie = dict(c.strip().split("=", 1) for c in (self.headers.get("Cookie") or "").split(";") if "=" in c)
        if key and query.get("k", [""])[0] == key:
            self._set_cookie = f"guild_k={key}; Path=/; HttpOnly; SameSite=Strict; Max-Age=2592000"
            return True
        self._set_cookie = ""
        return bool(key) and cookie.get("guild_k") == key

    def end_headers(self):
        if getattr(self, "_set_cookie", ""):
            self.send_header("Set-Cookie", self._set_cookie)
        super().end_headers()

    def do_GET(self):
        if not self.allowed():
            return self.send(403, "guild: this war table needs its key. Open the link from `guild remote url`.")
        return super().do_GET()

    def do_POST(self):
        if not self.allowed():
            return self.send(403, json.dumps({"error": "key needed"}), "application/json")
        return super().do_POST()


def remote_config():
    try:
        return json.load(open(os.path.join(GUILD_HOME, "local", "remote.json")))
    except (OSError, ValueError):
        return {}


def serve_remote():
    cfg = remote_config()
    if not (cfg.get("remote") and cfg.get("bind") and cfg.get("key")):
        return
    try:
        httpd = http.server.ThreadingHTTPServer((cfg["bind"], int(cfg.get("port", 4712))), RemoteHandler)
    except OSError:
        return                          # Tailscale down or the port taken: the local table still works
    threading.Thread(target=httpd.serve_forever, daemon=True).start()


def refresh_prs_forever():
    """Keep the campaign board's PR states fresh without making a page wait on GitHub, and
    put finished work away as it finishes."""
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import prs
    while True:
        try:
            prs.refresh()
        except Exception:
            pass
        try:                                   # PR follow-ups, Claude usage, questions waiting too long
            import alerts
            alerts.check(docket_items()["open"])
        except Exception:
            pass
        try:                                   # an !guild comment on a PR: a review quest, then the review posted
            import gh_watch
            gh_watch.once()
        except Exception:
            pass
        try:                                   # PR watch: quest PRs get their comments, conflicts and checks handled
            import shepherd
            if shepherd.is_on():
                import contextlib, io
                with contextlib.redirect_stdout(io.StringIO()):
                    shepherd.once()
        except Exception:
            pass
        try:                                   # a reply to a decision email answers that board
            import mailreply
            mailreply.poll(answer_board)
        except Exception:
            pass
        try:
            sweep()
        except Exception:
            pass
        try:                                   # once a month: rotate old events, pack old closed quests
            import contextlib, io, tidy
            with contextlib.redirect_stdout(io.StringIO()):
                tidy.maybe()
        except Exception:
            pass
        try:                                   # stop what finished quests left running (every 5 minutes)
            import reaper
            reaper.maybe()
        except Exception:
            pass
        time.sleep(120)


def compact_forever():
    """Compact quests that wait for you just before their prompt cache goes cold."""
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import alerts
    while True:
        try:
            alerts.compact_idle()
        except Exception:
            pass
        time.sleep(30)


def auto_close_on():
    try:
        return json.load(open(os.path.join(GUILD_HOME, "local", "dispatch.json"))).get("auto_close", True) is not False
    except (OSError, ValueError):
        return True


def sweep():
    """Finished work leaves the cockpit. A quest you graded merge or split loses its tab (the
    agent stops; the worktree stays, so a review fix can still revive it). A quest whose PR
    is merged or closed is closed for good: archived, worktree back to the pool. Never with
    uncommitted changes: `guild close` without --force refuses those."""
    if not auto_close_on():
        return
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import prs
    guild = os.path.join(os.path.dirname(os.path.realpath(__file__)), "guild")
    sock = os.environ.get("GUILD_TMUX_SOCKET", "guild")
    windows = subprocess.run(["tmux", "-L", sock, "list-windows", "-t", "guild", "-F", "#{window_id}\t#W"],
                             capture_output=True, text=True).stdout.splitlines()
    tab = {w.split("\t")[1]: w.split("\t")[0] for w in windows if "\t" in w}
    pr_of = prs.by_slug()
    for slug in sorted(os.listdir(QUESTS)) if os.path.isdir(QUESTS) else []:
        qdir = os.path.join(QUESTS, slug)
        try:
            meta = json.load(open(os.path.join(qdir, "meta.json")))
            state = open(os.path.join(qdir, "status")).read().split("\t")[0]
        except (OSError, ValueError):
            continue
        if meta.get("pseudo") or state != "done":
            continue
        pr = pr_of.get(slug) or {}
        if pr.get("state") in ("merged", "closed"):
            r = subprocess.run([guild, "close", slug], capture_output=True, text=True)
            if r.returncode == 0:
                with open(EVENTS, "a") as f:
                    f.write(f"{now()}\t{slug}\tclosed\tPR {pr['state']}: closed on its own\n")
            continue
        try:
            verdict = json.load(open(os.path.join(qdir, "grade.json"))).get("verdict")
        except (OSError, ValueError):
            verdict = None
        if verdict in ("merge", "split") and slug in tab:
            subprocess.run(["tmux", "-L", sock, "kill-window", "-t", tab[slug]], capture_output=True)
            with open(EVENTS, "a") as f:
                f.write(f"{now()}\t{slug}\tdone\tgraded {verdict}: its tab closed (guild revive {slug} reopens it)\n")


def heal_qm_forever():
    """The quartermaster's tab must not stay gone: once a minute, if the guild session is up and the
    tab is missing on two checks in a row (not just mid guild up), guild qm heal reopens it in the same
    conversation. GUILD_QM_HEAL=0 turns it off (the test suite does)."""
    if os.environ.get("GUILD_QM_HEAL") == "0":
        return
    sock = os.environ.get("GUILD_TMUX_SOCKET", "guild")
    guild = os.path.join(os.path.dirname(os.path.realpath(__file__)), "guild")
    missing = 0
    while True:
        time.sleep(60)
        try:
            r = subprocess.run(["tmux", "-L", sock, "list-windows", "-t", "guild", "-F", "#W"],
                               capture_output=True, text=True, timeout=10)
            missing = missing + 1 if r.returncode == 0 and "qm" not in r.stdout.split() else 0
            if missing >= 2:
                subprocess.run([guild, "qm", "heal"], capture_output=True, timeout=60)
                missing = 0
        except Exception:
            pass


def serve():
    """Start the server unless a current one is up. Writes the port to ~/.guild/.wartable-port.
    The port comes first and the background passes (PR watch and the rest) only after it is ours, so
    two daemons never run them side by side. An older guild's daemon on the port is stopped."""
    port = int(os.environ.get("GUILD_BOARD_PORT", "4711"))
    for candidate in range(port, port + 20):
        if port_open(candidate):
            held = verdict(candidate)
            if held == "current":
                raise SystemExit(0)              # one war table is enough
            if held != "stale" or not stop_daemon(candidate):
                continue
        try:
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", candidate), Handler)
        except OSError:
            continue
        with open(PORT_FILE, "w") as f:
            f.write(str(candidate))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        serve_remote()
        if not os.environ.get("GUILD_NO_PR_SYNC"):
            threading.Thread(target=refresh_prs_forever, daemon=True).start()
            threading.Thread(target=heal_qm_forever, daemon=True).start()
            threading.Thread(target=compact_forever, daemon=True).start()
        return candidate
    raise SystemExit("wartable: no free port")


def port_open(port):
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def probe(port):
    """What a war table on this port says about itself, or None (not one, or an older one without /version)."""
    import urllib.request
    try:
        return json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/version", timeout=2))
    except Exception:
        return None


def holder_pid(port):
    r = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], capture_output=True, text=True)
    return int(r.stdout.split()[0]) if r.returncode == 0 and r.stdout.split() else None


def is_daemon(pid):
    """Only ever a war table daemon is stopped, never another program that took the port."""
    cmd = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
    return "wartable.py" in cmd and " daemon" in cmd


def verdict(port):
    """current: this guild's war table, up to date. other: another checkout's or another home's, leave it.
    stale: a war table of this checkout with older code, or an older guild with no /version. foreign: not ours."""
    info = None
    for _ in range(3):                           # a daemon that has just bound the port may not answer yet
        info = probe(port)
        if info:
            break
        time.sleep(0.2)
    if info:
        if info.get("repo") != REPO or info.get("home") != GUILD_HOME:
            return "other"
        return "current" if info.get("stamp") == code_stamp() else "stale"
    pid = holder_pid(port)
    return "stale" if pid and is_daemon(pid) else "foreign"


def stop_daemon(port):
    """Stop the war table daemon that holds the port. True when the port is free."""
    import signal
    info = probe(port)
    pid = (info or {}).get("pid") or holder_pid(port)
    if not pid or not is_daemon(pid):
        return False
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.kill(pid, sig)
        except OSError:
            break
        for _ in range(30):
            time.sleep(0.1)
            if not port_open(port):
                return True
    return not port_open(port)


def running_port():
    if not os.path.exists(PORT_FILE):
        return None
    port = int(open(PORT_FILE).read().strip() or 0)
    return port if port_open(port) else None


def ensure_server():
    port = running_port()
    if port:
        if verdict(port) != "stale" or not stop_daemon(port):      # up to date, someone else's, or not stoppable: use it
            return port
    subprocess.Popen([sys.executable, os.path.realpath(__file__), "daemon"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    for _ in range(50):
        time.sleep(0.1)
        port = running_port()
        if port:
            return port
    raise SystemExit("wartable: server did not start")


AGENT_LABEL = "com.guild.wartable"


def agent_plist():
    python = shutil.which("python3") or sys.executable
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>{AGENT_LABEL}</string>
<key>ProgramArguments</key><array><string>{python}</string><string>{os.path.join(REPO, "bin", "wartable.py")}</string><string>daemon</string></array>
<key>EnvironmentVariables</key><dict><key>GUILD_HOME</key><string>{GUILD_HOME}</string><key>PATH</key><string>/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin</string></dict>
<key>RunAtLoad</key><true/>
<key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
<key>ThrottleInterval</key><integer>10</integer>
<key>StandardOutPath</key><string>{os.path.join(GUILD_HOME, "wartable.log")}</string>
<key>StandardErrorPath</key><string>{os.path.join(GUILD_HOME, "wartable.log")}</string>
</dict></plist>
"""


def agent(action, run=subprocess.run):
    """guild wartable install|uninstall|status: the launchd user agent that starts the war table at login."""
    plist = os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", AGENT_LABEL + ".plist")
    target = f"gui/{os.getuid()}"
    loaded = lambda: run(["launchctl", "print", f"{target}/{AGENT_LABEL}"], capture_output=True, text=True).returncode == 0
    if action == "install":
        new = agent_plist()
        if os.path.exists(plist) and open(plist).read() == new and loaded():
            return "war table agent: already loaded"
        os.makedirs(os.path.dirname(plist), exist_ok=True)
        open(plist, "w").write(new)
        run(["launchctl", "bootout", f"{target}/{AGENT_LABEL}"], capture_output=True, text=True)
        r = run(["launchctl", "bootstrap", target, plist], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(f"guild wartable: could not load the agent (launchctl bootstrap {target} {plist}): {(r.stderr or '').strip()}")
        return f"war table agent: loaded {plist}; the war table starts at every login"
    if action == "uninstall":
        run(["launchctl", "bootout", f"{target}/{AGENT_LABEL}"], capture_output=True, text=True)
        if os.path.exists(plist):
            os.remove(plist)
        return "war table agent: removed (a running war table keeps running until you stop it)"
    if action == "status":
        port = running_port()
        info = probe(port) if port else None
        up = (f"answering on port {port}" + ("" if info else " (an older guild: it is replaced by the next guild command)")
              if port else "not running")
        return f"war table agent: {'loaded' if loaded() else 'not loaded (guild wartable install)'}; war table: {up}"
    raise SystemExit("usage: guild wartable install|uninstall|status")


def open_page(url, args):
    # GUILD_BOARD_NO_OPEN=1 keeps the tests (and any script) out of your browser.
    if not args.get("wrapup") and not args.get("no_open") and os.environ.get("GUILD_BOARD_NO_OPEN") != "1":
        # bin/opener.sh queues it for the login-session agent, or opens it, and logs a failure
        subprocess.run([os.path.join(os.path.dirname(os.path.realpath(__file__)), "opener.sh"), "open", url], check=False)
    print(url)


def reopen(args):
    """No --html: bring the server back and show a board that already exists, or the docket."""
    quest, board = args.get("quest"), args.get("id")
    if quest and board and board is not True:
        if not SAFE.match(quest) or not SAFE.match(board) or not os.path.isfile(
                os.path.join(board_dir(quest, board), "board.json")):
            raise SystemExit(f"guild board open: no board {board} in quest {quest}")
        open_page(f"http://127.0.0.1:{ensure_server()}/b/{quest}/{board}/", args)
    else:
        open_page(f"http://127.0.0.1:{ensure_server()}/", args)


def cmd_open(args):
    if not args.get("html"):
        return reopen(args)
    quest = args["quest"]
    board = args.get("id") or time.strftime("%H%M%S")
    if not args.get("id"):                  # two pages in the same second must not share a folder
        base, n = board, 2
        while os.path.exists(board_dir(quest, board)):
            board, n = f"{base}-{n}", n + 1
    d = board_dir(quest, board)
    fresh = not os.path.exists(d)
    if args.get("id") and not fresh:
        raise SystemExit(f"guild board open: board {board} already exists in quest {quest}; "
                         f"to show it again: guild board open --quest {quest} {board}")
    os.makedirs(d, exist_ok=True)
    try:
        write_board(d, quest, board, args)
    except BaseException:
        if fresh:                           # a half-made board would look like an open decision forever
            subprocess.run(["rm", "-rf", d])
        raise
    finish_open(quest, board, args)


def write_board(d, quest, board, args):
    src = os.path.abspath(args["html"])
    # The page and everything beside it (images, css) move into the board folder.
    srcdir = os.path.dirname(src)
    for name in os.listdir(srcdir) if args.get("assets") else [os.path.basename(src)]:
        s, t = os.path.join(srcdir, name), os.path.join(d, name)
        if os.path.isdir(s):
            subprocess.run(["cp", "-R", s, t], check=True)
        else:
            subprocess.run(["cp", s, t], check=True)
    os.replace(os.path.join(d, os.path.basename(src)), os.path.join(d, "content.html"))
    pull_outside_files(d, srcdir)
    if args.get("decisions"):
        subprocess.run(["cp", os.path.abspath(args["decisions"]), os.path.join(d, "decisions.json")], check=True)
    json.dump({"id": board, "quest": quest, "title": args.get("title") or board,
               "subtitle": args.get("subtitle", ""), "wrapup": bool(args.get("wrapup")), "created": now()},
              open(os.path.join(d, "board.json"), "w"), indent=2)


LOCAL_REF = re.compile(r"""(\b(?:src|href)\s*=\s*)(["'])([^"'#?]+)([^"']*)\2""", re.I)


def pull_outside_files(d, srcdir):
    """A page often points at files outside its own folder (../shots/after.png). The board only
    holds what was copied into it, so those links broke. Copy each such file into _files/ and point
    the page there. Web urls, data:, anchors and war table paths (/q/..., /b/...) are left alone."""
    page = os.path.join(d, "content.html")
    try:
        text = open(page, encoding="utf-8").read()
    except (OSError, UnicodeDecodeError):
        return
    home = os.path.expanduser("~")

    def fix(m):
        url = m.group(3)
        if re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I):      # http:, data:, mailto:, file: stays
            return m.group(0)
        if url.startswith("/") and not url.startswith(home + "/"):
            return m.group(0)                                 # a war table path
        path = os.path.normpath(url if url.startswith("/") else os.path.join(srcdir, url))
        if not os.path.isfile(path) or os.path.commonpath([path, srcdir]) == srcdir and os.path.exists(os.path.join(d, os.path.relpath(path, srcdir))):
            return m.group(0)                                 # missing, or already beside the page
        name = f"{os.path.basename(os.path.dirname(path))}-{os.path.basename(path)}"
        os.makedirs(os.path.join(d, "_files"), exist_ok=True)
        subprocess.run(["cp", path, os.path.join(d, "_files", name)], check=True)
        return f"{m.group(1)}{m.group(2)}_files/{name}{m.group(4)}{m.group(2)}"

    new = LOCAL_REF.sub(fix, text)
    if new != text:
        open(page, "w", encoding="utf-8").write(new)


def supersede_wrapups(quest, keep):
    """A quest that posts its wrap-up again (a fix, a missing picture) replaces the old page, so the
    guildmaster never sees two. Only an ungraded one goes: a graded page is history. It moves to
    boards-superseded/, out of every list, and can be moved back."""
    bdir = os.path.join(QUESTS, quest, "boards")
    gone = []
    for b in sorted(os.listdir(bdir)):
        bd = os.path.join(bdir, b)
        if b == keep or os.path.exists(os.path.join(bd, "decision.json")):
            continue
        if (load_json_safe(os.path.join(bd, "board.json")) or {}).get("wrapup"):
            os.makedirs(os.path.join(QUESTS, quest, "boards-superseded"), exist_ok=True)
            os.replace(bd, os.path.join(QUESTS, quest, "boards-superseded", b))
            gone.append(b)
    return gone


def finish_open(quest, board, args):
    port = ensure_server()
    url = f"http://127.0.0.1:{port}/b/{quest}/{board}/"
    if args.get("wrapup"):
        for old in supersede_wrapups(quest, board):
            print(f"replaced the earlier wrap-up {old} (moved to boards-superseded/)")
        # The wrap-up is the end of the road: it stays hidden (no grading, not on the docket, no
        # browser tab) until the quest reports done, so it never shows beside an open question.
        record(quest, "working", f"wrap-up posted, shown when the quest reports done: {args.get('title') or board} -> {url}")
    else:
        record(quest, "needs-decision", f"war table ready: {args.get('title') or board} -> {url}")
    open_page(url, args)
    print(f"board id: {board}")
    print(f"now wait for the answer: guild board wait {board} --timeout 3600")



# ── Markdown for pages: plans and long details, readable instead of one grey paragraph ──
# names that read as code in prose: paths, CamelCase (with .members and ()), snake_case, #123
CODE_WORD = (r"(?:[\w.-]*/[\w./-]*[\w/-])|(?:[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)+(?:\.[A-Za-z_]+)*(?:\(\))?)"
             r"|(?:[a-z]+_[a-z0-9_]+)|(?:#\d+)")


def md_inline(text, auto_code=False):
    """Code spans first (kept aside), then bold and links over the whole line, so **bold with
    `code` inside** works."""
    spans = []

    def keep(m):
        spans.append(f"<code>{_esc(m.group(1))}</code>")
        return f"\x00{len(spans) - 1}\x00"
    t = _esc(re.sub(r"`([^`]+)`", keep, text))
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2" target="_blank" rel="noopener">\1</a>', t)
    if auto_code:                                       # names in prose read as code
        t = re.sub(r"(?:^|(?<=[\s(]))(?:" + CODE_WORD + r")(?![\w/])", lambda m: f"<code>{m.group(0)}</code>", t)
    return re.sub(r"\x00(\d+)\x00", lambda m: spans[int(m.group(1))], t)


def md_to_html(md):
    """Enough Markdown for a plan: headings, lists (nested by indent), tables, code blocks, quotes."""
    lines, out, i = md.splitlines(), [], 0
    stack = []                                          # open lists: (indent, tag)

    def close_lists(to=-1):
        while stack and stack[-1][0] > to:
            out.append(f"</li></{stack.pop()[1]}>")

    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            close_lists()
            code, i = [], i + 1
            lang = line.strip()[3:].strip().lower()
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i]); i += 1
            out.append(f'<pre class="mermaid">{_esc(chr(10).join(code))}</pre>' if lang == "mermaid"
                       else f"<pre><code>{_esc(chr(10).join(code))}</code></pre>")
            i += 1
            continue
        if line.strip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1]):
            head = [c.strip() for c in line.strip().strip("|").split("|")]
            rows, i = [], i + 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")]); i += 1
            table = "<table><tr>" + "".join(f"<th>{md_inline(h)}</th>" for h in head) + "</tr>"
            table += "".join("<tr>" + "".join(f"<td>{md_inline(c)}</td>" for c in r) + "</tr>" for r in rows) + "</table>"
            out.append(f'<div class="tablewrap">{table}</div>')
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            close_lists()
            level = min(4, len(m.group(1)) + 1)          # the page title is the h1
            out.append(f"<h{level}>{md_inline(m.group(2))}</h{level}>")
            i += 1
            continue
        m = re.match(r"^(\s*)([-*]|\d+[.)])\s+(.*)", line)
        if m:
            indent, tag = len(m.group(1)), "ol" if m.group(2)[0].isdigit() else "ul"
            if not stack or indent > stack[-1][0]:
                out.append(f"<{tag}><li>"); stack.append((indent, tag))
            else:
                close_lists(indent)
                if stack and stack[-1][0] == indent:
                    out.append("</li><li>")
                else:
                    out.append(f"<{tag}><li>"); stack.append((indent, tag))
            out.append(md_inline(m.group(3)))
            i += 1
            continue
        if line.strip().startswith(">"):
            close_lists()
            out.append(f"<blockquote>{md_inline(line.strip()[1:].strip())}</blockquote>")
            i += 1
            continue
        if not line.strip():
            nxt = next((l for l in lines[i + 1:] if l.strip()), "")
            if not (stack and (nxt.startswith(" ") or re.match(r"^\s*([-*]|\d+[.)])\s", nxt))):
                close_lists()
            i += 1
            continue
        if stack and line.startswith(" "):              # a list item's wrapped line
            out.append(" " + md_inline(line.strip()))
            i += 1
            continue
        close_lists()
        para = [line.strip()]                           # one paragraph: every line up to a blank or a block
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(r"^(\s*([-*]|\d+[.)])\s|#{1,4}\s|\s*\||\s*```|\s*>)", lines[i]):
            para.append(lines[i].strip()); i += 1
        out.append(f"<p>{md_inline(' '.join(para))}</p>")
    close_lists()
    return "\n".join(out)


def detail_html(detail):
    """A long one-line detail becomes short bullets, with names shown as code."""
    detail = detail.strip()
    if not detail:
        return ""
    parts = [p.strip() for p in re.split(r";\s+|(?<=[.!?])\s+(?=[A-Z0-9#`])", detail) if p.strip()]
    if len(detail) > 220 and len(parts) > 2:
        return '<ul class="detail">' + "".join(f"<li>{md_inline(p, auto_code=True)}</li>" for p in parts) + "</ul>"
    return f'<p class="detail">{md_inline(detail, auto_code=True)}</p>'


PLAN_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Approve the plan?</title>
<style>
 body { max-width: 980px; }
 .kicker { font-variant: small-caps; letter-spacing: .08em; color: var(--dim); font-size: 13px; }
 .summary { font-size: 17px; margin: 6px 0 22px; }
 .plan h2 { font-size: 18px; margin: 26px 0 8px; }
 .plan h3 { font-size: 16px; margin: 18px 0 6px; }
 .plan ol > li { margin: 0 0 12px; }
 .plan li li { margin: 3px 0; }
 .plan p { margin: 6px 0; }
 .plan code { overflow-wrap: anywhere; }
 .plan pre code { white-space: pre; }
 .tablewrap { overflow-x: auto; margin: 8px 0 12px; }
 .tablewrap td code { white-space: normal; overflow-wrap: anywhere; }
 .next { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-top: 30px; }
 .next div { background: var(--card); border: 1px solid var(--line); border-radius: 4px; padding: 12px 16px; }
 .next div.go { border-left: 4px solid var(--ok); }
 .next div.change { border-left: 4px solid var(--accent); }
 .next h3 { margin: 0 0 6px; font-size: 15px; }
 .next ol { margin: 0; padding-left: 20px; }
 .hint { color: var(--dim); font-size: 13px; margin-top: 22px; }
 @media (max-width: 700px) { .next { grid-template-columns: 1fr; } }
</style></head><body>
<div class="kicker">__QUEST__ · the scout's map, for your approval</div>
<h1>Approve the plan?</h1>
<p class="summary">__SUMMARY__</p>
<div class="plan">__PLAN__</div>
<h2>What happens next</h2>
<div class="next">
 <div class="go"><h3>If you approve</h3><ol>__IF_GO__</ol></div>
 <div class="change"><h3>If you ask for changes</h3><ol>
  <li>Write what to change in the notes on the right.</li>
  <li>The adventurer updates the plan and puts it here again.</li>
  <li>Nothing is built until you approve.</li></ol></div>
</div>
<p class="hint">The full plan file: <code>__PATH__</code></p>
</body></html>
"""


def cmd_plan(args):
    """The plan phase's approval board: plan.md rendered, and what each answer leads to."""
    quest = args["quest"]
    qdir = os.path.join(QUESTS, quest)
    path = os.path.join(qdir, "plan.md")
    if not os.path.exists(path):
        raise SystemExit(f"guild plan: write the plan to {path} first")
    meta = json.load(open(os.path.join(qdir, "meta.json")))
    md = open(path).read()
    md = re.sub(r"^#\s+.*\n+", "", md, count=1)          # its title is the page's
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import planpage
    import why
    why_card = why.load(quest)
    forced = args.get("shape") if isinstance(args.get("shape"), str) else ""
    if forced and forced not in planpage.SHAPES:
        raise SystemExit(f"guild plan: --shape is one of {', '.join(planpage.SHAPES)}")
    kind = planpage.shape(planpage.split(md), why_card, forced)
    gaps = planpage.missing(md, kind)
    if gaps:
        raise SystemExit(f"guild plan: this is a {kind} plan, and plan.md lacks: "
                         + ", ".join(planpage.TITLES[g] for g in gaps)
                         + ".\nWrite it in these sections (short, plain words; a ```mermaid block draws a diagram):\n\n"
                         + planpage.template(kind))
    if kind != "small" and planpage.needs_picture(planpage.split(md)):
        raise SystemExit("guild plan: the pain is on a screen, and the plan shows none. Put a picture in The pain "
                         "(or Today), the way the guildmaster would see it:\n"
                         "  1. the ticket's own screenshots (Jira: jira_get_issue_images or jira_download_attachments)\n"
                         "  2. the running app, local or staging: guild shot <url> --name before\n"
                         "  3. or draw it: guild draw\n"
                         "Then add ![what to look at](path/to/picture.png) to the section. A picture of the result goes in After this plan.\n"
                         "If no screen can be shown, write a line \"No screen picture: <why>\" in The pain.")
    import impactmap                                # what this will change, by business area, with a level
    if isinstance(args.get("no_impact_map"), str):
        impact_html = f'<p class="lead2 warn">No impact map: {_esc(args["no_impact_map"])}.</p>'
    else:
        problems = impactmap.check(impactmap.load(quest), "plan")
        if problems:
            raise SystemExit(f"guild plan: the plan opens with what it will change, and {os.path.join(qdir, 'impact.json')} is not ready:\n  "
                             + "\n  ".join(problems)
                             + "\nOne row per business area (never per file), each high, medium or low:\n"
                               "  high: a rule's outcome changes (money, permissions, state changes, deleting or migrating data, an API others use)\n"
                               "  medium: a user sees a different behavior, or code nobody touched uses what changed (\"touched\": false)\n"
                               "  low: no behavior change (refactor, tests, docs)\n"
                               "guild impact-map example prints a filled one. Nothing a person or another system would notice? "
                               "guild plan ready \"...\" --no-impact-map \"<why>\"")
        impactmap.snapshot(quest)
        impact_html = impactmap.render(impactmap.load(quest), stage="plan")
    md, pics = plan_pictures(md, qdir, meta)
    import video
    has_video = os.path.exists(os.path.join(qdir, "video.json"))
    if has_video and kind != "full":
        raise SystemExit(f"guild plan: this is a {kind} plan, and a {kind} plan is told on the page: a video is for a full "
                         f"plan whose pain is a story. Delete {os.path.join(qdir, 'video.json')}"
                         + (" (a small plan needs only the steps and how to know it works)." if kind == "small" else
                            ", and show the pain with one picture, a ```mermaid flow or a before and after table."))
    if has_video:                                   # told as a video too: check it now, build it in the background
        spec, err = video.load(os.path.join(qdir, "video.json"))
        errs = [err] if err else video.check(spec, video.bases_for(quest))
        if errs:
            raise SystemExit("guild plan: video.json needs work (guild video spec shows the format):\n  " + "\n  ".join(errs))
        if not os.environ.get("GUILD_VIDEO_NO_BUILD"):
            video.spawn(quest)
    build = meta.get("build_model") or meta.get("model") or "the build model"
    effort = meta.get("build_effort") or ""
    budget = meta.get("budget")
    go = [f"The adventurer restarts on <b>{_esc(build)}</b>{' (' + _esc(effort) + ' effort)' if effort else ''}, in the same conversation.",
          "It builds these steps and runs the acceptance checks.",
          "It runs the trial (an adversarial review, the project's checks and the behaviour check), then opens the PR.",
          "You get a wrap-up page to grade."]
    if budget:
        go.append(f"It stops and asks you if it passes its ${float(budget):g} budget.")
    contract = None
    try:
        contract = json.load(open(os.path.join(qdir, "acceptance.json")))
    except (OSError, ValueError):
        pass
    review = bool(planpage.review_groups(planpage.split(md), kind))
    diagnosis = ""
    if meta.get("kind") == "bug":                       # a bug quest: the diagnosis comes before the fix
        import rootcause
        diagnosis = rootcause.report(quest)
        go.insert(0, "You agree the diagnosis above is the bug, and the fix may start.")
    page = planpage.render(quest, args.get("summary") or "", md, meta, why_card, contract, go,
                           md_to_html, md_inline, path, kind=kind, video=has_video, diagnosis=diagnosis, impact=impact_html)
    decisions = {"questions": [{"id": "choice", "title": "Is the plan clear, and right?", "type": "single", "recommended": "go",
                                "options": [{"id": "go", "label": "Approve", "why": "it is clear and right: build it as planned"},
                                            {"id": "explain", "label": "Explain more", "why": "something is not clear: your questions go back, it answers here"},
                                            {"id": "change", "label": "Change it", "why": "your notes go back; it replans"}]}]}
    decisions["shape"] = kind
    if planpage.explain(planpage.split(md), md, kind, has_video, why_card)["grill"]:
        decisions["questions"][0]["options"].insert(2, {"id": "grill", "label": "Grill me first",
                                                        "why": f"it asks up to {GRILL_ROUNDS} hard questions, one at a time, then replans"})
    if review:
        decisions["review"] = True
    if args.get("board"):                               # redo an open board in place (same id, same question)
        d = board_dir(quest, args["board"])
        copy_pictures(pics, os.path.join(d, "pics"))
        open(os.path.join(d, "content.html"), "w").write(page)
        json.dump(decisions, open(os.path.join(d, "decisions.json"), "w"), indent=2)
        print(f"board {args['board']} redrawn")
        return
    tmp = os.path.join(GUILD_HOME, ".plan-tmp")
    subprocess.run(["rm", "-rf", tmp])
    os.makedirs(tmp, exist_ok=True)
    copy_pictures(pics, os.path.join(tmp, "pics"))
    open(os.path.join(tmp, "page.html"), "w").write(page)
    json.dump(decisions, open(os.path.join(GUILD_HOME, ".plan-decisions.json"), "w"), indent=2)
    args.update(html=os.path.join(tmp, "page.html"), decisions=os.path.join(GUILD_HOME, ".plan-decisions.json"),
                title=f"Approve the plan: {quest}", assets=bool(pics))
    cmd_open(args)


GRILL_ROUNDS = 5


def grill_left(quest):
    """Questions the grill may still ask: after "Grill me first" on the newest plan board, each guild ask
    counts one. None when the quest is not being grilled."""
    bdir = os.path.join(QUESTS, quest, "boards")
    plans = []
    for b in os.listdir(bdir) if os.path.isdir(bdir) else []:
        dec = load_json_safe(os.path.join(bdir, b, "decisions.json")) or {}
        if "shape" in dec:
            plans.append(((load_json_safe(os.path.join(bdir, b, "board.json")) or {}).get("created", ""), b))
    if not plans:
        return None
    newest = max(plans)[1]
    path = os.path.join(bdir, newest, "decision.json")
    answer = (load_json_safe(path) or {}).get("answers", {}).get("choice")
    if answer != "grill":
        return None
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(os.path.getmtime(path)))
    asked = sum(1 for b in os.listdir(bdir)
                if "shape" not in (load_json_safe(os.path.join(bdir, b, "decisions.json")) or {})
                and (load_json_safe(os.path.join(bdir, b, "board.json")) or {}).get("created", "") >= since)
    return max(0, GRILL_ROUNDS - asked)


def plan_pictures(md, qdir, meta):
    """plan.md's ![caption](path) pictures: each file found (absolute, ~, or beside plan.md, or in the
    worktree), renamed under pics/ and the Markdown pointed there. Web links stay as they are."""
    pics = []

    def swap(m):
        cap, src = m.group(1), m.group(2)
        if re.match(r"^(https?:|pics/)", src):
            return m.group(0)
        src_ = os.path.expanduser(src)
        found = next((p for p in ([src_] if os.path.isabs(src_) else
                                  [os.path.join(qdir, src_), os.path.join(meta.get("worktree") or qdir, src_)])
                      if os.path.isfile(p)), None)
        if not found:
            raise SystemExit(f"guild plan: plan.md shows a picture that is not there: {src}")
        base = re.sub(r"[^a-z0-9]+", "-", os.path.splitext(os.path.basename(found))[0].lower()).strip("-") or "picture"
        name = f"{len(pics) + 1:02d}-{base}{os.path.splitext(found)[1].lower() or '.png'}"
        pics.append((found, name))
        return f"![{cap}](pics/{name})"
    import planpage
    return planpage.IMG.sub(swap, md), pics


def copy_pictures(pics, dest):
    if pics:
        os.makedirs(dest, exist_ok=True)
    for src, name in pics:
        subprocess.run(["cp", src, os.path.join(dest, name)], check=True)


FINDINGS_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>__TITLE__</title>
<style> body { max-width: 980px; } .lead2 { color: var(--dim); font-size: 14px; margin: 0 0 10px; }
 .sev.high { color: #c0392b; } .sev.medium { color: #b9770e; } .sev.low { color: var(--dim); }
 .rv-d pre { white-space: pre-wrap; margin: 4px 0; font-size: 13px; }
 html.realm.rm-dark .sev.high { color: #ff7a66; } html.realm.rm-dark .sev.medium { color: #f0b45a; }</style></head><body>
<h1>__TITLE__</h1>
<p class="summary">__SUMMARY__</p>
__REVIEW__
<p class="hint">Nothing is posted anywhere from this page. The points you agree with go back with your answer; a draft
of PR comments is only a draft until you say to post it.</p>
</body></html>
"""
SEVERITY = (("high", "Must fix"), ("medium", "Should fix"), ("low", "Worth a look"))


def cmd_findings(args):
    """A code review's findings as points you mark: Agree, Disagree or Not sure, with your eyes on each.
    findings.json: {"title", "summary", "pr", "findings": [{"file", "line", "summary", "failure_scenario",
    "severity": "high|medium|low", "category", "comment"}]}"""
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import planpage
    spec = json.load(open(args["file"]))
    items = spec.get("findings") or []
    if not items:
        raise SystemExit("guild findings: no findings in " + args["file"])
    esc = _html.escape
    groups = []
    for n, (sev, title) in enumerate([s for s in SEVERITY if any((f.get("severity") or "medium") == s[0] for f in items)], 1):
        points = []
        for i, f in enumerate([f for f in items if (f.get("severity") or "medium") == sev], 1):
            where = f"{f.get('file', '')}" + (f":{f['line']}" if f.get("line") else "")
            detail = (f'<div class="rv-d"><p><span class="sev {sev}">{esc(sev)}</span>'
                      + (f" · {esc(f['category'])}" if f.get("category") else "")
                      + (f" · <code>{esc(where)}</code>" if where else "") + "</p>"
                      + (f"<p><b>When it breaks:</b> {esc(f['failure_scenario'])}</p>" if f.get("failure_scenario") else "")
                      + (f"<p><b>Comment I would leave:</b></p><pre>{esc(f['comment'])}</pre>" if f.get("comment") else "")
                      + "</div>")
            points.append((f"{n}.{i}", f.get("summary", ""), detail))
        groups.append((sev, title, points))
    quest = args.get("quest") or os.environ.get("GUILD_QUEST") or "reviews"
    lead = ("Mark each finding: <b>Agree</b> if you see the same problem, <b>Disagree</b> if it is wrong or not worth it, "
            "<b>Not sure</b> if you want me to show more. A disagree or a doubt asks for a short note.")
    review = planpage.review_html(f"findings:{quest}:{os.path.basename(args['file'])}", groups,
                                  head="My findings, point by point", lead=lead, change="Disagree", label="Findings")
    title = spec.get("title") or "Review findings"
    summary = spec.get("summary") or ""
    if spec.get("pr"):
        summary = (summary + " " if summary else "") + f"PR: {spec['pr']}"
    page = (FINDINGS_PAGE.replace("__TITLE__", esc(title)).replace("__SUMMARY__", md_inline(summary, auto_code=True))
            .replace("__REVIEW__", review))
    decisions = {"questions": [{"id": "next", "title": "What should I do with the points you agree with?", "type": "single",
                                "options": [{"id": "fix", "label": "Fix them", "why": "I fix the agreed points on the branch"},
                                            {"id": "draft", "label": "Draft PR comments", "why": "I write the comments for you to read; nothing is posted until you say so"},
                                            {"id": "explain", "label": "Show me more", "why": "I answer your Not sure points here first"},
                                            {"id": "keep", "label": "Keep as notes", "why": "nothing else happens"}]}],
                 "review": True}
    tmp = os.path.join(GUILD_HOME, ".findings-tmp")
    os.makedirs(tmp, exist_ok=True)
    open(os.path.join(tmp, "page.html"), "w").write(page)
    json.dump(decisions, open(os.path.join(tmp, "decisions.json"), "w"), indent=2)
    args.update(quest=quest, html=os.path.join(tmp, "page.html"), decisions=os.path.join(tmp, "decisions.json"),
                title=title)
    cmd_open(args)


ASK_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>__TITLE__</title>
<style>
 :root { color-scheme: dark light;
   --bg:#0f1117; --card:#161922; --line:#242835; --text:#e6e8ef; --dim:#9aa3b8; --accent:#7aa2f7; }
 @media (prefers-color-scheme: light) {
   :root { --bg:#f6f7fa; --card:#fff; --line:#e2e5ec; --text:#1b1f2a; --dim:#5c6478; --accent:#3a63c8; } }
 * { box-sizing:border-box; }
 body { margin:0; padding:32px 36px 56px; background:var(--bg); color:var(--text);
   font:15px/1.65 ui-sans-serif,-apple-system,"Segoe UI",Roboto,sans-serif; }
 h1 { font-size:22px; margin:0 0 10px; max-width:70ch; }
 p.detail { margin:0 0 26px; max-width:74ch; }
 ul.detail { margin:0 0 26px; padding-left:20px; max-width:74ch; }
 ul.detail li { margin:0 0 6px; }
 code { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:.88em; }
 .opt { background:var(--card); border:1px solid var(--line); border-left:3px solid var(--accent);
   border-radius:10px; padding:14px 16px; margin-bottom:10px; max-width:70ch; }
 .opt .id { font-family:ui-monospace,monospace; font-size:11px; color:var(--accent);
   text-transform:uppercase; letter-spacing:.06em; }
 .opt .label { font-weight:600; margin:2px 0 4px; }
 .opt .why { color:var(--dim); font-size:14px; white-space:pre-wrap; }
 .opt.suggested { border-left-color:#e0af68; }
 .opt.suggested .id { color:#e0af68; }
 .hint { color:var(--dim); font-size:13px; margin-top:28px; border-top:1px solid var(--line); padding-top:14px; }
 .pics { display:grid; grid-template-columns:repeat(auto-fit, minmax(280px, 1fr)); gap:14px; margin:0 0 26px; }
 .pics figure { margin:0; }
 .pics img { display:block; width:100%; height:auto; border:1px solid var(--line); border-radius:8px; background:#fff; }
 .pics figcaption { color:var(--dim); font-size:13px; margin-top:6px; }
</style></head><body>
<h1>__QUESTION__</h1>
__DETAIL__
__PICTURES__
__OPTIONS__
<p class="hint">Choose in the panel (beside this page, or below it on a narrow window). Notes and screenshots go there too.</p>
</body></html>
"""


def _esc(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def cmd_ask(args):
    """Turn a plain question into a board: page, decision file, browser, all in one call."""
    question = args["question"]
    left = grill_left(args["quest"]) if args.get("quest") else None
    if left == 0:
        raise SystemExit(f"guild ask: the grill's {GRILL_ROUNDS} questions are used. Write what you learned into plan.md "
                         "and run guild plan ready again.")
    options = []
    raw = args.get("option") or []
    if isinstance(raw, str):
        raw = [raw]
    for item in raw:
        # "id=Label" or "id=Label: why this one"
        ident, _, rest = item.partition("=")
        label, _, why = rest.partition(":")
        options.append({"id": ident.strip(), "label": label.strip() or ident.strip(), "why": why.strip()})

    blocks = []
    for o in options:
        suggested = " suggested" if o["id"] == args.get("recommend") else ""
        why = f'<div class="why">{md_inline(o["why"], auto_code=True)}</div>' if o["why"] else ""
        blocks.append(f'<div class="opt{suggested}"><div class="id">{_esc(o["id"])}'
                      f'{" · suggested" if suggested else ""}</div>'
                      f'<div class="label">{_esc(o["label"])}</div>{why}</div>')
    detail = detail_html(args.get("detail") or "")

    # A picture the question talks about has to be on the board, not only named in the text.
    pics = args.get("image") or []
    if isinstance(pics, str):
        pics = [pics]
    if not pics:
        spoken = " ".join([question, args.get("detail") or ""] + [o["label"] + " " + o["why"] for o in options])
        named = re.findall(r"[^\s\"'`()]+\.(?:png|jpe?g|webp|gif|svg)\b", spoken, re.I)
        if named:
            raise SystemExit(f"guild ask: the text names a picture ({named[0]}) but the board would show none. "
                             f"Pass it: --image \"<path>=<caption>\" (repeat for more). The guildmaster judges a screen by seeing it.")

    tmp = os.path.join(GUILD_HOME, ".ask-tmp")
    subprocess.run(["rm", "-rf", tmp])
    os.makedirs(os.path.join(tmp, "pics"), exist_ok=True)
    figures = []
    for n, item in enumerate(pics, 1):
        src, _, caption = item.partition("=")
        src = os.path.expanduser(src.strip())
        if not os.path.isfile(src):
            raise SystemExit(f"guild ask: --image not found: {src}")
        ext = os.path.splitext(src)[1].lower() or ".png"
        name = f"{n:02d}-{re.sub(r'[^a-z0-9]+', '-', os.path.splitext(os.path.basename(src))[0].lower()).strip('-') or 'picture'}{ext}"
        subprocess.run(["cp", src, os.path.join(tmp, "pics", name)], check=True)
        caption = caption.strip()
        cap = f"<figcaption>{md_inline(caption, auto_code=True)}</figcaption>" if caption else ""
        figures.append(f'<figure><img src="pics/{name}" alt="{_esc(caption)}">{cap}</figure>')
    pictures = f'<div class="pics">{"".join(figures)}</div>' if figures else ""

    page = (ASK_PAGE.replace("__TITLE__", _esc(args.get("title") or question[:60]))
            .replace("__QUESTION__", _esc(question))
            .replace("__DETAIL__", detail)
            .replace("__PICTURES__", pictures)
            .replace("__OPTIONS__", "\n".join(blocks)))

    question_id = "choice"
    decisions = {"questions": [{
        "id": question_id,
        "title": question,
        "detail": args.get("detail", ""),
        "type": "single" if options else "text",
        "recommended": args.get("recommend"),
        "options": [{"id": o["id"], "label": o["label"], "why": o["why"]} for o in options],
    }]}

    page_path, dec_path = os.path.join(tmp, "page.html"), os.path.join(tmp, "decisions.json")
    with open(page_path, "w") as f:
        f.write(page)
    with open(dec_path, "w") as f:
        json.dump(decisions, f, indent=2)

    args["html"], args["decisions"] = page_path, dec_path
    if figures:
        args["assets"] = True                     # the pics folder travels with the page
    args.setdefault("title", question[:60])
    cmd_open(args)


def cmd_wait(args):
    d = board_dir(args["quest"], args["id"])
    dec = os.path.join(d, "decision.json")
    deadline = time.time() + float(args.get("timeout") or 3600)
    while time.time() < deadline:
        if os.path.exists(dec):
            print(open(dec).read())
            return
        time.sleep(2)
    print(json.dumps({"timeout": True}))


def main():
    argv = sys.argv[1:]
    if not argv:
        raise SystemExit(__doc__)
    cmd, rest = argv[0], argv[1:]
    if cmd == "due":
        due_boards()
        return
    if cmd == "sweep":
        sweep()
        return
    if cmd == "next":                   # guild next: the one most urgent thing, in full
        print(next_text(), end="")
        return
    if cmd == "standing":               # guild sweep: the four sections, every open question first
        print(standing_text(rest[0] if rest else None), end="")
        return
    if cmd == "questions":              # guild close: exit 1 while a question is neither answered nor snoozed
        due = [i for i in open_questions(rest[0]) if i["due"]]
        for i in due:
            print(f"  #{i['board']}  {i['title']}")
        raise SystemExit(1 if due else 0)
    if cmd == "snooze":                 # guild ask snooze <slug> <id> --until 7d|YYYY-MM-DD [--note T]
        quest, board = rest[0], rest[1]
        flags = dict(zip(rest[2::2], rest[3::2]))
        until = until_date(flags.get("--until", ""))
        if not os.path.exists(os.path.join(board_dir(quest, board), "board.json")):
            raise SystemExit(f"guild: no board {board} in quest {quest}")
        if os.path.exists(os.path.join(board_dir(quest, board), "decision.json")):
            raise SystemExit(f"guild: board {board} is already answered")
        hold_board(quest, board, until, flags.get("--note", ""))
        print(f"snoozed until {until}: it comes back on the docket that day")
        return
    if cmd == "answer":                 # guild ask answer <slug> <id> "<your words>" [--pick OPTION]
        quest, board, words = rest[0], rest[1], rest[2] if len(rest) > 2 else ""
        flags = dict(zip(rest[3::2], rest[4::2]))
        d = board_dir(quest, board)
        if not os.path.exists(os.path.join(d, "board.json")):
            raise SystemExit(f"guild: no board {board} in quest {quest}")
        if os.path.exists(os.path.join(d, "decision.json")):
            raise SystemExit(f"guild: board {board} is already answered")
        qs = board_questions(d, json.load(open(os.path.join(d, "board.json"))))
        answers = {}
        if flags.get("--pick"):
            if not qs:
                raise SystemExit("guild: this board has no options; give your answer as words only")
            answers[qs[0]["id"]] = flags["--pick"]
        elif len(qs) == 1 and qs[0].get("type") == "text":
            answers[qs[0]["id"]] = words
        if not words.strip() and not answers:
            raise SystemExit("guild: an answer needs your words or --pick")
        answer_board(quest, board, {"answers": answers, "message": words})
        print(f"answered and recorded as a decision in {quest}/decisions.md")
        return
    if cmd == "agent":                  # guild wartable install|uninstall|status
        if sys.platform != "darwin":
            raise SystemExit("guild wartable: the login agent is for macOS (launchd)")
        print(agent(rest[0] if rest else "status"))
        return
    if cmd == "daemon":
        serve()
        with open(os.path.join(GUILD_HOME, ".wartable-pid"), "w") as f:
            f.write(str(os.getpid()))
        while True:
            time.sleep(3600)
    args, key = {}, None
    positional = []
    for token in rest:
        if token.startswith("--"):
            key = token[2:].replace("-", "_")
            if not isinstance(args.get(key), list):  # keep what a repeated flag collected
                args[key] = True
            if key in ("no_open", "assets", "wrapup"):  # switches: never swallow the next word
                key = None
        elif key:
            if key in ("option", "image"):
                if not isinstance(args.get(key), list):
                    args[key] = []
                args[key].append(token)
            else:
                args[key] = token
            key = None
        else:
            positional.append(token)
    if cmd == "open":
        args["quest"] = positional[0] if positional else None
        if len(positional) > 1:
            args["id"] = positional[1]
        return cmd_open(args)
    if cmd == "plan":
        args["quest"] = positional[0]
        args["summary"] = positional[1] if len(positional) > 1 else ""
        return cmd_plan(args)
    if cmd == "findings":
        args["file"] = positional[0]
        return cmd_findings(args)
    if cmd == "ask":
        args["quest"] = positional[0]
        args["question"] = positional[1]
        return cmd_ask(args)
    if cmd == "wait":
        args["quest"], args["id"] = positional[0], positional[1]
        return cmd_wait(args)
    if cmd == "list":
        for m in list_boards():
            print(f'{"answered" if m["answered"] else "waiting "}  {m["quest"]:<24} {m["id"]:<10} {m.get("title", "")}')
        return
    if cmd == "url":
        port = running_port()
        print(f"http://127.0.0.1:{port}/" if port else "war table is not running")
        return
    raise SystemExit(f"wartable: unknown command {cmd}")


if __name__ == "__main__":
    main()

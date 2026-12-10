#!/usr/bin/env python3
"""Call it a day: what the guild did today, as one page.

  day.py --json                                   today's facts as JSON (for the skill)
  day.py [--summary-file F] [--big SLUG] [--no-open]
                                                  write ~/.guild/day.html and open it

Only today. The page is overwritten on every run; no past day is kept.

A quest belongs to the day when events.log has a line for it on that date. The page holds:
the day in short (written by the call-it-a-day skill), the big feature, every quest that
shipped or moved, the business rules that changed (before and after, from rules.json and
impact.json), the decisions taken, and what is still open for tomorrow.
"""
import argparse
import html
import json
import os
import re
import subprocess
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eventlog  # noqa: E402
import ledger  # noqa: E402

GUILD_HOME = ledger.GUILD_HOME
# events.log names that are not quests
NOT_QUESTS = {"mail", "quartermaster", "jira", "lessons", "fleet", "guild", "war-table", "sketch"}
OPEN_STATES = {"needs-decision", "blocked", "failed", "working", "planned", "stopped"}
PR_URL = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+")


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def day_events(day):
    """events.log lines of one day, grouped by quest: {slug: [(time, kind, note)]}."""
    out = {}
    for line in eventlog.lines():
        parts = line.rstrip("\n").split("\t")
        if len(parts) < 3 or not parts[0].startswith(day):
            continue
        slug, kind, note = parts[1], parts[2], (parts[3] if len(parts) > 3 else "")
        if slug in NOT_QUESTS or not slug:
            continue
        out.setdefault(slug, []).append((parts[0][11:16], kind, note))
    return out


def quest_dir(slug):
    """Live folder, or the newest archive folder of that slug."""
    live = os.path.join(ledger.QUESTS, slug)
    if os.path.isfile(os.path.join(live, "meta.json")):
        return live
    if os.path.isdir(ledger.ARCHIVE):
        hits = sorted(n for n in os.listdir(ledger.ARCHIVE)
                      if (n == slug or re.fullmatch(re.escape(slug) + r"-\d{14}", n))
                      and os.path.isfile(os.path.join(ledger.ARCHIVE, n, "meta.json")))
        if hits:
            return os.path.join(ledger.ARCHIVE, hits[-1])
    return None


def title_of(d, slug):
    """The wrap-up title when there is one, else the first real line of the brief."""
    boards = os.path.join(d, "boards")
    if os.path.isdir(boards):
        for b in sorted(os.listdir(boards), reverse=True):
            meta = read_json(os.path.join(boards, b, "board.json"), {})
            if isinstance(meta, dict) and meta.get("wrapup") and meta.get("title"):
                return meta["title"]
    for line in read_text(os.path.join(d, "brief.md")).splitlines():
        line = re.sub(r"^(intent|goal|summary)\s*:\s*", "", line.strip().lstrip("#").strip(), flags=re.I)
        if not line or line.endswith(":") or line.lower() in ("intent", "goal", "summary") \
                or line.lower().startswith(("quest type", "ticket")):
            continue
        line = re.split(r"(?<=[.!?])\s", line)[0]
        return line if len(line) <= 110 else line[:107].rsplit(" ", 1)[0] + "..."
    return slug


def rules_of(d, slug):
    """Business rules that changed: rules.json first, then impact rows that say what it was before."""
    out = []
    for r in (read_json(os.path.join(d, "rules.json"), {}) or {}).get("rules", []) or []:
        if isinstance(r, dict) and r.get("after"):
            out.append({"quest": slug, "area": r.get("area", ""), "before": r.get("before", ""),
                        "after": r["after"], "why": r.get("why", ""), "level": r.get("level", ""), "source": "rules"})
    seen = {(x["area"], x["after"]) for x in out}
    for r in (read_json(os.path.join(d, "impact.json"), {}) or {}).get("rows", []) or []:
        if not isinstance(r, dict) or not r.get("after") or not str(r.get("before") or "").strip():
            continue
        if (r.get("area", ""), r["after"]) in seen:
            continue
        out.append({"quest": slug, "area": r.get("area", ""), "before": r["before"], "after": r["after"],
                    "why": r.get("who", ""), "level": r.get("level", ""), "source": "impact"})
    return out


def decisions_on(d, slug, day):
    """Boards of this quest answered on that day: what was asked and what was picked."""
    out, boards = [], os.path.join(d, "boards")
    if not os.path.isdir(boards):
        return out
    for b in sorted(os.listdir(boards)):
        dec = os.path.join(boards, b, "decision.json")
        if not os.path.isfile(dec) or date.fromtimestamp(os.path.getmtime(dec)).isoformat() != day:
            continue
        answer = read_json(dec, {}) or {}
        title = (read_json(os.path.join(boards, b, "board.json"), {}) or {}).get("title", b)
        asked = (read_json(os.path.join(boards, b, "decisions.json"), {}) or {}).get("questions", []) or []
        for qu in asked or [{"id": "", "title": title}]:
            picked = (answer.get("answers") or {}).get(qu.get("id"), "")
            if isinstance(picked, list):
                picked = ", ".join(map(str, picked))
            rec = qu.get("recommended")
            labels = {str(o.get("id")): o.get("label", "") for o in qu.get("options", []) or [] if isinstance(o, dict)}
            if picked or answer.get("message"):
                out.append({"quest": slug, "question": qu.get("title", title), "picked": picked,
                            "picked_label": labels.get(str(picked), ""), "recommended": rec,
                            "recommended_label": labels.get(str(rec), ""),
                            "overruled": bool(rec and picked and picked != rec), "message": answer.get("message", "")})
    return out


def collect(day):
    quests, rules, decisions = [], [], []
    for slug, evs in sorted(day_events(day).items()):
        d = quest_dir(slug)
        if not d:
            continue
        try:
            q = ledger.load(d)
        except (OSError, ValueError):
            continue
        notes = " ".join(n for _, _, n in evs) + " " + q.get("note", "")
        pr = PR_URL.search(notes + " " + read_text(os.path.join(d, "pr-body.md")))
        impact = (read_json(os.path.join(d, "impact.json"), {}) or {}).get("rows", []) or []
        r = rules_of(d, slug)
        rules += r
        decisions += decisions_on(d, slug, day)
        quests.append({
            "slug": slug, "title": title_of(d, slug), "state": q.get("state", "?"), "note": q.get("note", ""),
            "shipped": q.get("state") in ("done", "closed"),
            "ticket": q["meta"].get("ticket", ""), "repo": os.path.basename(q["meta"].get("repo", "") or ""),
            "pr": pr.group(0) if pr else "", "cost": round(q.get("cost") or 0, 2), "trial": q.get("trial", ""),
            "first": evs[0][0], "last": evs[-1][0], "events": len(evs),
            "high": sum(1 for x in impact if isinstance(x, dict) and x.get("level") == "high"),
            "areas": [x.get("area", "") for x in impact if isinstance(x, dict)][:6],
            "rules": len(r)})
    shipped = [q for q in quests if q["shipped"]]
    big = max(shipped or quests, key=lambda q: (q["high"], q["rules"], q["cost"]), default=None)
    still_open = [q for q in quests if not q["shipped"] and q["state"] in OPEN_STATES]
    return {"date": day, "quests": quests, "rules": rules, "decisions": decisions,
            "big": big["slug"] if big else "", "open": [q["slug"] for q in still_open],
            "totals": {"quests": len(quests), "shipped": len(shipped), "rules": len(rules),
                       "decisions": len(decisions), "cost": round(sum(q["cost"] for q in quests), 2)}}


# ── the page ─────────────────────────────────────────────────────────────────
# The guild look: the same theme.css and realm.css the war table serves, inlined so the file opens on its own.

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")

CSS = """
html:root body{max-width:1000px}
.sub{color:var(--dim);margin:2px 0 18px}
.stats{display:flex;flex-wrap:wrap;gap:10px;margin:0 0 8px}
.stat{background:linear-gradient(180deg,#241d2b,#17121c);border:1px solid var(--line);border-radius:6px;padding:10px 16px;min-width:120px}
.stat b{display:block;font-size:26px;color:var(--accent)}.stat small{color:var(--dim);font-variant:small-caps;letter-spacing:.04em}
.card{background:linear-gradient(180deg,#241d2b,#17121c);border:1px solid var(--line);border-radius:6px;padding:14px 18px;margin:0 0 10px}
.short dl{display:grid;grid-template-columns:150px 1fr;gap:8px 16px;margin:0}
.short dt{font-variant:small-caps;letter-spacing:.04em;color:var(--accent)}.short dd{margin:0}
.short dd.ba{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.ba>div{border-left:3px solid #9a8b72;padding:2px 10px}.ba>div.after{border-left-color:var(--ok)}
.ba b{font-variant:small-caps;display:block;color:var(--dim);font-weight:normal}
.big{border-color:var(--accent)}.big h3{margin:0 0 6px;font-size:20px;color:var(--text)}
.meta{font-size:13px;color:var(--dim)}
.rule h3,.dec h3{margin:0 0 6px;font-size:16px;color:var(--text);font-variant:normal;text-transform:none;letter-spacing:0}
.rule h3::before,.dec h3::before{content:none;display:none}
.tag{font-size:11px;text-transform:uppercase;letter-spacing:.06em;border:1px solid currentColor;border-radius:999px;padding:0 7px;margin-left:6px;color:var(--dim)}
.tag.high{color:var(--bad)}.tag.medium{color:var(--warn)}.tag.low,.tag.ok{color:var(--ok)}
table.q{width:100%;border-collapse:collapse}.q td,.q th{text-align:left;vertical-align:top;padding:8px 10px;border-bottom:1px solid var(--line);font-size:14.5px}
.q th{font-variant:small-caps;color:var(--dim);font-weight:normal}
.choice{font-size:15px}.choice b{color:var(--accent)}
.empty{color:var(--dim);font-style:italic}
a{color:var(--accent)}
@media(max-width:640px){.short dl,.short dd.ba,.ba{grid-template-columns:1fr}}
"""

LABELS = [("focus", "Today's focus"), ("big", "Big feature"), ("change", "What changed"),
          ("open", "Still open"), ("risk", "Watch out")]


def e(t):
    return html.escape(str(t or ""))


def theme():
    out = []
    for name in ("theme.css", "realm.css"):
        out.append(read_text(os.path.join(WEB, name)))
    return "\n".join(out)


def link(q):
    bits = []
    if q["ticket"]:
        bits.append(e(q["ticket"]))
    if q["pr"]:
        bits.append(f'<a href="{e(q["pr"])}">PR #{e(q["pr"].rsplit("/", 1)[-1])}</a>')
    return " · ".join(bits)


def summary_html(summary):
    """The skill writes labelled lines: 'Focus: ...', 'Big: ...', 'Change: before X | now Y', 'Open: ...', 'Risk: ...'.
    Unlabelled lines are shown as they are."""
    rows = []
    for line in summary.splitlines():
        line = line.strip().lstrip("-*• ").strip()
        if not line:
            continue
        m = re.match(r"(focus|big|change|open|risk)\s*:\s*(.+)$", line, re.I)
        key, text = (m.group(1).lower(), m.group(2)) if m else ("", line)
        label = dict(LABELS).get(key, "")
        ba = re.match(r"before\s*:?\s*(.+?)\s*\|\s*now\s*:?\s*(.+)$", text, re.I) if key == "change" else None
        if ba:
            rows.append(f'<dt>{e(label)}</dt><dd class="ba"><div><b>Before</b>{e(ba.group(1))}</div>'
                        f'<div class="after"><b>Now</b>{e(ba.group(2))}</div></dd>')
        else:
            rows.append(f'<dt>{e(label)}</dt><dd>{e(text)}</dd>')
    return '<div class="card short"><dl>' + "".join(rows) + '</dl></div>'


def decision_html(x):
    asked = re.sub(r"[:\s]+$", "", x["question"])
    chosen = x.get("picked_label") or x.get("picked") or ""
    h = f'<div class="card dec"><h3>{e(asked)}</h3>'
    if chosen:
        h += f'<div class="choice">You chose: <b>{e(chosen)}</b>'
        if x.get("overruled"):
            rec = x.get("recommended_label") or x.get("recommended")
            h += f' <span class="tag high">against the advice: {e(rec)}</span>'
        elif x.get("recommended"):
            h += ' <span class="tag ok">same as the advice</span>'
        h += '</div>'
    if x.get("message"):
        h += f'<div class="meta">Your note: {e(x["message"][:240])}</div>'
    return h + f'<div class="meta">Quest: {e(x["quest"])}</div></div>'


def page(data, summary=""):
    t, by = data["totals"], {q["slug"]: q for q in data["quests"]}
    h = ['<!doctype html><html lang="en" class="realm rm-dark"><head><meta charset="utf-8">'
         '<meta name="viewport" content="width=device-width,initial-scale=1">'
         f'<title>Call it a day: {e(data["date"])}</title><style>{theme()}\n{CSS}</style></head><body>',
         f'<h1>Call it a day: {e(data["date"])}</h1>'
         '<p class="sub">What the guild did today, the rules that changed, and what is left for tomorrow.</p>',
         '<div class="stats">' + "".join(f'<div class="stat"><b>{v}</b><small>{k}</small></div>' for k, v in (
             ("quests touched", t["quests"]), ("shipped", t["shipped"]), ("rules changed", t["rules"]),
             ("decisions", t["decisions"]), ("cost", f'${t["cost"]:.2f}'))) + '</div>']
    if summary.strip():
        h.append('<h2>The day in short</h2>' + summary_html(summary))
    big = by.get(data["big"])
    if big:
        areas = ", ".join(e(a) for a in big["areas"] if a)
        h.append('<h2>Big feature</h2><div class="card big">'
                 f'<h3>{e(big["title"])}</h3><div class="meta">{e(big["slug"])} · {e(big["state"])}'
                 + (f' · {link(big)}' if link(big) else "") + '</div>'
                 + (f'<p>Touches: {areas}</p>' if areas else "") + '</div>')
    h.append('<h2>Main changes</h2>')
    if data["quests"]:
        h.append('<div class="card"><table class="q"><tr><th>Quest</th><th>State</th><th>Links</th><th>Cost</th></tr>')
        for q in sorted(data["quests"], key=lambda q: (not q["shipped"], q["slug"])):
            tag = "ok" if q["shipped"] else "medium"
            h.append(f'<tr><td>{e(q["title"])}<div class="meta">{e(q["slug"])}'
                     + (f' · {e(q["repo"])}' if q["repo"] else "") + '</div></td>'
                     f'<td><span class="tag {tag}">{e(q["state"])}</span>'
                     + (f'<div class="meta">trial: {e(q["trial"])}</div>' if q["trial"] else "") + '</td>'
                     f'<td>{link(q) or "-"}</td><td>${q["cost"]:.2f}</td></tr>')
        h.append('</table></div>')
    else:
        h.append('<p class="empty">No quest moved today.</p>')
    h.append('<h2>Business rules: before and after</h2>')
    if data["rules"]:
        order = {"high": 0, "medium": 1, "low": 2}
        for r in sorted(data["rules"], key=lambda r: (order.get(r["level"], 3), r["quest"])):
            lvl = f'<span class="tag {e(r["level"])}">{e(r["level"])}</span>' if r["level"] else ""
            h.append(f'<div class="card rule"><h3>{e(r["area"])}{lvl}</h3>'
                     f'<div class="ba" style="display:grid;grid-template-columns:1fr 1fr;gap:10px">'
                     f'<div><b>Before</b>{e(r["before"]) or "-"}</div><div class="after"><b>Now</b>{e(r["after"])}</div></div>'
                     f'<div class="meta">' + (f'Who or why: {e(r["why"])} · ' if r["why"] else "")
                     + f'Quest: {e(r["quest"])}</div></div>')
    else:
        h.append('<p class="empty">No business rule changed today.</p>')
    h.append('<h2>Decisions you made</h2>')
    h.append("".join(decision_html(x) for x in data["decisions"]) if data["decisions"]
             else '<p class="empty">No decision was taken today.</p>')
    h.append('<h2>Still open for tomorrow</h2>')
    if data["open"]:
        h.append("".join(f'<div class="card"><b>{e(by[s]["title"])}</b> <span class="tag medium">{e(by[s]["state"])}</span>'
                         + (f'<div class="meta">{e(by[s]["note"][:200])}</div>' if by[s]["note"] else "") + '</div>'
                         for s in data["open"]))
    else:
        h.append('<p class="empty">Nothing left open.</p>')
    h.append('</body></html>')
    return "\n".join(h)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="guild day", description="Call it a day: the day's work as one page.")
    ap.add_argument("--json", action="store_true", help="print the day's facts as JSON and stop")
    ap.add_argument("--summary-file", help="a short text for 'The day in short'")
    ap.add_argument("--big", help="the quest slug to show as the big feature")
    ap.add_argument("--no-open", action="store_true", help="write the page but do not open it")
    a = ap.parse_args(argv)
    today = date.today().isoformat()
    data = collect(today)
    if a.big:
        if a.big not in {q["slug"] for q in data["quests"]}:
            sys.exit(f"guild day: {a.big} did not move today")
        data["big"] = a.big
    if a.json:
        print(json.dumps(data, indent=2))
        return
    summary = read_text(a.summary_file) if a.summary_file else ""
    path = os.path.join(GUILD_HOME, "day.html")   # one page, today only, overwritten each run
    with open(path, "w", encoding="utf-8") as f:
        f.write(page(data, summary))
    try:
        import artifacts  # noqa: E402
        artifacts.register_day(path, today)
    except Exception:
        pass
    print(path)
    if not a.no_open and sys.platform == "darwin":
        subprocess.run(["open", path], check=False)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Call it a day: what the guild did today, as one page.

  day.py [--date YYYY-MM-DD] --json                      the day's facts as JSON (for the skill)
  day.py [--date YYYY-MM-DD] [--summary-file F] [--big SLUG] [--no-open]
                                                         write ~/.guild/days/<date>.html and open it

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
SHIPPED = {"done", "closed", "trial-pass", "trial-skip", "wrapup", "graded"}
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
            rec = qu.get("recommended")
            if picked or answer.get("message"):
                out.append({"quest": slug, "question": qu.get("title", title), "picked": picked, "recommended": rec,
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
        kinds = {k for _, k, _ in evs}
        notes = " ".join(n for _, _, n in evs) + " " + q.get("note", "")
        pr = PR_URL.search(notes + " " + read_text(os.path.join(d, "pr-body.md")))
        impact = (read_json(os.path.join(d, "impact.json"), {}) or {}).get("rows", []) or []
        r = rules_of(d, slug)
        rules += r
        decisions += decisions_on(d, slug, day)
        quests.append({
            "slug": slug, "title": title_of(d, slug), "state": q.get("state", "?"), "note": q.get("note", ""),
            "shipped": bool(kinds & SHIPPED) or q.get("state") in ("done", "closed"),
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

CSS = """body{margin:0;background:#f6f4ef;color:#1d1b17;font:16px/1.55 system-ui,-apple-system,sans-serif}
main{max-width:1040px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:28px;margin:0}h2{font-size:19px;margin:34px 0 10px;border-bottom:2px solid #d9d3c4;padding-bottom:6px}
.sub{color:#6b6457;margin:4px 0 18px}
.stats{display:flex;flex-wrap:wrap;gap:10px}.stat{background:#fff;border:1px solid #ddd6c6;border-radius:8px;padding:10px 16px;min-width:110px}
.stat b{display:block;font-size:24px}.stat small{color:#6b6457}
.short{background:#fff;border-left:5px solid #2f6f5e;padding:12px 16px;border-radius:6px;white-space:pre-wrap}
.big{background:#1f3b34;color:#f3efe4;border-radius:10px;padding:18px 20px}.big h3{margin:0 0 6px;font-size:21px}.big a{color:#9fe0c9}
.big .areas{margin-top:8px;color:#cfe5dc;font-size:14px}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #ddd6c6;border-radius:8px;overflow:hidden}
th,td{text-align:left;vertical-align:top;padding:9px 11px;border-bottom:1px solid #ece6d8;font-size:14.5px}
th{background:#efe9dc;font-size:13px;text-transform:uppercase;letter-spacing:.03em;color:#5b5446}
td.before{background:#fbeeee}td.after{background:#eaf6ef}
.lvl{display:inline-block;font-size:12px;border-radius:10px;padding:1px 8px;background:#eee}
.lvl.high{background:#f6d0cc;color:#7a1f12}.lvl.medium{background:#f8e7bf;color:#6b4b00}.lvl.low{background:#dcefe3;color:#1f5b3f}
.state{font-size:12px;border-radius:10px;padding:1px 8px;background:#e7e2d6}.state.ok{background:#d8efe1}
.muted{color:#6b6457}a{color:#1f5f8b}ul{margin:6px 0;padding-left:22px}
"""


def e(t):
    return html.escape(str(t or ""))


def link(q):
    bits = []
    if q["ticket"]:
        bits.append(e(q["ticket"]))
    if q["pr"]:
        bits.append(f'<a href="{e(q["pr"])}">PR #{e(q["pr"].rsplit("/", 1)[-1])}</a>')
    return " · ".join(bits)


def page(data, summary=""):
    t, by = data["totals"], {q["slug"]: q for q in data["quests"]}
    h = [f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
         f'<title>Call it a day: {e(data["date"])}</title><style>{CSS}</style></head><body><main>',
         f'<h1>Call it a day: {e(data["date"])}</h1><p class="sub">What the guild did today, the rules that changed, and what is left for tomorrow.</p>',
         '<div class="stats">'
         + "".join(f'<div class="stat"><b>{v}</b><small>{k}</small></div>' for k, v in (
             ("quests touched", t["quests"]), ("shipped", t["shipped"]), ("rules changed", t["rules"]),
             ("decisions", t["decisions"]), ("cost", f'${t["cost"]:.2f}')))
         + '</div>']
    if summary.strip():
        h.append(f'<h2>The day in short</h2><div class="short">{e(summary.strip())}</div>')
    big = by.get(data["big"])
    if big:
        areas = ", ".join(e(a) for a in big["areas"] if a)
        h.append('<h2>Big feature</h2><div class="big">'
                 f'<h3>{e(big["title"])}</h3><div>{e(big["slug"])} · {e(big["state"])}'
                 + (f' · {link(big)}' if link(big) else "") + '</div>'
                 + (f'<div class="areas">Touches: {areas}</div>' if areas else "") + '</div>')
    if not data["quests"]:
        h.append('<h2>Main changes</h2><p class="muted">No quest moved today.</p>')
    else:
        h.append('<h2>Main changes</h2><table><tr><th>Quest</th><th>State</th><th>Links</th><th>Cost</th></tr>')
        for q in sorted(data["quests"], key=lambda q: (not q["shipped"], q["slug"])):
            ok = " ok" if q["shipped"] else ""
            h.append(f'<tr><td><b>{e(q["title"])}</b><br><span class="muted">{e(q["slug"])}'
                     + (f' · {e(q["repo"])}' if q["repo"] else "") + f'</span></td>'
                     f'<td><span class="state{ok}">{e(q["state"])}</span>'
                     + (f'<br><span class="muted">trial: {e(q["trial"])}</span>' if q["trial"] else "") + '</td>'
                     f'<td>{link(q) or "-"}</td><td>${q["cost"]:.2f}</td></tr>')
        h.append('</table>')
    h.append('<h2>Business rules: before and after</h2>')
    if data["rules"]:
        h.append('<table><tr><th>Area</th><th>Before</th><th>After</th><th>Why / who</th></tr>')
        order = {"high": 0, "medium": 1, "low": 2}
        for r in sorted(data["rules"], key=lambda r: (order.get(r["level"], 3), r["quest"])):
            lvl = f' <span class="lvl {e(r["level"])}">{e(r["level"])}</span>' if r["level"] else ""
            h.append(f'<tr><td><b>{e(r["area"])}</b>{lvl}<br><span class="muted">{e(r["quest"])}</span></td>'
                     f'<td class="before">{e(r["before"]) or "-"}</td><td class="after">{e(r["after"])}</td>'
                     f'<td>{e(r["why"]) or "-"}</td></tr>')
        h.append('</table>')
    else:
        h.append('<p class="muted">No business rule changed today (no rules.json or impact rows with a before).</p>')
    h.append('<h2>Decisions you made</h2>')
    if data["decisions"]:
        h.append('<ul>' + "".join(
            f'<li><b>{e(x["question"])}</b>: {e(x["picked"]) or "answered"}'
            + (' <span class="lvl high">you overruled the advice</span>' if x.get("overruled") else "")
            + (f'<br><span class="muted">{e(x["message"][:240])}</span>' if x.get("message") else "")
            + f' <span class="muted">({e(x["quest"])})</span></li>' for x in data["decisions"]) + '</ul>')
    else:
        h.append('<p class="muted">No decision was taken today.</p>')
    h.append('<h2>Still open for tomorrow</h2>')
    if data["open"]:
        h.append('<ul>' + "".join(
            f'<li><b>{e(by[s]["title"])}</b> <span class="state">{e(by[s]["state"])}</span>'
            + (f' <span class="muted">{e(by[s]["note"][:160])}</span>' if by[s]["note"] else "") + '</li>'
            for s in data["open"]) + '</ul>')
    else:
        h.append('<p class="muted">Nothing left open. A clean day.</p>')
    h.append('</main></body></html>')
    return "\n".join(h)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="guild day", description="Call it a day: the day's work as one page.")
    ap.add_argument("--date", default=date.today().isoformat())
    ap.add_argument("--json", action="store_true", help="print the day's facts as JSON and stop")
    ap.add_argument("--summary-file", help="a short text for 'The day in short'")
    ap.add_argument("--big", help="the quest slug to show as the big feature")
    ap.add_argument("--no-open", action="store_true", help="write the page but do not open it")
    a = ap.parse_args(argv)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.date):
        sys.exit("guild day: --date must be YYYY-MM-DD")
    data = collect(a.date)
    if a.big:
        if a.big not in {q["slug"] for q in data["quests"]}:
            sys.exit(f"guild day: {a.big} did not move on {a.date}")
        data["big"] = a.big
    if a.json:
        print(json.dumps(data, indent=2))
        return
    summary = read_text(a.summary_file) if a.summary_file else ""
    out_dir = os.path.join(GUILD_HOME, "days")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{a.date}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page(data, summary))
    print(path)
    if not a.no_open and sys.platform == "darwin":
        subprocess.run(["open", path], check=False)


if __name__ == "__main__":
    main()

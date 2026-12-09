---
name: call-it-a-day
description: End-of-day report for the guildmaster. Gathers every quest that moved today, picks the big feature, lists the business rules that changed with their before and after, the decisions taken and what is left for tomorrow, then opens it as one page. Use when the guildmaster says call it a day, end of day, wrap up my day, daily report, or what did I do today.
---

# Call it a day

One page at the end of the day, so the guildmaster sees what changed in the business, not only which PRs moved.

## 1. Gather

```bash
guild day --json            # today only
```

It returns the quests that have events today (title, state, ticket, PR, cost, trial), `rules` (each with `area`, `before`, `after`, `why`, `level`, from `rules.json` and the impact rows that say what it was before), `decisions` answered today, `big` (the quest with the most high-impact rows) and `open` (still waiting for tomorrow).

If `quests` is empty, say "Nothing moved today." and stop.

## 2. Read what matters

For the big feature and any quest with a high or medium rule, read its `brief.md` and wrap-up (or `pr-body.md`) in `~/.guild/quests/<slug>` or `~/.guild/quests/_archive/<slug>-<stamp>`. You need enough to say in plain words what changed for the people who use the product. Do not read code.

Change `big` only if another quest is clearly the larger change for users (pass `--big <slug>`).

## 3. Write the day in short

Write 4 to 7 short lines to a temp file, plain B1 English, no em dashes, no emojis:

- one line: what the day was about;
- the big feature: what users can do now that they could not before;
- the rule changes that matter most, each as "before X, now Y";
- one line on risk or follow-up if there is one (a skipped trial, a high-impact rule without proof, something still blocked).

Facts only, from the JSON and the files. No praise, no filler.

## 4. Open the page

```bash
guild day --summary-file /tmp/day-summary.txt [--big <slug>]
```

It writes `~/.guild/day.html` (today only, overwritten each run, no past days kept) and opens it. Then tell the guildmaster in two or three lines: how many quests shipped, the big feature, the number of rule changes, and anything left open. Give the path of the page.

## Daily run

The page also works without the summary: `guild day` alone (for example from a scheduled job at the end of the workday) writes and opens it with the facts only. Run this skill when you want the short story on top.

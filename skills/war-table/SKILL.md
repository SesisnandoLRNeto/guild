---
name: war-table
description: Put a decision board or a wrap-up report on the guild war table, a local page where the guildmaster compares options with visuals, picks one, and sends notes or images back. Use inside a quest when a choice needs the guildmaster's eyes, and at the end of a feature to show what changed and why. Trigger words: war table, board, show me the options, wrap up.
---

# War table

A board is a normal HTML page you write, opened in a local browser with a side panel for choices, a message and images. Text in a terminal cannot show a UI change, three variants, or a before and after. A board can.

Use it for two things:

1. **Decision board**, when a choice is the guildmaster's to make: several designs, a trade-off, an ambiguous requirement, anything that changes intent or scope.
2. **Wrap-up report**, at the end of a feature, after the trial: what it changed in the business (the impact map, by area and level), what it looks like now, what it cost, what still hurts.

## The short way

A plain decision needs no HTML at all:

```bash
guild ask "Ship the chooser now or after the icons?" \
  --detail "The icons quest is still running; shipping first means two releases." \
  --option "now=Ship now: users get it this week, two releases" \
  --option "later=Wait for the icons: one release, about four days later" \
  --recommend later
guild board wait <id> --timeout 3600
```

Guild builds the page, opens it and waits. When the question is about a design frame, a screen or a screenshot, the picture goes on the board: `--image "<path>=<caption>"`, once per picture (the Figma export, the screen today). Naming a file in the text is not showing it; `guild ask` refuses a text that names a `.png` without an `--image`. Use the long way below when the decision needs more than a question and pictures: variants side by side, a diagram, numbers.

## Decision pages: show what each choice leads to (`guild decide`)

When the guildmaster must choose between options, do not describe the choice in prose: put it on a decision page built from a spec, so they judge the consequences, not your summary of them. `guild decide spec.json` builds the page and opens it; wait with `guild board wait <id>`. The answer is an option id, `explain` (their questions are in the message: answer them on a new page, nothing changes) or `own` (their own answer is in the message).

Pick the visual by what is being decided. Use as many as help; skip the ones that do not:

| What is being decided | Use | Why |
|---|---|---|
| How the system should behave (a business rule) | `"kind": "rule"` and `"cases"`: real situations as rows, each option's exact outcome per cell | Two people never read one rule two ways when they see the same cases; required for a rule decision |
| Which approach to build | `"flow"` per option (mermaid), and `"today"` with its flow; `"criteria"` rows with the `"best"` marked | The shape of each approach at a glance, then the trade-off in one table |
| How a screen should look | `"image"` per option and for `"today"`, same size, real screenshots (`guild shot`) | A screen is judged by seeing it |
| Speed, cost, size, time | `"numbers"`: one bar chart per measure, `"lower_is_better"` set | Magnitudes are compared by length, not by reading digits |

Always: `"question"` in one line, `"why_now"`, each option's `"summary"`, `"effort"` (S/M/L), `"risk"` (low/medium/high), `"reversible"`, `"pros"`, `"cons"`, `"after"` (what happens next if picked) and `"blocks"` (what it rules out), a `"recommend"` with its `"why"`, `"if_no_answer"`, and `"sources"` (tickets, spec sections). Real values in cases (dates, amounts, roles), never "some user" or "an amount". `bin/decide.py` has the full format; `guild decide` refuses a spec that is not ready and says why.

## How to run one

```bash
# inside a quest, after writing page.html (and its images) in a folder
guild board open --html /tmp/board/page.html --assets --title "Snowy mountains: 3 variants" --subtitle "pick one, or ask for another pass"
guild board wait <id> --timeout 3600     # the id is printed in the url; blocks until the answer comes back
```

`--assets` copies everything next to the page (images, css). The quest goes to `needs-decision` on its own, so the quartermaster knows you are waiting. When the answer arrives it goes back to `working`.

The answer is JSON: `answers` (your question id to the chosen option id), `message` (free text), `attachments` (image paths, relative to the board folder), `ended` (the guildmaster considers this closed). Read it, say in one line what you understood, and continue.

## Decision file

Write `decisions.json` beside the page and pass `--decisions`:

```json
{ "questions": [
  { "id": "peak", "title": "Which peak shape?", "detail": "Affects the silhouette at every distance.",
    "type": "single", "recommended": "d",
    "options": [
      { "id": "a", "label": "Rounded hills", "why": "Softest, but reads flat at dawn", "image": "shots/a.png" },
      { "id": "d", "label": "Carved peaks", "why": "Closest to Everest photos, costs one extra draw call", "image": "shots/d.png" }
    ] },
  { "id": "scope", "title": "Ship the chooser now or later?", "type": "single",
    "options": [{ "id": "now", "label": "Now" }, { "id": "later", "label": "Later" }] }
] }
```

`type` is `single`, `multi` or `text`. Keep it to the few questions that really need the guildmaster. Always give a `recommended` option and say why in `why`. Do not ask what you can decide yourself.

## What a good page holds

**Decision board**
- The question in one line at the top, in plain words, and what happens after each choice.
- The options side by side, same vantage point, same size. Use `<img>` for screenshots, real ones, never drawings of what it might look like.
- The current state as one of the columns, labelled "today", so the guildmaster sees the change, not just the options.
- A short "what I already ruled out and why".
- Numbers when they exist: bundle size, query count, render time, token cost.

**Wrap-up report** (after the trial, before or with the PR). Open it with `--wrapup`, which marks it as the quest's report and leaves the quest working instead of waiting on a decision. A code quest cannot report `done` without one. The wrap-up stays hidden (no grading, not on the docket) until you report `done`, so settle the checklist and any open question first; a question asked after the wrap-up is posted would otherwise sit beside it. `--no-scenarios "<why>"` waives the checklist for good: a draft scenarios.json left behind no longer holds back the merge.

Write it so someone who does not read code knows what happened in one minute. The war table already puts an "At a glance" strip on top (where the quest stands as a path of steps, cost, time, checks, trial, PR, grade), then **What this changed** (the impact map, below), then "Where it stands" in the four sections every status report uses: Needs you (every unanswered question of the quest, and the grade), Underway (helpers still running), Next (snoozed questions with their dates), Landed (the guildmaster's decisions in their words, the trial). Do not repeat any of that. A question still open there also stops `guild close`.

**The impact map** (`quests/<slug>/impact.json`) is the first thing the guildmaster reads: what the change did to the business, by area, each high, medium or low. You wrote it with the plan; the plan's copy is kept, and the wrap-up shows what shipped against it. Before `guild status done`, bring it up to date:
- Each area as it shipped, with its `proof`: the scenario or test that shows it, in plain words. A high area without proof is refused.
- An area the plan did not have gets `"surprise": "<why it changed anyway>"`. It shows in red.
- A planned area that did not ship goes in `"dropped": [{"id", "why"}]`.
- Areas the change did not touch but that use what changed (`guild impact` lists the modules) are rows with `"touched": false`, usually medium.
- Levels: **high** when a rule's outcome changes (money, permissions, state changes, deleting or migrating data, an API others use); **medium** when a user sees different behavior but no rule's outcome changes; **low** when nothing behaves differently. `guild impact-map example` prints a filled file; `guild impact-map check <slug> done` shows what is missing. `--no-impact-map "<why>"` on done is the recorded escape for a change nobody would notice.

Then follow the template's order:

1. **Your ruling** (your decision): merge as is, change something, or split a follow-up, and what happens after each. Point to the validation checklist (below): "ready to merge" waits for it.
2. **In plain words**: two to four sentences a product person can read. What people can do now that they could not before, who it is for, and a short yes/no list of what is and is not included. No file names, class names or code words here.
3. **Through the spyglass** (what it looks like): real screenshots in before and after pairs, same viewport and same data (`guild shot`). Each caption says what changed for the user.
4. **How the gears turn** (how it works): one picture drawn by guild, not by hand. Write a small spec and run `guild draw spec.json --into <page.html>` (the figure lands at `<!--GUILD-DRAW-->`, or right under this heading). Guild picks the form that fits and says why under the picture: a state machine when modes loop back with guards, a flow for a one-way path, an organogram for who contains or owns what, a rules table for conditions and outcomes (`guild draw --example` prints a spec; `"kind"` forces a form). A picture alone is not enough for the guildmaster: every move or rule that matters carries its **scene**, in the spec as `trigger` (the screen, form field or endpoint where it fires), `who` (the person doing it), `scenario` (an example in words, with the data that makes it happen), `result` (what that person sees) and `where` (`Class.method`). Guild numbers each scene on its arrow and lists them under the picture; hovering one lights the other. Write scenes from what you read in the code and the tests, never from a guess. Mermaid is still fine for a sequence between services or a quick sketch on a decision board.
5. Proofs live on the impact map rows now: there is no separate proof table. A proof that is not about the business (speed, memory) goes in the engineers' section.
6. **For the engineers' guild**, folded in `<details class="dev">`: the file list with one line each, performance numbers and how you measured them, the monsters you met (pain points), the design choices you made alone with their reasons, what you ruled out, the quests this touches (`guild roster`), and the backend section below.

- **Backend: data model, impact and business rules.** When the change touches migrations, entities, services or validation, the report gets a drawn section. Guild builds it; you explain it:
  1. `guild impact --out /tmp/impact.html` gives a first look. Read what it found: the schema diff (every migration replayed on the base and on your branch), changed entities and fields, every module that uses what changed (the files you did *not* touch are the ones to double check), changed endpoints, and the code lines that look like rules.
  2. Write `rules.json` beside your page. For every real business rule change, one entry in plain words a product person can read:
     ```json
     {"rules": [{"rule": "A workstream paid by units needs its units per hour",
                 "before": "not stored", "after": "required when paid by UNITS, above 0",
                 "where": "WorkstreamClosureService.java:148", "why": "hourly equivalent for the minimum wage check",
                 "example": {"given": "a UNITS workstream saved with no units per hour", "then": "400 on unitsPerHour, nothing saved"},
                 "source": "SARA-832 and the pay rate spec v3.3, section 4", "tests": "WorkstreamClosureServiceTest.requiresUnitsPerHour"}],
      "note": "The other candidates only carry the new field; same behaviour."}
     ```
     Every rule also goes into the guildmaster's **rule book** (`guild rules`) and can come up in their weekly drill, so write it for someone who does not read code: `example` with real values (`given`, `then`) is what the drill asks, `source` says where the rule comes from (ticket, spec, person), `tests` names what proves it.
     Use `note` to say why the remaining candidates are not rule changes. Never leave a candidate unexplained.
  3. `guild impact --into <page.html> --rules rules.json` puts the section where the page has `<!--GUILD-IMPACT-->` (or at the end): an ER diagram of the changed tables with NEW, CHANGED and REMOVED columns, before and after column lists, the constraints the database now enforces, a module impact map, the endpoints, and your rules table. Rerunning it replaces the section.
  4. If an entity field has no column in the migrations, the section shows it in red. Fix it before the wrap-up.
  `guild status done` refuses a backend quest whose wrap-up lacks this section or leaves rules unexplained. `--no-impact "<why>"` is the recorded escape.

## Review findings (`guild findings`)

When the guildmaster asks for a PR review, do not answer with a list in the terminal. Put the findings on the
war table so they can check each one with their own eyes:

```bash
guild findings findings.json      # {"title", "summary", "pr", "findings": [{"file", "line", "summary",
                                  #   "failure_scenario", "severity": "high|medium|low", "category", "comment"}]}
```

Each finding is a point they mark Agree, Disagree or Not sure. `summary` is one plain sentence; `comment` is the
PR comment you would leave, word for word. The answer brings back the agreed points and what to do with them:
fix them, draft PR comments (a draft only: never post without their word), show more, or keep as notes.

## The plan video (optional)

For a plan that is a story (a screen, data that changes shape, steps that fail in order), write `quests/<slug>/video.json` before `guild plan ready`: a one-minute explainer the plan page plays at the top. `guild video spec` shows the scene types and the teaching order; `guild video check <slug>` finds the problems. Skip it for small plans, refactors, upgrades, config, tests and docs.

## The reel (optional)

Guild builds a pixel-art reel of every quest from what it left behind (`guild reel <slug>`, and the "Watch the reel" button on the wrap-up). For a feature, you may tell the story better than the defaults: write `quests/<slug>/reel.json` with up to seven scenes, each `{"kind": "pain|cause|change|build|trial|result|note", "title", "say", "items", "before", "after"}`. `say` is what the narrator reads: one or two plain sentences a product person follows, no file names. A scene you write replaces the one guild would build; a `note` scene is added before the end.

## Validation scenarios (scenarios.json)

Every code quest ends with an end-to-end checklist the guildmaster runs before any merge. Write it to `quests/<slug>/scenarios.json` (the quest folder is in your prompt); the war table shows it at `/q/<slug>/validate`, the At-a-glance strip links to it, and `guild status done` is refused without it (`--no-scenarios "<why>"` only when there is nothing a person can run). The guildmaster marks each scenario pass, fail or skip. When the last one passes, guild writes a certificate for the commit it was run on; a wrap-up cannot be graded "ready to merge" without a certificate for the current commit, so a new commit means the list is run again. Failed scenarios come back to you with the guildmaster's notes.

```json
{
  "title": "Pay rates: equations per level, end to end",
  "lede": "What this run proves, in one or two sentences a product person can read.",
  "tested": [{"what": "HAS_VALUE and keyword IF", "ticket": "SARA-1064", "pr": "#179", "state": "in review"}],
  "setup": [
    {"title": "project-api on the quest branch", "text": "JDK 25 on JAVA_HOME.",
     "cmd": "cd ~/Workspace/crowdgen-project-api\ngit fetch origin && git switch --detach origin/SARA-1064/has-value\n./scripts/up   # API on :8081",
     "note": "If the port is busy, stop the other stack first."},
    {"title": "Shell helpers", "cmd": "export API=http://localhost:8081\nrc() { curl -s -w '\\nHTTP %{http_code}\\n' -H 'Content-Type: application/json' \"$@\"; }"}
  ],
  "screens": [
    {"id": "S1", "name": "Project pay rates", "route": "/projects/:id/pay-rates", "what": "New tabs and the version badge.",
     "before": "shots/s1-before.png", "after": "shots/s1-after.png", "next": [{"to": "S2", "action": "Add rate"}]},
    {"id": "S2", "name": "Equation builder", "route": "(dialog)", "after": "shots/s2-after.png"}
  ],
  "groups": [
    {"id": "A", "title": "Dated equations and supersession", "refs": "#160 #162", "scenarios": [
      {"id": "A1", "do": "Create an hourly equation on the objective.",
       "cmd": "rc -X POST $API/rate-configs -d '{\"rateUom\":\"hour\",\"equationText\":\"FAIR_PAY() * 1.2\"}'",
       "expect": "201, active, effectiveTo 2099-12-31, `warnings` with `NO_FAIR_PAY_FLOOR`."},
      {"id": "A2", "do": "Open the project and the Pay rates tile.", "screen": "S1",
       "expect": "Four tabs; the objective's hourly row is Active with a version badge."}]}
  ],
  "gaps": [{"gap": "No gap list on save", "why": "waiting on product", "where": "SARA-1054"}]
}
```

How to write it (the guildmaster's model is a run sheet a colleague could follow cold):

- **Setup first, exact.** Every command to get the change running locally: branches (detached when the branch lives in a worktree), ports, env vars, seed data, the shell helpers the scenarios use. Nothing like "start the app".
- **Groups in run order.** Group A creates the data later groups read. Say so in a group title when it matters. `refs` lists the PRs or tickets the group covers.
- **One scenario, one check.** `do` is a single action in plain words; `cmd` is the exact command to paste (the page adds a Copy button), or leave it out for a UI step; `expect` is what the guildmaster must see: status codes, values, messages, row counts, what must NOT happen. Put names in backticks: they render as code.
- **Cover the edges, not only the happy path:** the error each rule should give, the case that crashed before, permissions, empty states, and one regression group for what must still work.
- **Frontend: the screen map.** One entry per screen a person must look at, with its route and `next` actions (the map draws the path through the app). Take the pair with `guild shot`: `before` on the base branch, `after` on your branch, same URL, same data, same flags; store them under the quest folder (`shots/`). A new screen has no `before`. Every UI scenario names its `screen`.
- **Known gaps** are what the guildmaster should not report as bugs, each with why and where it is tracked.
- Plain B1 English, no emojis, no em dashes.

## Artifacts you publish outside guild

Every claude.ai artifact or doc you publish is registered at once, so the guildmaster can review it: `guild artifact add <url> --title "<title>" --kind claude-artifact|doc`. Wrap-up boards, findings, reports, plans and boards that only ask a question are quest output, not artifacts: they are never registered (`guild artifact add` refuses `wrapup`, `plan`, `report`, `board`).

## The guild's voice

The war table is a guild hall, and every page speaks like one. The vocabulary (`bin/lore.py`, `guild lore`): the guildmaster rules; the quartermaster sends parties out; the adventurers are classes by model (an Oracle on Fable, an Archmage on Opus, a Knight on Sonnet, a Scout on Haiku); helpers are squires; the behaviour validator is the Inquisitor. Trouble has a face: an orc for a failure, a troll for a block, goblins for red tests, a skull for a quest that stopped without a tale. Places are stages: the tavern (to do), the road (working), the oracle (your call), the castle gate (PR in review), the treasury (merged).

Use it in headings and asides, never instead of the facts. A heading may say "Proof by trial"; the rows under it still say exactly what was checked and what came back. When a lore word could be misread, put the plain word next to it in brackets, as the template does. The "In plain words" block and the validation checklist's rows stay plain: they are for people who did not sign up for the game.

## Diagrams and screenshots

- **Diagrams**: business rules, modes, flows and ownership are drawn with `guild draw` (see "How the gears turn" above), which lays them out cleanly and carries the scenes. Mermaid in `<pre class="mermaid">` blocks stays for a sequence between services or a quick sketch; the war table serves Mermaid itself, so it renders offline.
- **Prototypes first**: when a decision is about behaviour, draw the state machine or flow as the options themselves (one diagram per option) and let the guildmaster pick before any code exists.
- **Screenshots**: `guild shot <url> --name before|after` takes them one way every time (headless, fixed viewport). Take the pair with identical flags, then put them side by side.

## Page rules

- Start from `~/Workspace/guild/web/board-template.html`. It already has the colors, the option grid, the numbers table and dark and light support. Copy it, then replace the content.
- One self-contained HTML file, plus images in a subfolder. Relative paths only.
- No CDNs and no network calls. The board must work offline.
- The war table dresses every page in the guild theme (a parchment sheet on a wooden table, serif small-caps headings) when it serves it. Use the template's tokens (`--card`, `--line`, `--text`, `--dim`, `--accent`, `--ok`, `--bad`) instead of hard-coded colors, so your page takes the theme. Mermaid is drawn in its light variant to read on parchment.
- It has to read well in a 900px wide frame. The side panel takes the rest.
- Plain B1 English, no emojis, no em dashes.

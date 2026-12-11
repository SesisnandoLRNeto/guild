# guild

Personal agent orchestration for Claude Code and other agent CLIs.

You are the **guildmaster**. You talk to one agent, the **quartermaster**. It turns your requests into **quests** and sends **adventurers** (other agent sessions) to do them, each in its own git worktree and its own tab of a tmux cockpit. An adventurer must pass a **trial** (an adversarial review and the project's checks) before it can open a PR. You review every PR, and nothing merges without you.

Inspired by the "one orchestrator, many workers" idea from Kun Chen's [firstmate](https://github.com/kunchenguid/firstmate). This is a separate take, written from scratch for one person's workflow.

> **Status: a personal tool, shared in the open.** It is built for one person's daily work on macOS (the core also runs on Linux, where CI runs the tests). It is not a product, and nothing here is supported or stable. It is MIT licensed (see [LICENSE](LICENSE)): use it, fork it, take the parts you like. The RPG names (guildmaster, quest, war table) are a skin; [How it works](#how-it-works) maps each one to a plain engineering term.

## What it does

- **One screen.** A tmux [cockpit](#the-cockpit) with the same side menu in every tab, click and key driven, in claude-deck's colors. New terminals, editors and Claude tabs open inside it.
- **Decisions on pages, not in chat.** Agents put every real choice on the [war table](#the-war-table), a local parchment page. The [docket](#the-war-table) lists every open decision on one page: rule, hold until a date, send all. It works from your phone over Tailscale, and you get a notification when something waits for you.
- **Plans before code.** A quest can plan first on Opus, show the plan on a page, and build on another model once you approve ([routing](#routing-which-model-does-which-work)).
- **Proof before review.** Acceptance written as commands and sealed at the start ([EDD](#acceptance-as-checks-edd)), the trial gate on `gh pr create`, and a wrap-up page for every code quest. Backend wrap-ups draw the data model changes, their impact and the business rule changes. You grade each wrap-up, and the grades feed the retro.
- **The whole picture.** A [campaign board](#the-campaign-board): a kanban of every quest, every Claude session on the machine, its subagents and your tickets, with Trello-like labels and the real PR state from GitHub. Finished work closes itself once graded or merged.
- **Any model, any CLI.** Harnesses are config: Claude Code, OpenRouter, Codex or your own. Tiers route planning to Opus, building to Sonnet, hard work to Fable and small fixes to Haiku, each with an effort level and an optional dollar cap ([harnesses](#harnesses-who-runs-a-quest)).
- **Room to grow.** Helper quests under a quest, quests on another machine over SSH, lessons that need evidence from two quests, a Jira watcher, and optional [Jev](#the-war-table) for small judgment calls.

## How it works

guild is a small control plane around agent CLIs. It adds no server of its own except a local web page, and it keeps all state in plain files.

```
 you ──asks──> quartermaster ──guild quest + brief──> adventurer (one per quest)
  │            (Claude Code)                          own worktree, own tmux tab
  │                 ▲                                        │
  │           guild wait                          guild status / guild ask
  │                 │                                        ▼
  └──answers──> war table <──reads/writes──> ~/.guild/quests/<slug>/  +  events.log
               (127.0.0.1)                                   │
                                                  trial passes ──> gh pr create ──> you merge
```

1. You ask the quartermaster for something. It picks a rule from `dispatch.json` (which harness, tier, budget, plan first or not) and writes a brief.
2. `guild quest` takes a warm worktree from the pool, makes the branch, seals the acceptance checks, and starts the adventurer in its own tmux tab.
3. The adventurer works and reports with `guild status`. A real question goes to the war table (`guild ask`), and it blocks on `guild board wait` until you answer on the page.
4. The quartermaster sleeps on `guild wait` (a blocking background command, so no tokens are spent polling) and wakes when a line lands in `events.log`.
5. Before `gh pr create`, the trial must pass for the current commit: sealed checks green, adversarial review done. A `gh` shim and a hook enforce it.
6. The adventurer writes a wrap-up page. You grade it and review the PR. Only you merge. A merged or closed PR closes the quest and returns the worktree to the pool.

| guild name | Plain term | Where |
|---|---|---|
| guildmaster | the human | - |
| quartermaster | orchestrator agent (a Claude Code session) | tmux window `qm`, `agents/quartermaster.md` |
| quest | one unit of work: brief, branch, worktree, status | `~/.guild/quests/<slug>/` |
| adventurer | worker agent session for one quest | `prompts/adventurer.md` |
| harness / tier | how to launch an agent CLI / which model and effort for a kind of work | `config/harnesses.json`, `dispatch.json` |
| trial | pre-PR gate for one commit | `hooks/pr-gate.sh`, `bin/shims/gh`, `skills/trial` |
| war table / board / docket | local web server / one decision or report page / the list of open decisions | `bin/wartable.py`, `web/` |
| campaign board | kanban of quests, sessions and tickets | `bin/fleet.py`, `web/campaign.html` |
| map room | find any file of a quest, read it with its changes marked, compare with the base or any commit | `bin/files.py`, `web/files.html` |
| cockpit | tmux on its own server, with a side menu | `config/guild.tmux.conf`, `bin/watch.py` |

Code map: `bin/guild` is the CLI (Bash); every `bin/*.py` is one area (war table, fleet, ledger, checks, lessons, budget, impact, harness, Jira, Jev, machines). Python uses only the standard library.

## Design

- **Personal, not per repo.** Everything installs into `~/.claude` and `~/.guild`. No project repo gets new files.
- **Scoped hooks.** Guild hooks load only in sessions guild starts (`claude --settings ~/.guild/*.json`), never in your normal sessions.
- **State on disk.** `~/.guild/quests/<slug>/` holds the brief, status, trial result and report. `~/.guild/events.log` is the event stream. Kill any session and nothing is lost.
- **No polling tokens.** The quartermaster runs `guild wait` in the background. It returns only when an adventurer reports, and Claude Code wakes the quartermaster when a background command finishes.
- **No false alarms.** A turn that ends while an adventurer waits on a background command is not a silent stop. The stop hook looks again after two minutes (`GUILD_STOP_GRACE`) and only flags the quest if nothing moved.
- **Right identity per repo.** A quest's git author and `gh` account come from the repo's remote owner (`~/.guild/local/identities.json`), so work repos get work identity and personal repos get personal identity.
- **Nothing leaves the Mac by default.** The phone access, push notifications and Jev are off until you turn them on, and Jev follows a data rule (blocked owners stay home). Guild reads GitHub and Jira. It writes to them only when you tag it: the review an `!guild` comment asks for, the push an `!guild fix` asks for, and deleting your own trigger comment.

## Install

Needs `tmux`, `git`, `gh`, `python3` and Claude Code. Optional: `nvim` (or set `$EDITOR`) for `guild edit`, and [claude-deck](https://github.com/SesisnandoLRNeto/claude-deck) if you want its tab (`GUILD_DECK=1 guild up`).

```sh
git clone https://github.com/SesisnandoLRNeto/guild ~/Workspace/guild
~/Workspace/guild/install.sh
# edit ~/.guild/local/dispatch.json and ~/.guild/local/identities.json
guild up ~/Workspace
```

## Commands

| Command | What it does |
|---|---|
| `guild up [dir]` | Start or attach the `guild` tmux session, with the quartermaster in window `qm` |
| `guild quest <slug> --repo PATH [--ticket KEY] [--harness NAME] [--tier T \| --model M] [--plan] < brief` | Worktree + branch + adventurer window. With `--ticket`, the branch is `KEY/<slug>`. See [Routing](#routing-which-model-does-which-work) |
| `guild quest ... --quick ["<why>"]` / `--epic-dagger ["<why>"]` | Quick: no plan, no acceptance contract, no Why card, no validation checklist, trial skipped; a wrap-up is still owed. Epic dagger: all of that and no interaction at all. The adventurer never asks or opens a board, decides alone (choices listed in the PR body under "Decisions taken alone"), opens the PR and reports done. Only the guildmaster's own `--epic-dagger` (or the Jira label `epic-dagger`) means this flag; the quartermaster never skips a step on its own, and a PR review-fix quest keeps every step |
| `guild quest ... --bug` | A [bug quest](#bug-quests-and-scouts): a failing repro before any fix, the diagnosis on the plan board, and a trial that checks the repro failed before and passes on HEAD |
| `guild quest ... --scout` | A [scout](#bug-quests-and-scouts) (the ranger): an investigation in its own worktree that ends in findings with evidence and a recommendation, never a trial or a PR |
| `guild quest ... --errand` | An errand: run the tests, the app or a check, and report. No plan, contract, checklist or wrap-up; `done` needs the result as its note. A brief that opens with "run the tests locally", "smoke test" and the like is an errand by itself |
| `guild promote <scout> [<new-slug>] [--brief FILE]` | Start a normal quest from a clean base with the scout's findings in its brief; the scout's code stays on its branch |
| `guild repro new\|facts\|compare\|bisect\|theory\|verify\|report` | Inside a bug quest: record the repro, compare paths, bisect, test theories, verify the fix (state in the quest's `repro.json`) |
| `guild roster` | All quests and their state |
| `guild wait [secs]` | Block until the next event. No timeout by default: after 30 quiet minutes it checks less often and still never wakes the quartermaster empty |
| `guild peek <slug>` / `guild send <slug> "<msg>"` | Look at or talk to an adventurer |
| `guild trial pass [note]` / `guild trial skip "<reason>"` | Record the trial for HEAD (inside a quest) |
| `guild scope sort <findings.json>` / `report` / `answer <id> no` | Inside a quest, during the trial: sort the review's findings against the agreed plan. In-scope ones get fixed; each expansion becomes a yes/no card for you and is not fixed. See [The trial](#the-trial) |
| `guild close <slug> [--force]` | Kill the window, remove the worktree, archive the quest. Refused while a question of the quest is neither answered nor snoozed (it lists them). `--force` still closes and logs the questions it left |
| `guild revive [slug]` | Bring an active quest's window back after a restart |
| `guild pool list\|drop [repo]` | The warm worktree slots quests start from |
| `guild check [slug] [--baseline]` | Run the brief's acceptance checks in the quest worktree (EDD) |
| `guild check <slug> --reseal` | Accept a changed Acceptance block (you only, never an adventurer) |
| `guild vision <repo>` / `guild vision status <repo>` | Collect a repo's evidence for its written vision |
| `guild reel <slug>` | What a quest did, as a short pixel-art explainer: the pain, the cause, before and after, the forge, the trial, the PR. Typed captions, an optional narrator voice, and "Save as video" (a 1280x720 .webm). The wrap-up has a "Watch the reel" button; `reel.json` in the quest folder lets the adventurer tell it in its own words |
| `guild video spec\|check\|build\|status <slug>` | The plan video: a one-minute vertical explainer (1080x1920 mp4) for a full plan that is a story (small and standard plans are told on the page, with one picture, flow or table). The adventurer writes `video.json` only when it fits (a screen, data that changes shape, steps that fail in order), in the order that teaches: a hook, the parts, the normal case, the pain as a tiny story, the turn, the fix as a checklist, your decision, the close. Guild draws the scenes, voices them with `say` (captions light up word by word), captures them in headless Chrome and joins them with ffmpeg, in the background when `guild plan ready` runs. The plan page plays it at the top, on the phone too. Voice and speed: `~/.guild/local/video.json` (`voice`, `rate`, `fps`). `guild video render web/video-example.json out.mp4` builds the example |
| `guild jira on\|once\|watch\|status` | Start quests from your comments on tickets: `!guild` starts a guarded quest at once (and the comment is deleted once it started), `@quartermaster` asks first |
| `guild github once\|status` | `!guild` in your comment on a PR (words after it are the focus) starts a review quest that runs `/pr-review`. Guild then posts one review as the account that commented: **Request changes** when there is a blocker, critical or major finding, each with a file and line as a comment on that line, else **Approve**; then it deletes your comment. The trigger is `!guild`, not `@guild`, because `@guild` on GitHub notifies a real user with that name. On your own PR nothing is posted: the findings go on the war table. `!guild fix` on your own PR starts a code quest on its branch that fixes the open review comments and failing checks it agrees with, runs the trial and pushes to the same branch (never a new PR, never a force-push). The war table polls it every two minutes while `~/.guild/local/github.json` has `"watch": true` |
| `guild plan ready "<one line>" [--shape small\|standard\|full]` | Inside a quest: the plan approval page, sized to the work. A small plan shows only the steps and how you will know it works. A standard one adds the pain, the cause and the change, and you mark only the risks and questions. A full one (a Why card, six or more steps, or open questions) shows everything, offers the reel, and you approve only when every point is Agree |
| `guild findings <findings.json>` | A code review's findings on the war table, grouped by how much they matter. You mark each one Agree, Disagree or Not sure; the agreed ones go back with your answer (fix them, draft PR comments, or keep as notes). Nothing is posted anywhere |
| `guild quest ... --guarded ["<why>"]` | No plan; the trial and the contract stay, and the guildmaster validates the branch end to end before `gh pr create` is allowed. The adventurer runs `guild validate ready`, then `guild validate wait` |
| `guild shot <url> --name before\|after` | A screenshot taken the same way every time, filed under the quest |
| `guild peek <slug> --calls` | The tool calls an adventurer actually ran, from its session log |
| `guild doctor` | Check tools, config, identities, orphan quests, waiting boards |
| `guild cost [slug]` | Tokens, replies, time and dollars per quest |
| `guild log [slug] [--since 7d] [--repo NAME]` | History: what ran, what it decided, what it cost |
| `guild retro [--since 14d]` | The facts a retro needs: overruled calls, skipped trials, stalls, spend |
| `guild find [--grep] [--open FILE[:LINE]]` | Your nvim in a popup with a file picker or live grep, at the repo of the tab. Select lines and press `<leader>aq` to ask the quartermaster. See [Find a file and ask about lines](#find-a-file-and-ask-about-lines) |
| `guild listen [--to TAB] [--yes]` | Speak in English or Portuguese; the English is typed into the quartermaster or a quest after you confirm. See [Voice](#voice) |
| `guild voice setup\|status\|text FILE` | Local speech: install check and model download, or an audio file to English as JSON |
| `guild day [--json]` | Call it a day, today only (the page is overwritten each run): one page with the quests that moved, the big feature, business rules before and after, and the decisions taken. The `call-it-a-day` skill adds a short summary |
| `guild board open --html FILE [--decisions FILE] [--assets]` | Put a war table up and open it in the browser |
| `guild board open [--quest NAME] [ID]` | No `--html`: start the war table if it is down and open board `ID` (or the docket) |
| `guild wartable install\|uninstall\|status` | A launchd user agent that starts the war table at login (see [War table at login](#the-war-table)); status shows whether it is loaded and which guild version answers on the port |
| `guild board wait <id>` | Block until the guildmaster answers, then print the answer |
| `guild board list` / `guild board url` | Boards and their state |
| `guild ask "<question>" [--option "id=Label: why"]...` | Turn a question into a board page and open it |
| `guild ask answer <slug> <id> "<your words>" [--pick OPTION]` | Answer a question from the terminal. Every answer, here or on the docket, is kept as a decision in your words (`decisions.md` beside the quest, and a `decided` event) |
| `guild ask snooze <slug> <id> --until 7d\|YYYY-MM-DD [--note T]` | Park a question until a date (the docket's Snooze). It comes back under Needs you that day |
| `guild next` (or `guild ahoy`) | Only the most urgent thing that needs you, in full, with the commands to answer or snooze it and how many wait behind it. Say "ahoy" to the quartermaster to go through them one at a time |
| `guild sweep [slug]` | Where everything stands, in four sections: Needs you (every open question, most urgent first), Underway, Next (snoozed, by date), Landed (last 7 days). With a slug, that one quest |
| `guild calm on\|off\|status` | Draw a party walking through a forest instead of tool calls |
| `guild new [dir] [name] [--harness H] [--tier T]` | A plain agent session in a new cockpit tab (also `Ctrl-g n`, or click `+ claude`) |
| `guild campaign` | The campaign board: every quest, session, subagent, ticket and to-do as a kanban (`Ctrl-g k`) |
| `guild pin [tab]` / `guild unpin [tab]` / `guild pins [menu]` | Keep sessions at the top of the sidebar; the menu jumps to one (`Ctrl-g p`, `Ctrl-g P`) |
| `guild todo add "<text>"` / `done <n>` / `drop <n>` | Your own cards on the campaign board, personal or not |
| `guild story "<name>" TICKET...` | Name the campaign board row those tickets sit in (an empty name removes it) |
| `guild validate <slug>` / `guild validate export <slug> [--out F]` | The quest's end-to-end checklist, run before a merge; a standalone copy for the team |
| `guild files <slug>` | The map room at `/q/<slug>/files`: a finder like an editor's (type part of a name, changed files first), the file with the quest's changes marked in the margin, a diff against the base branch or any commit, and the file's history. Also the "files" link on a campaign card and the Files tile on a report |
| `guild why <slug>` / `guild why open <slug>` | The quest's Why card: show your answers, or put the card on the docket again |
| `guild rules` / `guild drill` | The rule book (every business rule the work changed, per area) and this week's three-question drill |
| `guild reap [--dry-run]` | Stop what finished quests left running: window (paused, `guild revive <slug>` brings it back), stray processes by exact PID, `s<ticket>-*` containers. After 30 minutes in done, failed or stopped (`GUILD_REAP_AFTER`); runs on its own every 5 minutes. Skips a quest that looks busy. `"auto_reap": false` in `local/dispatch.json` turns it off |
| `/rules/week` on the war table | This week's rule changes, drafted by the quests, grouped by business area. You mark each Agree, Wrong (with the real rule) or Not sure; a mark holds until the rule changes again. The docket says when it waits. It replaces the Why card, which is now optional (`guild quest --why`) |
| `guild tidy [--dry-run]` | Move old events to monthly files and pack old closed quests (runs monthly on its own); also prints a one-line lore summary |
| `guild lore check` | Lessons and vision lines past their date, with file:line; duplicates; tokens a quest loads per repo. See [Lore that expires](#lore-that-expires) |
| `guild lore refresh <file:line> "<evidence>"` | Re-date a stale line; refused without what you checked (logged) |
| `guild lore archive <file:line> "<reason>"` | Move a line to `<name>.archive.md` next to it; a pinned line asks you on the docket first |
| `guild lore mark <file:line> pinned\|aging\|perishable [--check "<what>"]` | Set a line's tier |
| `guild lore read [repo]` | `lessons.md` and the repo's vision as quests read them: archived lines gone, stale ones flagged |
| `guild library [open]` / `guild library status` | The [library](#the-library): your notes as a graph page on the war table (`/library`); status shows notes, graph size, last refresh, notes changed since and notes with no links |
| `guild library refresh` | Export Notion Memory (when the source is `notion`, read only), run graphify, rebuild the page. Manual only |
| `guild keeper "<question>" [--hops N]` | Ask the Keeper of the Library Keys: matching notes and concepts, the strongest links (in the text or guessed), and the note files to read next |
| `guild behaviour [slug]` | An independent validator drives the running app through the scenarios; it never reads the code |
| `guild pr-body [slug]` | The PR's contract section for HEAD; `gh pr create` needs it |
| `guild decide <spec.json>` | A decision page: options as cards, case table, flows, screens, numbers |
| `guild treasury` | What the work cost and what it was worth, as charts: spend per day, per story, ticket and model, grades against cost, Jev |
| `guild harnesses` | The agent CLIs guild knows, and the model each tier maps to |
| `guild impact-map example\|check <slug> plan\|done` | The impact map: what a change does to the business, one row per area, each high, medium or low. It opens the plan page and the wrap-up, and the wrap-up compares what shipped against the plan |
| `guild impact [--rules FILE] [--into PAGE]` | Data model, impact and business rule changes, drawn for a backend wrap-up |
| `guild draw <spec.json> [--into PAGE]` | Draws a picture for a page from a small spec and picks the form: a state machine, a flow, an organogram or a rules table. Each move or rule carries its scene (where it is triggered, who, the scenario, what they see, where in the code), numbered on the arrow and listed under the picture |
| `guild watch [secs]` | The sidebar renderer (the cockpit runs it for you) |
| `guild edit [slug\|path]` | Your editor: a quest's worktree or any folder (with the file tree), one file, or your work root |

Skills: `/campfire` (catch up: needs you, underway, next, landed), `/call-it-a-day` (end-of-day page: what shipped, the big feature, business rules before and after), `trial` (the pre-PR gate) and `war-table` (decision boards and wrap-up reports).

## The war table

**Every decision becomes a page.** An adventurer cannot escalate with a line of terminal text: `guild status <slug> needs-decision` either finds a board waiting for you, or builds one from the question and opens it. The short way is one command:

```sh
guild ask "Ship the chooser now or after the icons?" \
  --option "now=Ship now: users get it this week, two releases" \
  --option "later=Wait for the icons: one release, four days later" --recommend later
```

The agent then blocks on `guild board wait <id>` until you answer, and picks up your choice, your notes and your screenshots.

Terminal text cannot show a UI change or three variants side by side. So an adventurer can write an HTML page plus a `decisions.json` and put it on the war table: a local server (127.0.0.1 only) that wraps the page with a side panel for the options, a message and images you paste or drop. Your answer is written to the quest folder and the waiting adventurer picks it up and continues. Use it for decisions, and after a feature for the wrap-up report: before and after screens, evidence, performance, pain points, and the reasons behind each choice. Start pages from `web/board-template.html`. Click any picture on a board page to open it large: zoom with the wheel or `+`/`-`, drag to move, arrows for the next picture, `F` for full screen.

**Decision pages that show what each choice leads to.** `guild decide spec.json` turns a choice into a page built for judging it: the question and why it must be decided now, the suggestion with its reason, the options as cards (effort, risk, whether it can be undone, pros and cons, what happens next, what it rules out), then the visual that fits the decision: for a business rule, a table of real cases with each option's exact outcome (required, so two readers never understand one rule two ways); for an approach, a flow per option next to today's, and a comparison with the best value per row marked; for a screen, real screenshots side by side; for speed, cost or time, a bar chart per measure. Besides the options you can answer **Explain more** (questions go back, nothing changes) or **My own answer**.

**Diagrams and screenshots.** Write Mermaid inside `<pre class="mermaid">` in a board page and it renders, offline: the war table serves a pinned Mermaid that `install.sh` fetched once, so a state machine, a flow or a sequence can be the options themselves, approved before any code exists. `guild shot <url> --name before|after` takes screenshots one way every time (headless Chrome, fixed viewport, throwaway profile) so before and after pairs can be compared. Chrome starts cold on each shot, so one takes about 20 seconds.

**Backend wrap-ups: data model, impact and business rules.** `guild impact` draws the part of a backend report that a diff hides:

- **Data model changes.** Every migration (Liquibase formatted SQL or XML, Flyway SQL) is replayed once on the base branch and once on the quest's branch, and the two schemas are compared: an ER diagram of the changed tables with NEW, CHANGED and REMOVED columns, before and after column lists, and the constraints the database now enforces (CHECK, NOT NULL, DEFAULT, UNIQUE). Changed JPA entities are compared field by field, and a field with no column in the migrations is flagged in red.
- **Impact on the rest of the project.** Every file outside the migrations that names a changed table, entity or removed field, grouped by module and layer (API, service, repository, mapper, contract, tests), as a map and a table. The files the change did not touch are the ones to double check. Changed `@...Mapping` lines list the endpoints.
- **Business rule changes.** Code cannot say what a rule means, so guild finds the candidates (validation annotations, throws, conditions, enum constants, schema constraints) and the adventurer explains each one in plain words in a rules file: rule, before, after, where, why.

```sh
guild impact --into wrapup.html --rules rules.json    # inside a quest; rerunning replaces the section
```

`guild status done` refuses a backend quest whose wrap-up lacks the section, or leaves a rule candidate unexplained (`--no-impact "<why>"` is the recorded way out). No database and no build are needed: it reads the repo and git.

**The docket.** `guild docket` (or `Ctrl-g g`) is the war table's front page: every open decision from every quest on one parchment ledger, one row each. Pick a ruling (a star marks the adventurer's suggestion), add a note, or snooze it until a date, then send them all with one button. A snoozed decision parks its quest and tells the adventurer to stop waiting; on its date `guild wait` raises it again and the quartermaster brings it back to you. Wrap-ups waiting for your grade are rows too. The full list of boards stays at `/boards`.

**One status shape.** The docket, the `/campfire` catch-up and every wrap-up page say where things stand in the same four sections, in this order: **Needs you** (only what needs your decision), **Underway**, **Next** (snoozed questions and the day each comes back) and **Landed**. Every section always shows, with a plain sentence when it is empty ("Nothing needs you right now."), and each one is a full snapshot, never only what changed. `guild sweep` prints it in the terminal; on a wrap-up it sits under the At a glance strip and lists every unanswered question of the quest.

**A quest cannot close with an open question.** `guild close` refuses while any question of the quest is neither answered nor snoozed, and prints them. A snooze counts only until its date: then the question is back under Needs you and holds the close again. An open question of a finished quest stays on the docket for the same reason. `--force` still closes (the quartermaster asks you first), and the event log keeps the questions it left. When a merged PR closes its quest on its own, an open question holds that back too.

**From your phone.** `guild remote on` opens a second copy of the war table on your Tailscale address (Tailscale must be running), behind a random key: `guild remote qr` prints the link as a QR code to scan with the phone camera (and `guild remote on` prints it too; a bigger one is at `127.0.0.1:4711/remote/qr`, served on the Mac only). The link opens the quest console and sets a cookie, so the next pages need no key. `guild remote url` prints it as text. `guild remote restart` applies it, `guild remote off` closes it. Guild sends a Mac notification when something waits for you (a decision, a block, a failure, a wrap-up to grade); add `"ntfy": "https://ntfy.sh/<a-private-topic>"` to `~/.guild/local/remote.json` for a phone push too. The push says only which quest waits and links to the docket: never the note, the ticket text or code, because the topic lives on a third-party service. `"mac": false` turns the Mac notifications off; `guild notify test` checks both.

**Sketch from a tablet.** `/sketch` on the war table (linked from the docket and the console) is a drawing page for a tablet, Android Chrome or iPad Safari, best on the remote war table. Draw with a finger or a pen (pen pressure, and once a pen is seen touches are ignored, so the palm does not draw), with a pen, an eraser, three colors, undo, clear and full screen. Pick what it is (task, checklist or architecture), add one line if you like, and send. The PNG is kept as an answered board of the quartermaster (`~/.guild/quests/quartermaster/boards/sketch-*/`) and one `sketch` event wakes its `guild wait`. The quartermaster reads the picture, says back what it understood, and proposes quests for you to confirm.

**The quest console.** `/console` on the war table is made for the phone: every open tab (quests and the quartermaster) with its state; tap one to read its screen as plain text, refreshed every 3 seconds (cleaned for a narrow screen: calm mode's side panel, terminal-wide rules and the wide ASCII scene Claude Code draws while it works are left out, so nothing wraps into noise), and type to it in a normal text box, with the phone keyboard, autocorrect and dictation. Send does what `guild send` does. A row of keys (1, 2, 3, Enter, Esc, arrows, y, n) answers a prompt waiting on screen. Only tabs open now can be read or typed to, text is typed literally, and only those keys can be pressed. Typing needs a header another web site cannot add, so a page you open elsewhere cannot type into your quests. From the phone it is the remote war table (`guild remote url`), behind its key: keep that link to yourself, because it can type into your sessions.

**War table at login.** `guild wartable install` puts a launchd user agent on this Mac (`~/Library/LaunchAgents/com.guild.wartable.plist`) that starts the war table when you log in, so `http://127.0.0.1:4711` is up after a reboot with no command. `guild wartable status` says whether it is loaded and which guild version answers on the port; `guild wartable uninstall` removes it. Guild never installs it by itself. After a guild update, the first command that needs the war table (or the agent at the next login) replaces an older daemon that still holds the port, so a stale one cannot answer "Not found" for pages it does not know. The war table reports its code version at `/version`.

**PR watch.** `guild shepherd on` makes guild look after the open pull requests of your quests until they are merged (`off` stops it, `status` shows what it watches). Every few minutes the war table checks each quest PR. New comments and reviews from other people (bots left out), a merge conflict, or failing checks on the head go to the quest's adventurer: revived first if its window was closed, when there is room (at most 5 quest windows, 30% of memory free), and only when it is not busy. Comments wait 5 quiet minutes so a review written in pieces goes as one. The adventurer merges the target branch in (never a rebase), fixes, runs the checks and the trial, pushes to the PR's branch, answers each comment it addressed in one line with `guild shepherd reply` ("Fixed in <sha>: ..."), and reports done. A branch that is only behind its target is updated on GitHub, the same merge commit as the Update branch button, with no agent. Nothing is ever merged, approved or resolved, and the quest closes when its PR is merged. What was on a PR before you turned it on is history, not news, and so is anything a quest already handled: the watch keeps that memory through GitHub errors and restarts, and ignores comments by bots and by any of your own GitHub accounts (`~/.guild/local/identities.json`). A revived quest finds its work in `~/.guild/quests/<slug>/pr-watch.md`, named in its status note. Your PRs opened by hand in the watched repos show on the docket with an **Adopt** button, which starts a fix quest on that branch and watches it from then on.

**Alerts while you are away.** Every 2 minutes the war table looks for things that went wrong without you: a quest PR with a merge conflict, failing checks, or a reviewer who has waited a day for an answer; Claude usage over 80% of the 5-hour or weekly limit; a plan, decision or result waiting on you for an hour. Each one is sent once (it is sent again only if it goes away and comes back) and stays on the docket while it is true; `guild alerts` lists them. `guild notify email you@gmail.com` also emails them, through Gmail with an app password you keep in the macOS Keychain (`security add-generic-password -s guild-email -a you@gmail.com -w`), never in a file. Usage comes from Claude Code's status line (`rate_limits`), which only some plans report. Alerts never write to GitHub.

**Waiting quests stay cheap.** A quest that ended its turn to wait for you, with a context over 80k tokens, gets `/compact` typed into its session in the last 90 seconds before the prompt cache goes cold (Claude Code keeps it 1 hour on your plan, so about 59 minutes after it went quiet). Your answer later is read from a short summary instead of the whole cold context. Done quests, the quartermaster and quests with `"nocompact": true` in their meta are never compacted. Tune it under `"alerts"` in `~/.guild/local/remote.json`: `cache_minutes`, `compact_tokens`, `compact`, `unanswered_hours`, `usage_percent`, `wait_minutes`.

**Mail only when it is worth it.** Quest steps never mail you. Two things mail at once: a quest's PR was opened, and a PR was merged. Everything else waits for you first, and mails once only if it has waited an hour with no answer (`wait_minutes`, default 60): a plan or a decision, results or a report to check, a quest blocked or failed, and a review that asked for changes and is still open. Merge conflicts, failing checks, reviewers waiting and Claude usage stay on the docket and the Mac. `"instant": true` in the email config mails every event as it happens.

**Finished work leaves the cockpit.** Grade a wrap-up "ready to merge" or "split" and the quest's tab closes (the agent stops; the worktree and branch stay, so `guild revive <slug>` or a later "needs changes" brings it back in the same conversation). When the PR is merged or closed on GitHub, the war table server closes the quest for good: archived, worktree back to the pool, never with uncommitted changes. `"auto_close": false` in `dispatch.json` turns this off.

**Jev for small judgment calls (optional).** With a TypeSafe key (`TYPESAFE_API_KEY` in `~/.guild/local/env`), `guild jev on <scope>` lets Jev answer typed questions in under a second: `board` decides whether any session on this Mac is waiting for your decision (cached per message); `quests` sorts a silent stop into asking (a board on the docket), finished, stuck or waiting on a job, and gives the trial a 1-5 risk score (`guild jev risk`); `global` adds a Stop hook to `~/.claude/settings.json` (with a backup) that notifies you when an allowed session waits for you. The data rule decides what may leave the Mac: owners or paths in `block` (Appen by default) stay home unless in `allow` (`guild jev allow <owner or path>`; quests run in worktrees elsewhere, so allow by owner). Off, without a key, or on any error, guild does exactly what it did before. `guild jev test` checks the key.

**Validation before a merge.** Every code quest also writes `scenarios.json`: an end-to-end run sheet shown at `/q/<slug>/validate` (`guild validate <slug>`, or the Validation tile on the wrap-up). It lists what is being tested, the exact setup commands, then scenarios in groups run in order, each with what to do, a command with a Copy button and what you must see. When the frontend changed, a map of the screens shows the path through the app, and each screen has its before (base branch) and after (the quest's branch) shots side by side. You mark each scenario pass, fail or skip; a fail or a skip needs a note. "Send the failures to the adventurer" hands the failed ones back with your notes. When the last one passes, guild writes a certificate (`certificate.json`: when, the counts, the commit), logs `validated`, and the page, the wrap-up and the campaign card say so. A wrap-up cannot be graded "ready to merge" without a certificate for the commit the branch is on now, so a later commit means the list is run again. `guild status done` refuses a code quest without scenarios (`--no-scenarios "<why>"` is the recorded way out). For the team, `guild validate export <slug>` (or "Download for the team" on the page) writes one self-contained HTML file, screenshots inside, with your results on each scenario and checkboxes that stay in each reader's browser; ask the quartermaster to publish it as a private Artifact and share it from its Share menu.

**Grading the result.** Every wrap-up page asks you for a grade (1 to 5) and a verdict: ready to merge, needs changes, or split a follow-up. "Needs changes" sends your notes straight back to the adventurer, which carries on. The grade stays with the quest (`grade.json`), the campaign board shows it (or a red "grade it" until you do), and `guild retro` compares grades by model, tier and harness, so routing in `dispatch.json` follows your judgment, not only whether checks passed.

## The lore

The war table is a guild hall, and its pages speak like one. `guild lore` prints the whole bestiary (`bin/lore.py`); the plain meaning always sits next to the flavour, so nothing has to be decoded.

| On the page | What it means |
|---|---|
| Guildmaster, Quartermaster | You; the agent that sends parties out and reads their reports |
| Oracle, Archmage, Knight, Scout, Artificer | The adventurer's class, from its model: Fable, Opus, Sonnet, Haiku, Codex. A tier names it when the model is not known (plan is a Sage) |
| Squire, Inquisitor, Elf | A helper quest; the behaviour validator; the code reviewer (the elves read every diff at the trial) |
| The Tavern, On the Road, The Oracle, The Castle Gate, The Treasury | The campaign's columns: to do, in progress, needs you, PR in review, merged or closed |
| The call, the map, the forge, the gauntlet, the elves' court, the gate, the treasury | A quest's steps on the At-a-glance strip: asked, plan, build, checks, trial, PR open, merged |
| Path A, Path B; the bard | The options on a decision board; the one dry line under them |
| The notice wall | The list of every board (`/boards`) |
| An orc, a troll, goblins, a skull | Failed; blocked; checks failing; stopped without a report |
| The bard's tale | A wrap-up waiting for your grade |

Pages people outside the guild receive (the validation export for the team) stay plain.

## Costs and history

Claude Code writes a session log per working directory. A quest owns its worktree, so those are its logs: guild reads the token usage from them and prices it.

```
guild cost                     # every quest, most expensive first
guild log --since 7d           # what ran this week, with trial result and decisions
guild log pay-rate-fix         # one quest's whole story
```

`guild log <slug>` prints the brief, the harness and identity, how long it ran, tokens in and out, cache reads and writes, the trial result, every war table decision with what you picked, and the last events.

The live cost of each quest also shows in the cockpit sidebar and the total sits in the status bar. When a quest closes, its numbers are frozen into `ledger.json` next to the archived quest, so history never drifts.

Prices live in `~/.guild/local/pricing.json` (per million tokens, input, output, cache write, cache read). A model that is not in that file is priced with the default and flagged as estimated, so add new models as they ship. On a subscription nothing is billed per token: the dollars are what the same work would have cost on the API, which is still the honest way to compare two quests.

### The treasury

`guild treasury` opens a page on the war table with what the work cost and what it was worth:

- **Spend per day**, last 30 days, for every Claude Code session on this Mac, split by scope (quests, quartermasters, your own sessions) or by model.
- **Where the money went**: totals per story, ticket, quest, model or repo, for 7 days, 30 days or all time.
- **Was it worth it?** Per model, tier or harness: quests, total and average cost, your average grade, first-pass rate, overruled calls, stalls. A scatter of cost against grade, one dot per quest, and the token mix per model (cache reads are most tokens but cost little).
- **Your own sessions by folder**, **Jev** calls and tokens by use, and a sortable table of every quest.

### The hall of heroes

`/heroes` on the war table (linked from the treasury) turns each model into a character that levels up. Fable is the dragon oracle, Opus the high elf archmage, Sonnet the dwarf knight, Haiku the scout, Codex the gnome artificer (ranks by effort), and OpenRouter models are hired sellswords. Each quest gives XP: 20 for setting out, +80 done, +40 for a PR, +15 per grade star, +25 for first-run green checks, +5 per dollar. Every hero shows its level and title, an XP bar, HP (how often it finishes), six stats (STR quests won, INT grades, DEX speed, CON finish rate, WIS first-run green, CHA advice you took), badges, gold spent, an XP line over time, and its quest log. Numbers come from the same quest list as the treasury (`bin/heroes.py`).

Every Jev call is logged with its tokens (`~/.guild/jev-usage.jsonl`); add `"jev": {"input": N, "output": N}` (dollars per million tokens) to `pricing.json` to see dollars. A model with no price is flagged and priced with the default.

How costs are counted: Claude Code writes one log line per content block of a reply, each carrying the same usage, so guild counts each reply once by its message id. A pooled worktree also holds the logs of earlier quests, so a quest counts only lines written after it started.

## Understanding the business rules

Three habits, built in, so the rules behind the work reach you whole: why each exists, what it changes, and what comes next.

**The Why card.** Every quest starts by putting a card on the docket with five questions you answer in your own words: the **pain** (who suffers today, one real example), the **rule** (in one sentence), the **decision** (who decided, what was rejected), the **impact** (what changes, for which users, data or money) and the **future** (what it unlocks or blocks). The AI never fills it in: thinking first is the point. Your answers are kept in `why.json` and top the quest's plan and wrap-up, so you judge the result against your own why. The adventurer then checks your card against the ticket, the spec and the code, and raises up to three challenges on the war table where something contradicts it or is missing. Only a feature or an implementation gets the card: a PR review fix, a merge, a CI or conflict chore has no pain or rule of its own, so `guild quest` skips the card there (it reads the slug and the brief, `python3 bin/why.py wanted <slug>` shows the call) and says so. `--why` forces the card, `--no-why` drops it; helpers never get one.

**The rule book.** Every backend wrap-up explains its business rule changes in a rules file (`guild impact --rules`): the rule, before, after, where, why, and an example with real values, its source and the tests that prove it. `guild rules` gathers them from every quest, live and closed, into one book per area, with search and the history of each rule (which quests changed it, and when).

**What changed, by week.** The rule book opens on **What changed**: one week (or one month) at a time, with arrows (or the left and right keys) to walk back. It says in one line how many rules changed how the app already worked, how many are new, from which tickets and in which areas, then lists the behaviour changes first (before struck out, then now) and the new rules after. A rule you have not confirmed yet says "to confirm". **By area** is the full book.

**The weekly drill.** `guild drill` asks three rules a week: first those you were never asked, then those you missed, then the ones asked longest ago. You answer first, then see the truth with where it lives in the code, and mark yourself right or wrong; a miss comes back the next week. The docket says when this week's drill waits.

## The learning loop

History is only useful if it changes the next quest.

```
guild retro --since 14d
```

It counts the things worth learning from: **where your call differed from the agent's recommendation**, trials that were skipped, quests that escalated more than once or stopped silently, very short briefs, and spend per model. The `retro` skill turns that into three to five lessons in `~/.guild/lessons.md`, each with its evidence and what to do differently.

### Call it a day

At the end of the day, run `/call-it-a-day` (or `guild day` for the facts only). It writes one page, `~/.guild/day.html`, in the guild look, for today only: the page is replaced on every run and no past day is kept. It shows:

- the day's numbers: quests touched, shipped, rules changed, decisions, cost;
- **The day in short**, written by the skill as labelled rows: today's focus, the big feature, what changed (each as before and now), what is still open and what to watch;
- the big feature, every quest that moved (state, trial, ticket, PR, cost);
- every business rule that changed, before and now, from the quests' `rules.json` and impact maps;
- the decisions you took, with your choice in words and whether it matched the advice;
- what is still open for tomorrow.

The quartermaster reads that file before writing any brief, so a lesson written on Friday changes Monday's work. A lesson that stops showing up in the evidence gets removed.

**Lessons need evidence.** A lesson is proposed with `guild lesson propose "<lesson>" --evidence "<quest>: <quote>" --evidence "<quest>: <quote>"`. It needs verbatim quotes from at least two different quests, and guild checks each quote really is in that quest's brief, report, trial, boards, your grade notes, events or session log. The proposal becomes a docket row; only what you accept reaches `lessons.md` (with its evidence), and a hook stops the quartermaster from writing that file by hand. `guild lessons` lists them all.

### Find a file and ask about lines

Your own nvim, in a popup over the cockpit, with your config and your picker (fzf-lua, snacks or telescope; netrw without any):

- **prefix + f**: pick a file in the repo of the tab you are in (a quest opens at its worktree). **prefix + /** searches inside the files (live grep). `guild find` does the same from a shell; `:q` closes the popup.
- **Edit as usual**: it is your nvim, so your keys, LSP and formatters work and `:w` saves.
- **Ask about lines**: select lines and press `<leader>aq` (or `:'<,'>GuildAsk your question`). Guild saves the file, the line numbers, the lines and the branch in `~/.guild/asks/`, then types the question into the quest you opened the popup from, or the quartermaster.
- **File links in the chat**: double-click a path the quartermaster wrote (`bin/guild:731`, `src/app.py`, `a.py#L12`) and it opens in the same popup at that line. Guild looks for the path in the tab's folder, the quest worktrees and the repos under `~/Workspace` (`GUILD_EDIT_ROOT`). A double-click on anything else does what it always did.

### Voice

Talk to the guild in English or Portuguese. Whatever you speak, the agents get English.

- `guild listen`: records from the Mac mic, stops when you pause (or on Enter), shows what it heard and the English, then types it into the quartermaster's tab after you press Enter. `--to <quest>` sends to a quest instead; `e` lets you edit first; `--yes` skips the question.
- **prefix + v** in the cockpit opens a small popup that does the same for the tab you are in (a quest, or the quartermaster).
- **The war table console** (`/console`) has a 🎙 button: tap, speak, tap again. The English lands in the message box and you press Send. The browser only allows the mic on localhost or https.

How it works: [whisper.cpp](https://github.com/ggml-org/whisper.cpp) hears the audio on your Mac and detects the language. When it is not English, the `claude` CLI (haiku) rewrites it as one clear English instruction and keeps ticket keys, PR numbers and code words; without claude, whisper's own `--translate` is used. Audio files are deleted right after. Each message sent is logged with both versions in `~/.guild/voice/log.jsonl`.

Setup, once:

```sh
brew install whisper-cpp ffmpeg
guild voice setup        # checks the tools and downloads the model (small, about 466 MB, to ~/.guild/voice/models)
```

macOS asks for mic access for your terminal app the first time. Settings live in `~/.guild/local/voice.json`: `model` (`small` by default; `base` is faster, `medium` hears better), `mic` (an avfoundation index or name; list them with `ffmpeg -f avfoundation -list_devices true -i ''`), `silence_db`, `silence_seconds`, `max_seconds`, `translate_with` (`claude` or `whisper`). `guild voice text <audio file>` prints the result as JSON, for other tools.

## Acceptance as checks (EDD)

"The agent says it works" is not evidence. A brief's `Acceptance:` block can hold checks:

```
Acceptance:
- check: ./mvnw -q test -Dtest=RateValueIT
- check: curl -sf localhost:8080/health
- the list shows dated history            <- no command: shown on the wrap-up page
```

- When the quest starts, those lines are **sealed** into `acceptance.json` with a hash. The adventurer cannot quietly rewrite them: a hook refuses the edit, and `guild check` refuses to run a contract whose hash changed. Only you reseal (`guild check <slug> --reseal`).
- `guild check --baseline` runs before any work. A check that already passes is reported as **weak**: it proves nothing about the change.
- `guild check` runs them in the worktree; `guild trial pass` is refused until the last run was green on the current commit.
- The retro reports **first-pass rate per model**: how often a quest met its own acceptance on its first real run. That is how you find out, with numbers, whether a cheaper model is enough for a kind of ticket.

## Bug quests and scouts

**A bug quest** (`guild quest ... --bug`) proves the bug before anyone fixes it. Before changing code, the adventurer records a command that fails today (`guild repro new --cmd "..."`; guild refuses one that passes), the trigger, the condition (why it happens only sometimes) and the symptom (`guild repro facts`). It runs the repro on an older commit or with another input to get a failing path and a working one (`guild repro compare`), can let `git bisect` name the first bad commit (`guild repro bisect --good <ref>`), and writes each theory with a command that could prove it wrong (`guild repro theory`). Older commits run in a temporary worktree that is removed after every run, bisect state included; the quest's pool slot is never moved, so its build cache stays warm. A bug quest always plans first: `guild plan ready` refuses until the diagnosis is complete, then shows it above the plan, and your approval is the yes to the fix. After the fix, `guild repro verify` runs the repro on the last commit. `guild trial pass` refuses until it failed before and passes on HEAD, and `guild pr-body` puts the diagnosis block in the PR. This is the [root-cause-proof](#just-want-one-piece) idea, inside guild.

**A scout** (`guild quest ... --scout`, drawn as a Ranger on the campaign board and marked `scout` in the sidebar) investigates in its own worktree on a `scout/<slug>` branch. It has no plan, no contract and no trial. It ends in `findings.md` in the quest folder: `## Findings`, each with its evidence, and `## Recommendation`, plus an `Acceptance:` block when it can say how a fix would be proven. Guild refuses `guild trial` and `gh pr create` on a scout, and refuses `done` until both sections exist. When you want the fix, `guild promote <scout> [<new-slug>]` starts a normal quest from the scout's base, with the findings and the recommendation in its brief. The scout's code is left behind on its branch.

**Housekeeping and errands** have no wrap-up of their own. A review fix, a conflict or a CI fix (found from the slug or the first lines of the brief) skips the plan, the contract, the checklist, the wrap-up and the impact map; the trial stays. Its done note joins the wrap-up of the quest that opened the PR (matched by the PR url), under "Fixed after this report", and a note that starts with `Rule change:` is marked there. An errand (`--errand`) runs something and reports, and ends with `guild status <slug> done "<result>"`.

## A repo's vision

A vision is an acceptance policy for a whole repo: given a change, would this repo accept it or resist it?

- `guild vision <repo>` collects the evidence: merged PRs, declined PRs, reverts, read with the repo owner's GitHub account. It refuses when there is too little history to find real values.
- The `vision` skill drafts principles that each cite that evidence, then writes 8 to 12 hard hypothetical changes and puts them on the war table as one board. You rule on them; your answers are folded back in and the result is sealed in `~/.guild/visions/<repo>.md`, outside the repo.
- Every new quest on that repo is told to read it and to stop and ask when a change goes against it. The quartermaster reads it before writing a brief.
- Principles are written as aging lines and your rulings as pinned lines (see [Lore that expires](#lore-that-expires)).

## From ticket to quest

Your work starts in a tracker, not in a terminal. The `intake` skill queries your open tickets live (Jira through its MCP tools), sorts them into ready, needs-you and not-code, proposes a shortlist, and after your yes creates the quests:

```sh
guild quest work-api-null-fix --repo ~/code/work-api --ticket PMC2-1023 < brief.md
```

The key is stored with the quest, so `guild log` and `guild retro` can show which ticket the work came from. Nothing is ever posted back to the tracker without your word.

## Tickets that start themselves

Comment on a ticket, and a quest starts from it. Two words:

- **`!guild repo:work-api build the fair pay list`** starts a **guarded** quest at once, under the quartermaster's watch: no plan, straight to the build. Validation guards it instead. After the trial, the adventurer writes the end-to-end checklist and waits; you run it on the branch, and only then may it open the PR. A fail goes back with your notes. A new commit needs your validation again, so what you validated is what the PR holds.
- **`@quartermaster ...`** asks first on the war table, and the quest plans first.

This is the one part of guild that acts without you typing a command, so it is built around what it must never do:

- **Only your comments count.** Anyone else mentioning the trigger is ignored, and remembered as ignored.
- **No double work.** Before any start it checks whether someone is already on the ticket: a guild quest on that ticket under any name, the ticket assigned to someone else or already done, or a branch with the ticket key on origin. Any of these turns the start into a question on the war table that lists what it found, with "do not start" suggested.
- **Ticket text never becomes a command.** `check:` lines come only from your comment; the ticket description is context, with any `check:` lines stripped.
- **`@quartermaster` asks first.** It puts "start a quest for SARA-812?" on the war table with the exact brief it would use, and starts only on your yes. `"autostart": true` skips the question. `!guild` is your yes already written. Both are capped by `max_active`; `!guildmaster` or an email address does not count as `!guild`.
- **Its only write to Jira is deleting your `!guild` comment**, once the quest has started, so the ticket stays clean (`"delete_trigger": false` keeps it). Everything else in the ticket stays yours. It tells you, with a desktop notification, when a quest it started is done, with the note (usually the PR).
- It watches only the projects you list; the repo comes from `repo:<name>` or a per-project default, and an unknown repo is a question, not a guess.

Set it up with `config/jira.example.json` copied to `~/.guild/local/jira.json` and `JIRA_API_TOKEN=...` in `~/.guild/local/env`. `guild jira once` polls one time; with `"watch": true` the cockpit opens a `jira` tab running `guild jira watch`.

## Lore that expires

`lessons.md` and the repo visions only grow. Old lines go stale, every quest pays for them in tokens, and a quest follows them as rules even when they no longer hold. So each line carries a small dated marker, an HTML comment that Markdown hides:

```markdown
- Pass --ticket on every quest from Jira  <!-- lore:aging 2026-11-17 -->
- Staging is read-only  <!-- lore:perishable 2026-11-17 check="ask in #ops" -->
- Money is never a float  <!-- lore:pinned 2026-11-17 -->
```

- **pinned** never goes stale. Vision rulings start pinned.
- **aging** is stale 30 days after its date. Accepted lessons and vision principles start aging.
- **perishable** is stale after 7 days and says what to check.
- A line without a marker counts as aging from the file's last git commit, or from the day guild first saw it. Indented lines under a line (a lesson's evidence) belong to it.

Once a week the quartermaster runs `guild lore check`: stale lines with file:line, near-duplicate lines across lessons and visions (word overlap), and the tokens a quest loads per repo. Each stale line is either refreshed with named evidence (`guild lore refresh`, logged in `lore-log.jsonl`) or moved with its reason to `lessons.archive.md` or `visions/<repo>.archive.md` (`guild lore archive`). Nothing is deleted. A pinned line is only archived with your yes: the archive puts a board on the docket, and the line moves when you pick Archive.

A quest reads a copy of the vision made at its start (`<quest>/vision.md`): archived lines are not in it, markers are stripped, and stale lines still load with a flag, so the quest checks them before it relies on them. `guild lore read <repo>` shows the quartermaster the same view of lessons and vision.

## The Library

The Library is your second brain inside guild: a folder of markdown notes, and a graph of them built by the `graphify` CLI and its Claude Code skill. The **Keeper of the Library Keys** is the plain search over it: give it a question and it lists the notes to read.

- `guild library` opens the map on the war table (`/library`): a Notes view and a Concepts view, and a side panel with each note's text and its links. Each link says if it was found in the text or guessed by the model.
- `guild keeper "<question>"` uses no model. It matches the question's words to note titles and concept labels, walks the links two steps, and prints the matches, the strongest links (links found in the text first) and the note files to read next. The `keeper` skill tells an agent to read those notes before it answers, and the quartermaster asks the Keeper before it briefs a topic you have history with.
- `guild library refresh` is the only way the library changes, and you run it by hand. With `"source": "notion"` a headless Claude run first copies your Notion Memory pages into the notes folder (read only on Notion, one file per page, `[[slug]]` links, secrets redacted; `prompts/library-export.md`). With `"source": "folder"` you keep the markdown yourself. Then a headless `/graphify --update` builds the graph, and the page is rebuilt.

Privacy: the notes, the graph and the page live in the library home (`~/.guild/library` by default, set in `~/.guild/local/library.json`, see `config/library.example.json`). They never go into this repo, and `/library` is not served on the remote war table.

## The artifact registry

Everything published for people to read (a claude.ai artifact, a Claude Doc, another shared doc or page) gets a review status in `~/.guild/artifacts.json`: **pending** until you mark it **approved** (to be shared), **closed** or **rejected** (a reason is required).

```sh
guild artifact                       # the war table page: every pending artifact, with Open, Approve, Close, Reject
guild artifact list [--all | --status rejected]   # in the terminal; pending only by default
guild artifact open <id>             # one artifact
guild artifact approve <id> | close <id> [reason] | reject <id> "<reason>"
guild artifact add <url|path> --title "..." --kind claude-artifact [--source <quest>] [--ticket KEY]
```

Kinds: `claude-artifact`, `doc`, `page`, `other`. `add` refuses `wrapup`, `plan`, `report` and `board`: quest output (wrap-ups, findings, reports, plans, boards) and the day page are not artifacts, they have their own review path (wrap-up grading, the war table), and guild never registers them. Entries of those kinds from earlier versions are closed once with the reason "quest output, not an artifact" and hidden. The same location is never added twice. The quartermaster and the quests register anything they publish outside guild with `guild artifact add`. Every status change is a line in `events.log` (kind `artifact`), so the quartermaster hears it from `guild wait`.

## Housekeeping

Once a month the war table server runs `guild tidy`: events older than 30 days move from `events.log` to `events/YYYY-MM.log` (the readers' byte cursors are shifted, so nothing is replayed or missed, and history, the retro and lessons read the monthly files too), and quests closed more than 60 days ago get their boards and screenshots packed into `files.tar.gz`, keeping meta, costs, grades and certificates as they are. It also prints one lore line: how many lessons and vision lines are stale, the duplicate pairs, and the most tokens a quest loads on one repo. `guild tidy --dry-run` shows what it would do.

## Tests

```sh
./test/run.sh      # about 770 checks, a few minutes, no model calls
```

The suite runs against a throwaway `HOME`, a throwaway repo, its own tmux socket and a stub `claude`, so it never touches your real setup and never spends a token. It covers the quest lifecycle, identities, the war table and the docket, the trial gate in both forms, checks and grades, costs and the retro, budget caps, helpers, lessons, revive and close. Fakes stand in for everything outside: a fake Jira, a fake Jev, a fake ntfy, a fake GitHub PR cache, and a fake `ssh` that runs the "remote" guild in its own home. `test/cockpit.py` drives a real tmux client in a pty to test keys and clicks. It also runs in CI on every push.

## Running a phase of tickets

A phase is not "start seven quests". Tickets depend on each other, and a quest that starts before its dependency is merged writes against a schema that does not exist yet.

**Before the first quest**

1. `guild doctor` — green, and the repo's owner maps to the right GitHub account.
2. Check the repo has agent instructions (`AGENTS.md` or `CLAUDE.md`). A quest is only as good as what the repo tells an agent.
3. Write the phase down: ticket, what it waits on, one line of intent. The `intake` skill does that from the tracker.

**Then run it in waves**

A wave is the set of tickets whose dependencies are already merged. Three or four at a time is plenty: the pool has 4 slots per repo by default, and every quest you start is another PR you owe a review.

```sh
guild quest fair-pay-values --repo ~/code/project-api --ticket SARA-812 --model sonnet <<'EOF'
Intent: why this ticket exists, in your words
Context: the ticket, the spec page, the code it touches, decisions already made
Acceptance: what done looks like, as checks someone can run
Constraints: what not to touch; whether the trial may be skipped
Quest type: code
EOF
```

The branch is `SARA-812/fair-pay-values`, the way the repo already names branches, so branch, PR and ticket line up.

**While a wave runs**

- The sidebar shows each quest, its model and its live cost. `*` wants a decision, `!` is blocked, `?` stopped without reporting.
- Answer boards the same day. A blocked adventurer costs nothing and moves nothing.
- `/campfire` tells you what needs you, what runs, what comes next and what landed.
- Review each PR as it arrives. A merged dependency is what unblocks the next wave.

**Closing a wave**

`guild close <slug>` returns the worktree to the warm pool and freezes the cost into history. Then `guild retro --since 7d`, and let the `retro` skill write the lessons before the next phase.

**What it costs**

`guild cost` after the first wave beats any estimate. Route the mechanical tickets (DDL, contracts, small endpoints) to Sonnet in `~/.guild/local/dispatch.json` and keep the expensive models for the ones with judgment in them.

## The worktree pool

A fresh worktree has no `node_modules`, no `target/`, no build cache, so the first build of every quest pays for all of it again, in minutes and in tokens. Guild keeps a small pool of slots per repo instead (4 by default, `GUILD_POOL_MAX`).

A quest takes a free slot and points it at its own branch; closing the quest returns the slot with `git clean -fd`, which removes untracked leftovers but keeps ignored build output. The next quest on that repo starts warm. `guild quest --fresh` opts out and gets a throwaway worktree, removed on close. `guild pool list` shows what is busy, `guild pool drop [repo]` clears free slots.

## After a restart

Close the terminal, reboot, or kill tmux: nothing is lost.

- The quartermaster keeps its Claude session id in `~/.guild/qm-session`, so the next `guild up` **resumes the same conversation** instead of waking up with an empty head. If that session log is gone, it starts a fresh one under a new id.
- Active quests get their windows back automatically (`guild revive` does it on its own during `guild up`). Each adventurer is relaunched in its worktree with `--continue`, and is told it was interrupted, so it checks `git log` and its own status before carrying on. A Codex quest resumes with `codex resume --last`.
- `guild doctor` reports anything left behind: quests with no window, finished quests still holding a worktree, boards waiting on you, broken identities, missing tools.

## Harnesses: who runs a quest

A harness is an agent CLI. Guild is not tied to Claude Code: each harness is a few lines of config in `config/harnesses.json`, and you add your own in `~/.guild/local/harnesses.json` without touching code. `guild harnesses` lists them.

| Harness | What it is | Needs |
|---|---|---|
| `claude` | Claude Code on your Anthropic plan (default) | nothing |
| `openrouter` | Claude Code pointed at OpenRouter's Anthropic-compatible endpoint, so any model it serves can run a quest | `OPENROUTER_API_KEY` in `~/.guild/local/env` |
| `codex` | The OpenAI Codex CLI on your ChatGPT or API account | `npm i -g @openai/codex`, then `codex login` once (sign in with ChatGPT, no API key needed; `codex login status` checks it) |

**Adding a CLI.** A harness says how to start a quest, how to resume one, how to open a plain tab, how to pass a model, and which model each tier means:

```json
{
  "gemini": {
    "bin": "gemini",
    "hooks": false,
    "model_flag": "-m {model}",
    "start": "gemini {model_args} --yolo -i {prompt_and_kickoff}",
    "tab": "gemini {model_args}",
    "tiers": { "plan": "gemini-pro-latest", "build": "gemini-flash-latest", "deep": "gemini-pro-latest", "light": "gemini-flash-latest" }
  }
}
```

That is an example of the shape, not a tested config: check the CLI's own flags and model names. Placeholders: `{slug}`, `{qdir}`, `{worktree}`, `{guild_home}`, `{settings}`, `{name}`, `{session}`, `{model_args}`, `{prompt}`, `{kickoff}`, `{prompt_and_kickoff}`. `env` and `needs_env` set and check variables for that harness only.

**What works on any harness, and what needs Claude Code**

- Any harness: worktrees, briefs, reports (`guild status`), the war table, acceptance checks, the trial gate on `gh pr create` (a `gh` shim, not a hook), history, the campaign board and pins. Dollar costs and the session cards on the campaign board come from Claude Code logs, so other harnesses show their quests there but no spend. When the process exits while the quest still says working, guild marks it stopped, so a quiet stop is caught even without hooks.
- Claude Code only (`hooks: true`): the stop hook that notices a turn ending without a report while the process is still alive, the guard hooks, calm mode, and the `trial` skill. `openrouter` keeps all of these, because it is still Claude Code.
- The quartermaster itself runs on Claude Code (it is a Claude Code agent). The adventurers can be anything.
- Context is not shared between harnesses. The quartermaster holds it and writes a brief per quest; the reports come back as files. That is the whole protocol, so any CLI agent can play.

## Routing: which model does which work

Tiers name the kind of work. Each harness maps a tier to its own model, so a rule keeps its meaning when you switch harness.

| Tier | Work | `claude` | `openrouter` (default map) |
|---|---|---|---|
| `plan` | Planning, architecture, open investigations | `opus` | `moonshotai/kimi-k2-thinking` |
| `build` | Normal implementation | `sonnet` | `deepseek/deepseek-chat` |
| `deep` | High complexity | `claude-fable-5-1` | `moonshotai/kimi-k2-thinking` |
| `light` | Easy, well defined | `haiku` | `deepseek/deepseek-chat` |

**Understand the plan before you approve it.** A plan is written in fixed sections and shown as an explainer: the pain, why it happens and what you should expect in one minute at the top; how it works today and after this plan side by side (a ```` ```mermaid ```` block draws a diagram); your Why card next to the plan's understanding, so a misunderstanding shows before any code; the sealed acceptance contract (what "done" means); then how it will be built, what is not included, the risks, the words to know and the questions for you. Only a full plan has all of them: a small or standard plan shows only what it holds (see `guild plan ready` above), and `guild plan ready` refuses a plan missing what its shape needs. Housekeeping (a merge, conflicts, a PR review fix, a CI chore) gets no plan, no acceptance contract and no checklist at all; the trial stays. `--plan` brings the plan back. Besides Approve and Change it, you can answer **Explain more**: your questions go back, the adventurer answers them in the plan and asks again, and nothing is built yet.

**Sized to the plan.** The page says how it chose to explain the plan ("Shown as"): a small plan gets a few lines, a standard one adds a diagram and tables, a full one gets every section, and a full plan with open questions puts **Your decisions first** at the top. A full plan that is a story can also get the one-minute video. On a full plan with questions, guesses or a Why card you can answer **Grill me first**: the adventurer questions you, up to 5 rounds, before you approve. It costs the most (your time and a few more turns), so it is offered, never forced.

**Plan, then build.** `--plan` splits a quest in two. The adventurer starts on the `plan` tier, writes `plan.md`, and puts it on the war table for you. When you approve, it runs `guild status <slug> planned`, and guild restarts it in the same conversation on the build model (`--tier`, `--model`, or the `build` tier). So Opus thinks, you approve, and Sonnet types.

```sh
guild quest rate-api  --repo ~/code/api --plan < brief.md                 # opus plans, sonnet builds
guild quest hard-bug  --repo ~/code/api --plan --tier deep < brief.md     # opus plans, fable builds
guild quest typo      --repo ~/code/web --tier light < brief.md           # haiku, no plan
guild quest big-sweep --repo ~/code/app --harness openrouter --tier build < brief.md
```

**Effort and budget.** Each tier also carries an effort level (Claude's `--effort`, Codex's reasoning effort): plan and deep run high, build medium, light low. Override with `--effort`. There is no dollar cap by default. When you want one, pass `--budget 40` on the quest, or set a rule's `budget` or `budget_default` in `dispatch.json`. Past the cap, the adventurer's tools pause (the hook still lets it run `guild` commands), and the docket asks you: raise by $50 or $100, or stop. `guild budget <slug> [N | +N]` shows or changes a cap by hand. Claude Code's own `--max-budget-usd` works only in print mode, so guild enforces the cap itself, from the same cost numbers as `guild cost`.

**Helpers, for big work.** Inside a quest, `guild helper <name> [--tier light|build] < brief` starts a helper quest: same repo, a worktree on `<parent branch>--<name>`, the parent's ticket. The parent waits with `guild wait --for <slug>` (its own cursor, so the quartermaster still sees every event), then merges the helper's branch and reviews it. Helpers do not push or open PRs, and cannot start helpers of their own; `helpers_max` in `dispatch.json` caps them (2 by default). In the side menu a helper sits right after its parent (`└ name`); on the campaign board it joins the parent's thread and shows on the parent's card.

**Another machine.** Describe a machine once in `~/.guild/local/machines.json` (`{"mini": {"ssh": "you@mini", "guild": "~/Workspace/guild/bin/guild", "repos": {"crowdgen-project-api": "~/Workspace/crowdgen-project-api"}}}`, with guild installed there), check it with `guild machines check`, and send a quest with `--machine mini`. Guild on that machine builds the worktree and runs the agent; your cockpit tab is an SSH session into it, so peek, send and revive work as usual. `guild wait` mirrors the quest here about every 20 seconds (status, events, boards), your docket answers go back to the agent, and `guild close` closes it there first. Cost numbers stay on the machine. The side menu marks such quests `@mini`.

**Default and fallback.** Every rule lists two entries in `use`: the default and a fallback on another harness. The quartermaster takes the fallback only when the default cannot run (harness not ready, Claude usage over 90%, or a rate limit, missing model or auth error), starts a new quest on it, and says why. Code work falls back to OpenRouter, which is still Claude Code and keeps every guard; reviews, planning, docs and small fixes fall back to Codex on the ChatGPT plan. The rules cover hard features, unknown bugs, normal features, UI from a design, tests and QA, planning, PR reviews, PR housekeeping, docs, images, mechanical sweeps and small fixes.

You rarely type these. The quartermaster matches each task to a rule in `~/.guild/local/dispatch.json` (copied from `config/dispatch.example.json`) and says which rule it used. The default rule is "build with a plan first". Change the map in `harnesses.json` and the rules in `dispatch.json`; name a model yourself and it wins.

## The cockpit

`guild up` builds the whole workspace in tmux:

```
┌─ sidebar ────────┬─ quartermaster ─────────────────────────────┐
│ fleet            │                                             │
│                  │  > ship the pay rate change                 │
│  crowdgen-api    │                                             │
│  ● pay-rate      │  Quest pay-rate is on opus. Two others are   │
│    opus·working  │  still running. I will report back.          │
│  crowdgen-front  │                                             │
│  ● layouts [board]│                                            │
│    fable·waiting │                                             │
│                  │                                             │
│ recent           │                                             │
│  07:14 done      │                                             │
│   docs: PR #12   │                                             │
└──────────────────┴─────────────────────────────────────────────┘
 guild   0 qm   1 pay-rate   2 layouts*    2 working · 1 waiting on you
```

- **One screen, like herdr**: every tab carries the same side menu at the same width, so switching tabs changes only the content on the right. New Claude tabs, terminals (`Ctrl-g t`) and editors (`Ctrl-g e`) open as tabs inside the cockpit, never as a separate window. The tab strip sits on top.
- **The side menu**, laid out like claude-deck: a title bar, thin panels with the title in the border (Pinned, Tabs, Activity), rows numbered like the tab strip with a colored chip per repo or kind (`term`, `edit`, `ai`, `qm`), the tab you are on highlighted, and a `key:Action` help bar. Click a row to switch to that tab. The help bar says which way the keys work right now: a green dot means the side menu has focus and plain letters work (`n` new Claude tab, `t` terminal, `b` board, `g` war table, `p` pins, `0`-`9` tab, `x` close a terminal or editor tab, `?` every key, `q` back); `^g` means press `Ctrl-g` first, from anywhere, with the same letters. The whole cockpit uses the deck's blue-grey surface (Catppuccin Mocha).
- **Right pane**: the quartermaster. The only session you talk to.
- **One tab per quest**, plus your terminals, editors and Claude tabs. The side menu and the campaign board show what claude-deck used to, so its tab is off by default; `GUILD_DECK=1 guild up` brings it back. A tab whose program exits closes itself. A tab is marked when its quest wants you: `*` waiting on a decision, `!` blocked or failed, `?` stopped without a report, `+` done.
- **Status bar**: every tab is a button, click it to switch. On the right, buttons for `+claude`, `+term`, `board` (the campaign) and `pins`, then how many quests are working, how many wait on you, how many boards are open.

### Keys

Press **Ctrl-g**, then a letter. You can keep Ctrl held for the letter: `Ctrl-g Ctrl-k` works the same as `Ctrl-g k`, so each action is one hand, one motion. Not sure which letter? **`Ctrl-g ?`** (or `Ctrl-g Space`) opens a menu of every action; press its letter or click it.

Why not a bare `Ctrl-k`: every Ctrl letter already means something in Claude Code, zsh or nvim (`Ctrl-k` deletes a line, `Ctrl-t` opens the todo list, `Ctrl-h/j/k/l` move between nvim windows), so taking one away would break the tools inside the cockpit.

| Key | What |
|---|---|
| `Ctrl-g` `?` | Menu of every action |
| `Ctrl-g` then `0`…`9` | Jump to a tab |
| `Ctrl-g` `Left` / `Right` | Previous or next tab |
| `Ctrl-g` `Ctrl-h` / `Ctrl-l` | Move to the sidebar, and back to the quartermaster |
| `Ctrl-g` `w` | Pick a tab from a list |
| `Ctrl-g` `n` | A new Claude tab in the current folder (`Ctrl-g N` asks for the folder) |
| `Ctrl-g` `t` | A plain terminal tab in the current folder |
| `Ctrl-g` `e` | Your editor with the file tree on the current quest's worktree |
| `Ctrl-g` `E` | Asks what to open: a quest, a folder or one file |
| `Ctrl-g` `b` (or `k`) | Open the campaign board in the browser |
| `Ctrl-g` `g` | The docket: every open decision on one page |
| `Ctrl-g` `p` | Pin or unpin the current tab (it goes to the top of the sidebar) |
| `Ctrl-g` `P` | Menu of pinned sessions: pick one to jump to it, or to reopen it if its tab is gone |
| `Ctrl-g` `=` | Put the sidebar back to its size (about a quarter of the window, 24 to 36 columns) |
| `Ctrl-g` `\|` / `-` | Split a pane; the mouse works too |

### The campaign board

`guild campaign` (or `Ctrl-g k`) opens a kanban on the war table server, laid out in swimlanes: **one row per story, its tickets moving left to right** through five columns. A summary line on top counts everything ("12 done · 2 in progress · 3 need you (2 blocked) · 4 in review · 3 to do").

| Column | What sits there |
|---|---|
| To do | Tickets with no quest yet (when Jira is set up), stopped quests, idle sessions, your own to-dos |
| In progress | Quests and Claude sessions at work |
| Needs you | A decision only you can make: an open board, a blocked or failed quest, a session that asked you something |
| In review | Finished quests whose PR is still open, as GitHub says |
| Done | Merged or closed in the last week (three per row, then "+N more") |

**What makes a row.** Quests on the same ticket, or built on each other's branch, are one story. Its name comes from you (`guild story "Rate engine" SARA-832 SARA-838`, or "Name this story" on the row), else from the Jira parent (the epic or story above the tickets), else from its tickets. Giving two stories the same name merges them. Each row shows a progress bar, "2/5 done", and one line on its state ("Blocked: SARA-839 builder", "1 needs your decision", "All done"). Tickets with no story share a "Single tickets" row; sessions and to-dos have the last row, unless a session talks about a story's ticket, which puts it in that story.

**Cards** show the ticket, a plain title, the model as a wax seal, and what the agent is on. A red edge means blocked, failed or stopped, orange means it waits for you, green means it is working, and the reason is written in words on the card. Labels show the PR as GitHub sees it (draft, open, merged, review, checks) and the Jira status. Buttons appear on hover: go to its tab, reopen a session, pin, wrap-up, decide, PR. Sessions are read from Claude Code's own logs, so a session you named with `/rename` shows by that name. The page refreshes every 3 seconds; PR states refresh every two minutes (`guild prs` shows them in the terminal). Nothing is written to GitHub or Jira.

### A tree of tabs, and more than one quartermaster

The side menu's Tabs panel is a tree: each quartermaster, the quests it started under it, helpers under their quest, then the other tabs (terminals, editors). Activity lists only quests still alive, for the last day (`GUILD_ACTIVITY_HOURS` changes it); `events.log` keeps everything for the retro.

`guild qm new <name> [dir]` opens another quartermaster in its own tab (`qm-<name>`), with its own conversation. Each quest remembers who started it, and `guild wait` shows each quartermaster only the events of its own quests. `guild up` brings them all back; `guild qm close <name>` hands its quests to the first one. `guild qm reset [name]` gives a quartermaster a fresh conversation (quests, boards and history stay; the new id is kept for `guild up`); `/compact` in its pane is the lighter option.

### Pins

`Ctrl-g p` pins the tab you are on (or select a row in the side menu and press `s`), and it moves to the top of the sidebar with its state (working, your turn, how many subagents). A tab opened with `guild new` pins by its session id, so the pin survives `guild up`: `Ctrl-g P` lists the pins and reopens a closed one with its conversation. Pinned cards also come first on the campaign board.

### It does not touch your tmux

The cockpit runs on its own tmux server, socket `guild`, with `config/guild.tmux.conf`. Your normal `tmux` keeps its own server, config, keys and sessions. Attach by hand with `tmux -L guild attach -t guild`, and kill everything with `tmux -L guild kill-server`.

## Calm mode: the party on the road

While an adventurer works, the tool calls scrolling by are noise. With calm on, guild sessions draw a party where the spinner was: the sessions running right now, one hero each by model, walking right through a night forest (stars and a moon, near and far pines drifting at different speeds, bushes and grass). Sonnet walks as an orange archer, Opus as a cyan mage, Fable as a gold paladin, Haiku as a red warrior, Codex as a violet artificer, and a model the guild does not know as a wanderer with a torch. Two are always there: the mage is the quartermaster itself (it runs on Opus), and a warrior always leads: when no session runs on Haiku, the guild's own guard takes the front. The road is a fixed sequence of 32 encounters, one every ten seconds. Quests in trouble send their own creature first in their turn (a goblin for red checks, a troll for a blocked quest, an orc for a failed one); between them the road brings bats, slimes, skeletons, wolves, spiders, wisps, ghosts, rats, harpies, imps, snakes, bandits, kobolds, gargoyles, a golem, a necromancer, a treant, a mimic that looks like a chest until it bites, and four bosses (an ogre, a dragon whelp, a hydra that loses a head per blow, a lich) that drop loot. A fight is an exchange: every ranged hero fires in volleys while the creature comes (arrows, spells, flasks, light, a thrown torch), creatures have hit points shown as dots over their heads, some blows do nothing to them (arrows pass through a ghost, no sword reaches a bat) and others count double (ice on the whelp, light on the undead), and what is still alive at the front meets the warrior's sword. Whoever lands the last blow gets the kill and a star over their head; a flying thing nobody stopped swoops over the party and is gone. Some stretches are obstacles instead: a fallen log, a river, a locked gate, a web, a chasm, a boulder; the hero who knows how opens the way (the mage freezes the river, the artificer picks the gate, the paladin bridges the chasm, the wanderer's torch burns the web, the warrior clears the log and the boulder) and the party walks across. Five rows, plain ASCII, colors follow your dark or light theme. Tool rows (`ToolUse`, `ToolResult`, `ToolGroup`) draw at zero height. The model's context and the stored transcript are untouched: only the drawing changes. `/calm` toggles it inside a session, and `guild peek <slug> --calls` still shows every command from the session log.

It is a `mods/guild-calm` plugin on Claude Code's early-access function-hooks surface, so it is opt-in twice: `guild calm on` writes the preference, and guild exports `CLAUDE_CODE_ENABLE_FUNCTION_HOOKS=1` and `GUILD_CALM=1` only for the sessions it starts. Without both, the mod is a complete no-op, so your normal sessions never change. Since Claude Code 2.1.309 a mod loads only in a folder you trusted (the "Yes, I trust this folder" answer): the quartermaster runs in your home folder, so trust it once or the party never shows; `guild calm status` says when that is the case. Verified on Claude Code 2.1.309; the API may change between releases.

## The trial

A `PreToolUse` hook blocks `gh pr create` in adventurer sessions unless `guild trial` recorded a result for the current HEAD. A new commit makes the trial stale. A skipped trial needs a reason, and the PR body must say `Trial: skipped - <reason>`.

**The contract comes first.** `guild quest` refuses a brief with no `Acceptance:` block, before any worktree exists: what "done" means is written from the ticket and the spec, not described after the code. The block is sealed with a hash, the trial judges against it, and a quest with nothing to accept (a merge, a review) starts with `--no-acceptance "<why>"`, recorded.

**An independent behaviour check.** The reviewer agent and the project checks both look at what the implementing agent wrote, so a test that passes against a mock, or a stub that hides a defect, gets past both. `guild behaviour` starts a separate Claude run that cannot read the code: it gets only the scenarios, its file tools are off and it starts in an empty folder, it starts the app from the quest's worktree and drives each scenario against the real local API, and anything that needs a mock is "blocked", never "pass". Afterwards guild reads that run's own session log; a run that looked at a diff or opened a source file is marked tainted and does not count. `guild trial pass` needs a clean run on the current commit with no fail (`--no-behaviour "<why>"` is the recorded way out).

**Bug quests and scouts.** On a bug quest the trial also needs the repro to have failed before the fix and to pass on HEAD (`guild repro verify`), and the PR body must carry the diagnosis block. A scout never reaches the trial: the gate refuses it.

**A PR body that cannot drift.** `gh pr create` needs the section `guild pr-body` prints: the sealed contract, each check's result on HEAD, the behaviour check and the checklist state, stamped with the contract hash and the commit. The adventurer writes the rest; the gate refuses a body without a current section.

**A review that cannot grow the PR.** Each round of review finds more, and fixing all of it slowly adds options, guarantees, abstractions and refactors you never approved. So the trial sorts every finding against the plan, the brief and the sealed acceptance list (`guild scope sort`). In scope (a bug in the new code, a missing test for agreed behaviour, a security hole in the new code) is fixed as before. An expansion (something not agreed, something destructive, or a theme already fixed that comes back with more machinery) is not fixed: it becomes one short card on the war table with what was agreed, what the review wants, the smallest option, what yes and no each mean, and a recommendation. Labels like "security" or "required" are evidence on the card, not a reason to widen scope. Yes adds it to `plan.md`; no records it as a follow-up on the campaign board (`guild todo`). `guild trial pass` waits for every card, and `trial.md` shows the counts: fixed in scope, sent to you, follow-ups.

**CI that did not run is red.** An open PR with no checks at all (a conflict, a skipped workflow) shows "no CI run" on the campaign board and the wrap-up, says NO CI RUN in `guild prs`, and sends one notification, instead of looking quiet.

## Folder trust

Claude Code asks you to trust every new git checkout. Worktrees go to `~/Workspace/.guild-worktrees/` (change with `GUILD_WORKTREES`), and `guild quest` marks a new worktree as trusted in `~/.claude.json` only when its main repo, or a parent folder, is already trusted.

## Just want one piece?

Guild needs tmux, a local server and some setup. If you only want one habit inside your own agent, the core ideas also ship as single-file skills (one Python script plus instructions, no server) on Agensi, as **The Guild** line: The Quartermaster (quests, decisions and wrap-ups), The Oathkeeper (sealed acceptance checks), The Tracker (root-cause proof), The Archivist (memory hygiene), The Lorekeeper (a repo's vision from its history) and The Inspector (QA validation pages). See [agensi.io/creators/sesisnando-neto](https://www.agensi.io/r/SESISNANDONETO?to=/creators/sesisnando-neto&utm_source=github).

## License

MIT. See [LICENSE](LICENSE).

## Contributing

Ideas, questions and bug reports are welcome as GitHub issues. For code, open an issue first: the design follows one person's workflow, and a change that fits it is easier to agree on before it is written. Every change runs `./test/run.sh` (no model calls, no real accounts). Keep the lines in [Design](#design): nothing merges without the human, nothing writes to Jira or GitHub on its own, and normal Claude Code sessions stay untouched.

## Roadmap

- Prove the newer pieces in daily use: OpenRouter and Codex quests, the second machine over real SSH, and the phone access.
- Click on a thing in a board page to comment on it.
- Faster `guild shot` (Chrome starts cold, about 20 seconds a shot).
- Rotate the event log; clean up old boards and branches after close.
- Voice input for the quartermaster, if macOS dictation is not enough.

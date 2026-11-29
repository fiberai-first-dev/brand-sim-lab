# D2C Ops Idea Lab — change proposal for the Fill Rate POC

Nov 29, 2026 · @Thanish

Most of the engine you need already exists. The job is mostly moving the fill-rate problem out of the Python code and into files a teammate can edit. Most of the plumbing is already there: the multi-page Streamlit Team Lab, the Teammate/Host view, background jobs, the budget cap, dry-run mode, per-run folders with transcripts, and the capability-request queue that hands off to Cursor.

## What the Fill Rate POC has today, and what blocks a generic lab

| Area | Today (where in code) | Why it blocks a generic lab |
| --- | --- | --- |
| Problem definition | Hard-coded: `KNOWN_FEATURES` and `phrase_for()` in `run_experiment.py`; fill-rate/OTIF wording inside every FyBud prompt | Testing a new ops problem (returns, RTO, cash-flow) means editing Python |
| Proposal / idea | Hard-coded: `FEATURE_TO_MODULES`, `FAMILY_MODULES` and the Lean Action Engine M1–M5 text in `build_demo_brief()` (`satisfaction_loop.py`) | The thing being tested can't be swapped without a code change |
| Brand roster | 30 brands in `lab/brands.json`, personas in `personas.py`; the fields are fill-rate shaped (`seeded_problem_family`, `lead_time_days`) | Fine to keep fixed, but you can't pick a subset or a different mix by name from the UI |
| Brand facts | Phase A lets the brand agent improvise its own profile | B01 MasalaTrail is seeded with Shopify, Blinkit and Zepto. The live interview turned that into Blinkit, Zepto, Amazon, Nykaa and Direct, and the synthetic data followed it. The brands aren't stable across runs |
| What brands react to | Phase C sends a text walkthrough (`build_streamlit_ui_walkthrough`) and asks brands to "textually simulate" using the UI | Brands never see the real dashboard. Their UI feedback is about a description of it |
| Iteration between rounds | Only `ui_config.json` toggles change (tab order, filters); `apps/Bxx/app.py` are 52-line thin shells | Nothing is actually rebuilt during a run |
| Signal quality | In the last live 30-brand run, 19 brands scored 4/5, 10 scored 3/5 and 1 scored 2/5; brand agents run on gpt-4o-mini | The scores barely spread, so two ideas would be hard to tell apart |
| Hosting | `serve_webapp.ps1` serves on your LAN; the key sits in `lab/.env` on your PC; no `.git` folder | Teammates can only use it while your machine is on and they're on your network |
| Entry points | `run_experiment.py`, `rerun_phase_c.py`, `run_lab.py`, `consultant.py`, `generate_brand_apps.py`, `dashboard.py`, `apps/brand_hub.py`, 30 `apps/Bxx/app.py` | Too many doors. A teammate can't tell which one to use |

## Target product: the ops lead's flow

The user is an operations lead with an idea who wants to hear how 30 brands react. They should get from "I have an idea" to "I'm reading brand replies" in four screens, with no terminal and no code.

1. **Pick brands.** By default all 30 fixed brands are pre-selected. Narrow by country, industry, channel or ARR band, or load a saved mix ("India quick-commerce 8").
2. **Describe the problem.** Pick a saved problem card (Fill rate / OTIF ships as the first one) or fill a short form: who feels the pain, the symptom, the metric that shows it, and what data a brand would have.
3. **Describe the proposal.** A plain-text pitch, plus the asks you want a reaction to (pilot terms, price, data access). Optionally attach a demo app; each brand sees a text snapshot of it running on its own data.
4. **Run and read.** Choose Quick (dry-run, free) or Live, with a budget cap shown in rupees and dollars. Conversations stream in per brand. Each brand has a raw transcript page and a download. You keep the verdict screen you already have, and a host reviews the brands' change requests afterwards.

The one rule behind all four screens: everything the ops lead types is saved as a versioned file in the experiment folder, so a run can be repeated, compared or handed to a teammate.

## Experiment spec: the three controllables as files

Each controllable becomes a small YAML file in a `library/` folder. An experiment is one file that points at one of each. The UI forms only read and write these files, so a teammate can use the form and you can use Cursor on the same thing.

```
lab/library/
  brands/roster.yaml            # 30 brands: identity (locked) + persona + slot ranges
  brands/fact_sheets/B01.yaml   # filled by the brand's first conversation, then locked
  mixes/all_30.yaml             # which brands take part
  mixes/india_8.yaml
  problems/fill_rate_otif.yaml  # includes slots_needed
  proposals/lean_action_engine_v1.yaml
lab/experiments/<exp_id>/
  experiment.yaml               # points at a mix + problem + proposal + run settings
  runs/<run_id>/                # events.jsonl, transcripts, close.json, change_requests.json
lab/review/change_requests.yaml # reviewed after runs; approved items become Cursor briefs
```

**Brand mix: a skeleton the first conversation fills in.** The conversation comes first; the mix only supports it. Each brand has three parts:

- *Identity* (locked): name, country, industry, ARR band.
- *Persona*: tone, skepticism, decision style, constraint, hidden trade-off.
- *Slots* (open): sales channels, SKU mix, warehouses, lead time, and so on. Each has a range that fits the industry and country, so a Mumbai snack brand can't claim 40 warehouses.

The first conversation fills the slots in the brand's own words. A cheap extraction step writes them to `fact_sheets/<id>.yaml`, and from then on the sheet is locked for every later round and experiment. That way idea #2 meets the same MasalaTrail that idea #1 did. Each problem card lists the `slots_needed`, so the first conversation on a new problem asks only about slots still empty. A host-only **Re-interview** button wipes a sheet. A mix file is a list of ids or a filter, for example `country: India`.

**Problem card.** Example, migrated from today's code:

```yaml
id: fill_rate_otif
title: Fill rate and OTIF on trade / quick-commerce POs
one_liner: Brands ship most units eventually but miss on-time, and can't see which step loses them
who_feels_it: [Head of Ops, Supply planner, Finance lead]
symptoms:
  - Bestseller stockouts on Blinkit / Zepto
  - PO rejections and short shipments
metrics:
  - name: accepted_fill_pct
    definition: accepted units / ordered units, per channel
  - name: on_time_unit_fill_pct
    definition: units accepted on or before due date / ordered units
slots_needed: [channels, sku_mix, warehouses, lead_time_days, channel_fill_by_channel]
synthetic_data: fill_rate_v1      # optional generator plug-in; omit for talk-only problems
interview_focus: |
  Separate eventual fill from timeliness. Ask which step loses units.
```

**Proposal.** Example:

```yaml
id: lean_action_engine_v1
problem: fill_rate_otif
title: Lean Owner & Action Recommendation Engine
pitch: |
  Read-only tool. Ranks the top 3 fixes for fill-rate loss, names an owner role per cause,
  and measures before/after. No tickets, no ERP writeback.
capabilities: [ownership map, action playbooks, ranked cards (max 3), recommendation log, outcome measurement]
not_included: [tickets, escalations, writebacks, reminders]
asks:
  - Would you pilot this for 30 days on one channel?
  - What would you pay per month?
  - What data would you refuse to share?
demo:
  type: existing_app            # none | existing_app
  app: packs/fill_rate/default_app.py
  shown_as: text_snapshot       # text_snapshot (default) | screenshots (host only, costly)
change_policy:                  # what the FyBud agent may "change" between rounds
  allowed: [layout, filters, tab order, card wording, export]
  max_per_round: 2
```

**Experiment.**

```yaml
name: lean_action_v1_india
brands: { mix: india_8 }
problem: fill_rate_otif
proposal: lean_action_engine_v1
conversation: { qa_turns: 6, roles: [Operations Lead, Finance Lead], demo: true, change_rounds: 1, close: commitment }
run: { mode: live, budget_usd: 1, brand_model: <model>, interviewer_model: <model>, seed: 42, repeats: 1 }
```

The 8 problem families in `capability_requests.py` and the 11 `KNOWN_FEATURES` become the first entries in this library. They stop being Python constants.

Status, 29 Nov: prompt 1 has created `lab/library/` and `lab/core/library.py`. Its `roster.yaml` locks channels, SKU counts, lead times and the fill-rate pain as `locked_facts`, the opposite of the skeleton above. Prompt 1b fixes that.

## Code restructure: core engine vs problem packs

Split the code into a core that never mentions fill rate, and problem packs that add synthetic data and a default demo for one problem. A new problem with no pack still runs as a talk-only experiment: pitch, Q&A and close, without data or a dashboard.

&#91;embedded content: Lab v2 architecture · core, library, packs, builder\]

A run reads the library and the worker talks to the brands. In the demo stage the worker runs the demo app on each brand's data and sends a text snapshot to the brand agents. Change requests land in the review queue, and the builder touches the demo app only after a host approves them.

| Today | New home |
| --- | --- |
| Phase A/B loops in `run_experiment.py` | `core/session.py` (context, pitch, Q&A stages) |
| `satisfaction_loop.py` | `core/session.py` (demo, feedback stages); demo text moves to the proposal file |
| `brands.json`, `personas.py` | `library/brands/roster.yaml` |
| `profile_schema.py`, `synthetic_generator/`, `packages/fillrate_kit`, `packages/fybud_actions` | `packs/fill_rate/` |
| `apps/brand_hub.py` | `packs/fill_rate/default_app.py` (v0 of the demo) |
| `jobs.py`, `_job_runner.py` | `core/queue.py` (SQLite) + the worker |
| `capability_requests.py` | Folded into the review queue (`core/changes.py`) |
| `MODEL_RATES`, `cost_estimator.py`, `live_call()` | `core/llm.py` + `config/models.yaml` |

## Conversation engine changes

Replace the hard-coded Phase A/B/C loops with one session loop whose stages are switched on by the experiment file. Every brand gets the same script, so differences in replies come from the brand and not the code path.

| Stage | What happens | Captured |
| --- | --- | --- |
| 1. Context | Brand describes its operation. On its first conversation (or when the problem needs slots it hasn't filled) this fills the fact sheet; after that it is grounded in the locked sheet | Raw turns, fact sheet |
| 2. Pitch | Proposer agent presents the proposal's `pitch` and `asks` only | Raw turns |
| 3. Q&A | N turns of objections and questions, Ops and Finance alternating (today's Phase B) | Raw turns |
| 4. Demo | Brand gets a text snapshot of the real app run on its own data: tabs, KPIs, table headers and top rows, card text, filters | Raw turns + the snapshot shown |
| 5. Change round | Brand asks for changes. The proposer accepts (within `change_policy`), narrows or declines each, and describes accepted ones concretely. The brand reacts as if they are live | Raw turns + `change_requests.json` |
| 6. Close | Commitment questions, in character: pilot score, "will you give 2 hours of ops time and share PO data next week?", price reaction, data it won't share, top objection | `close.json` per brand |

Changes inside the loop:

- **Lock the brand's facts once they exist.** Every prompt after the first conversation carries "what you've told FyBud so far" from the fact sheet. A drift check compares later claims against that sheet and logs mismatches.
- **Keep the proposer honest.** Generate its prompt from the proposal file only, and tell it not to promise anything in `not_included` or outside `change_policy`.
- **Make "no" a normal answer.** Add persona fields like skepticism, budget authority, current workaround and past bad vendor. Let a status-quo answer ("we'll keep doing it in Excel") count as a valid outcome.
- **Use commitment questions, not only scores.** "Will you give us time and data next week?" separates real interest from politeness better than a 1–5 score. This is standard in every close.
- **Score the two rounds separately.** Round 1 is the reaction to the real app; the change round is the reaction to described changes. Never average them.
- **Calibrate occasionally (optional, host only).** This isn't an A/B test, since the lab tests one idea at a time. A **Calibrate brands** button runs a deliberately weak proposal once whenever you change the brand model or personas. It tells you how easy the brands are to please: if a weak idea averages 3.5/5, a real idea at 3.6 means nothing.
- **Allow repeats.** `repeats: 3` with different seeds shows how stable a brand's verdict is.
- **Ask a follow-up.** After a run, the ops lead can open any brand and type one more question. The session resumes with that brand's full history and appends the reply to the same transcript.
- **Run brands in parallel.** 4–6 at a time with a shared budget meter.
- **Stay text-only to keep cost flat.** The 14 Nov live 30-brand run was estimated at $0.23. Text snapshots and the change round add a few short turns per brand, and fact-sheet extraction runs once per brand, not every run.
- **One transcript format.** Each `events.jsonl` line holds `run_id, brand_id, stage, turn, speaker, role, text, model, tokens, cost_usd, ts`, plus a readable `transcript.md` per brand. Raw only, no summarising (out of scope for now).

## Changes between rounds, and when Cursor builds

Nothing is built during a run. Brands ask for changes, the FyBud agent describes them as done, and the brands react. Every request goes into a review queue, and the team decides after the run what Cursor actually builds. Runs stay text-only and cheap, and Cursor never has to be live while a teammate is running an experiment.

**Showing the app (stage 4) without images.** Streamlit's built-in test runner (`streamlit.testing.v1.AppTest`) runs an app with no browser and lists what it renders. The lab turns that into a short text snapshot per brand: tab names, KPI values, table headers with the top 5 rows, recommendation-card text and the available filters. The layout part is the same for every brand, so it's written once; only each brand's figures differ. Screenshots stay a host-only option for spot checks on 2–3 brands.

**The change round (stage 5):**

1. The brand asks for changes after reading the snapshot.
2. The proposer accepts what fits `change_policy` and narrows or declines the rest, at most 2 per round.
3. For each accepted change it writes a concrete description against that brand's data, for example "Recommendations now opens first and lists your 3 Blinkit SKUs with the lowest on-time fill".
4. The brand reacts as if the change is live. That reaction is scored separately from round 1.
5. Each request is saved with the brand, its own words, the change as described, and whether it was accepted, narrowed or declined.

**After the run: the review queue.** A Changes page merges similar requests across brands and runs. For each one it shows how many brands asked, their quotes and their reaction to the described change. A host marks each one Approve, Reject or Later, and the approved items become one build brief.

**Building approved changes.** The build runs on the lab server, not on anyone's laptop, when a host clicks **Build approved changes**:

- **Cursor CLI, headless:** print mode with `--force` inside the server's copy of the repo ([Cursor headless docs](https://cursor.com/docs/cli/headless)), using a `CURSOR_API_KEY` set on the server.
- **Cursor Cloud Agents API:** launches an agent on the GitHub repo and can open a PR for review. It's in public beta ([Cloud Agents API](https://cursor.com/docs/cloud-agent/api/endpoints)).

Either way, edits are limited to the demo app's folder and smoke-tested with AppTest on 3 brands. If the test fails, the previous version stays. The next experiment shows brands the real, built version. Builds are billed to whichever Cursor account owns the key; for a team, a service-account key is cleaner than a personal one.

## Hosting for teammates

Host it on one small Linux VM running Docker Compose. Your runbook is right that Vercel won't work, and Streamlit Community Cloud won't either: the lab needs long background jobs, a persistent disk and the Cursor CLI. All three rule out serverless hosts.

| Option | Setup | Good for | Catch |
| --- | --- | --- | --- |
| **0. Stopgap:** your PC + Tailscale or Cloudflare Tunnel | 30 minutes, nothing to rewrite | This week, 2–3 teammates | Only works while your PC is on; Windows-only scripts |
| **1. Recommended:** one Linux VM (any cloud, Mumbai region) + Docker Compose | A Dockerfile and a compose file | The real lab | You run one small server |
| 2. Later: managed containers with a volume (Railway, Render, Fly) | Same Dockerfile | Less server care | Persistent disk needs care; check the plan supports it |

What the compose file holds for option 1:

- `web`: the Streamlit lab (today's `lab/webapp`), with no long work inside the request.
- `worker`: picks up queued runs and approved builds; runs brand sessions, AppTest snapshots and Cursor builds. Concurrency is one experiment at a time, with brands in parallel inside it.
- `proxy`: Caddy for HTTPS, plus a login (a shared team password to start; Cloudflare Access with email login when the team grows).
- One volume `/data` holding `library/`, `experiments/` and `demos/`.

Around it:

- **Put the repo in Git** (a private GitHub repo). There's no `.git` folder today. Cloud Agents need a repo, and teammates need one to see what changed.
- **Secrets as server environment variables:** `OPENAI_API_KEY`, `CURSOR_API_KEY`, `LAB_PASSWORD`. Never in the repo.
- **Replace the pid-file jobs** in `jobs.py` with a small SQLite queue the worker polls, so a browser refresh or web restart doesn't lose a run.
- **Spend guardrails:** every run states its estimated cost before Start; a per-run cap (already there) plus a monthly cap per teammate name; spend shown on the Host page.
- **Start with 2 vCPU and 4 GB RAM** and resize if runs get slow. This is a starting guess, not a measured figure.

## Keeping it simple: the lab UI

Cut the eight pages down to four. Keep Streamlit for the lab itself: it already works, and your team knows it.

| New page | Replaces today's | What's on it |
| --- | --- | --- |
| **New experiment** | Run a test | A 4-step wizard: Brands → Problem → Proposal → Run. Every field pre-filled from the last experiment. Cost estimate and a Start button on the last step |
| **Experiments** | Start here, Verdict, Brand feedback, Jobs | A list of experiments. Each one opens to live progress, a tab per brand with the raw transcript and demo screenshots, an "Ask this brand a follow-up" box, the existing verdict view, and "Download all transcripts" (zip) |
| **Library** | Brands | Brands, mixes, problem cards and proposals, each with view, duplicate and edit. Edits save as a new version and never overwrite |
| **Changes** | Brand apps, Ask for a feature | The review queue of brand change requests (merged, with counts and quotes), the feature-request form, demo app versions, and Build approved changes (host only) |

UI rules to hand Cursor along with this:

- One primary action per page. "Run again with changes" on every finished experiment is the main way people iterate.
- No JSON, phase letters or file paths in Teammate view. Use stage names (Context, Pitch, Q&A, Demo, Feedback, Close). Keep the Host toggle for raw logs.
- Spend shown before Start, never only after.
- Archive the old doors: `run_lab.py`, `dashboard.py`, `consultant.py`, `generate_brand_apps.py`, the 30 `apps/Bxx_*/app.py` shells (`brand_hub.py` covers them) and `_review/`. Move them to `archive/` rather than deleting, and keep one CLI, `lab run experiments/<id>/experiment.yaml`, for you.

## Cursor prompts, in order

Run these one at a time in Cursor's Agent mode. After each one, review the diff and do a dry-run on 2 brands before you start the next. Each prompt assumes this doc is saved in the repo as `docs/LAB_V2_PROPOSAL.md` (export it as Markdown), so Cursor can read the full context.

**Git workflow** (the initial commit on `master` was made on 29 Nov):

1. Create a branch once with `git switch -c lab-v2`. `master` stays the working old lab until v2 is ready.
2. Export this doc as Markdown to `docs/LAB_V2_PROPOSAL.md` and commit it. It isn't in the repo yet, so prompt 1 ran without it. Re-export whenever the doc changes.
3. After each prompt: review `git diff`, run the tests or a 2-brand dry-run, then `git add -A` and `git commit -m "lab v2: prompt N – <what>"`. If a prompt goes wrong, `git restore .` plus `git clean -fd` takes you back to the last commit.
4. Push to a private GitHub repo when convenient (`git remote add origin <url>`, then `git push -u origin lab-v2`). Hosting and Cloud Agents both need it. `.env`, `.venv/` and `runs/` are already ignored.

Prompt 1's output is uncommitted right now. Commit it as is (step 3), then run 1b.

- [x] **1. Library and migration** (done 29 Nov)

```text
Read docs/LAB_V2_PROPOSAL.md (sections "Experiment spec" and "Code restructure").
Create lab/library/ with brands/roster.yaml, mixes/, problems/, proposals/.
Migrate lab/brands.json + personas.py into roster.yaml, splitting each brand into
locked_facts and persona. Create problems/fill_rate_otif.yaml and
proposals/lean_action_engine_v1.yaml from KNOWN_FEATURES, FAMILY_MODULES,
FEATURE_TO_MODULES and build_demo_brief(). Add pydantic schemas + a loader in
lab/core/library.py with validation errors in plain English. Don't change
run_experiment.py yet. Add a test that loads all files.
```

- [ ] **1b. Reshape the roster into a skeleton**

```text
Read docs/LAB_V2_PROPOSAL.md ("Experiment spec"). Reshape
lab/library/brands/roster.yaml from prompt 1 into a skeleton. Per brand:
- identity (locked): id, name, fictional, region, country, industry, currency,
  arr_band_label, arr_local
- persona: existing persona fields + constraint, hidden_tradeoff, customer_maturity
- slots (open): channels, sku_mix, sku_count, warehouses, lead_time_days,
  replenishment_cycle_days, demand_volatility, primary_pain. For each slot store
  a range or candidate list that fits the industry and country, using today's
  values only as hints, e.g. channels: {candidates: [...], min: 2, max: 5}.
Remove seeded_problem_family and other fill-rate fields from identity.
Add lab/library/brands/fact_sheets/ (empty) and a FactSheet schema: slot values,
source turn ids, filled_at, locked. Add slots_needed to
problems/fill_rate_otif.yaml. In the proposal, drop the build_brief demo type and
add change_policy (allowed, max_per_round). Update lab/core/library.py schemas,
plain-English errors and the test. Don't touch run_experiment.py.
```

- [ ] **2. Generic session engine**

```text
Build lab/core/session.py: one loop with stages context, pitch, qa, demo,
change_round, close, switched on by experiment.yaml. Build prompts only from
the library files (no fill-rate wording in code). Context stage: if the brand's
fact sheet lacks any of the problem's slots_needed, ask for them and extract
into fact_sheets/<id>.yaml (once, then locked); otherwise inject the sheet as
"what you've told FyBud so far" and log drift. Close stage = commitment
questions saved to close.json. Write events.jsonl in the schema in the
proposal, plus transcript.md per brand. Keep dry-run mode with canned replies.
Run brands in parallel (max 5) with one shared budget meter. Add
`python -m lab run experiments/<id>/experiment.yaml`. Leave the old scripts in
place until a 2-brand dry-run matches.
```

- [ ] **3. Problem packs**

```text
Move synthetic_generator/, packages/fillrate_kit and packages/fybud_actions into
lab/packs/fill_rate/ behind an interface: generate_data(brand, problem) -> dir,
fingerprint(dir) -> str, default_demo_app -> path. A problem card names its pack
or none; a problem with no pack runs as a talk-only experiment. Fix imports and
keep a dry-run green.
```

- [ ] **4. Wizard and Experiments pages**

```text
Rebuild lab/webapp as 4 pages per the proposal's "Keeping it simple" table:
New experiment (4-step wizard that writes experiment.yaml), Experiments (live
progress, per-brand transcript tabs, follow-up box, verdict, zip download),
Library (view/duplicate/edit with versioning; fact sheets read-only with a
host-only Re-interview button), Changes (review queue). Reuse ui_common.py
Teammate/Host modes. No JSON in Teammate view. Add "Run again with changes".
Move old entry points to archive/.
```

- [ ] **5. App snapshot for brands (text, no images)**

```text
Add lab/core/snapshot.py using streamlit.testing.v1.AppTest: run the
proposal's demo app with BRAND_DIR set to a brand's data folder and collect
tab labels, metrics, table headers + top 5 rows, card/markdown text and filter
widgets. Render a compact text snapshot: the layout once, the figures per
brand. Use it in the demo stage instead of build_streamlit_ui_walkthrough().
Log snapshot token counts per brand. Optional host-only flag to add Playwright
screenshots for at most 3 brands.
```

- [ ] **6. Change round, review queue, build after approval**

```text
Add the change_round stage: the brand asks for changes; the proposer accepts
within proposal.change_policy (max_per_round), narrows or declines, and
describes each accepted change concretely against that brand's data; the brand
reacts as if it is live; score this separately from round 1. Save
change_requests.json per run (brand_id, quote, described_change, decision).
Add lab/core/changes.py to merge similar requests across runs into
lab/review/change_requests.yaml with counts, quotes and status
(open/approve/reject/later). Add lab/core/builder.py with a CursorCliBuilder
(Cursor CLI print mode with --force, CURSOR_API_KEY from env) that turns the
approved items into one brief, limits edits to the demo app folder (reject if
git diff touches other paths), smoke-tests with AppTest on 3 brands and keeps
the previous version on failure. Host-only "Build approved changes" button on
the Changes page. Leave a stub CursorCloudBuilder for the Cloud Agents API.
```

- [ ] **7. Hosting**

```text
Add Dockerfile (Python + Cursor CLI) and
docker-compose.yml with web, worker, caddy and a /data volume. Replace the
pid-file jobs in jobs.py with a SQLite queue polled by the worker. Read
secrets from env vars only. Add a shared-password login and a monthly
spend cap per teammate name. Write DEPLOY.md for a fresh Ubuntu VM.
```

- [ ] **8. Signal quality**

```text
Add persona fields (skepticism, budget_authority, current_workaround,
past_bad_vendor) to roster.yaml and use them in brand prompts. Add a host-only
"Calibrate brands" button that runs a deliberately weak proposal
(library/proposals/_calibration.yaml) on the current brands and shows its mean
score next to real runs. Support repeats: N with different seeds, and show
per-brand spread on the verdict page. Add "Ask this brand a follow-up", which
resumes the brand session from events.jsonl.
```

## Risks to watch, and what's out of scope

| Risk | What it looks like | Guardrail |
| --- | --- | --- |
| Polite AI brands | Everyone scores 3–4 and nobody says no (already visible in the 14 Nov run) | Harsher personas, commitment questions in every close, occasional calibration, repeats |
| Imagined changes flatter | Brands love a change described in their own words, so change-round scores run high | Concrete descriptions, max 2 per round, proposer may decline, change-round scores kept separate from round 1 |
| Brands inventing facts | Channels or SKU counts change mid-run | Fact sheet filled once, then locked, plus a drift check (prompts 1b and 2) |
| Proposer overselling | FyBud agent promises things that aren't in the proposal | Prompt built only from the proposal file; `not_included` and `change_policy` enforced |
| Review queue piles up | Nobody reviews change requests, so the demo never improves | Merge duplicates, sort by number of brands asking, show open count on the Experiments page |
| Cursor builds breaking things | An app that crashes, or edits outside the demo folder | Builds only after approval, path guard, AppTest smoke test, previous version kept |
| Runaway spend | Teammates firing 30-brand live runs | Estimate before Start, per-run and monthly caps, text-only by default |
| Over-trusting the lab | Treating synthetic replies as market evidence | Keep the synthetic caveat on every verdict; use the lab to sharpen a pitch before talking to real brands, not instead of it |

**Out of scope for now,** as you said: summarising and interpreting conversations. The raw transcripts, `close.json` and the existing verdict page are all this proposal delivers. The one thing to keep from that later work: `close.json` uses the same fields for every experiment, so cross-experiment comparison can be added later without re-running anything.

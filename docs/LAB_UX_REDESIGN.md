# Ops Idea Lab — UX review and redesign

Dec 1, 2026 · @Thanish

The lab is organised around its own internals (problem cards, proposal ids, stages, fact sheets, change requests), not around the ops lead's job: *I have an idea → ask brands → read what they said → decide*. Most of the confusion is naming and structure, not the framework, so fix that first and keep Streamlit for now.

## Glossary: what the screens are actually saying

The screens use 15 internal names that an ops lead has never been taught. Each one gets a plain name on screen; the internal name stays only in code and files.

| On screen today | What it actually is | Plain name to use |
| --- | --- | --- |
| Problem card (`fill_rate_otif`) | A saved description of the ops problem: who feels it, symptoms, the metrics that show it, what the brands get asked about it | **The problem** |
| `talk_only_discovery` | Not a problem at all: a mode with no data and no demo | **"Talk only, no demo"** toggle |
| Proposal (`lean_action_engine_v1`) | Your idea: the pitch, what's in and out, and the questions you want brands to answer | **Your idea** |
| Mix / Brand roster | Which of the 30 fictional brands take part | **Brand panel** |
| Fact sheet | What a brand has told us about itself (channels, SKUs, warehouses), saved and reused | **What we know about this brand** |
| Context | Brand describes its business | **Getting to know the brand** |
| Pitch | FyBud presents your idea | **Your pitch** |
| Q&A | Brand pushes back and asks questions | **Questions and objections** |
| Demo | Brand sees its own dashboard | **Demo on their data** |
| Feedback / Change round | Brand asks for tweaks; FyBud describes them as done | **Requested tweaks** |
| Close | Final questions: pilot, price, data, objection | **Final verdict** |
| Pilot score | Brand's 1–5 answer to "would you pilot this?" | **Would pilot (1–5)** |
| Change-round score | How the brand reacted to its tweaks, kept apart because it runs high | **Reaction to tweaks** |
| Practice / dry-run | Scripted replies, no AI, free | **Practice run (free)** |
| Teammate / Host | Normal user vs admin | Hide; admin lives on its own page |

## Screen-by-screen critique

The biggest gap is that **you can't type a problem or an idea anywhere**. The promise was "describe your problem and proposal, see how brands react"; the screens only let you pick pre-made files by their ids.

| Screen | What confuses today | Fix |
| --- | --- | --- |
| **New experiment** | Starts with brands, but your starting point is the idea. Problem and Proposal are dropdowns of file ids (`fill_rate_otif`, `lean_action_engine_v1`) with one or two options and no way to write your own. "Talk-only discovery" sits in the problem list. The name pre-fills as `talk_only_smoke_2`. The last step shows ids, "Save experiment.yaml only", and a budget in dollars | One page, idea first: problem in your words, idea in your words, then brands, then Start. Saved problems and ideas become templates you can start from, not the only choice |
| **Experiments** (also the Home page) | Opens on a list of run ids (`20261130_185058_live_2brands`), with dry-runs and smoke tests mixed in. Shows a stage strip (Context → Pitch → Q&A…) nobody explained. The verdict is raw keys (`commit_time_and_data: yes`). Transcripts are raw markdown headed `[context] turn 1`. No headline answer to "did my idea land?" | A list of tests as cards, each with a one-line result. A test page that opens on a summary (would pilot, price range, top objections), then conversations as chat bubbles under plain stage headings |
| **Library** | 30 expanders, each repeating a persona paragraph, with "Duplicate" buttons. Mixes is empty, and Problems and Proposals show raw settings. This is the lab's back office, not a daily screen | A **Brands** page of cards: who the brand is, what it told us, and how it talks. Problems and ideas are reached from New test; raw settings move to Admin |
| **Changes** | Mixes three jobs: reviewing brand tweak requests, a feature-request form, and the demo app. Asks are cut off mid-sentence, and statuses read "Status: approve" | What brands asked for appears inside each test's results. Approving and building moves to Admin |
| **Everywhere** | "View as Teammate/Host" toggle, "3 open change requests" banner and the synthetic caveat repeated on every page, and run ids instead of names | Remove the toggle (Admin is a separate page), show the caveat once on results, and use names everywhere |

**A conversation bug that makes it feel fake.** In the latest run, FyBud opens with "Acknowledged. I have the following locked fact sheet… I will not change these values" and lists the brand's facts back to it. The fact sheet is meant to be private background, not something said out loud. Fix this with the redesign (prompt UX-3).

## Proposed structure

Four pages plus a results view per test, built around the test as the main object. An ops lead lives in three: Tests, New test and Test results. Brands is reference; Admin is for whoever builds and pays.

&#91;embedded content: Redesigned lab · 3 daily screens, 2 back-office pages\]

The results page leads with the answer. Brand facts open from the panel picker and the conversation view; approving brand asks and building is an admin job.

## New test: one page, idea first

Replace the 4-step wizard with one scrolling form in five short blocks. It reads top to bottom like a brief you'd write to a colleague. Each block has a one-line explanation under its heading. Behind the scenes it still saves the same problem, proposal and experiment files, so the engine doesn't change.

| Block | Heading and one-line help on screen | Fields | Defaults |
| --- | --- | --- | --- |
| 1 | **What problem are you testing?** *Describe the ops pain the way a brand would feel it.* | "Start from a saved problem" (optional) → fills: problem in one line · who feels it · how it shows up · how they'd measure it | Empty, or the template picked |
| 2 | **What's your idea?** *What you'd offer them. Brands only hear what you write here.* | Start from a saved idea (optional) → your pitch · what it does · what it does not do · questions you want answered (pre-filled: pilot? price? data they won't share?) | Empty, or the template picked |
| 3 | **Show them a demo?** *Brands see your dashboard running on their own numbers.* | No demo / Fill-rate dashboard | Shown only if the problem has a demo app |
| 4 | **Which brands should we ask?** *30 fictional D2C brands: India and the US (6 each), the Gulf (6), Europe (6) and Asia-Pacific (6).* | Filter by country, industry and channel, with a live count ("12 brands"); expand to pick individual brands | All 30 |
| 5 | **Practice or real?** | Practice (free, scripted replies, checks the setup) / Real (AI brands, ≈ ₹X, max ₹Y) | Practice |

A single **Start test** button. The test name is generated from the idea ("Lean Action Engine · 12 brands · 1 Dec") and can be edited after.

Two helpers make free text workable:

- **"Tidy this up"** under blocks 1 and 2: one cheap model call turns rough notes into the structured fields, for you to edit. That keeps the brand prompts as good as the hand-written files.
- **"Save as template"** after a test, so a good problem or idea can be reused and shared with the team.

## Test results: answer first, conversations second

The page answers "did my idea land, and why not?" in the first screenful. Raw conversations are one click down, for when you want to dig.

1. **Headline strip**, four numbers:
   - Would pilot (4–5 out of 5): "7 of 12"
   - Will give time and data next week: "5 yes · 4 maybe · 3 no"
   - Price they'd accept: range and median, in each brand's currency
   - Cost of this test
2. **Why brands said no or maybe**: the top objections, grouped, each with the brands that raised it and one quote.
3. **Brand by brand**: one row per brand with country, industry, would-pilot score, commitment, price, top objection and a "Read conversation" link. Sortable, so you can see which kinds of brands liked it.
4. **Conversation view** (per brand): chat bubbles, FyBud on the left and the brand on the right, under plain section headings: Getting to know the brand · Your pitch · Questions and objections · Demo on their data · Requested tweaks · Final verdict. A side panel shows "What we know about this brand" and the demo snapshot it saw. At the bottom: **Ask this brand a follow-up**.
5. **What brands asked for**: tweak requests and feature ideas from this test, grouped by ask, with how many brands asked. A host can approve them for the next build from here.

Keep "Reaction to tweaks" visibly separate from "Would pilot", with one line of help: *brands react to described tweaks, not built ones, so this runs high*.

## Streamlit or React

**Stay on Streamlit for this redesign, and plan React for when the team uses it daily.** Nothing in the confusion above is caused by Streamlit: it comes from labels, ordering and missing free-text inputs. Streamlit has the pieces the redesign needs: chat bubbles (`st.chat_message`), bordered cards, live status, forms, and proper page routing (`st.navigation`), which also removes today's CSS hack that hides the sidebar. Rewriting in React now would spend a week rebuilding what exists and still leave the naming problems.

The engine is already separate from the UI (`lab/core`, `lab/packs`), so moving later is cheap: add a small API (FastAPI) over the core and build a React front end on it.

| Switch to React + an API when… | Why Streamlit struggles there |
| --- | --- |
| Several teammates run tests at the same time on the hosted lab | Each browser tab re-runs the whole page on every click; shared state and long jobs get fragile |
| You want conversations to stream in live, brand by brand | Possible in Streamlit, but polling-based and clunky |
| Each test needs its own shareable URL (send a teammate "this test") | Streamlit's URLs are per page, not per object |
| The lab becomes something you show to real brands or investors | A polished, branded feel takes constant workarounds in Streamlit |

A reasonable trigger: when you start prompt 7 (hosting), decide based on how many teammates will use it in the first month. One or two people: stay. A team using it weekly: build the React front end as part of hosting.

## Cursor prompts, in order

Export this doc as Markdown to `docs/LAB_UX_REDESIGN.md` and commit it first, so Cursor can read the glossary and screen designs. Run one prompt at a time and commit after each, as before.

- [ ] **UX-1. Structure and words**

```text
Read docs/LAB_UX_REDESIGN.md. Restructure lab/webapp with st.navigation and
st.Page (remove the CSS that hides the sidebar nav). Pages: Tests (home),
New test, Brands, Admin. Remove the Teammate/Host toggle everywhere; Admin is
its own page, gated by LAB_HOST_PIN if set. Apply the glossary: no internal
ids, snake_case keys or stage codes in the UI. Add a lab/webapp/labels.py
mapping (stage, field and status names -> plain names) and use it
everywhere. Show the synthetic caveat once, on test results. Don't change
lab/core.
```

- [ ] **UX-2. New test as one page, idea first**

```text
Replace the 4-step wizard with the one-page "New test" form in
docs/LAB_UX_REDESIGN.md (blocks 1-5): problem in your words, idea in your
words (both can start from a saved template), optional demo, brand panel with
filters and a live count, practice or real with a cost estimate in INR and
USD. On Start, write the problem, proposal and experiment files the engine
already reads (new files, never overwrite) and launch the run. Add a "Tidy
this up" button that makes one cheap model call to turn rough notes into the
structured fields for editing. Auto-name the test from the idea and date.
```

- [ ] **UX-3. Test results page and a natural opener**

```text
Build the test results page in docs/LAB_UX_REDESIGN.md: headline strip
(would pilot 4-5, commitment yes/maybe/no, price range and median, cost), top
objections grouped with brands and one quote, a sortable brand-by-brand table,
a conversation view with st.chat_message bubbles under plain section headings,
a side panel with the brand's facts and the demo snapshot it saw, the
follow-up box, and "What brands asked for" grouped by ask. The Tests page
lists tests as cards with name, panel size, date, status and a one-line
result; hide practice runs behind a "Show practice runs" toggle.
Also fix the conversation opener: FyBud must never read the fact sheet aloud
("Acknowledged. I have the following locked fact sheet..."). The fact sheet
is private background; the opener should sound like a person starting a call.
```

- [ ] **UX-4. Brands and Admin**

```text
Brands page: one card per brand with name, country, industry, revenue band,
"What we know" (filled fact-sheet slots in plain words, with the brand's
quote on hover) and "How they talk" (one line of persona). Filters by country
and industry. Admin page: the review queue with approve and build, the
feature-request list, saved problem and idea templates, raw library files,
models, budget caps and spend. Remove the old Library and Changes pages.
```

After UX-3 it's worth a quick check: give the lab to someone who hasn't seen it, ask them to test an idea without help, and watch where they stop. That's the real test of this redesign.

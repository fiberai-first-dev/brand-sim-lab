---
title: "FyBud | Lean Owner & Action Recommendation Engine"
subtitle: "Revised builder specification for 30 synthetic D2C brands"
version: "1.0 — approved POC scope"
date: "14 November 2026"
---

> **BUILD DIRECTIVE — READ FIRST**  
> Revise the Operations Head’s original *OTIF Owner, Action and Ticket Loop: Build Specification* into a **read-only recommendation engine** for the 30-brand synthetic experiment. Build **exactly five capabilities**: **(1) ownership configuration, (2) action playbooks, (3) prioritized recommendations, (4) an optional lightweight recommendation log, and (5) outcome measurement**. Do **not** build a ticket system or any disguised equivalent. Preserve compatibility with upstream OTIF/fill-rate diagnosis wherever the current code already provides it. Report missing dependencies rather than inventing their business rules.

# 1. Outcome and definition of success

## 1.1 What we are building

FyBud must convert each evidence-backed service/fill-rate exception into a short, brand-specific decision aid: **what went wrong, what should be done next, who at this brand can act, why this is worth doing, and what observed data later says about the outcome**. The agent does not manage work execution.

The new system targets the central gap observed in the previous synthetic experiment: brands generally recognized the diagnosis and KPI views, but frequently found the resulting recommendations insufficiently actionable, tailored, integrated or supported by impact evidence. This extension addresses that gap **within a limited, read-only POC**, without claiming to solve actual execution or realtime operational integrations.

**Definition of a successful test**: each of the 30 brands receives at least one grounded recommendation for its selected synthetic issue (or a transparent *insufficient evidence* result); owner and actions are tailored to its operating context; priority is reproducible; any measured result is clearly distinguished from predicted uplift. A Phase C reviewer can inspect the entire evidence chain. A higher satisfaction score is a hypothesis to test, **not** an acceptance condition for software correctness.

## 1.2 The five and only five in-scope capabilities

| ID | Capability | Deliverable | Explicit limit |
|---|---|---|---|
| M1 | Ownership configuration | Brand-specific cause-to-role lookup, with optional named contact and fallback | No assignment queue, acknowledgement, dispute routing or workload management |
| M2 | Action playbooks | Configurable root-cause-to-intervention templates with triggers, prerequisites, safety guardrails and evidence | No PO writeback, allocation execution or action completion tracking |
| M3 | Prioritized recommendations | Ranked, explanation-rich action cards with expected impact range and urgency | No tickets, deadlines, escalation clocks or automatic task creation |
| M4 | Optional lightweight recommendation log | Idempotent append-only record of generated recommendation snapshots and optional feedback | No statuses, ticket IDs, SLAs, event-sourced workflow or notifications |
| M5 | Outcome measurement | Separate process, service and economic observations from later refreshed data; defensible before/after comparisons | No automatic claim of causality, no fabricated ROI or ticket closure |

## 1.3 Excluded, including features from the original specification

**Do not implement** `tickets.py`, ticket state machine, ticket actions, owner queue, ticket details, ticket transitions, evidence-submission workflow, confirmation buttons that advance work states, reminders, escalation timers, disputes and arbitration, external scheduler, recurrence/systemic tickets, notification transport, authentication/roster management application, automated learning or parameter changes, seven-page Streamlit UI, separate impact ledger tied to tickets, automatic operational writeback, or production database as a prerequisite. These are **not** dependencies to be recreated under new names.

A simple CSV/JSONL recommendation export and a read-only dashboard/card view are enough. Manual feedback on usefulness is allowed only as a small optional field in M4; it does not constitute task tracking.

# 2. Source fidelity, assumptions and dependencies

## 2.1 Sources supplied for this revision

- Original proposal: `Pasted markdown(2).md` ("OTIF Owner, Action and Ticket Loop: Build Specification"). It refers to **unprovided** `OTIF_Owner_Action_Impact_Agent_Prompt.md` (owner map, action tables, impact formulas) and `Layer_2_Dummy_Model.html` (HITL classification logic). Do not claim to have verified these unavailable artifacts.
- Previous 30-brand experiment: `experiment.json`, `events.jsonl`, `brand_reviews.json`, `brand_priority.json`, `brand_data_paths.json`, `satisfaction_results.json`, `product_backlog.json`, `inventory_results.json`, `report.md`.
- `brand_data_paths.json` contains Windows paths **pointing to** brand datasets, not the underlying SKU/PO/order records. The dataset directories are not part of the supplied attachment set. Test outcome calculations only after the builder has actual brand data, or use separately labelled synthetic fixtures.

## 2.2 Keep source-derived context separate from proposed defaults

Do not treat the original proposal's sample owner (`warehouse_manager`), hypothetical thresholds, INR-only fields, 16-cause taxonomy, 120 pair classifications, example 50/50 cause splits or verification rules as validated for all 30 brands. The first two companion files are needed to adopt the exact legacy rules. The seven test problem families listed later are **derived from the prior experiment’s brand-priority metadata**, not a verified universal cause taxonomy.

Prefer reusing existing Layer 1 flags, Layer 2 RCA and dashboard components. If they are unavailable, build the new modules behind a strict documented input contract with fixture adapters; **do not** port or fabricate an unknown Layer 2 model.

# 3. Revised architecture and pipeline

```text
Existing operating profile (Phase A) + discovery evidence (Phase B)
                   |                           |
                   +------------+--------------+
                                v
                  Brand configuration / constraints
                                |
Existing Layer 1 flags + Layer 2 RCA + underlying order/SKU evidence
                                |
                  Validate / preserve uncertainty
                                |
             +------------------+-----------------+
             |                                    |
     M1. Map accountable role             M2. Select playbooks
             |                                    |
             +------------------+-----------------+
                                v
                    M3. Rank and explain actions
                                |
                  Read-only recommendation cards
                         |                |
              M4. Optional log     M5. Later KPI/impact
                                   observation (if data)
                                |
                    Phase C evaluation & evidence
```

Design principles: deterministic decisions; configuration as data; brand isolation; traceability to source records; abstention rather than speculation; no silent data fabrication; human approval for any action outside FyBud; locale/currency correctness; repeated evaluation of the same snapshot must give the same ranked output.

## 3.1 Minimal repository addition

```text
fybud_actions/
  config/
    brands/                  # B01.yaml ... B30.yaml (validated config)
    cause_map.yaml           # existing codes -> candidate roles / playbooks
    playbooks.yaml           # action catalog with prerequisites & safety
    priority.yaml            # weights and scoring method
    metrics.yaml             # service metric formulas and baselines
  core/
    validate.py              # schema and missing-data checks
    ownership.py             # M1 deterministic brand-specific resolution
    playbooks.py             # M2 filtered action selection
    prioritize.py            # M3 ranked candidates
    recommend.py             # orchestrator, structured output
    log_optional.py          # M4 opt-in JSONL/CSV snapshots
    outcomes.py              # M5 observational measurement
  adapters/
    existing_rca.py          # upstream flags / Layer 2 ingestion
    brand_context.py         # A/B evidence & optional local brand data
  tests/
    test_ownership.py
    test_playbooks.py
    test_priority.py
    test_isolation.py
    test_idempotency.py
    test_outcomes.py
    test_30_brand_smoke.py
  fixtures/                  # labelled illustrative synthetic examples
  README.md
```

A UI is optional and should reuse the present app: add **one recommendation panel** and **one compact outcomes panel**, not an independent workflow application. No Streamlit hosting, database, user-authentication or scheduler assumption is required for this limited implementation.

# 4. Input and output contracts

## 4.1 Normalized input (one exception / risk record)

Provide an adapter from the existing system to the following **minimum** structure. Values absent from upstream data must remain `null`/`unknown`, not inferred. Preserve source units and timestamps.

```json
{
  "brand_id": "B01",
  "flag_id": "example-flag-001",
  "observed_at": "2026-11-14T10:00:00+05:30",
  "source_record_refs": ["illustrative-order-101"],
  "sku": "SKU-104",
  "channel": "Blinkit",
  "issue_type": "stock_availability",
  "cause_candidates": [
    {"code": "supplier_delay", "confidence": 0.77, "evidence_refs": ["po-late-101"]}
  ],
  "ordered_qty": 500,
  "fulfilled_qty": 350,
  "lead_time_days": 3,
  "available_stock_units": null,
  "promised_at": null,
  "delivered_at": null,
  "unit_price": null,
  "currency": "INR",
  "missing_fields": ["available_stock_units", "unit_price"],
  "data_source": "synthetic_fixture_example"
}
```

**Illustrative only:** the numbers above are a worked example, **not** MasalaTrail's observed data. Actual upstream flags may carry a different schema; document the adapter's field mapping. Do not assume OTIF is identical to unit fill. Date-window and acceptance rules must come from the brand or be explicitly marked as unconfirmed.

## 4.2 Structured recommendation output

```json
{
  "recommendation_id": "stable-hash-of-brand-flag-playbook-version",
  "brand_id": "B01",
  "flag_id": "example-flag-001",
  "config_version": "v1",
  "cause": {"code": "supplier_delay", "confidence": 0.77},
  "owner": {"role": "procurement_lead", "person": null, "basis": "brand_config", "needs_review": false},
  "action": {
    "playbook_id": "SUPPLIER_ETA_RECHECK",
    "instruction": "Confirm revised supplier ETA for SKU-104 and assess approved contingency stock",
    "prerequisites": ["supplier_PO_status"],
    "execution_mode": "human_only"
  },
  "priority": {"score": 73, "band": "high", "rationale": ["service impact", "replenishment urgency"]},
  "expected_impact": {"type": "units_at_risk", "value": 150, "basis": "ordered minus fulfilled", "currency": null},
  "evidence_refs": ["illustrative-order-101", "po-late-101"],
  "data_gaps": ["available_stock_units", "unit_price"],
  "measurement_plan": {"baseline": "unfilled_units", "follow_up": "next_available_snapshot"},
  "is_demo_fixture": true
}
```

All fields above illustrate an **output schema**, not a calculated, customer-specific recommendation. Priority `73` is a placeholder example; a real run must produce it from transparent versioned weights. `expected_impact.value = 150` is simply the unfilled quantity; it is **not** guaranteed recoverable volume.

# 5. M1 — Brand-specific ownership configuration

## 5.1 Required behavior

Resolve a **role able to perform the recommended action**, not merely a department associated with a problem category. The mapping hierarchy is: (1) brand + channel + cause + action, (2) brand + cause + action, (3) brand + cause, (4) brand-wide default operations owner. If none is supported, return `owner.unknown=true` and request configuration. A person name is optional; do not invent one. Multi-cause RCA may generate multiple role/action recommendations; do not force a 50/50 financial responsibility allocation.

Capture lightweight brand configuration: roles actually available, relevant channels, operational constraints, timezone, currency, acceptable intervention types, and read-only data sources. A lean D2C brand may combine planning and procurement in one role; enterprise naming should not be imposed. Separate **action owner** from optional **consulted role**; no elaborate RACI workflow is needed.

## 5.2 Suggested configuration shape

```yaml
brand_id: B01
brand_name: MasalaTrail
currency: INR
timezone: Asia/Kolkata   # confirm from brand; this is a local example
channels: [Blinkit, Zepto, Amazon, Nykaa, Direct]
roles:
  operations_lead: {label: Operations Lead, person: null}
  procurement_lead: {label: Procurement Lead, person: null, status: proposed}
default_owner_role: operations_lead
owner_rules:
  - when: {cause: supplier_delay, action_type: supplier_escalation}
    owner_role: procurement_lead
    status: proposed  # do not present as confirmed brand agreement
constraints: [read_only_erp_wms, expiry_sensitive, show_INR_value_case]
```

When only Phase A/B narrative supports a role or constraint, attach `source_event_ref` and `status: proposed`. When a role is absent from the brand configuration, use the valid brand fallback or return `needs_review`—never quietly assign a non-existent person.

# 6. M2 — Root-cause-specific action playbooks

## 6.1 The playbook contract

For each supported cause, define: cause code, detectable symptom, evidence prerequisites, available action types, action steps, eligibility/contraindications, required role capability, acceptable outcome metric, uncertainty handling, and brand/channel constraints. The playbook must include at least one **safe diagnostic or mitigation suggestion** for low-confidence situations; it must not suggest changes unsupported by available data.

Three action modes are allowed inside the playbook catalog: `diagnose` (collect missing evidence), `mitigate` (reduce immediate service risk), and `prevent` (reduce recurrence). These are **recommendation categories**, not ticket tiers or time-based execution workflows. Each recommended step remains advisory and human-approved.

## 6.2 Candidate cross-brand playbooks (configurable, not a claimed legacy cause map)

| Experiment family | Illustrative actionable recommendation | Required evidence / safeguard | Candidate owner capability |
|---|---|---|---|
| Stock availability | Check stock-cover shortfall and recommend a feasible reorder or redistribution review | Inventory by location, committed stock, replenishment lead time, shelf-life/MOQ where relevant | Inventory planning or procurement |
| Supplier delays | Identify late supplier/PO lines; suggest supplier ETA confirmation, expedite review or alternate supply | PO dates, receipt history, supplier lead times, approval for expedite | Procurement / supplier management |
| Allocation | Recommend review of reservation rules and channel-specific reallocations | Free vs reserved stock, channel commitments, allocation policy | Inventory / channel operations |
| Picking | Surface SKU/location pick-error exceptions and recommend bin/master-data check or re-pick process review | Pick records, exceptions, WMS rules | Warehouse operations |
| Appointments | Identify booking/cutoff failure and recommend rebook or logistics coordination | Slot SLA, dock/retailer booking records, last-mile constraints | Logistics / fulfilment |
| Master-data validation | Identify inconsistent SKU, pack size or product attributes and recommend controlled data correction review | Source/target values, field provenance and change authority | Systems / catalogue operations |
| Expiry planning | Suggest FEFO review, expiry-aware replenishment or targeted stock transfer | Batch expiry, remaining shelf-life, saleability, marketplace acceptance rules | Inventory / quality operations |

Additional channel-specific examples may be added **inside these playbooks** (quick commerce, Shopify, Amazon, retail, subscription, cross-border, seasonal promotions) only when supported by actual brand context. No standalone alerting engine is authorized in this scope. A proactive risk flag from an existing upstream detector may flow through the same playbook and recommendation pipeline.

## 6.3 Exclusions and safe handling

Do not automatically issue purchase orders, move inventory, change credit holds, reroute carriers, notify external suppliers, change ERP/WMS data, or promise recovered sales. If no action is clearly feasible, recommend a diagnostic check and label the blocking data. For a cause relationship that is ambiguous, do not let the LLM silently choose an ancestor or split monetary accountability; emit alternatives and request review.

# 7. M3 — Prioritized, evidence-grounded recommendation cards

## 7.1 Ranking approach

Rank feasible candidate actions **within each brand**, not by mixing order values across currencies or comparing synthetic brands' commercial scale. Separate (A) eligibility/safety filters from (B) priority scoring. Illustrative score dimensions: service severity, time-to-risk, expected benefit, evidence quality, and operational feasibility. Put adjustable weights in `priority.yaml` and display the component scores and missing inputs.

**Initial scoring formula (proposed default, not taken from the original Runtime Prompt):**

`priority_score_0_100 = 0.30*severity + 0.25*urgency + 0.20*expected_benefit + 0.15*evidence_quality + 0.10*feasibility`

Each component is normalized to 0–100. Missing evidence reduces confidence and may make an action ineligible; it must not be silently scored as average. The weights can be reviewed after test results, but **do not optimize them directly to satisfy synthetic reviewers**. Report priority with its numerical inputs and `scoring_version`.

Return at most **three primary recommendations per exception** in the initial POC, ordered by priority. Each card must answer: What happened? Why do we believe this? What is the concrete intervention? Who can do it? What should they check first? How urgent is it? What impact is realistically at risk? What evidence later would show progress? Use separate slots for `observed`, `estimated`, `not_available` and `needs_confirmation`.

## 7.2 Critical distinction: useful but not executable

An action must be more specific than "contact supplier" or "improve allocation". It should identify the affected supplier, SKU/warehouse/channel, relevant observed quantity or delay, conditional next step, owner and expected measurement whenever evidence permits. If the needed quantity or target is unavailable, request it rather than inventing it.

# 8. M4 — Optional lightweight recommendation log

Add `ENABLE_RECOMMENDATION_LOG=false` by default. When enabled, store a single append-only JSONL or CSV **snapshot per unique recommendation-version and input snapshot** containing: recommendation ID, brand ID, flag ID, generated time, source/evidence references, owner role, playbook ID, priority, assumptions, config version, output hash and optional user feedback (`useful`, `not_useful`, `unclear`, plus free-text comment).

Use a stable idempotency key such as `hash(brand_id, flag_id, playbook_id, config_version, input_snapshot_hash)`. Re-running unchanged inputs must not generate duplicate log entries. A new data snapshot may generate a new recommendation snapshot linked by `supersedes_recommendation_id`, without lifecycle or status transitions. The log is for **analysis and traceability only**; it must have no acknowledgement, assigned/due dates, closure, blocked states, escalation, or performance incentives.

Use per-brand file paths or partitions; never mix brand records. A file log is acceptable for local synthetic testing. Document that local files are not durable production storage.

# 9. M5 — Outcome measurement without ticketing

## 9.1 Outcome contract

For any recommendation, calculate three **independent** fields from available later snapshots:

1. **Process observation** (if data exists): did the recommended operational condition change? E.g., supplier ETA updated, allocation imbalance reduced, missing master field corrected. Do not assume a person's intervention caused it.
2. **Service observation** (if data exists): did accepted unit fill, on-time unit fill or OTIF improve under a fixed metric definition? Preserve differences among ordered, accepted, dispatched, delivered, on-time and in-full.
3. **Economic observation** (only with supported inputs): at-risk value, observed lost sales, or observed incremental margin; each with formula, assumptions and relevant currency. Do not conflate gross order value with recovered profit.

Each observation needs `baseline_window`, `followup_window`, `unit`, `source_record_refs`, `data_completeness`, `calculation`, and `confidence/limitation`. If data is absent, output `not_measurable` and specify what is required. An actual later action need not be confirmed through FyBud: the goal is to **measure outcomes**, not to track tasks.

## 9.2 Suggested metric safeguards

- **Unit fill rate**: fulfilled units / ordered units, where the brand's exact accepted/ordered convention is explicit.
- **On-time unit fill**: units delivered by the agreed cutoff / eligible ordered or accepted units, with the denominator and timestamp window declared.
- **Order-level OTIF**: orders meeting both on-time and in-full conditions / eligible orders; never substitute the unit-fill fraction without explanation.
- **Unfilled units at a snapshot**: ordered units − fulfilled units; this is not automatically lost sales or recoverable units.
- **At-risk sales value**: units at risk × price, where the price and saleability are known; flag as *gross at-risk value*, not uplift.
- **Observed margin**: measured incremental net revenue and variable costs, with inventory holding, expedite and waste effects considered where data is available.

The previous `inventory_results.json` compares **periodic vs daily reorder review** in a toy synthetic unit-fill experiment; it is explicitly *not* evidence of product-induced OTIF improvement or profitability. Do not use it as an observed ROI claim. For simulation pilots, prefer test/control or matched baseline when feasible; otherwise label comparisons observational and non-causal.

## 9.3 Outcomes feedback view (not ticket status)

Display: recommendation ID, initial problem/KPI, later snapshot period, direction/size of observed change, data caveats, and whether the result is **not measured / observed change / supported effect estimate**. Never display `closed`, `resolved`, `verified ticket` or similar labels. A negative or inconclusive result is valid evidence and must be preserved.

# 10. Explicit handoff from Phase A/B to Phase C

This is essential to avoid repeating the previous simulation's discovery-to-demo mismatch.

| Stage | Required capture | Verification rule |
|---|---|---|
| Phase A — operating profile | Main service failure, channel, operational constraints, available roles, current workflow and data latency | Config evidence references must point to the original transcript or documented brand record |
| Phase B — product discovery | Requested capability, expected action, feasibility constraints, success metric and pilot/ROI objections | Each must-have receives a stable `requirement_id` and mapped playbook or explicit `not_implemented` |
| Phase C — demonstration | At least one real recommendation card using the brand's data or clearly labelled fixture, plus owner, action, priority and measurement plan | A reviewer sees concrete evidence—not a future promise, abstract module list or unrelated dashboard |

For each brand, generate a compact `requirement_trace` table: `requirement_id`, `source_phase`, `source_event_ref`, `requirement`, `mapped_module`, `evidence_demo_ref`, `status` (`demonstrated`, `partially_demonstrated`, `not_implemented`, `needs_data`). **Do not infer that a requirement has been implemented merely because the agent's narrative says it will be built.**

This POC does not promise to satisfy every requirement from earlier Phase B discussions: e.g. realtime APIs, automatic PO execution and ROI causality may be explicitly out of scope. Transparency is preferable to a false pass.

# 11. Thirty-brand test matrix

The following testing focus comes from `brand_priority.json`, and names/currencies from `brand_data_paths.json`. The final historical scores come from `satisfaction_results.json`. **The `tier` values (A/B/C) in `brand_priority.json` refer to data/module depth, not experiment Phases A/B/C.** Brands may have several problems; this is only the **selected test family**, not an exclusive diagnosis.

| ID | Brand | Region / currency | Selected test family | Prior Phase C |
|---|---|---|---|---|
| B01 | MasalaTrail | India / INR | stock availability | 2/5 |
| B02 | GlowSutra | India / INR | allocation | 2/5 |
| B03 | LoomLane | India / INR | supplier delays | 2/5 |
| B04 | NourishNest | India / INR | appointments | 2/5 |
| B05 | PawBowl | India / INR | master-data validation | 2/5 |
| B06 | UrbanBasket | India / INR | picking | 2/5 |
| B07 | SnackHarbor | USA / USD | expiry planning | 2/5 |
| B08 | RadiantForge | USA / USD | stock availability | 2/5 |
| B09 | FitRidge | USA / USD | allocation | 4/5 |
| B10 | HomeSprig | USA / USD | supplier delays | 2/5 |
| B11 | LittleComet | USA / USD | appointments | 2/5 |
| B12 | CircuitBloom | USA / USD | master-data validation | 2/5 |
| B13 | NordLeaf | Europe / EUR | picking | 2/5 |
| B14 | BelleMosaic | Europe / EUR | expiry planning | 2/5 |
| B15 | BiscuitVale | Europe / GBP | stock availability | 2/5 |
| B16 | VeloraWear | Europe / EUR | allocation | 2/5 |
| B17 | CasaRia | Europe / EUR | supplier delays | 3/5 |
| B18 | PawNord | Europe / EUR | appointments | 2/5 |
| B19 | DesertBite | Middle East / USD | master-data validation | 2/5 |
| B20 | OasisGlow | Middle East / USD | picking | 2/5 |
| B21 | MajlisLiving | Middle East / USD | expiry planning | 2/5 |
| B22 | SwiftAbaya | Middle East / USD | stock availability | 2/5 |
| B23 | PalmPaws | Middle East / USD | allocation | 2/5 |
| B24 | MiniOasis | Middle East / USD | supplier delays | 2/5 |
| B25 | HarborCrave | Asia-Pacific / USD | appointments | 2/5 |
| B26 | KireiForm | Asia-Pacific / USD | master-data validation | 2/5 |
| B27 | SouthernPaw | Asia-Pacific / USD | picking | 2/5 |
| B28 | KainWorks | Asia-Pacific / USD | expiry planning | 2/5 |
| B29 | SeoulPulse | Asia-Pacific / USD | stock availability | 4/5 |
| B30 | PurePantry | Asia-Pacific / USD | allocation | 2/5 |

### 11.1 Testing requirements for each brand

1. Generate/load a brand configuration from the actual operating/discovery evidence; attach evidence references for each role and constraint. Unconfirmed items remain `proposed`.
2. Ingest one known synthetic exception from the **actual** brand dataset or an explicitly named fixture. Preserve its expected cause and source evidence.
3. Produce 1–3 ranked cards. Confirm the owner belongs to the configured brand; no cross-brand names, currency, channels, warehouses or constraints may leak.
4. Validate at least one **positive** case, one **insufficient-data/abstention** case and one **contraindicated/unsafe-action** case for that family. This is a test design requirement, not an assertion those cases currently exist in the uploaded records.
5. Generate the Phase B → Phase C requirement trace. Include the current module boundaries and missing demo evidence.
6. Supply an outcome scenario with two data snapshots when possible; otherwise explicitly state the data missing for a real measurement. Do not manufacture a favourable outcome.
7. Run a fixed evaluator rubric on all 30 brands; record whether the reviewer judged owner fit, specificity, feasibility, evidence and measurable value, separately from pilot willingness.

### 11.2 Fixed Phase C review rubric (proposed)

Score five dimensions **0–2 each**: correct and credible RCA (0–2); brand-specific owner (0–2); operationally specific/feasible action (0–2); transparent prioritization and evidence (0–2); honest, testable outcome or value plan (0–2). Total 0–10. Keep the synthetic reviewer's free-form 1–5 satisfaction separate; do not mechanically transform this rubric into that score. Evaluate all variants with the same rubric and same source material.

### 11.3 Evidence integrity

A high final score is not proof of product-market fit. The original experiment's final distribution was 27 brands scoring 2, one scoring 3 and two scoring 4. Use this as a historical reference, not a tuning target. Differences in evaluator tolerance and the synthetic nature of the data must be acknowledged.

# 12. Tests and acceptance criteria

## 12.1 Unit and contract tests

- Every of the 30 brand IDs has loadable configuration and receives a valid currency/region/channel context; missing source fields are explicit, not invented.
- Ownership selection applies brand-specific mapping and fallback; a missing owner produces `needs_review`. Two different brands with the same cause may map to different roles.
- Action selection respects prerequisites and contraindications. A missing stock location or supplier ETA prevents unsupported quantity-specific orders.
- Same input snapshot/configuration produces the same ranked recommendations and explanations. Priority ranking is reproducible and sensitivity-tested for changed urgency and severity.
- Never merge currencies, assume exchange rates, default to INR, or treat historical revenue as recovered value.
- With logging **off**, no recommendation history file is written. With logging **on**, repeated identical runs do not duplicate entries.
- Outcome logic distinguishes no follow-up data, unchanged outcome, improved outcome and deteriorated outcome. An external fulfilment event is not automatically attributed to FyBud.
- A human-readable recommendation renders with clear source, relevant facts, assumptions, owner, concrete intervention, risk and proposed measurement.

## 12.2 Scenario coverage

At minimum, cover the seven priority families in Section 6.2, plus: multiple independent causes; ambiguous causal chains; conflicting brand roles; unknown supplier ETA; zero available stock; near-expiry stock (do not recommend an unsafe transfer); high-value but low-confidence exception; late transport with already-completed delivery; cross-border constraint; low-capacity small team; recurring synthetic flag; and a negative outcome after a recommendation.

**Legacy HITL warning:** The original specification documents unresolved issues in its HTML (displayed class counts, order-dependent nesting owner, an AR–TransitDelay taxonomy mismatch and placeholder 50/50 splits). Do not silently copy or “fix” these business rules. If exact legacy cause/owner behavior is required, request the two companion files and explicit owner approval before relying on them.

## 12.3 Release acceptance gate

Consider the lean extension implemented only when:

1. All five selected capabilities are present; M4 can be turned off without affecting the others.
2. There is **no ticket entity**, ticket state, owner queue, scheduler, escalation or hidden operational action runner in the implementation.
3. All 30 brand configs load and pass validation; each has a representative end-to-end recommendation or a transparent missing-data report.
4. All seven test families and adverse/unknown-data scenarios pass.
5. Every output recommendation links back to the original flag and supporting evidence; no fabricated data or exact ROI claims.
6. At least one Phase C demo per brand explicitly traces a Phase B need to owner + action + priority + measurement; non-covered must-haves are disclosed.
7. Unit tests, 30-brand smoke tests and deterministic reruns complete successfully; results are saved in the test report.

# 13. Agent build instructions and outputs

**Implementation sequence (do this, not a ticketing rewrite):**

1. Inspect the existing repository and locate the current OTIF/fill-rate flag and RCA output. Report existing interfaces and missing prerequisites first.
2. Build configuration validation and a 30-brand `config/brands/` factory based only on the provided metadata and evidence. Mark unsupported fields `unknown` or `proposed`.
3. Implement M1 and M2 as deterministic pure functions, then M3 ranking and a small recommendation renderer.
4. Add M5 observational outcome comparison using data adapters. Implement M4 as a separately toggled optional log last.
5. Generate smoke tests and fixed evaluation cases for all 30 brands, trace Phase B requirements, and produce evidence-rich before/after examples (without guaranteeing positive uplift).
6. Provide a short final engineering handoff: implemented modules, file changes, CLI/UI instructions, tests passed/failed, unimplemented requirements, data blockers and known risks.

**Required outputs:** source code for M1–M5, one README, 30 brand configuration files (or equivalent validated records), actionable playbook catalog, deterministic priority configuration, input/output contracts, comprehensive tests, sample recommendation cards, an optional recommendation-log sample, and an outcome measurement report noting unknown/unsupported claims. Do not create a production deployment unless separately requested.

## 13.1 Boundaries the agent must acknowledge before coding

- The original Runtime Prompt and HTML are missing. No validated port of their 16-cause mapping, owner rules or value splits can be claimed.
- Real brand-level data directories referred to by `brand_data_paths.json` are not part of this handoff. Use source-connected datasets only if available; otherwise test with explicitly labelled fixtures and identify quantitative evaluation as pending.
- The historical simulator tested synthetic agents, not actual customers. Never present results as real commercial uplift.
- Locale and currency are brand fields, not universal constants. Direct/indirect distributor structures from the original proposal are optional only where a specific brand operates that way.

# 14. Decision record — what changed from the Operations Head’s proposal

| Original proposal element | Revised decision | Treatment |
|---|---|---|
| Ownership / accountable role resolution | **KEEP, simplify** | Brand-level cause + action → role; no assigned work queue |
| Action library and tailoring | **KEEP** | Advisory playbooks with prerequisites and concrete instructions |
| Priority scoring | **KEEP** | Explainable per-brand ranking, confidence and feasibility |
| Ticket event history / audit | **REPLACE with optional lightweight log** | Recommendation snapshots and optional usefulness feedback only |
| Verification and impact ledger | **REPLACE with outcome measurement** | Independent observed KPI/economic measures; no closure decisions |
| HITL handling | **NARROW** | Abstain or request evidence/owner review inside M1/M2; no HITL queue |
| LLM messages and digests | **NARROW** | Optional language formatting of recommendations only; never owns decisions |
| Ticket creation, states, owner responses, reopens | **REMOVE** | Not required in POC |
| Reminders, escalations, disputes, notification channels | **REMOVE** | Not required in POC |
| Recurrence, systemic tracking, learning-driven config changes | **REMOVE** | No automatic learning loop in POC |
| External scheduler, durable production database, seven Streamlit pages | **REMOVE** | Keep pure functions and optional read-only display |
| Legacy Layer 2 port from HTML | **DEFER pending files** | Do not guess unavailable classification logic |
| Seed data and demo | **RETAIN as testing practice only** | Test five modules on 30 synthetic brands, not a ticket lifecycle |

---

**Final directive:** Build the smallest trustworthy bridge between *RCA* and *specific, owner-mapped, prioritized, measurable recommendations*. **No ticketing system.** If a capability requires a full workflow engine to function, omit it from this iteration and flag the dependency instead of quietly enlarging scope.

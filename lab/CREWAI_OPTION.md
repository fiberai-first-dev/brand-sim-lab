# Switching to CrewAI later

Yes: CrewAI can call OpenAI models and run role-based agents. The supplied Python starter instead uses explicit Responses API calls for **turn control, cost accounting and experimental reproducibility**. For a natural two-party conversation with an independent brand and a shared FyBud state, don't create a single unbounded `Crew` containing all 60 participants; you may get uncontrolled handoffs, cross-brand information leaks and large costs.

## Suggested design

Use CrewAI **Flows** as the outer controller, with one short-lived crew or agent call per speaker turn. Preserve the exact data contracts in `brands.json`, `sim_engine.py`, and the JSON output schemas.

```text
CrewAI Flow
  select_brand -> brand_ops_agent -> fybud_agent -> decide_next_turn
                                                  -> brand_finance_agent (optional)
                                                  -> final_review
                                                  -> update_shared_backlog
                                                  -> save_transcript
                                                  -> next_brand
```

Your shared `product_backlog.json` should be available only to FyBud. Brand agents should see their own profile and that brand's dialogue, **not other brand's confidential data**. For independent repeats, reset the shared backlog and random seed; for cumulative learning, retain it deliberately.

To create the official Flow scaffold (in another folder after installing CrewAI):

```bash
pip install crewai
crewai create flow fybud-lab-flow
```

Then replace the generated research crew's agents/tasks with brand operations, brand finance, and FyBud roles. Use a Flow to manage state, alternate speakers, stop after your selected rounds, and persist experiment events.

For current CLI conventions and platform support, refer to https://docs.crewai.com/ and https://github.com/crewAIInc/crewAI. The scaffold commands are supported in CrewAI's current official Quickstart, but versions change; this file is an architectural migration note, **not an independently tested CrewAI adapter**.

## When LangGraph is worth adding

Use LangGraph when you need interrupt/resume midway through a customer conversation, per-brand checkpointed state, approval gates, conditional switching between agents, repeated tests, or branching product decisions. In a larger build, move the state machine first, leaving the simulator and brand profiles as pure Python.

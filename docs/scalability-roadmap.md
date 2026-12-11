# Scalability Roadmap — Synthetic Gen Z Audience Engine

## What's true today (honest baseline)

- **One category simulated end-to-end, others ingestible but not yet simulatable.** Butter concept tests, Gen Z only, 4 fixed concepts, 5 proxy-derived personas, fully wired through simulate/validate/critique. The Data Ingestion Agent can already onboard an arbitrary new xlsx/csv (any category) and propose its schema - verified against a real file it had no prior knowledge of - but a newly-ingested dataset isn't yet wired into simulate_segment_response's hardcoded concept/KPI assumptions (see Horizon 1).
- **Panel-level simulation, not individual respondents.** The LLM simulates aggregate persona reactions; individual synthetic *demographic* records exist (for population validation) but are not individually LLM-generated.
- **Single-session memory.** AgentCore Memory is wired but each run is independent; no cross-session learning yet.
- **5 agent roles, 1 deployed runtime.** Orchestrator, Simulator, Validator, Critic, Data Ingestion - all running as agents-as-tools inside one AgentCore deployment, not 5 separate services.
- **Two real, unlinked audience sources ground the simulation.** The butter study's 364 Gen Z respondents (persona derivation + validation) plus a real third-party Merkury-style panel of 5,224 Gen Z people (demographics + purchase propensity, grounding only). They're never merged - no shared ID exists between them.

This section is deliberately specific about what doesn't scale yet, so the roadmap reads as engineering judgment, not a sales pitch.

## Horizon 1 (weeks): Generalize beyond butter, same architecture

- **Wire ingested datasets into simulation.** The Data Ingestion Agent already produces a reviewed, approved schema and loads it into its own DuckDB file (`load_proposed_schema`). The remaining work is making `simulate_segment_response`/`validate_against_benchmark` read that schema instead of the hardcoded `KPI_KEYS`/`CONCEPTS` list, so a newly-ingested category gets the full pipeline, not just a loaded table.
- **More behavioral-validation rules per category.** The current 5 rules are butter/persona-specific; each new category needs its own 3-5 domain rules (e.g. a skincare test would check ingredient-sensitivity logic differently than a food test).
- **Richer ingestion loader.** Today's loader keeps raw codes as-is (no value-label decoding, no quality filtering); the ingestion agent already identifies the right filters to apply (e.g. it correctly flagged `status=3` qualified-only and speeder/straightliner exclusion on our own test file) - the loader just needs to apply what the agent already found.
- **The Merkury panel is already category-agnostic.** It's general demographic/purchase-propensity data, not butter-specific - it can ground any new category's audience the same way it grounds butter today. Extending it to other age cohorts (not just 18-29) is a one-line filter change in `merkury_prep.py`, not new data sourcing.

## Horizon 2 (1-2 months): Deepen the audience model

- **Individual synthetic respondents, properly.** Move from persona-level LLM calls to per-individual LLM-generated respondents (sampled from the real demographic distribution, as today, but each one gets its own simulated answer, aggregated up) — the cost tradeoff only makes sense once there's a caching/batching layer, since naive per-individual calls are 50-100x current cost.
- **Richer personas.** Current personas are proxy-derived from purchase/ingredient columns because that's what this dataset supports. A production version would support any segmentation attribute the client's data provides (lifestyle survey questions, loyalty-program data, media consumption) without re-deriving proxies by hand.
- **Multi-segment, not just Gen Z.** The `gen_z` filter is currently hardcoded in several places; generalizing to any age cohort (or any client-defined segment) is mechanical but touches `audience_data.py`, `tools.py`, and the UI's selectors.

## Horizon 3 (quarter+): Platform, not project

- **Multi-tenant data isolation.** Each client's survey data needs its own DuckDB file (or a move to a proper per-tenant store) rather than one shared file — straightforward given DuckDB's file-per-dataset model, but needs an upload/provisioning flow.
- **Persistent run history & trend tracking at scale.** The current JSONL log (`run_history.py`) is a local file suitable for a demo; a production version needs a real store (DynamoDB, per the workshop's allowed-services list) so confidence trends, calibration fixes, and population-match history are queryable across many concurrent studies.
- **Human-in-the-loop sign-off as a real workflow.** Today the "pending researcher review" gate is a UI checkbox. At scale this needs an actual approval record (who reviewed it, when, what they approved) tied to downstream systems that consume the findings - a believable extension given AgentCore's existing session/identity primitives.
- **Cost/latency optimization.** At persona x concept x category scale, the number of LLM calls grows multiplicatively. Candidates: caching repeated simulate calls for identical (persona, concept) pairs, batching validator calls, and considering a smaller/cheaper model for the deterministic-adjacent validator role where reasoning depth matters less than consistency.

## What does NOT need to change

The core trust architecture — separate grounding/validation data paths, four independent validation checks (benchmark, population, behavioral, critic), confidence scoring, human-reviewed data ingestion, and the mandatory findings review gate — is category-agnostic by design. Scaling this system is about *more data sources and more rules*, not a different architecture.

# Solution Architecture — Synthetic Gen Z Audience Engine

## System diagram

![Architecture diagram](architecture_diagram.png)

*(Rendered PNG above; Mermaid source below for editing.)*

```mermaid
flowchart TD
    R[Researcher] -->|question / concepts| UI

    subgraph UI[Streamlit UI]
        CHAT[Chat tab]
        DASH[Dashboard tab]
        HIST[History tab]
        INGEST_UI[New Study tab - file upload]
    end

    CHAT -->|boto3 invoke_agent_runtime| RUNTIME
    DASH -->|direct in-process calls| TOOLS
    INGEST_UI -->|direct in-process calls| ITOOLS

    subgraph AWS[Amazon Bedrock AgentCore - deployed runtime]
        RUNTIME[BedrockAgentCoreApp] --> ORCH

        subgraph ORCH[Orchestrator Agent - Strands]
            direction TB
            O1[Claude Sonnet 5.5]
        end

        ORCH --> TOOLS
        ORCH --> ITOOLS

        subgraph TOOLS[Research tool layer]
            T1[list_concepts / list_personas]
            T2[get_audience_profile]
            T3[population_validation]
            T4[simulate_segment_response]
            T5[validate_against_benchmark]
            T6[behavioral_validation]
            T7[generate_recommendations]
            T8[critique_findings]
        end

        subgraph ITOOLS[Ingestion tool layer]
            I1[inspect_uploaded_file]
            I2[propose_data_schema]
            I3[load_proposed_schema]
        end

        T4 -->|fresh sub-agent| SIM[Simulator Agent - Claude]
        T5 -->|fresh sub-agent| VAL[Validator Agent - Claude]
        T8 -->|fresh sub-agent| CRIT[Critic Agent - Claude]
        I2 -->|fresh sub-agent| ING[Data Ingestion Agent - Claude]

        T1 & T2 & T3 & T5 --> DB[(DuckDB\nbenchmark.duckdb)]
        I3 --> UDB[(DuckDB\nuploads/*.duckdb)]
    end

    DB -.->|one-time ETL| PREP[data_prep.py]
    PREP -.-> SRC[Raw hackathon files:\nxlsx + docx + pptx]
```

## Component breakdown

| Layer | Technology | Role |
|---|---|---|
| Orchestration | Strands (`strands-agents`) | Lets the model choose which of 12 tools to call, in what order, per researcher request |
| Model | Claude Sonnet 5.5 via Amazon Bedrock | Powers the orchestrator and all 4 sub-agents (simulator, validator, critic, data ingestion) — same model, different system prompts |
| Hosting | Amazon Bedrock AgentCore (CodeZip deploy) | Managed, autoscaling runtime; no servers to operate |
| Data | DuckDB (embedded, file-based) | 2,100 real butter-study respondents (364 Gen Z) + a real 5,224-person third-party Merkury-style audience panel (18-29), ships inside the deploy bundle, zero infrastructure |
| Data ingestion (demo dataset) | openpyxl / python-docx / python-pptx | One-time ETL (`data_prep.py`) that decodes the raw survey export + codebook into DuckDB |
| Data ingestion (new datasets) | Data Ingestion Agent (`ingestion.py`) | Researcher-facing: upload any new xlsx/csv, agent proposes a schema, researcher reviews/edits, deterministic loader builds a new DuckDB file |
| UI | Streamlit + Altair | Chat, structured dashboard, confidence history, and a file-upload "New Study" tab |
| Statistical sampling | Python `random` (bootstrap resampling) | Generates individual synthetic respondent records for population validation — no LLM call, fast at any N |

## The five agent roles

| Agent | Defined in | Job |
|---|---|---|
| Orchestrator | `main.py` | The one agent actually deployed/exposed; decides which tools to call per request |
| Simulator | `tools.py` | Generates a labeled SYNTHETIC concept response for a segment/persona, grounded in demographics from both the butter-study profile and a real 5,224-person third-party Merkury panel. Handles both pre-loaded butter concepts (`simulate_segment_response`, benchmark-validated) and brand-new researcher-submitted concepts with custom questions (`simulate_custom_concept`, exploratory only - no benchmark exists) |
| Validator | `tools.py` | Compares a simulation to the real human benchmark; returns drift + a 0-100 confidence score |
| Critic | `tools.py` | Fourth, independent adversarial review of the ranking/recommendation - catches overstated ties, confidence-vs-quality misreads, unexplained tie-breaks |
| Data Ingestion | `ingestion.py` | Given a new, unseen survey export, proposes a semantic schema (cell column, KPI columns, demographics) for researcher approval before anything loads |

All five are implemented as separate `Agent(...)` objects with distinct system prompts, created on demand (not persistent, except the orchestrator which is cached per session) - still one deployed AgentCore runtime.

## Why this shape

**Multi-agent via "agents-as-tools," not five separate deployments.** The orchestrator and its four sub-agents (simulator, validator, critic, data ingestion) are architecturally distinct agents (different system prompts, different jobs, run as separate LLM conversations) but ship as one AgentCore runtime. This cut deploy/debug surface area roughly 5x versus deploying each as an independent A2A-networked agent, with no loss of separation of concerns.

**The critic closes the loop the validator opens.** The validator checks a simulation against real data; the critic checks the *conclusion drawn from* that validation - whether a 0.1-point lead got reported as a clear win, whether a high confidence score got read as "the concept is good" rather than "the estimate is accurate." In testing, the critic has caught the orchestrator overstating a near-tie as a winner and forced a more honest restatement - this is a genuine check, not a scripted demo beat.

**Data ingestion proposes, never applies.** `propose_data_schema` always returns a draft the researcher must review/edit before `load_proposed_schema` runs - mirrors the same human-in-the-loop principle as the "pending researcher review" gate on findings, applied one step earlier, to the data itself.

**Grounding and validation deliberately read different columns.** `audience_profile()` (demographics/behavior only) is what the simulator sees before generating. `human_benchmark()` (real outcome scores) is only read afterward, by the validator. This prevents the simulation from "seeing the answer key" and makes the validation numbers meaningful rather than circular.

**Two real, unlinked audience sources ground the simulation - deliberately kept separate.** The butter study's own 364 Gen Z respondents are the *only* source with real K1-K6 outcome scores, so persona derivation and validation stay tied to them. But `get_merkury_grounding()` layers in a genuinely real, independent, much larger (5,224 real Gen Z people) third-party Merkury-style audience panel - real wealth ranking, real purchase-propensity across dozens of categories - purely for grounding, fed into the Simulator's prompt alongside the butter-study profile. The two populations have no shared ID and are never merged; the Merkury panel can't validate anything (it has no concept-test outcomes), it only makes "who this audience really is" far richer than 364 self-reported brand checkboxes could. This directly satisfies the original brief's call to ground simulations in "permitted Merkury-grounded audience data," which the first build iteration had missed.

**Statistical sampling, not per-individual LLM calls, for population validation.** Generating hundreds of individual synthetic respondents via one LLM call each would be 50-100x the cost/latency of the persona-level approach. Bootstrap resampling from the real demographic distribution gives a genuine synthetic *population* (with its own, independently-computed mix) to validate against the source distribution, at near-zero cost — while LLM calls are reserved for the part that actually needs reasoning: simulating how a persona would react to a concept.

## Data flow, step by step

1. Researcher asks a question (chat) or clicks "run" (dashboard).
2. Orchestrator grounds itself: `list_concepts`, `list_personas`, `get_audience_profile`.
3. `population_validation` checks both persona sample-size reliability and whether a bootstrap-sampled synthetic population matches the real demographic mix.
4. `simulate_segment_response` spins up a fresh Simulator sub-agent per concept/persona, grounded only in demographics — never shown real outcome scores.
5. `validate_against_benchmark` spins up a fresh Validator sub-agent that compares the simulation to the real human benchmark, returning drift and a 0-100 confidence score.
6. `behavioral_validation` (deterministic, no LLM) checks internal logical consistency across personas.
7. `generate_recommendations` (deterministic, no LLM, fully auditable) turns everything into a ranked, confidence-qualified action list.
8. `critique_findings` spins up a fresh Critic sub-agent that adversarially reviews the ranking and recommendation - reported to the researcher even when it finds nothing wrong.
9. Every output is labeled `SYNTHETIC` and carries a "DRAFT — pending researcher review" disclaimer, enforced in the orchestrator's system prompt.

**Separately, onboarding a new dataset:** `inspect_uploaded_file` (structure only, no LLM) → `propose_data_schema` (Data Ingestion sub-agent proposes a mapping) → researcher reviews/edits in the UI → `load_proposed_schema` (deterministic, builds a new DuckDB file, never touches the butter-study benchmark).

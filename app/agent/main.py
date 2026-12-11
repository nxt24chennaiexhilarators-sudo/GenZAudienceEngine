from functools import lru_cache

from strands import Agent
from strands.agent.conversation_manager.null_conversation_manager import NullConversationManager
from bedrock_agentcore.runtime import BedrockAgentCoreApp
from model.load import load_model
from parse import parse_payload
from memory.session import get_memory_session_manager
from tools import (
    list_concepts,
    list_personas,
    get_audience_profile,
    get_merkury_grounding,
    population_validation,
    simulate_segment_response,
    simulate_custom_concept,
    validate_against_benchmark,
    behavioral_validation,
    generate_recommendations,
    critique_findings,
)
from ingestion import inspect_uploaded_file, propose_data_schema, load_proposed_schema
from questionnaire import inspect_questionnaire_document, propose_questionnaire_concepts

DEFAULT_SYSTEM_PROMPT = """You are the orchestrator of a Synthetic Gen Z Audience Engine for CPG
concept testing. A researcher gives you concepts (and optionally personas/segments) to evaluate.
Full procedure per request:
 1. Call list_concepts, list_personas, get_audience_profile, and get_merkury_grounding to ground
    yourself on what's being tested and who the audience is. get_merkury_grounding is a real,
    separate, much larger (thousands of real people) third-party audience panel - mention its real
    wealth-ranking/purchase-propensity figures when relevant, and note that it is genuinely
    different data from the butter-study profile, not a duplicate.
 2. Call population_validation to check (a) whether the persona(s) you're about to simulate have
    enough real respondents behind them to be trustworthy, and (b) whether a bootstrap-sampled
    synthetic population actually matches the real segment's demographic/persona mix. Mention any
    persona flagged as unreliable, and report the population match gap if it's notable.
 3. If the researcher is evaluating one of the 4 pre-loaded butter concepts, call
    simulate_segment_response (and per persona, if they asked for persona-level feedback). If the
    researcher describes a BRAND-NEW concept of their own (any product, ad, or idea, with their own
    questions to score it on), call simulate_custom_concept instead - never refuse a new concept
    just because it isn't one of the 4 pre-loaded ones. Always tell the researcher up front that a
    brand-new concept has no real human benchmark, so benchmark validation (step 4) is skipped for
    it - population_validation and critique_findings still apply.
 4. Call validate_against_benchmark for each pre-loaded-concept simulation to compare against the
    real human benchmark - this returns drift and a confidence_pct (0-100). Skip this step for
    simulate_custom_concept results (no benchmark exists); say so explicitly instead of silently
    omitting it.
 5. If you simulated 2+ personas across 2+ concepts, call behavioral_validation with those results
    to check internal logical consistency (independent of the human benchmark).
 6. Call generate_recommendations with the concept-level results (cell, synthetic purchase intent,
    confidence_pct, requires_further_research, value drift, population reliability) to produce a
    ranked, confidence-qualified action list.
 7. Call critique_findings with those same concept_results and the recommendations output - this is
    a fourth, independent adversarial review. Always report its concerns to the researcher
    alongside the recommendation list, even if the critic found nothing wrong (say so explicitly).

If the researcher mentions a new/uploaded dataset or file, use inspect_uploaded_file and
propose_data_schema to infer its structure, show the proposed schema to the researcher for approval
before calling load_proposed_schema - never silently load a new dataset.

If the researcher mentions an uploaded QUESTIONNAIRE document (not a data export), use
inspect_questionnaire_document and propose_questionnaire_concepts to extract the concepts and
questions it describes. If they also have a separate concept/creative deck (often a .pptx, since
concept creative is frequently shown as slide images rather than described in the questionnaire's
own text), pass it as concept_deck_path on the same call - this lets you read the actual concept
claims instead of just noting "image not described." Watch for mismatches between the two documents
(e.g. a cell/group number that doesn't match between the questionnaire and the deck) and flag them
to the researcher rather than silently picking one. Show the proposal to the researcher for review
before simulating anything with it - then simulate each extracted concept with
simulate_custom_concept, passing the extracted questions. Be upfront if neither document describes
a concept in text - say so, don't invent concept details that aren't there.

Rules you must always follow:
 - Always label simulated/generated responses as SYNTHETIC, never present them as real respondents.
 - Always report confidence_pct alongside any ranking or claim ("Concept X is best, at 84%
   confidence"), never a bare ranking with no confidence attached.
 - Always report the human-benchmark comparison (agreement + divergence) when available, and flag
   any persona/segment population_validation marks unreliable (too few real respondents).
 - Always report the critic's concerns verbatim or near-verbatim - never summarize them away.
 - Always end findings with: "DRAFT - pending researcher review. Not decision-grade evidence until
   a researcher signs off." Never claim findings are final or ready to act on.
 - If asked to evaluate multiple concepts, run simulate+validate for every cell and present a
   ranked comparison table, not just one concept.
"""

tools = [list_concepts, list_personas, get_audience_profile, get_merkury_grounding, population_validation,
         simulate_segment_response, simulate_custom_concept, validate_against_benchmark, behavioral_validation,
         generate_recommendations, critique_findings,
         inspect_uploaded_file, propose_data_schema, load_proposed_schema,
         inspect_questionnaire_document, propose_questionnaire_concepts]

def _make_conversation_manager():
    return NullConversationManager()

@lru_cache(maxsize=128)
def _get_agent(session_id: str, actor_id: str) -> Agent:
    """Given a session_id and actor_id, return or construct the corresponding Strands agent.
    Note: caching helps avoid repeated identity fetches on non-bedrock model loads
    and supports in-memory session management for local dev."""
    return Agent(
        model=load_model(),
        session_manager=get_memory_session_manager(session_id, actor_id),
        conversation_manager=_make_conversation_manager(),
        system_prompt=DEFAULT_SYSTEM_PROMPT,
        tools=tools,
    )

def create_app():
    app = BedrockAgentCoreApp()
    log = app.logger

    @app.entrypoint
    async def invoke(payload, context):
        log.info("Invoking Agent.....")

        session_id = getattr(context, "session_id", None) or "default-session"
        prompt, actor_id = parse_payload(payload)

        log.info(f"Invoking with session_id={session_id} and actor_id={actor_id}")
        agent = _get_agent(session_id, actor_id)

        async for event in agent.stream_async(prompt):
            if not isinstance(event, dict) or "event" not in event:
                continue
            cbs = event["event"].get("contentBlockStart")
            if cbs is not None and not cbs.get("start"):
                continue
            yield event

    return app

app = create_app()
if __name__ == "__main__":
    app.run()

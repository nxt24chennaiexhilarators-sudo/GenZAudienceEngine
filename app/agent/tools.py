import json
import re
from functools import lru_cache

from strands import Agent, tool

import audience_data as ad
from model.load import load_model

KPI_KEYS = ["purchase_intent", "relevance", "uniqueness", "liking", "brand_fit", "value", "clarity"]
SEED_OIL_CELLS = {"Concept 1", "Concept 2"}  # canola, sunflower
NO_SEED_OIL_CELLS = {"Control", "Concept 3"}  # olive oil only, olive oil + sea salt
CONSISTENCY_TOLERANCE = 0.15

SIMULATOR_SYSTEM_PROMPT = """You are a synthetic-respondent simulator for a CPG concept test.
You role-play as a panel of real US Gen Z consumers (under 29) reacting to a product concept,
grounded ONLY in the aggregate audience data given to you: a butter-study profile (brand purchase
habits, income mix, gender mix, and - if given - a named behavioral persona and its basis), AND,
when present, a REAL THIRD-PARTY MERKURY AUDIENCE PANEL block - a separate, much larger (thousands
of real people) real demographic/purchase-propensity panel for this exact persona/segment (wealth
ranking, organic-grocery/discount-store/upscale-apparel buying propensity). Use the Merkury block
to inform how financially comfortable, price-sensitive, or premium-oriented this audience really
is - it is real population data, weight it accordingly, but it is still grounding, not an answer
key. You have NOT been given any real human survey results for THIS CONCEPT - you are estimating
what this audience would plausibly say, in character, based on who they really are.

KNOWN CALIBRATION BIAS - correct for this deliberately: simulated respondents (including you)
systematically over-rate how CLEAR, UNIQUE, and LIKABLE a concept is compared to real consumers
reacting to actual packaging. Marketing copy reads as more self-evident and more appealing on the
page than it does to a real shopper skimming a shelf for a few seconds. Real respondents are
usually lukewarm on clarity even for simple claims, and reserve "very clear" or "extremely
appealing" for concepts that are genuinely exceptional, not just competently written. When you are
tempted to rate clarity, uniqueness, or liking at 4 or 5, ask whether a time-pressed, skeptical
real shopper - not an attentive reader - would actually say that, and default one point lower
unless the audience profile gives a specific, strong reason for enthusiasm.

Always return ONLY a single JSON object, no prose, no markdown fences, in exactly this shape:
{
  "purchase_intent": <1-5 float>,
  "relevance": <1-5 float>,
  "uniqueness": <1-5 float>,
  "liking": <1-5 float>,
  "brand_fit": <1-5 float>,
  "value": <1-5 float>,
  "clarity": <1-5 float>,
  "rationale": "<2-3 sentences explaining the reasoning, in plain English>"
}
Scale for all fields: 5=most positive (e.g. definitely would buy / like very much), 1=most negative.
"""

CUSTOM_SIMULATOR_SYSTEM_PROMPT = """You are a synthetic-respondent simulator for a CPG concept test.
A researcher has submitted a brand-new concept (not one of the pre-loaded butter concepts) and
their own list of questions to evaluate it on. You role-play as a panel of real US Gen Z consumers
reacting to this concept, grounded ONLY in the aggregate audience data given to you (a demographic/
behavioral profile, and - when present - a real third-party Merkury audience panel block). You have
NOT been given any real human survey results for this concept, because none exist yet - you are
estimating what this audience would plausibly say, in character, based on who they really are.

KNOWN CALIBRATION BIAS - correct for this deliberately: simulated respondents (including you)
systematically over-rate how clear, novel, and appealing something is compared to real consumers
reacting to actual stimuli. When tempted to rate something a 4 or 5, ask whether a time-pressed,
skeptical real shopper - not an attentive reader - would actually say that, and default lower unless
the audience profile gives a specific, strong reason for enthusiasm.

You will be given a list of question names. Score EACH one, 1-5 (5=most positive, 1=most negative),
using the question's own name as the JSON key. Always return ONLY a single JSON object, no prose,
no markdown fences, in exactly this shape:
{
  "<question_name_1>": <1-5 float>,
  "<question_name_2>": <1-5 float>,
  ...
  "rationale": "<2-3 sentences explaining the reasoning, in plain English>"
}
"""

VALIDATOR_SYSTEM_PROMPT = """You are a research validator. You are given simulated (synthetic LLM-
generated) concept-test scores for a Gen Z segment, and the matched real human benchmark scores for
the same segment and concept. Explain, in 2-4 plain-English sentences, where the simulation agrees
with real respondents and where it diverges, and whether the divergence is large enough that a
researcher should not treat the simulated finding as decision-grade evidence without further human
research. Be specific about which metric(s) diverge most. Do not repeat the raw numbers back verbatim,
interpret them."""

CRITIC_SYSTEM_PROMPT = """You are an adversarial research critic. Your only job is to find reasons a
skeptical research director would refuse to act on the findings you're shown - you are the last
check before anything reaches a human researcher, and you do not work for whoever ran the study.

You will be given: the ranked concept results (synthetic purchase intent, confidence_pct, whether
further research was flagged, value drift, population reliability) and the recommendation engine's
output. Actively look for:
 - Rankings presented as a clear winner when the gap between top concepts is within noise.
 - A recommendation leaning on a concept/persona that population_reliable=False flags as thin.
 - Confidence numbers being treated as "the concept is good" rather than "the estimate is accurate"
   (a weak concept can have high confidence - that's not a contradiction, but it's often misread).
 - Any concept flagged requires_further_research=True that the recommendations still treat casually.
 - Small human sample sizes being used to support a precise-sounding claim.
 - Internal contradictions between the ranking and the recommendation text.

Always return ONLY a single JSON object, no prose, no markdown fences, in exactly this shape:
{
  "concerns": ["<specific, concrete concern>", ...],
  "trust_recommendation_as_is": <true/false>,
  "summary": "<2-3 sentence verdict a research director would actually say out loud>"
}
If you find no real concerns, say so plainly in concerns (e.g. ["No material concerns found."]) rather
than inventing one - manufacturing a concern to seem thorough is itself a failure of this job."""


def _extract_json(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError(f"no JSON object found in model output: {text[:200]}")
    return json.loads(match.group(0))


@tool
def list_concepts() -> list[dict]:
    """List the available product concepts (including the control) with name and claim."""
    return ad.list_concepts()


@tool
def list_personas(segment: str = "gen_z") -> list[dict]:
    """List the behavioral personas derived from real audience data (Health-Conscious, Premium
    Shopper, Trend Seeker, Budget-Conscious, Mainstream Buyer), with their basis and real sample
    size within the segment. Check this before simulating a persona - small samples are flagged
    as unreliable."""
    return ad.list_personas(segment=segment)


@tool
def get_audience_profile(segment: str = "gen_z", gender: str | None = None, persona: str | None = None) -> dict:
    """Get aggregate demographic/behavioral grounding data for a permitted audience segment.
    Does NOT include any outcome/attitude scores - grounding only.
    segment: currently "gen_z" (under 29). gender: optional "Male"/"Female"/"Non-binary" sub-filter.
    persona: optional persona name from list_personas (e.g. "Health-Conscious", "Premium Shopper").
    """
    return ad.audience_profile(segment=segment, gender=gender, persona=persona)


@tool
def get_merkury_grounding(persona: str | None = None) -> dict:
    """Real grounding from a genuine third-party Merkury-style audience panel: 5,224 real Gen Z
    (18-29) people, demographics + purchase-propensity across dozens of real categories/retailers
    (dataset_NXT24.csv). This is a SEPARATE, unlinked population from the butter-study respondents
    - it grounds who this audience really is at panel scale (wealth ranking, organic-grocery/
    discount-store/upscale-apparel buying propensity), and is never used to validate concept-test
    outcomes (only the butter survey's real K1-K6 scores do that).
    persona: optional persona name (e.g. "Health-Conscious", "Premium Shopper") to narrow the panel.
    """
    return ad.merkury_grounding(persona=persona)


@tool
def population_validation(segment: str = "gen_z", synthetic_n: int = 200) -> dict:
    """Population validation, two checks: (1) whether each persona slice of the segment has
    enough real respondents behind it to be a trustworthy basis for simulation (sample-size
    representativeness), and (2) whether a bootstrap-sampled synthetic population of synthetic_n
    individual respondents matches the real segment's gender/persona mix within 5 percentage
    points. A larger synthetic_n gives a tighter population match - useful to show how much
    synthetic sample size matters."""
    return ad.population_validation(segment=segment, synthetic_n=synthetic_n)


@tool
@lru_cache(maxsize=256)
def simulate_segment_response(cell: str, segment: str = "gen_z", gender: str | None = None,
                               persona: str | None = None) -> dict:
    """Generate a labeled SYNTHETIC concept-test response for one segment (optionally narrowed to
    one persona) + one concept cell. cell must be one of: Control, Concept 1, Concept 2, Concept 3.
    Grounds the simulation in the real audience profile for that segment/persona, but does NOT see
    any real human outcome scores first (those are only used afterward, by validation).
    Cached per (cell, segment, gender, persona): this is an LLM call, and LLM sampling noise would
    otherwise make repeated asks about the same concept/persona give different scores each time -
    caching makes the simulation reproducible within a running process, which is what a researcher
    actually expects from "run this concept test" rather than "roll the dice every time."
    """
    concepts = {c["cell"]: c for c in ad.list_concepts()}
    if cell not in concepts:
        return {"error": f"unknown cell '{cell}'"}
    concept = concepts[cell]
    profile = ad.audience_profile(segment=segment, gender=gender, persona=persona)
    merkury = ad.merkury_grounding(persona=persona)

    persona_line = f"Persona: {persona}\n" if persona else ""
    merkury_block = ""
    if "error" not in merkury:
        merkury_block = (
            f"\nREAL THIRD-PARTY MERKURY AUDIENCE PANEL (separate population, n={merkury['sample_size']}, "
            f"grounding only - never an outcome score):\n{json.dumps(merkury, indent=2)}\n"
        )
    prompt = (
        f"CONCEPT: {concept['name']}\n"
        f"Claim: {concept['claim']}\n"
        f"Oil blend: {concept['oils']}\n\n"
        f"{persona_line}"
        f"AUDIENCE PROFILE (butter-study grounding data, n={profile['sample_size']}):\n"
        f"{json.dumps(profile, indent=2)}\n"
        f"{merkury_block}\n"
        "Simulate this segment's concept-test response now."
    )
    sim_agent = Agent(model=load_model(), system_prompt=SIMULATOR_SYSTEM_PROMPT, tools=[])
    result = sim_agent(prompt)
    scores = _extract_json(str(result))
    scores["label"] = "SYNTHETIC"
    scores["cell"] = cell
    scores["segment"] = segment
    scores["gender_filter"] = gender
    scores["persona_filter"] = persona
    return scores


@tool
@lru_cache(maxsize=128)
def simulate_custom_concept(concept_name: str, concept_description: str, questions: str,
                             segment: str = "gen_z", gender: str | None = None, persona: str | None = None) -> dict:
    """Simulate a SYNTHETIC response for a BRAND-NEW concept the researcher just submitted live -
    not one of the 4 pre-loaded butter concepts. Use this when the researcher describes their own
    product/ad/concept and their own questions to evaluate it on, instead of simulate_segment_response.
    questions: comma-separated list of question names to score, e.g. "purchase_intent, novelty, trust".
    There is NO real human benchmark for a brand-new concept - validate_against_benchmark cannot be
    called on this result. Always tell the researcher this is exploratory/directional only, with no
    benchmark validation possible, though population_validation and critique_findings still apply.
    """
    q_list = [q.strip() for q in questions.split(",") if q.strip()]
    profile = ad.audience_profile(segment=segment, gender=gender, persona=persona)
    merkury = ad.merkury_grounding(persona=persona)
    persona_line = f"Persona: {persona}\n" if persona else ""
    merkury_block = ""
    if "error" not in merkury:
        merkury_block = (
            f"\nREAL THIRD-PARTY MERKURY AUDIENCE PANEL (separate population, n={merkury['sample_size']}, "
            f"grounding only):\n{json.dumps(merkury, indent=2)}\n"
        )
    prompt = (
        f"NEW CONCEPT: {concept_name}\n"
        f"Description: {concept_description}\n\n"
        f"QUESTIONS TO SCORE: {', '.join(q_list)}\n\n"
        f"{persona_line}"
        f"AUDIENCE PROFILE (grounding data, n={profile['sample_size']}):\n{json.dumps(profile, indent=2)}\n"
        f"{merkury_block}\n"
        "Simulate this segment's response now."
    )
    sim_agent = Agent(model=load_model(), system_prompt=CUSTOM_SIMULATOR_SYSTEM_PROMPT, tools=[])
    result = sim_agent(prompt)
    scores = _extract_json(str(result))
    scores["label"] = "SYNTHETIC"
    scores["concept_name"] = concept_name
    scores["segment"] = segment
    scores["gender_filter"] = gender
    scores["persona_filter"] = persona
    scores["no_human_benchmark"] = True
    scores["requires_further_research"] = True
    scores["note"] = ("No real human benchmark exists for this new concept - benchmark validation is "
                       "not possible. Treat as exploratory/directional only until tested with real people.")
    return scores


@tool
def validate_against_benchmark(cell: str, simulated_scores: dict, segment: str = "gen_z",
                                gender: str | None = None, persona: str | None = None) -> dict:
    """Compare a synthetic simulation's scores against the real human benchmark for the same
    cell/segment/persona, and produce a plain-English divergence explanation, a numeric drift
    summary, and a 0-100 confidence score for how much weight this simulated finding deserves.
    simulated_scores must be the dict returned by simulate_segment_response.
    """
    benchmark = ad.human_benchmark(cell=cell, segment=segment, gender=gender, persona=persona)
    if benchmark.get("sample_size", 0) == 0:
        return {"cell": cell, "segment": segment, "warning": "no human benchmark data available for this slice",
                 "requires_further_research": True, "confidence_pct": 0}

    drift = {}
    for k in KPI_KEYS:
        sim_v = simulated_scores.get(k)
        human_v = benchmark["mean_scores_1to5"].get(k)
        if sim_v is None or human_v is None:
            continue
        drift[k] = round(sim_v - human_v, 2)

    max_abs_drift = max((abs(v) for v in drift.values()), default=0)
    avg_abs_drift = sum(abs(v) for v in drift.values()) / len(drift) if drift else 0

    # Confidence and the research flag share one drift measure so they can't contradict each
    # other: a single badly-missed metric (max_abs_drift) costs more than broad small misses
    # (avg_abs_drift), on a 1-5 scale, then capped low if the human sample itself is too small
    # to trust as a benchmark.
    confidence_pct = round(max(0, 100 - max_abs_drift * 30 - avg_abs_drift * 10), 1)
    if not benchmark["reliable_sample"]:
        confidence_pct = min(confidence_pct, 50.0)
    requires_further_research = confidence_pct < 65

    prompt = (
        f"SIMULATED scores: {json.dumps({k: simulated_scores.get(k) for k in KPI_KEYS})}\n"
        f"REAL HUMAN BENCHMARK (n={benchmark['sample_size']}): {json.dumps(benchmark['mean_scores_1to5'])}\n"
        f"Per-metric drift (simulated - human): {json.dumps(drift)}\n"
    )
    val_agent = Agent(model=load_model(), system_prompt=VALIDATOR_SYSTEM_PROMPT, tools=[])
    explanation = str(val_agent(prompt)).strip()

    return {
        "cell": cell,
        "segment": segment,
        "persona_filter": persona,
        "human_sample_size": benchmark["sample_size"],
        "human_sample_reliable": benchmark["reliable_sample"],
        "human_top2box_purchase_intent_pct": benchmark["top2box_purchase_intent_pct"],
        "drift_simulated_minus_human": drift,
        "max_abs_drift": round(max_abs_drift, 2),
        "confidence_pct": confidence_pct,
        "requires_further_research": requires_further_research,
        "explanation": explanation,
    }


@tool
def behavioral_validation(entries: list[dict]) -> dict:
    """Behavioral/logical-consistency validation: checks whether a set of already-simulated
    persona responses behave the way real consumer logic predicts they should, independent of
    any human benchmark. Each entry must be a dict with keys "persona", "cell", "scores" (the
    dict returned by simulate_segment_response). Pass in results across personas/cells to check:
      1. Health-Conscious persona should not prefer seed-oil concepts (Concept 1, Concept 2) over
         non-seed-oil concepts (Control, Concept 3) on purchase_intent or value.
      2. Premium Shopper should rate uniqueness/brand_fit at least as high as Budget-Conscious for
         the same concept (premium shoppers weight quality/positioning more than price).
      3. Premium Shopper should not rate the canola-blend concept (Concept 1, perceived as less
         premium than a pure olive-oil blend) higher than Control on brand_fit.
      4. Trend Seeker (variety/experimentation proxy) should rate uniqueness at least as high as
         Mainstream Buyer for the same concept - novelty-seekers should notice novelty at least as
         much as the baseline persona, not less.
    Returns pass/fail per check plus an overall pass flag - violations suggest the simulator isn't
    reasoning coherently about that persona and its output should be treated with lower confidence.
    """
    by_persona_cell = {(e["persona"], e["cell"]): e["scores"] for e in entries}
    checks = []

    hc_seed = [by_persona_cell[("Health-Conscious", c)] for c in SEED_OIL_CELLS if ("Health-Conscious", c) in by_persona_cell]
    hc_noseed = [by_persona_cell[("Health-Conscious", c)] for c in NO_SEED_OIL_CELLS if ("Health-Conscious", c) in by_persona_cell]
    if hc_seed and hc_noseed:
        for metric in ("purchase_intent", "value"):
            avg_seed = sum(s[metric] for s in hc_seed) / len(hc_seed)
            avg_noseed = sum(s[metric] for s in hc_noseed) / len(hc_noseed)
            ok = avg_seed <= avg_noseed + CONSISTENCY_TOLERANCE
            checks.append({
                "check": f"Health-Conscious should not prefer seed-oil concepts on {metric}",
                "passes": ok,
                f"seed_oil_avg_{metric}": round(avg_seed, 2),
                f"no_seed_oil_avg_{metric}": round(avg_noseed, 2),
            })

    premium_cells = {c for p, c in by_persona_cell if p == "Premium Shopper"}
    budget_cells = {c for p, c in by_persona_cell if p == "Budget-Conscious"}
    for cell in premium_cells & budget_cells:
        prem = by_persona_cell[("Premium Shopper", cell)]
        budg = by_persona_cell[("Budget-Conscious", cell)]
        ok = (prem["uniqueness"] >= budg["uniqueness"] - CONSISTENCY_TOLERANCE and
              prem["brand_fit"] >= budg["brand_fit"] - CONSISTENCY_TOLERANCE)
        checks.append({
            "check": f"Premium Shopper should rate uniqueness/brand_fit >= Budget-Conscious for {cell}",
            "passes": ok,
            "premium_uniqueness": prem["uniqueness"], "budget_uniqueness": budg["uniqueness"],
            "premium_brand_fit": prem["brand_fit"], "budget_brand_fit": budg["brand_fit"],
        })

    if ("Premium Shopper", "Concept 1") in by_persona_cell and ("Premium Shopper", "Control") in by_persona_cell:
        prem_c1 = by_persona_cell[("Premium Shopper", "Concept 1")]
        prem_ctrl = by_persona_cell[("Premium Shopper", "Control")]
        ok = prem_c1["brand_fit"] <= prem_ctrl["brand_fit"] + CONSISTENCY_TOLERANCE
        checks.append({
            "check": "Premium Shopper should not rate the canola blend (Concept 1) higher than Control on brand_fit",
            "passes": ok,
            "concept1_brand_fit": prem_c1["brand_fit"], "control_brand_fit": prem_ctrl["brand_fit"],
        })

    trend_cells = {c for p, c in by_persona_cell if p == "Trend Seeker"}
    mainstream_cells = {c for p, c in by_persona_cell if p == "Mainstream Buyer"}
    for cell in trend_cells & mainstream_cells:
        trend = by_persona_cell[("Trend Seeker", cell)]
        main = by_persona_cell[("Mainstream Buyer", cell)]
        ok = trend["uniqueness"] >= main["uniqueness"] - CONSISTENCY_TOLERANCE
        checks.append({
            "check": f"Trend Seeker should rate uniqueness >= Mainstream Buyer for {cell}",
            "passes": ok,
            "trend_seeker_uniqueness": trend["uniqueness"], "mainstream_uniqueness": main["uniqueness"],
        })

    if not checks:
        return {"passes": None, "checks": [], "note": "not enough persona/cell combinations provided to run a behavioral check"}
    return {"passes": all(c["passes"] for c in checks), "checks": checks}


@tool
def generate_recommendations(concept_results: list[dict]) -> dict:
    """Final recommendation engine. Pass a list of dicts, one per evaluated concept, each with:
      cell, synthetic_purchase_intent (from simulate_segment_response), confidence_pct and
      requires_further_research (from validate_against_benchmark), and optionally value_drift
      (drift_simulated_minus_human["value"]) and population_reliable (bool, from population_validation).
    Deterministically turns the evaluated evidence into a ranked, confidence-qualified action list -
    this does not call the model, so the recommendation logic is auditable and repeatable.
    """
    if not concept_results:
        return {"recommendations": [], "note": "no concept results provided"}

    # concept_results may include a simulate_custom_concept result with no real benchmark - those
    # carry confidence_pct=None and no "cell" key (they use "concept_name" instead). Treat None as
    # "no confidence available" rather than letting it crash a numeric comparison, and never invent
    # a 0% in its place - that would look like a real, scored confidence rather than "unscoreable."
    no_benchmark = [r for r in concept_results if r.get("confidence_pct") is None]
    scoreable = [r for r in concept_results if r.get("confidence_pct") is not None]

    def label(r):
        return r.get("cell") or r.get("concept_name", "Unknown concept")

    actions = []
    for r in no_benchmark:
        actions.append(f"{label(r)} has no real human benchmark - cannot be ranked or scored for confidence. "
                        f"Field a human test before treating any of its synthetic numbers as evidence.")

    if not scoreable:
        return {
            "ranking": [],
            "recommendations": actions or ["No concept results had a benchmark-backed confidence score."],
            "overall_confidence_pct": None,
        }

    ranked = sorted(scoreable, key=lambda r: r.get("synthetic_purchase_intent", 0), reverse=True)

    CONFIDENCE_THRESHOLD = 65  # must match the requires_further_research cutoff in validate_against_benchmark

    top = ranked[0]
    if top.get("confidence_pct", 0) >= CONFIDENCE_THRESHOLD:
        actions.append(f"Prioritize {label(top)} - highest simulated purchase intent "
                        f"({top.get('synthetic_purchase_intent')}) at {top.get('confidence_pct')}% confidence.")
    else:
        actions.append(f"{label(top)} currently ranks first on synthetic purchase intent, but confidence is only "
                        f"{top.get('confidence_pct')}% - do not prioritize it without further validation.")

    for r in scoreable:
        if r.get("requires_further_research") or r.get("confidence_pct", 100) < CONFIDENCE_THRESHOLD or r.get("population_reliable") is False:
            actions.append(f"Validate {label(r)} with real people before treating its findings as decision-grade.")
        if abs(r.get("value_drift") or 0) >= 0.5:
            actions.append(f"Test pricing/value sensitivity for {label(r)} - synthetic and human value perception diverge notably.")

    avg_confidence = sum(r.get("confidence_pct") or 0 for r in scoreable) / len(scoreable)
    if avg_confidence >= CONFIDENCE_THRESHOLD + 5:
        actions.append(f"Overall confidence across evaluated concepts is {round(avg_confidence, 1)}% - "
                        f"proceed to quantitative research to confirm before a launch decision.")
    else:
        actions.append(f"Overall confidence across evaluated concepts is only {round(avg_confidence, 1)}% - "
                        f"treat all rankings here as directional, not launch-ready evidence.")

    return {
        "ranking": [{"cell": label(r), "synthetic_purchase_intent": r.get("synthetic_purchase_intent"),
                     "confidence_pct": r.get("confidence_pct")} for r in ranked],
        "recommendations": actions,
        "overall_confidence_pct": round(avg_confidence, 1),
    }


@tool
def critique_findings(concept_results: list[dict], recommendations: dict) -> dict:
    """Fourth, independent check: an adversarial Critic agent reviews the concept_results and the
    recommendation engine's output, looking for reasons a skeptical research director would refuse
    to act on them as-is (overstated ties, reliance on thin samples, confidence being misread as
    concept quality, etc.). Call this AFTER generate_recommendations, and report its concerns to the
    researcher alongside the recommendation - don't let a clean-looking ranking go out unchallenged.
    concept_results: the same list passed to generate_recommendations.
    recommendations: the dict returned by generate_recommendations.
    """
    prompt = (
        f"CONCEPT RESULTS:\n{json.dumps(concept_results, indent=2)}\n\n"
        f"RECOMMENDATION ENGINE OUTPUT:\n{json.dumps(recommendations, indent=2)}\n\n"
        "Critique this now."
    )
    critic_agent = Agent(model=load_model(), system_prompt=CRITIC_SYSTEM_PROMPT, tools=[])
    result = critic_agent(prompt)
    critique = _extract_json(str(result))
    critique["label"] = "CRITIC_REVIEW"
    return critique

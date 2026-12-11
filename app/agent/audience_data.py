"""Grounding + benchmark data access over the real NXT24 Gen Z respondent pool.

Two distinct read paths, kept separate on purpose:
  - audience_profile(): demographic/behavioral grounding only (no outcome scores).
    This is what the segment simulator agent sees before it generates.
  - human_benchmark(): the real K1-K6/Q1 outcome scores for a cell.
    This is only ever used by the validator agent, after simulation, so the
    simulator can't just copy the answer.

Personas (Health-Conscious, Premium Shopper, Trend Seeker, Budget-Conscious,
Mainstream Buyer) are proxy-derived from real purchase/ingredient-sensitivity
columns in data_prep.py - not a survey question respondents answered directly.
MIN_RELIABLE_N is the sample-size floor below which a persona/segment slice is
too small for its aggregate scores to be trustworthy - this backs population_
validation() and the confidence score.
"""
import random
from pathlib import Path

import duckdb

DB_PATH = Path(__file__).parent / "data" / "benchmark.duckdb"

KPI_COLS = {
    "purchase_intent": "k1_purchase_intent",
    "relevance": "k2_relevance",
    "uniqueness": "k3_uniqueness",
    "liking": "k4_liking",
    "brand_fit": "k5_brand_fit",
    "value": "k6_value",
    "clarity": "q5_clarity",
}

VALID_CELLS = ["Control", "Concept 1", "Concept 2", "Concept 3"]
VALID_PERSONAS = ["Health-Conscious", "Premium Shopper", "Trend Seeker", "Budget-Conscious", "Mainstream Buyer"]
MIN_RELIABLE_N = 30


def _connect():
    return duckdb.connect(str(DB_PATH), read_only=True)


def _where(segment: str, gender: str | None, persona: str | None, cell: str | None = None):
    clauses = []
    params = []
    if cell is not None:
        clauses.append("cell = ?")
        params.append(cell)
    if segment == "gen_z":
        clauses.append("gen_z")
    if gender:
        clauses.append("gender = ?")
        params.append(gender)
    if persona:
        clauses.append("persona = ?")
        params.append(persona)
    return (" AND ".join(clauses) if clauses else "TRUE"), params


def list_concepts() -> list[dict]:
    con = _connect()
    rows = con.execute("SELECT cell, name, claim, oils FROM concepts").fetchall()
    con.close()
    return [dict(zip(["cell", "name", "claim", "oils"], r)) for r in rows]


def list_personas(segment: str = "gen_z") -> list[dict]:
    """Available behavioral personas with their basis and current sample sizes,
    so callers know which slices are reliable before simulating on them."""
    where, params = _where(segment, gender=None, persona=None)
    con = _connect()
    counts = dict(con.execute(f"SELECT persona, count(*) FROM responses WHERE {where} GROUP BY persona", params).fetchall())
    total = con.execute(f"SELECT count(*) FROM responses WHERE {where}", params).fetchone()[0]
    con.close()
    basis = {
        "Health-Conscious": "Flagged 2+ seed-oil/synthetic-additive ingredients as purchase dealbreakers (Q9)",
        "Premium Shopper": "Purchased an artisan/premium butter brand in the past 12mo (Kerrygold, Cabot, Plugra, etc.)",
        "Trend Seeker": "Purchased 3+ different butter brands in the past 12mo (variety/experimentation proxy)",
        "Budget-Conscious": "Purchased store-brand butter, or household income under $50k",
        "Mainstream Buyer": "Fallback - none of the above signals present",
    }
    return [
        {
            "persona": p,
            "basis": basis[p],
            "sample_size": counts.get(p, 0),
            "pct_of_segment": round(100 * counts.get(p, 0) / total, 1) if total else 0,
            "reliable": counts.get(p, 0) >= MIN_RELIABLE_N,
        }
        for p in VALID_PERSONAS
    ]


def audience_profile(segment: str = "gen_z", gender: str | None = None, persona: str | None = None) -> dict:
    """Aggregate demographic/behavioral grounding for a segment (no outcome scores).

    segment: "gen_z" (under 29) is currently the only supported cohort filter.
    gender/persona: optional sub-filters.
    """
    where, params = _where(segment, gender, persona)
    con = _connect()
    n = con.execute(f"SELECT count(*) FROM responses WHERE {where}", params).fetchone()[0]
    income_dist = con.execute(
        f"SELECT income, count(*) FROM responses WHERE {where} GROUP BY income ORDER BY 2 DESC", params
    ).fetchall()
    gender_dist = con.execute(
        f"SELECT gender, count(*) FROM responses WHERE {where} GROUP BY gender ORDER BY 2 DESC", params
    ).fetchall()
    brands = con.execute(f"SELECT brands_purchased FROM responses WHERE {where}", params).fetchall()
    con.close()

    brand_counts: dict[str, int] = {}
    for (b,) in brands:
        for name in b.split(", "):
            brand_counts[name] = brand_counts.get(name, 0) + 1
    top_brands = sorted(brand_counts.items(), key=lambda kv: -kv[1])[:6]

    return {
        "segment": segment,
        "gender_filter": gender,
        "persona_filter": persona,
        "sample_size": n,
        "reliable_sample": n >= MIN_RELIABLE_N,
        "income_distribution": [{"income": i, "n": c} for i, c in income_dist],
        "gender_distribution": [{"gender": g, "n": c} for g, c in gender_dist],
        "top_brands_purchased_past_12mo": [{"brand": b, "n": c} for b, c in top_brands],
        "note": "Aggregated from permitted Merkury-sourced panel respondents. No outcome/attitude scores included here by design.",
    }


def human_benchmark(cell: str, segment: str = "gen_z", gender: str | None = None, persona: str | None = None) -> dict:
    """Real human outcome scores (K1-K6, Q1, Q5) for a given concept cell + segment.
    Used only by the validator, never shown to the simulator ahead of generation.
    """
    if cell not in VALID_CELLS:
        return {"error": f"unknown cell '{cell}', must be one of {VALID_CELLS}"}

    where, params = _where(segment, gender, persona, cell=cell)
    con = _connect()
    n = con.execute(f"SELECT count(*) FROM responses WHERE {where}", params).fetchone()[0]
    if n == 0:
        con.close()
        return {"cell": cell, "segment": segment, "sample_size": 0, "warning": "no matching human respondents"}

    agg_sql = ", ".join(f"avg({col}) AS {key}" for key, col in KPI_COLS.items())
    row = con.execute(f"SELECT {agg_sql} FROM responses WHERE {where}", params).fetchone()
    top2box = con.execute(
        f"SELECT 100.0 * sum(CASE WHEN k1_purchase_intent >= 4 THEN 1 ELSE 0 END) / count(*) "
        f"FROM responses WHERE {where}", params
    ).fetchone()[0]
    con.close()

    scores = {key: round(v, 2) for key, v in zip(KPI_COLS.keys(), row)}
    return {
        "cell": cell,
        "segment": segment,
        "gender_filter": gender,
        "persona_filter": persona,
        "sample_size": n,
        "reliable_sample": n >= MIN_RELIABLE_N,
        "mean_scores_1to5": scores,
        "top2box_purchase_intent_pct": round(top2box, 1),
    }


def generate_synthetic_population(n: int = 200, segment: str = "gen_z", seed: int | None = None) -> list[dict]:
    """Generate N individual synthetic respondent records by bootstrap-resampling
    (with replacement) demographic/persona rows from the real segment population.
    This is deliberately NOT an LLM call - it's a statistical sampling step, fast
    enough to run at any N, that produces an actual synthetic *population* (not
    just a persona-level aggregate) so population_validation has something real
    to compare against the source distribution. Bootstrap sampling is unbiased
    by construction, but a SMALL n still drifts from the true population by
    chance (sampling noise) - which is exactly what population_validation
    should be able to catch and report.
    """
    where, params = _where(segment, gender=None, persona=None)
    con = _connect()
    rows = con.execute(f"SELECT gender, income, persona, brands_purchased FROM responses WHERE {where}", params).fetchall()
    con.close()
    rng = random.Random(seed)
    sampled = rng.choices(rows, k=n)
    return [
        {"synthetic_id": i, "gender": g, "income": inc, "persona": p, "brands_purchased": b}
        for i, (g, inc, p, b) in enumerate(sampled)
    ]


def _distribution_pct(values: list[str]) -> dict[str, float]:
    total = len(values) or 1
    counts: dict[str, int] = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    return {k: round(100 * c / total, 1) for k, c in counts.items()}


def population_validation(segment: str = "gen_z", synthetic_n: int = 200, seed: int | None = 0) -> dict:
    # Default seed=0 (not None) deliberately: this check should be reproducible when called
    # repeatedly with the same n, not flip pass/fail from run-to-run sampling noise. Pass an
    # explicit different seed only when demonstrating sample-size variance on purpose.
    """Population validation, two checks in one:
      1. Persona reliability - does each persona slice have enough real respondents
         behind it to be a trustworthy simulation basis (sample-size floor).
      2. Population match - generate an actual synthetic population of synthetic_n
         individual respondents (bootstrap-sampled, not LLM-generated) and compare
         its persona/gender mix against the real segment's mix. A small synthetic_n
         will show a larger gap purely from sampling noise - that's expected and
         is itself useful to show (bigger samples = tighter population match).
    """
    personas = list_personas(segment)
    unreliable = [p["persona"] for p in personas if not p["reliable"]]

    where, params = _where(segment, gender=None, persona=None)
    con = _connect()
    real_rows = con.execute(f"SELECT gender, persona FROM responses WHERE {where}", params).fetchall()
    con.close()
    real_gender_pct = _distribution_pct([r[0] for r in real_rows])
    real_persona_pct = _distribution_pct([r[1] for r in real_rows])

    synth = generate_synthetic_population(n=synthetic_n, segment=segment, seed=seed)
    synth_gender_pct = _distribution_pct([s["gender"] for s in synth])
    synth_persona_pct = _distribution_pct([s["persona"] for s in synth])

    def _compare(real_pct, synth_pct):
        keys = set(real_pct) | set(synth_pct)
        return [{"category": k, "real_pct": real_pct.get(k, 0.0), "synthetic_pct": synth_pct.get(k, 0.0),
                 "gap_pct_points": round(abs(real_pct.get(k, 0.0) - synth_pct.get(k, 0.0)), 1)} for k in sorted(keys)]

    gender_comparison = _compare(real_gender_pct, synth_gender_pct)
    persona_comparison = _compare(real_persona_pct, synth_persona_pct)
    max_gap = max((row["gap_pct_points"] for row in gender_comparison + persona_comparison), default=0)
    POPULATION_MATCH_TOLERANCE = 5.0  # percentage points

    return {
        "segment": segment,
        "persona_distribution": personas,
        "unreliable_personas": unreliable,
        "min_reliable_n": MIN_RELIABLE_N,
        "passes": len(unreliable) == 0,
        "note": (
            "All personas have >= {} real Gen Z respondents behind them.".format(MIN_RELIABLE_N)
            if not unreliable else
            f"These personas have fewer than {MIN_RELIABLE_N} real Gen Z respondents and should be "
            f"treated as low-confidence / directional only: {', '.join(unreliable)}."
        ),
        "synthetic_population_size": len(synth),
        "gender_population_match": gender_comparison,
        "persona_population_match": persona_comparison,
        "max_population_gap_pct_points": max_gap,
        "population_match_passes": max_gap <= POPULATION_MATCH_TOLERANCE,
        "population_match_note": (
            f"Synthetic population (n={len(synth)}) matches the real segment's demographic/persona "
            f"mix within {POPULATION_MATCH_TOLERANCE} points on every category."
            if max_gap <= POPULATION_MATCH_TOLERANCE else
            f"Synthetic population (n={len(synth)}) drifts up to {max_gap} points from the real mix on "
            f"at least one category - likely sampling noise at this sample size; increase synthetic_n to tighten it."
        ),
    }


def merkury_grounding(persona: str | None = None) -> dict:
    """Real grounding from a genuine third-party Merkury-style audience panel (5,224 real Gen Z
    respondents, 18-29, from dataset_NXT24.csv) - a SEPARATE, unlinked population from the butter-
    study respondents (no shared ID, so it cannot be used for outcome validation). This exists so
    the Simulator is grounded in real demographic/purchase-propensity data at panel scale, not only
    the much smaller butter-survey self-reported brand checkboxes. merkury_persona here is derived
    independently (same names, different real signals - see merkury_prep.py) from the butter-
    survey's persona proxy, since the two populations don't overlap.
    """
    con = _connect()
    where = "merkury_persona = ?" if persona else "TRUE"
    params = [persona] if persona else []
    n = con.execute(f"SELECT count(*) FROM merkury_panel WHERE {where}", params).fetchone()[0]
    if n == 0:
        con.close()
        return {"error": f"no Merkury panel rows for persona '{persona}'", "sample_size": 0}

    avg_wealth = con.execute(f"SELECT avg(wealth_ranking_index) FROM merkury_panel WHERE {where}", params).fetchone()[0]

    def pct(col):
        return con.execute(f"SELECT 100.0 * sum(CASE WHEN {col} THEN 1 ELSE 0 END) / count(*) FROM merkury_panel WHERE {where}", params).fetchone()[0]

    pct_organic = pct("organic_grocery")
    pct_discount = pct("discount_stores")
    pct_upscale = pct("upscale_apparel")
    gender_dist = con.execute(f"SELECT gender, count(*) FROM merkury_panel WHERE {where} GROUP BY gender ORDER BY 2 DESC", params).fetchall()
    con.close()

    return {
        "source": "Real Merkury-style third-party audience panel (dataset_NXT24.csv), not the butter survey",
        "persona": persona,
        "sample_size": n,
        "reliable_sample": n >= MIN_RELIABLE_N,
        "avg_wealth_ranking_0to19": round(avg_wealth, 1) if avg_wealth is not None else None,
        "pct_organic_grocery_buyers": round(pct_organic, 1),
        "pct_discount_store_shoppers": round(pct_discount, 1),
        "pct_upscale_apparel_buyers": round(pct_upscale, 1),
        "gender_distribution": [{"gender": g, "n": c} for g, c in gender_dist],
        "note": "This population does not overlap with the butter-study respondents - it grounds "
                "who this audience really is, it is never used to validate concept-test outcomes.",
    }

"""Synthetic Gen Z Audience Engine — demo UI.

Five views:
  - "Ask the engine": a chat that calls the deployed AgentCore runtime directly
    (shows the real agentic orchestration end-to-end).
  - "Benchmark dashboard": runs the same simulate/validate tool functions
    in-process to produce structured charts (rank + drift) across all concepts.
  - "History": real run-to-run confidence trend, logged locally (run_history.py).
  - "New Study": upload a new survey export, let the Data Ingestion Agent propose a
    schema, review/edit it, then load it (human-in-the-loop, never silent).
  - "Upload Questionnaire": upload a questionnaire/research-brief doc, let the
    Questionnaire Parser agent propose concepts + questions, review, then simulate.
"""
import json
import sys
import tempfile
from pathlib import Path

import altair as alt
import boto3
import pandas as pd
import streamlit as st

AGENT_DIR = Path(__file__).resolve().parent.parent / "app" / "agent"
sys.path.insert(0, str(AGENT_DIR))

import audience_data as ad  # noqa: E402
import tools as agent_tools  # noqa: E402
import ingestion  # noqa: E402
import questionnaire  # noqa: E402
import run_history  # noqa: E402

st.set_page_config(page_title="Synthetic Gen Z Audience Engine", layout="wide")

BLUE = "#257de0"      # categorical slot 1 — Human benchmark
ORANGE = "#f47230"    # categorical slot 2 — Synthetic
AQUA = "#00b894"       # categorical slot 3
YELLOW = "#f2a600"    # categorical slot 4
MAGENTA = "#ee7fac"   # categorical slot 5
GOOD = "#0aac23"
WARNING = "#fbb315"
CRITICAL = "#dc3c3d"
GRID = "#e7e7e7"
INK = "#191919"   # primary text ink - labels never wear the series color

PERSONA_COLORS = {
    "Health-Conscious": BLUE, "Premium Shopper": ORANGE, "Trend Seeker": AQUA,
    "Budget-Conscious": YELLOW, "Mainstream Buyer": MAGENTA,
}

CELLS = ["Control", "Concept 1", "Concept 2", "Concept 3"]
KPI_KEYS = ["purchase_intent", "relevance", "uniqueness", "liking", "brand_fit", "value", "clarity"]
CONFIDENCE_THRESHOLD = 65


def confidence_badge(pct: float):
    if pct >= 80:
        return "🟢", "High confidence", GOOD
    if pct >= CONFIDENCE_THRESHOLD:
        return "🟡", "Moderate confidence", WARNING
    return "🔴", "Low confidence", CRITICAL


def status_pill(ok: bool, good_label: str, bad_label: str) -> str:
    """Status never carries meaning by color alone - always icon + label together."""
    return f"🟢 {good_label}" if ok else f"🔴 {bad_label}"


def takeaway(explanation: str) -> str:
    """First sentence only, for a scannable one-liner - full text stays in an expander."""
    if not explanation:
        return ""
    first = explanation.split(". ")[0].strip()
    return first if first.endswith(".") else first + "."


def inject_dashboard_css():
    st.markdown("""
    <style>
    div[data-testid="stMetric"] { background: #f9f9f9; border-radius: 10px; padding: 4px 4px 2px 4px; }
    .kpi-card { background:#f9f9f9; border-left:4px solid #257de0; border-radius:10px;
        padding:14px 18px 12px 18px; height:100%; }
    .kpi-label { font-size:12px; color:#666666; text-transform:uppercase; letter-spacing:.05em; font-weight:700; }
    .kpi-value { font-size:30px; font-weight:800; color:#191919; line-height:1.15; margin-top:4px; }
    .kpi-sub { font-size:13px; color:#666666; margin-top:3px; }
    .concept-card { background:#ffffff; border:1px solid #e7e7e7; border-radius:12px;
        padding:16px 22px; margin-bottom:12px; }
    .concept-row { display:grid; grid-template-columns:130px 1fr 54px; gap:10px; align-items:center; margin-top:8px; }
    .concept-meter-track { background:#e7e7e7; border-radius:5px; height:10px; overflow:hidden; }
    .concept-meter-fill { height:10px; border-radius:5px; }
    </style>
    """, unsafe_allow_html=True)


def kpi_card(col, icon: str, label: str, value: str, sub: str, color: str):
    with col:
        st.markdown(f"""
        <div class="kpi-card" style="border-left-color:{color}">
            <div class="kpi-label">{icon} {label}</div>
            <div class="kpi-value">{value}</div>
            <div class="kpi-sub">{sub}</div>
        </div>
        """, unsafe_allow_html=True)


def meter_row(label: str, value_pct: float, color: str, right_text: str) -> str:
    pct = max(0, min(100, value_pct))
    return (f'<div style="font-size:12px;color:#666666;">{label}</div>'
            f'<div class="concept-meter-track"><div class="concept-meter-fill" '
            f'style="background:{color};width:{pct}%;"></div></div>'
            f'<div style="font-size:13px;font-weight:700;text-align:right;">{right_text}</div>')


def concept_card_html(rank: int, cell: str, pi: float, confidence: float, human_pct: float, flagged: bool) -> str:
    medal = {1: "🥇", 2: "🥈", 3: "🥉"}.get(rank, "4️⃣")
    conf_color = GOOD if confidence >= 80 else (WARNING if confidence >= CONFIDENCE_THRESHOLD else CRITICAL)
    flag_html = (f'<span style="color:{CRITICAL};font-weight:700;font-size:13px;">⚠ Needs research</span>' if flagged
                 else f'<span style="color:{GOOD};font-weight:700;font-size:13px;">✓ No major flags</span>')
    rows = "".join([
        meter_row("Synthetic PI", (pi / 5) * 100, BLUE, f"{pi}/5"),
        meter_row("Confidence", confidence, conf_color, f"{confidence}%"),
        meter_row("Human top-2-box", human_pct, AQUA, f"{human_pct}%"),
    ])
    return f"""
    <div class="concept-card">
        <div style="display:flex;justify-content:space-between;align-items:baseline;">
            <div style="font-size:19px;font-weight:800;">{medal} &nbsp;{cell}</div>
            {flag_html}
        </div>
        <div class="concept-row">{rows}</div>
    </div>
    """


@st.cache_resource
def get_runtime_arn() -> str | None:
    # This AWS account is shared across the workshop, so list_agent_runtimes() can return many
    # pages of other people's runtimes before ours - must follow nextToken, not just the first page.
    control = boto3.client("bedrock-agentcore-control")
    next_token = None
    while True:
        kwargs = {"nextToken": next_token} if next_token else {}
        resp = control.list_agent_runtimes(**kwargs)
        for r in resp.get("agentRuntimes", []):
            if r.get("agentRuntimeName", "").startswith("GenZAudienceEngine"):
                return r.get("agentRuntimeArn")
        next_token = resp.get("nextToken")
        if not next_token:
            return None


def invoke_agent(prompt: str) -> str:
    arn = get_runtime_arn()
    if not arn:
        return "Could not find the deployed agent runtime ARN. Has `agentcore deploy` finished?"
    client = boto3.client("bedrock-agentcore")
    resp = client.invoke_agent_runtime(
        agentRuntimeArn=arn,
        contentType="application/json",
        payload=json.dumps({"prompt": prompt}).encode("utf-8"),
    )
    body = resp["response"].read().decode("utf-8")
    text_parts = []
    for line in body.splitlines():
        if not line.startswith("data: "):
            continue
        try:
            event = json.loads(line[len("data: "):])["event"]
        except (json.JSONDecodeError, KeyError):
            continue
        delta = event.get("contentBlockDelta", {}).get("delta", {})
        if "text" in delta:
            text_parts.append(delta["text"])
    return "".join(text_parts) or "(no text response — check agent logs)"


@st.cache_data(ttl=60, show_spinner=False)
def run_full_benchmark(gender: str | None, persona: str | None):
    """Direct in-process call to the same simulate/validate tools the deployed
    agent uses, for all four cells, to produce structured chart data."""
    rows = []
    for cell in CELLS:
        sim = agent_tools.simulate_segment_response.__wrapped__(cell=cell, segment="gen_z", gender=gender, persona=persona)
        val = agent_tools.validate_against_benchmark.__wrapped__(
            cell=cell, simulated_scores=sim, segment="gen_z", gender=gender, persona=persona
        )
        bench = ad.human_benchmark(cell=cell, segment="gen_z", gender=gender, persona=persona)
        rows.append({"cell": cell, "sim": sim, "val": val, "bench": bench})
    return rows


@st.cache_data(ttl=120, show_spinner=False)
def run_behavioral_matrix():
    """Simulates all 5 personas across all 4 concepts (20 model calls), then runs
    the deterministic behavioral_validation check covering all documented rules."""
    entries = []
    for persona in ["Health-Conscious", "Premium Shopper", "Trend Seeker", "Budget-Conscious", "Mainstream Buyer"]:
        for cell in CELLS:
            sim = agent_tools.simulate_segment_response.__wrapped__(cell=cell, segment="gen_z", persona=persona)
            entries.append({"persona": persona, "cell": cell, "scores": sim})
    return entries, agent_tools.behavioral_validation.__wrapped__(entries)


inject_dashboard_css()
st.title("🧈 Synthetic Gen Z Audience Engine")
st.caption("NXT24 Butter Concept Test — directional synthetic research, grounded in real audience data, validated against a human benchmark.")

tab_chat, tab_dashboard, tab_history, tab_ingest, tab_questionnaire = st.tabs(
    ["💬 Ask the engine", "📊 Benchmark dashboard", "📈 History", "📥 New Study", "📄 Upload Questionnaire"]
)

DRAFT_QUESTIONS = {
    "🧭 Orientation": [
        "What concepts and personas can you evaluate?",
        "List the personas and tell me which ones have enough real respondents to trust.",
    ],
    "🏆 Core comparison": [
        "Rank all four butter concepts for Gen Z.",
        "Which concept has the highest confidence score, and why isn't it higher?",
    ],
    "👤 Persona deep-dive": [
        "How would Health-Conscious Gen Z respond to Concept 2 (sunflower oil)?",
        "Compare Premium Shopper and Budget-Conscious reactions to the Control concept.",
    ],
    "✅ Validation & trust": [
        "Run a behavioral consistency check across personas.",
        "Use get_merkury_grounding for the Premium Shopper persona and tell me what real data backs it.",
    ],
    "📋 Recommendation": [
        "Give me your final recommendation: which concept should we prioritize, and what should we test with real people first?",
    ],
    "🆕 Test a brand-new concept": [
        "New concept: a Butter One Garlic Herb Spread — real butter with roasted garlic and herbs, squeezable format. Evaluate it for Gen Z on purchase_intent, novelty, and trust.",
    ],
}

with tab_chat:
    st.info("This calls the **deployed AgentCore agent** directly — the same orchestrator, simulator, and validator sub-agents running in AWS.")
    if "history" not in st.session_state:
        st.session_state.history = []

    if st.session_state.get("pending_prompt"):
        pending = st.session_state.pop("pending_prompt")
        st.session_state.history.append(("user", pending))
        with st.spinner("Running orchestrator → simulator → validator..."):
            answer = invoke_agent(pending)
        st.session_state.history.append(("assistant", answer))

    if not st.session_state.history:
        st.markdown("**Try one of these, or type your own below:**")
        for category, questions in DRAFT_QUESTIONS.items():
            st.caption(category)
            for q in questions:
                if st.button(q, key=f"draft_{hash(q)}", use_container_width=True):
                    st.session_state["pending_prompt"] = q
                    st.rerun()
        st.divider()
    else:
        with st.expander("💡 More example questions"):
            for category, questions in DRAFT_QUESTIONS.items():
                st.caption(category)
                for q in questions:
                    if st.button(q, key=f"draft_{hash(q)}", use_container_width=True):
                        st.session_state["pending_prompt"] = q
                        st.rerun()

    for role, msg in st.session_state.history:
        with st.chat_message(role):
            st.markdown(msg)

    if prompt := st.chat_input("e.g. Rank all four concepts for Gen Z and flag anything needing more research"):
        st.session_state["pending_prompt"] = prompt
        st.rerun()

with tab_dashboard:
    pop = ad.population_validation(segment="gen_z")
    rows = st.session_state.get("bench_rows")
    recs = st.session_state.get("recs")
    critique = st.session_state.get("critique")
    reliable_n = sum(1 for p in pop["persona_distribution"] if p["reliable"])

    # ---------------------------------------------------------------- at a glance
    g1, g2, g3, g4, g5 = st.columns([1.3, 1, 1, 1, 1])

    if recs:
        icon, word, spark_color = confidence_badge(recs["overall_confidence_pct"])
        kpi_card(g1, icon, "Overall confidence", f"{recs['overall_confidence_pct']}%", word, spark_color)
        hist = run_history.load_history()
        if len(hist) >= 2:
            spark_df = pd.DataFrame(hist)
            spark_df["timestamp"] = pd.to_datetime(spark_df["timestamp"])
            spark = alt.Chart(spark_df).mark_line(color=spark_color, strokeWidth=2).encode(
                x=alt.X("timestamp:T", axis=None), y=alt.Y("overall_confidence_pct:Q", axis=None, scale=alt.Scale(domain=[0, 100])),
            ).properties(height=36)
            with g1:
                st.altair_chart(spark, use_container_width=True)
    else:
        kpi_card(g1, "⚪", "Overall confidence", "—", "Run Compare concepts ↓", "#c2c2c2")

    if recs:
        top = recs["ranking"][0]
        kpi_card(g2, "🏆", "Leading concept", top["cell"], f"Synthetic PI {top['synthetic_purchase_intent']} / 5", BLUE)
    else:
        kpi_card(g2, "🏆", "Leading concept", "—", "Not yet run", "#c2c2c2")

    if critique:
        trust = critique.get("trust_recommendation_as_is")
        kpi_card(g3, "🧐", "Critic verdict", "Trust it" if trust else "Don't trust",
                 "No blockers" if trust else "Concerns found", GOOD if trust else CRITICAL)
    else:
        kpi_card(g3, "🧐", "Critic verdict", "—", "Run in Recommendation ↓", "#c2c2c2")

    kpi_card(g4, "👥", "Reliable personas", f"{reliable_n} / {len(pop['persona_distribution'])}", "≥30 real respondents", AQUA)

    n_flagged = sum(1 for r in (rows or []) if r["val"].get("requires_further_research")) if rows else None
    kpi_card(g5, "🚩", "Flagged for research",
             "—" if n_flagged is None else f"{n_flagged} / {len(rows)}",
             "Not yet run" if n_flagged is None else "concepts", WARNING if n_flagged else GOOD)

    st.write("")
    st.divider()

    sub_overview, sub_compare, sub_validate, sub_recommend, sub_behavioral = st.tabs(
        ["Overview", "Compare concepts", "Validation detail", "Recommendation + Critic", "Behavioral check"]
    )

    # ---------------------------------------------------------------- overview
    with sub_overview:
        persona_df = pd.DataFrame(pop["persona_distribution"])

        col_donut, col_table = st.columns([1, 2])
        with col_donut:
            donut = alt.Chart(persona_df).mark_arc(innerRadius=50).encode(
                theta=alt.Theta("sample_size:Q"),
                color=alt.Color("persona:N", scale=alt.Scale(domain=list(PERSONA_COLORS.keys()), range=list(PERSONA_COLORS.values())),
                                 legend=alt.Legend(title=None, orient="bottom")),
                tooltip=["persona", "sample_size", "pct_of_segment"],
            ).properties(height=260, title="Real Gen Z respondents by persona")
            st.altair_chart(donut, use_container_width=True)
        with col_table:
            display_df = persona_df.copy()
            display_df["reliable"] = display_df["reliable"].map({True: "✅ reliable", False: "⚠️ small sample"})
            st.dataframe(display_df.rename(columns={
                "persona": "Persona", "basis": "Derived from", "sample_size": "Real Gen Z n",
                "pct_of_segment": "% of segment", "reliable": "Status",
            }), use_container_width=True, hide_index=True)
            if not pop["passes"]:
                st.caption(f"⚠️ {pop['note']}")

        st.divider()
        st.markdown("**Population match** — statistical resampling (no LLM), drag to see sampling noise converge →")
        synthetic_n = st.slider("Synthetic population size", min_value=10, max_value=1000, value=200, step=10)
        pop_n = ad.population_validation(segment="gen_z", synthetic_n=synthetic_n, seed=42)
        st.markdown(f"{status_pill(pop_n['population_match_passes'], 'Matches real mix', 'Drifts from real mix')} "
                    f"— max gap **{pop_n['max_population_gap_pct_points']} points**")
        match_df = pd.DataFrame(pop_n["persona_population_match"])
        match_melt = pd.concat([
            match_df[["category", "real_pct"]].rename(columns={"real_pct": "Pct"}).assign(Source="Real"),
            match_df[["category", "synthetic_pct"]].rename(columns={"synthetic_pct": "Pct"}).assign(Source="Synthetic"),
        ])
        match_chart = alt.Chart(match_melt).mark_bar().encode(
            x=alt.X("category:N", title=None),
            xOffset="Source:N",
            y=alt.Y("Pct:Q", title="% of segment"),
            color=alt.Color("Source:N", scale=alt.Scale(domain=["Real", "Synthetic"], range=[BLUE, ORANGE]),
                             legend=alt.Legend(title=None, orient="top")),
            tooltip=["category", "Source", "Pct"],
        ).properties(height=280, title=f"Real vs. synthetic persona mix (n={synthetic_n})")
        st.altair_chart(match_chart, use_container_width=True)

    # ---------------------------------------------------------------- compare concepts
    with sub_compare:
        col1, col2 = st.columns(2)
        with col1:
            gender_choice = st.selectbox("Gender sub-filter (optional)", ["All", "Male", "Female", "Non-binary"])
        with col2:
            persona_choice = st.selectbox("Persona sub-filter (optional)", ["All"] + [p["persona"] for p in pop["persona_distribution"]])
        gender = None if gender_choice == "All" else gender_choice
        persona = None if persona_choice == "All" else persona_choice

        if st.button("Run simulation + validation for all 4 concepts", type="primary"):
            with st.spinner("Simulating each concept and validating against the human benchmark — this calls the model 8 times, ~30-60s..."):
                rows = run_full_benchmark(gender, persona)
            concept_results = [{
                "cell": r["cell"],
                "synthetic_purchase_intent": r["sim"].get("purchase_intent"),
                "confidence_pct": r["val"].get("confidence_pct", 0),
                "requires_further_research": r["val"].get("requires_further_research", True),
                "value_drift": r["val"].get("drift_simulated_minus_human", {}).get("value", 0),
                "population_reliable": pop["passes"] if not persona else next(
                    (p["reliable"] for p in pop["persona_distribution"] if p["persona"] == persona), True),
            } for r in rows]
            recs = agent_tools.generate_recommendations.__wrapped__(concept_results)
            st.session_state["bench_rows"] = rows
            st.session_state["recs"] = recs
            st.session_state["concept_results"] = concept_results
            st.session_state.pop("critique", None)  # stale critique from a previous run
            run_history.append_run(
                gender=gender, persona=persona, overall_confidence_pct=recs["overall_confidence_pct"],
                ranking=recs["ranking"], note=f"Dashboard run (gender={gender or 'All'}, persona={persona or 'All'})",
            )
            st.rerun()

        if not rows:
            st.caption("Click the button above to generate the comparison. (First run only — cached for 60s after that.)")
        else:
            lookup = {r["cell"]: r for r in rows}
            ranked_cells = [item["cell"] for item in recs["ranking"]]
            st.caption("Synthetic PI and human top-2-box are different units (1-5 scale vs. % of people) — each metric below is its own meter, not a shared scale.")
            for rank, cell in enumerate(ranked_cells, start=1):
                r = lookup[cell]
                pi = r["sim"].get("purchase_intent", 0)
                conf = r["val"].get("confidence_pct", 0)
                human_pct = r["bench"]["top2box_purchase_intent_pct"]
                flagged = r["val"].get("requires_further_research", True)
                st.markdown(concept_card_html(rank, cell, pi, conf, human_pct, flagged), unsafe_allow_html=True)

            melt_rows = []
            for r in rows:
                for k in KPI_KEYS:
                    melt_rows.append({"Concept": r["cell"], "Metric": k, "Source": "Synthetic", "Score": r["sim"].get(k)})
                    melt_rows.append({"Concept": r["cell"], "Metric": k, "Source": "Human", "Score": r["bench"]["mean_scores_1to5"].get(k)})
            melt_df = pd.DataFrame(melt_rows).dropna()

            st.markdown("**Synthetic vs. human mean scores, by metric** (1-5 scale both sides — these ARE comparable)")
            concept_pick = st.selectbox("Concept", CELLS)
            sub = melt_df[melt_df["Concept"] == concept_pick]
            chart2 = alt.Chart(sub).mark_bar().encode(
                x=alt.X("Metric:N", title=None),
                xOffset="Source:N",
                y=alt.Y("Score:Q", scale=alt.Scale(domain=[0, 5])),
                color=alt.Color("Source:N", scale=alt.Scale(domain=["Human", "Synthetic"], range=[BLUE, ORANGE]),
                                 legend=alt.Legend(title=None, orient="top")),
                tooltip=["Metric", "Source", "Score"],
            ).properties(height=320, title=f"{concept_pick}: synthetic vs. human")
            st.altair_chart(chart2, use_container_width=True)

    # ---------------------------------------------------------------- validation detail
    with sub_validate:
        if not rows:
            st.caption("Run the comparison in *Compare concepts* first.")
        else:
            summary_df = pd.DataFrame([{
                "Concept": r["cell"],
                "Confidence": f"{r['val'].get('confidence_pct', 'n/a')}%",
                "Max drift": r["val"].get("max_abs_drift", "n/a"),
                "Human n": r["val"].get("human_sample_size", "n/a"),
                "Status": "⚠️ Needs research" if r["val"].get("requires_further_research") else "✅ OK",
            } for r in rows])
            st.dataframe(summary_df, use_container_width=True, hide_index=True)
            st.write("")
            for r in rows:
                v = r["val"]
                with st.expander(f"{r['cell']} — {takeaway(v.get('explanation', ''))}"):
                    st.write(v.get("explanation", ""))
                    st.caption(f"Synthetic rationale: {r['sim'].get('rationale', '')}")

    # ---------------------------------------------------------------- recommendation + critic
    with sub_recommend:
        if not rows:
            st.caption("Run the comparison in *Compare concepts* first.")
        else:
            rc1, rc2 = st.columns([1, 3])
            icon, word, color = confidence_badge(recs["overall_confidence_pct"])
            kpi_card(rc1, icon, "Overall confidence", f"{recs['overall_confidence_pct']}%", word, color)
            with rc2:
                st.write("")
                for i, action in enumerate(recs["recommendations"], start=1):
                    st.markdown(f"**{i}.** {action}")

            st.divider()
            st.markdown("#### 🧐 Critic review — 4th independent check")
            if st.button("Run critic review", type="primary"):
                with st.spinner("Critic agent reviewing the findings..."):
                    critique = agent_tools.critique_findings.__wrapped__(st.session_state["concept_results"], recs)
                st.session_state["critique"] = critique
                st.rerun()
            critique = st.session_state.get("critique")
            if critique:
                trust = critique.get("trust_recommendation_as_is")
                n_concerns = len(critique.get("concerns", []))
                cc1, cc2 = st.columns([1, 3])
                kpi_card(cc1, "✅" if trust else "🚫", "Verdict", "Trust as-is" if trust else "Do not trust",
                         f"{n_concerns} concern(s) raised", GOOD if trust else CRITICAL)
                with cc2:
                    st.write("")
                    st.write(critique.get("summary", ""))
                with st.expander(f"All {n_concerns} concerns raised"):
                    for concern in critique.get("concerns", []):
                        st.markdown(f"- {concern}")

            st.divider()
            st.warning("⚠️ **DRAFT — pending researcher review.** Do not use as decision-grade evidence without researcher sign-off and, where flagged above, further human research.")
            st.checkbox("I am a researcher and I have reviewed these findings (demo-only acknowledgement, not persisted)")

    # ---------------------------------------------------------------- behavioral check
    with sub_behavioral:
        st.caption("Checks whether persona-level synthetic responses behave the way consumer logic predicts, independent of the human benchmark. Runs 20 model calls across all 5 personas (~2-3 min).")
        if st.button("Run behavioral consistency check", type="primary"):
            with st.spinner("Simulating all 5 personas across all 4 concepts..."):
                entries, bv = run_behavioral_matrix()
            st.session_state["behavioral"] = bv
            st.rerun()
        bv = st.session_state.get("behavioral")
        if bv and bv.get("checks"):
            n_pass = sum(1 for c in bv["checks"] if c["passes"])
            bc1, bc2 = st.columns([1, 3])
            kpi_card(bc1, "✅" if bv["passes"] else "⚠️", "Checks passed", f"{n_pass} / {len(bv['checks'])}",
                     "All consistent" if bv["passes"] else "Inconsistency found", GOOD if bv["passes"] else WARNING)
            with bc2:
                st.write("")
                st.caption("Does each persona's synthetic answer behave the way consumer logic predicts, independent of the human benchmark?")
            check_df = pd.DataFrame([
                {"Check": c["check"], "Result": "✅ Pass" if c["passes"] else "❌ Fail",
                 "Detail": ", ".join(f"{k}={v}" for k, v in c.items() if k not in ("check", "passes"))}
                for c in bv["checks"]
            ])
            st.dataframe(check_df, use_container_width=True, hide_index=True)
        elif bv is not None:
            st.caption("Not enough persona/cell combinations to run a check.")

with tab_history:
    st.subheader("Confidence over time")
    st.caption("Real logged runs from this project — including the simulator calibration fix that raised overall confidence.")
    hist = run_history.load_history()
    if not hist:
        st.caption("No runs logged yet. Run the dashboard's simulation step to start logging.")
    else:
        hist_df = pd.DataFrame(hist)
        hist_df["timestamp"] = pd.to_datetime(hist_df["timestamp"])
        line = alt.Chart(hist_df).mark_line(point=True, color=BLUE).encode(
            x=alt.X("timestamp:T", title=None),
            y=alt.Y("overall_confidence_pct:Q", title="Overall confidence %", scale=alt.Scale(domain=[0, 100])),
            tooltip=["timestamp", "overall_confidence_pct", "note"],
        ).properties(height=320, title="Overall confidence across logged runs")
        st.altair_chart(line, use_container_width=True)
        for h in reversed(hist):
            st.markdown(f"**{h['timestamp'][:19]} — {h['overall_confidence_pct']}% confidence**")
            st.caption(h.get("note", ""))

with tab_ingest:
    st.subheader("Onboard a new study (new category, not just butter)")
    st.caption("Upload a raw survey export. The Data Ingestion Agent proposes a schema — you review and edit it before anything loads. Nothing is loaded silently.")

    uploaded = st.file_uploader("Survey export (.xlsx or .csv)", type=["xlsx", "csv"])
    if uploaded is not None:
        tmp_dir = Path(tempfile.gettempdir()) / "genz_engine_uploads"
        tmp_dir.mkdir(exist_ok=True)
        tmp_path = tmp_dir / uploaded.name
        tmp_path.write_bytes(uploaded.getvalue())
        st.session_state["upload_path"] = str(tmp_path)
        st.success(f"Received {uploaded.name} ({len(uploaded.getvalue()):,} bytes)")

    upload_path = st.session_state.get("upload_path")
    if upload_path and st.button("1. Analyze file structure + propose schema", type="primary"):
        with st.spinner("Inspecting file structure, then asking the Data Ingestion Agent to propose a schema..."):
            inspection = ingestion.inspect_uploaded_file.__wrapped__(upload_path)
            if "error" in inspection:
                st.error(inspection["error"])
            else:
                schema = ingestion.propose_data_schema.__wrapped__(inspection)
                st.session_state["ingest_inspection"] = inspection
                st.session_state["ingest_schema"] = schema

    inspection = st.session_state.get("ingest_inspection")
    schema = st.session_state.get("ingest_schema")
    if inspection:
        with st.expander("Raw file structure (what the agent actually saw)"):
            st.write(f"Format: {inspection.get('format')}  |  Sheets: {inspection.get('sheets')}")
            st.write(f"Headers: {inspection.get('headers')}")

    if schema and "error" not in schema:
        st.markdown("### 2. Review the proposed schema (edit before loading)")
        st.info(f"Cell/group column: **{schema.get('cell_column', {}).get('header', 'unknown')}**  —  "
                f"values: {schema.get('cell_column', {}).get('possible_values', [])}")

        st.markdown("**KPI (outcome) columns**")
        kpi_df = pd.DataFrame(schema.get("kpi_columns", []))
        edited_kpi = st.data_editor(kpi_df, num_rows="dynamic", use_container_width=True, key="kpi_editor")

        st.markdown("**Demographic columns**")
        demo_df = pd.DataFrame(schema.get("demographic_columns", []))
        edited_demo = st.data_editor(demo_df, num_rows="dynamic", use_container_width=True, key="demo_editor")

        if schema.get("uncertain_columns"):
            st.caption(f"⚠️ Agent flagged as uncertain (not included above): {', '.join(schema['uncertain_columns'][:15])}"
                       + (" ..." if len(schema["uncertain_columns"]) > 15 else ""))
        st.caption(f"Agent's notes: {schema.get('notes', '')}")

        dataset_name = st.text_input("Dataset name (alphanumeric/underscore/hyphen)", value="new_study")
        if st.button("3. Confirm & load approved schema"):
            approved_schema = {
                "cell_column": schema.get("cell_column", {}),
                "kpi_columns": edited_kpi.to_dict("records"),
                "demographic_columns": edited_demo.to_dict("records"),
            }
            with st.spinner("Loading into a new DuckDB dataset..."):
                result = ingestion.load_proposed_schema.__wrapped__(upload_path, approved_schema, dataset_name)
            if "error" in result:
                st.error(result["error"])
            else:
                st.success(f"Loaded {result['rows_loaded']} rows into `{result['db_path']}`")
                st.write("Columns loaded:", result["columns_loaded"])
                st.caption(result["note"])

with tab_questionnaire:
    st.subheader("Upload a questionnaire / research brief")
    st.caption("Upload the questionnaire (.docx or .txt), and optionally a separate concept/creative deck (.pptx) — concept claims are very often shown as slides, not described in the questionnaire's own text. The Questionnaire Parser agent proposes concepts + questions from both; you review and edit before anything is simulated.")

    col_q, col_deck = st.columns(2)
    with col_q:
        q_uploaded = st.file_uploader("Questionnaire document (.docx or .txt)", type=["docx", "txt"], key="q_uploader")
    with col_deck:
        deck_uploaded = st.file_uploader("Concept deck (optional, .pptx)", type=["pptx"], key="deck_uploader")

    tmp_dir = Path(tempfile.gettempdir()) / "genz_engine_uploads"
    tmp_dir.mkdir(exist_ok=True)
    if q_uploaded is not None:
        tmp_path = tmp_dir / q_uploaded.name
        tmp_path.write_bytes(q_uploaded.getvalue())
        st.session_state["questionnaire_upload_path"] = str(tmp_path)
        st.success(f"Received {q_uploaded.name} ({len(q_uploaded.getvalue()):,} bytes)")
    if deck_uploaded is not None:
        deck_path = tmp_dir / deck_uploaded.name
        deck_path.write_bytes(deck_uploaded.getvalue())
        st.session_state["concept_deck_path"] = str(deck_path)
        st.success(f"Received concept deck {deck_uploaded.name} ({len(deck_uploaded.getvalue()):,} bytes)")

    q_upload_path = st.session_state.get("questionnaire_upload_path")
    deck_upload_path = st.session_state.get("concept_deck_path", "")
    if q_upload_path and st.button("1. Analyze questionnaire", type="primary"):
        with st.spinner("Reading the document(s), then asking the Questionnaire Parser agent to extract concepts + questions..."):
            q_inspection = questionnaire.inspect_questionnaire_document.__wrapped__(q_upload_path, deck_upload_path)
            if "error" in q_inspection:
                st.error(q_inspection["error"])
            else:
                q_schema = questionnaire.propose_questionnaire_concepts.__wrapped__(q_inspection)
                st.session_state["q_inspection"] = q_inspection
                st.session_state["q_schema"] = q_schema

    q_inspection = st.session_state.get("q_inspection")
    q_schema = st.session_state.get("q_schema")
    if q_inspection:
        with st.expander("Raw document text (what the agent actually saw)"):
            st.text(q_inspection.get("text", "")[:3000])

    if q_schema and "error" not in q_schema:
        st.markdown("### 2. Review the proposed concepts & questions (edit before simulating)")
        st.caption(f"Agent's notes: {q_schema.get('notes', '')}")

        concepts_df = pd.DataFrame(q_schema.get("concepts", []) or [{"name": "", "description": ""}])
        edited_concepts = st.data_editor(concepts_df, num_rows="dynamic", use_container_width=True, key="q_concepts_editor")

        questions_text = st.text_area("Questions to score each concept on (comma-separated)",
                                       value=", ".join(q_schema.get("questions", [])))

        col_g, col_p = st.columns(2)
        with col_g:
            q_gender_choice = st.selectbox("Gender sub-filter (optional)", ["All", "Male", "Female", "Non-binary"], key="q_gender")
        with col_p:
            pop_for_q = ad.population_validation(segment="gen_z")
            q_persona_choice = st.selectbox("Persona sub-filter (optional)", ["All"] + [p["persona"] for p in pop_for_q["persona_distribution"]], key="q_persona")
        q_gender = None if q_gender_choice == "All" else q_gender_choice
        q_persona = None if q_persona_choice == "All" else q_persona_choice

        if st.button("3. Simulate these concepts (SYNTHETIC, no benchmark exists)"):
            concept_rows = edited_concepts.to_dict("records")
            results = []
            with st.spinner(f"Simulating {len(concept_rows)} concept(s)..."):
                for c in concept_rows:
                    if not c.get("name"):
                        continue
                    sim = agent_tools.simulate_custom_concept.__wrapped__(
                        concept_name=c["name"], concept_description=c.get("description", ""),
                        questions=questions_text, segment="gen_z", gender=q_gender, persona=q_persona,
                    )
                    results.append(sim)
            st.session_state["q_results"] = results
            st.rerun()

    q_results = st.session_state.get("q_results")
    if q_results:
        st.markdown("### Results")
        st.warning("⚠️ **No real human benchmark exists for these concepts.** Exploratory/directional only — not decision-grade.")
        for r in q_results:
            with st.container(border=True):
                st.markdown(f"#### {r.get('concept_name', 'Concept')}")
                score_keys = [k for k in r if k not in ("label", "concept_name", "segment", "gender_filter",
                                                          "persona_filter", "no_human_benchmark",
                                                          "requires_further_research", "note", "rationale")]
                score_df = pd.DataFrame([{"Question": k, "Score": r[k]} for k in score_keys if isinstance(r[k], (int, float))])
                if not score_df.empty:
                    chart = alt.Chart(score_df).mark_bar(color=ORANGE, cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
                        x=alt.X("Question:N", title=None), y=alt.Y("Score:Q", scale=alt.Scale(domain=[0, 5])),
                        tooltip=["Question", "Score"],
                    ).properties(height=220)
                    st.altair_chart(chart, use_container_width=True)
                st.caption(r.get("rationale", ""))

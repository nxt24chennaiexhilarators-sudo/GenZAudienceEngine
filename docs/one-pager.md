# Synthetic Gen Z Audience Engine — One-Page Recommendation

## Use

A researcher submits a questionnaire and alternative product concepts — either one of the 4 pre-loaded, pre-validated butter concepts, **or a brand-new concept of their own, with their own questions, live in chat**. The engine generates segment- and persona-level **synthetic** Gen Z feedback, ranks the concepts, and validates every finding four independent ways — a real human benchmark (when one exists), a bootstrap-sampled population check, an internal logic check, and an adversarial critic review of the recommendation itself — before handing anything to a researcher for sign-off. A fifth agent lets a researcher upload a brand-new survey export and proposes how to map it in, for review before anything loads. For a brand-new concept with no benchmark, the system says so explicitly rather than inventing a confidence number - the recommendation engine excludes it from any ranking rather than silently scoring it, and the critic flags it as "not a finding" if anyone tries to force a ranking anyway.

Applied here to a real NXT24 butter concept test: Control (olive oil only) vs. three variants (canola+olive, sunflower+olive, olive oil+sea salt), evaluated against 364 real Gen Z respondents. Simulations are additionally grounded in a real, separate third-party Merkury-style audience panel — 5,224 real Gen Z respondents with genuine wealth-ranking and purchase-propensity data — directly fulfilling the brief's call to ground simulations in "permitted Merkury-grounded audience data," at panel scale rather than relying only on the butter survey's own self-reported brand checkboxes.

## Current finding (live run, this build)

| Concept | Synthetic purchase intent (1-5) | Confidence (~) | Real human top-2-box intent |
|---|---|---|---|
| Concept 3 (sea salt) | ~3.0 | ~85% | 45.1% |
| Control | ~2.9 | ~76% | **47.3%** (highest) |
| Concept 2 (sunflower) | ~2.9 | ~83% | 39.8% |
| Concept 1 (canola) | ~2.6-2.7 | ~90% | **31.2%** (lowest) |

*(Confidence figures are rounded deliberately — repeated runs within one warm server instance are consistent thanks to response caching, but different concurrent instances can each cache a different initial draw, typically within a few points. The ranking and gap sizes below are stable across runs; exact decimals are not.)*

**Recommendation: Control and Concept 3 are a genuine top-tier pair, not a clean single winner** — the synthetic simulation puts Concept 3 fractionally ahead, while the real human benchmark puts Control fractionally ahead (47.3% vs 45.1%). The gap in both directions is small relative to the human sample sizes (82-93 respondents), so the honest read is a near-tie worth a human head-to-head, not a confident pick. **Concept 1 is unambiguous** — both synthetic and human data agree it's the weakest, and it consistently carries the *highest* confidence of the four, meaning the tool is most sure about the concept that should be deprioritized. Overall confidence across all four: **~83-85%** — high enough to proceed to quantitative research to confirm, not high enough to skip it.

## Impact

- Turns a multi-week concept test into a same-day directional read.
- Catches and reports its own blind spots: this build's validator identified and we corrected a systematic bias (the simulator over-rated concept clarity), raising genuine confidence from ~59% to ~85% through a verified prompt fix, not a scoring adjustment.
- A dedicated Critic agent independently reviews every ranking and recommendation before it reaches the researcher. In testing, it correctly caught a 0.1-point lead being reported as "prioritize the winner" and forced the orchestrator to restate it as a statistical tie — a real check, not a scripted demo moment.
- A dedicated Data Ingestion agent can onboard a brand-new survey file (any category) it has never seen: given only raw column headers and a codebook, it independently re-derived our entire hand-built KPI schema, caught a known data bug (a "not familiar with brand" code polluting a numeric average) without being told about it, and flagged two data-quality filters our own hand-written pipeline doesn't apply.
- Flags exactly which personas/segments are too thin to trust (3 of 5 personas have fewer than 30 real Gen Z respondents in the butter study) instead of presenting every number with equal confidence.
- Grounds every simulation in a real 5,224-person third-party Merkury-style panel — all 5 personas are reliable (≥130 real people each) in this panel, even the ones too thin in the butter study. The agent itself flags its own surprising figures (e.g. a "Premium Shopper" slice showing 0% organic-grocery buyers) rather than reporting them uncritically.

## Limitations (stated plainly)

- **Panel-level simulation, not individual respondents.** The LLM simulates aggregate persona reactions, not thousands of distinct synthetic people each answering individually.
- **Thin human benchmark per cell.** Real respondent counts per concept are 82-96 — enough for a directional read, not a large-sample study. Some of the smaller drift numbers are plausibly benchmark noise, not simulator error.
- **3 of 5 personas are statistically unreliable** within this dataset (Trend Seeker n=7, Budget-Conscious n=22, Mainstream Buyer n=19) and are explicitly flagged as directional-only.
- **One category.** Built and validated on a single butter concept test; generalizing to other categories requires new domain-specific behavioral-validation rules (see scalability roadmap).
- **Behavioral-consistency rules are a seed set (5 rules), not a mature test suite.**
- **Data ingestion proposes a schema and loads raw data; it doesn't yet wire a new category into the simulate/validate pipeline.** That's the next engineering step (see scalability roadmap), not an automatic consequence of a successful upload.
- **The Merkury panel and the butter-study respondents are two separate, unlinked populations** (no shared ID). The Merkury panel strengthens *grounding* (who the audience really is); only the butter survey's real K1-K6 scores can validate concept-test *outcomes*. The two should never be conflated as the same people.

## Bottom line

This is not a replacement for human research — it is a triage layer that tells a researcher where synthetic data is trustworthy enough to act on directionally, and where it explicitly is not, backed by four independent validation checks (not a single confidence claim) and a human-reviewed path for onboarding new data.

**DRAFT — pending researcher review. Not decision-grade evidence until a researcher signs off.**

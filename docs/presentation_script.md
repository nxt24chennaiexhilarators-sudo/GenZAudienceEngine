# Presentation Script — Synthetic Gen Z Audience Engine
### Team Exhilarators · NXT24 Hackathon

Total runtime: ~7-8 minutes spoken + live demo. Read naturally, don't rush the pauses marked **[PAUSE]**.

---

## 1. Open (30 sec)

> "Hi, we're Team Exhilarators. We built a Synthetic Gen Z Audience Engine — a tool that lets a researcher test a new product concept on a synthetic Gen Z audience in minutes instead of weeks.
>
> **[PAUSE]**
>
> But here's the thing — any AI can generate a plausible-sounding survey answer. That's not hard. The hard part, and the part the challenge brief specifically called out, is proving that answer is trustworthy. That's what we spent our time on."

## 2. The problem (45 sec)

> "Concept testing normally means recruiting hundreds of real people and waiting weeks for results. AI can simulate opinions instantly — but a confident AI guess isn't the same as a correct one.
>
> So the real question isn't 'can we generate synthetic responses' — it's: how do we know when to trust them, and how do we say so clearly when we shouldn't?
>
> We applied this to a real NXT24 concept test — four butter product variants, tested against 364 real Gen Z respondents we had actual survey data for."

## 3. How it works — the five agents (90 sec)

> "Under the hood, this runs on five distinct AI agents, all working together, but deployed as one system on Amazon Bedrock AgentCore.
>
> **[PAUSE — show architecture slide]**
>
> First, an **Orchestrator** — it's the one the researcher actually talks to. It decides what needs to happen for any given question.
>
> Second, a **Simulator** — it role-plays how a Gen Z audience, or a specific persona within that audience, would react to a concept. Critically, it's only ever shown real demographic data — never the real survey answers — so it can't cheat.
>
> Third, a **Validator** — it takes that synthetic guess and checks it against the real human survey data we actually have on file. It returns a confidence score, not just a number.
>
> Fourth — and this is the one we're proudest of — a **Critic agent**. Its only job is to adversarially review our own recommendation before a researcher sees it. In testing, it literally caught us reporting a 0.1-point statistical tie as 'the winner,' and forced us to restate it honestly. That's not a scripted demo moment — that's the system checking itself and finding something real.
>
> And fifth, a **Data Ingestion agent** — upload any new, unseen survey file, and it proposes how to map it in, for a researcher to approve before anything loads."

## 4. The four validation checks (45 sec)

> "Every synthetic finding gets checked four independent ways:
> - **Benchmark validation** — does it match the real human data we have?
> - **Population validation** — do we even have enough real respondents behind this audience segment to trust it?
> - **Behavioral validation** — does the synthetic answer behave the way real consumer logic predicts, independent of any benchmark?
> - **Critic review** — does the final conclusion itself hold up to adversarial scrutiny?
>
> Four checks. Not one confidence number pulled out of the air."

## 5. Live demo (2-3 min)

> "Let's see it live."

**[Open the dashboard — walk through in this order:]**

1. **Overview tab** — "Here's our real audience: 364 Gen Z respondents, split into five behavioral personas derived from their actual purchase habits. Notice only two of the five have enough real respondents to be statistically reliable — we show that honestly instead of hiding it."
2. **Population match slider** — "Drag this — smaller synthetic samples drift from the real population purely by chance, exactly as statistics predicts. That convergence is proof our sampling method isn't biased."
3. **Compare concepts** — click "Run simulation" — "Watch it simulate all four concepts and validate each one against real human data live."
4. **Recommendation + Critic** — "Here's our ranked recommendation — and here's the Critic agent's independent review of that same recommendation."
5. **[Optional] Chat tab** — ask live: *"Why isn't your confidence higher on that ranking?"* — "This is hitting our actual deployed agent on AWS, not a script."

## 6. What we found, honestly (45 sec)

> "Four real things happened while we built this, that we think prove the system works, not just that it runs:
>
> We caught the simulator systematically over-rating how clear our own concepts were — a known AI bias — fixed it, and verified confidence genuinely rose from about 59% to the mid-80s, against the same real data.
>
> We caught our own population-validation check being non-deterministic — it could flip pass or fail on the exact same question. We fixed that too.
>
> Our Data Ingestion agent, given zero knowledge of butter or this study, independently re-derived our entire hand-built data schema from raw structure alone — and found a data bug we'd found manually, without being told about it.
>
> And partway through, we realized we had a real, genuine third-party Merkury-style audience panel — 5,224 real Gen Z people with actual wealth and purchase data — that we hadn't wired in yet. We fixed that too: every persona is now grounded in real panel data at a scale the original butter survey alone couldn't give us."

## 7. Limitations — say this part with confidence, not apology (30 sec)

> "We're upfront about what this isn't. This simulates audience *panels*, not thousands of individual synthetic people — that's a deliberate cost tradeoff. Three of our five personas don't have enough real respondents yet to be fully reliable, and we say so on screen, every time. This is built for one category today; generalizing to others is our next engineering step, not a hidden gap we're pretending doesn't exist."

## 8. Close (30 sec)

> "This isn't a tool that replaces human research. It's a triage layer that tells a researcher exactly where synthetic data is trustworthy enough to act on — and exactly where it honestly isn't — backed by four independent checks instead of one confident-sounding number.
>
> We're Team Exhilarators. Thank you — happy to take questions."

---

## Anticipated Q&A — quick answers

- **"Is this just the LLM making things up?"** → No — grounding data (who the audience is) and validation data (real outcome scores) are read through two completely separate code paths, so the simulator can't see the answer key.
- **"How do you know your confidence score means anything?"** → We caught and fixed a real calibration bias in the simulator and verified the confidence score rose for the right reason — accuracy improved, we didn't loosen the math.
- **"What happens with a new product category?"** → The Data Ingestion agent can already onboard the raw data; wiring it into full simulation is our documented Horizon 1 roadmap step, not something we're claiming works today.
- **"Why only one deployed agent if you built five?"** → Cost/ops efficiency — five distinct agent roles run as agents-as-tools inside one AgentCore runtime, instead of five separately networked services, with no loss of separation of concerns.

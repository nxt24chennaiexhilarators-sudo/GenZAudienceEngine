# Architecture Deep-Dive Script
### Synthetic Gen Z Audience Engine — Team Exhilarators

Use this alongside slides 4-6 of the main deck (Trust Architecture → How It Works → Architecture), or as a standalone technical walkthrough if a judge asks "how does this actually work under the hood." Runtime: ~3-4 minutes. Point at the diagram as you talk through each layer — don't read it top to bottom in one breath, pause between layers.

---

## Open (15 sec)

> "I want to walk through exactly how this is built, not just what it does. There are three ways to look at it: the structure — what's deployed where; the flow — what happens on a single request; and the trust layer — how four independent checks turn into one answer. Let's take them in that order."

## 1. The structure (45 sec) — point at the Architecture diagram

> "Everything here deploys as **one** Amazon Bedrock AgentCore Runtime — one ARN, one thing in AWS. Inside it, a researcher's request comes in through one of four UI surfaces — chat, which goes over the network to the real deployed agent, or the dashboard, history, and upload tabs, which call the same underlying code directly in-process, for speed.
>
> That request hits an **Orchestrator agent** — the only agent actually exposed. It doesn't do the work itself; it decides which of our 14 tools to call, in what order. Those tools split into two layers: a **research tool layer** — grounding, simulation, validation, recommendation — and an **ingestion tool layer**, for onboarding brand-new datasets or questionnaires.
>
> Four of those tools don't just run code — they spin up a **fresh Claude agent** each time: a Simulator, a Validator, a Critic, and a Data Ingestion parser. Each has its own system prompt, its own job, and none of them share context with each other. That's five agent roles, architecturally distinct, running inside one deployment — not five separate services. We did it this way deliberately: it cuts the deploy and debug surface roughly five-to-one versus running each as an independently networked agent, with no loss of separation of concerns.
>
> At the bottom, two DuckDB files — one holds our real butter-study respondents plus the Merkury audience panel; the other holds any new dataset a researcher uploads, kept completely separate so we never touch the original benchmark data."

## 2. The flow (60 sec) — point at the How It Works flowchart

> "Now, what actually happens on one request. It starts by grounding itself — pulling real audience data from two sources, which I'll get to. Then it checks population reliability: is this persona backed by enough real people to trust?
>
> Here's the one branch point that matters most: **is this a pre-loaded concept, or something brand-new the researcher just typed?** If it's pre-loaded, it simulates, then validates against the real human benchmark — drift, confidence score, the works. If it's brand-new, it still simulates, but it skips validation and says so, out loud, rather than faking a confidence number that doesn't exist.
>
> Both paths converge. If enough personas and concepts were covered, a behavioral consistency check runs — five rules that check whether the synthetic answers behave the way real consumer logic predicts, independent of any benchmark. Then a deterministic recommendation engine — no LLM, fully auditable — ranks everything. And last, before the researcher ever sees it, a **Critic agent** adversarially reviews that ranking. Every path ends the same way: labeled synthetic, confidence-scored, and gated behind 'pending researcher review.'"

## 3. The trust layer (45 sec) — point at The Trust Architecture diagram

> "This is the part that actually answers the challenge brief. Four independent checks, each asking a genuinely different question:
> - **Benchmark** — does this match real human survey data?
> - **Population** — do we even have enough real respondents to trust this audience slice?
> - **Behavioral** — does it behave the way consumer logic predicts, on its own terms?
> - **Critic** — does the final *conclusion* hold up, separate from whether the underlying data was right?
>
> All four feed into one confidence score and recommendation — never a single number asserted on its own. And that whole bundle sits behind a researcher review gate. Nothing this system produces is ever presented as final."

## Close (15 sec)

> "So: one deployment, five distinct agents inside it, a real branch point for brand-new concepts, and four checks that have to agree — or explicitly disagree out loud — before anything reaches a researcher."

---

## Anticipated technical questions

- **"Why not deploy each agent separately?"** → Cost and ops overhead. Five agents-as-tools inside one AgentCore runtime gives the same separation of concerns as five networked A2A services, at a fraction of the deploy/debug surface.
- **"How do you know the sub-agents aren't just copying each other's answers?"** → Grounding and validation read disjoint column sets. The Simulator never sees real outcome scores; the Validator never generates anything, it only compares. Verified in testing — we caught and fixed a real calibration bias this way.
- **"What happens if two tool calls disagree?"** → They're allowed to. The Critic exists specifically to catch disagreements the orchestrator might gloss over — it's caught the system overstating a statistical tie as a clear winner, live, in testing.
- **"Is this actually deployed, or a mockup?"** → It's a live Amazon Bedrock AgentCore Runtime, invokable right now via `agentcore invoke` or the chat tab — not a local script.

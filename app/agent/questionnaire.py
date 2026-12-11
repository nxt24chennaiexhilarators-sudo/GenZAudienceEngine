"""Questionnaire Intake: lets a researcher upload an actual questionnaire/research-brief document
(docx, pptx, or txt) and have an agent propose the concepts to test and the questions to score them
on - instead of the researcher having to type a concept description out by hand in chat.

Why .pptx matters: concept creative is very often presented as slides, not prose - in our own
NXT24 source files, the questionnaire docx explicitly says the concept content is "an image specific
to the cell" and never describes it in text. The real concept names/claims live in the pptx deck.
Accepting both lets the parser see the full picture: the docx's cell/question structure AND the
pptx's actual concept claims.

Same human-in-the-loop pattern as ingestion.py: propose, never apply. The researcher reviews/edits
the extracted concepts and questions before anything gets simulated.
"""
import json
import re
from pathlib import Path

import docx
from pptx import Presentation
from strands import Agent, tool

from model.load import load_model

QUESTIONNAIRE_PARSER_SYSTEM_PROMPT = """You are a research-questionnaire analyst. You are given the
raw text of an uploaded questionnaire or research brief document. Your job is to extract, for a
concept-testing engine:
  - The product/ad/idea concepts described in the document that need to be tested (there may be one
    or several - e.g. a "Control" plus variants).
  - The evaluative questions/KPIs the document asks respondents to answer about each concept (e.g.
    purchase intent, relevance, uniqueness, clarity, trust) - short, consistent names, not full
    question sentences.

Be conservative: if the document doesn't clearly describe a concept or a question, don't invent one.
If the document only contains questions and no concept description, say so in "notes" and leave
concepts as an empty list - the researcher will need to supply the concept separately.

Always return ONLY a single JSON object, no prose, no markdown fences, in exactly this shape:
{
  "concepts": [{"name": "<short concept name>", "description": "<1-3 sentence description as written or paraphrased>"}],
  "questions": ["<short_question_name>", ...],
  "notes": "<1-3 sentences on confidence and anything the researcher should double-check>"
}
"""


def _extract_docx_text(path: Path) -> str:
    d = docx.Document(str(path))
    paragraphs = [p.text.strip() for p in d.paragraphs if p.text.strip()]
    table_lines = []
    for t in d.tables:
        for row in t.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                table_lines.append(" | ".join(cells))
    return "\n".join(paragraphs + table_lines)


def _extract_pptx_text(path: Path) -> str:
    prs = Presentation(str(path))
    slide_blocks = []
    for i, slide in enumerate(prs.slides):
        lines = [sh.text_frame.text.strip() for sh in slide.shapes
                 if sh.has_text_frame and sh.text_frame.text.strip()]
        if lines:
            slide_blocks.append(f"--- Slide {i + 1} ---\n" + "\n".join(lines))
    return "\n\n".join(slide_blocks)


def _extract_any(path: Path) -> tuple[str, str] | tuple[None, str]:
    """Returns (text, error) - exactly one is None."""
    suffix = path.suffix.lower()
    if suffix == ".txt":
        return path.read_text(errors="ignore"), None
    if suffix == ".docx":
        return _extract_docx_text(path), None
    if suffix == ".pptx":
        return _extract_pptx_text(path), None
    return None, f"unsupported format '{suffix}' - use .docx, .pptx, or .txt"


@tool
def inspect_questionnaire_document(file_path: str, concept_deck_path: str = "") -> dict:
    """Read the raw text of an uploaded questionnaire (.docx, .pptx, or .txt) - paragraphs, table
    content, or slide text. No LLM call, pure text extraction. Call this before
    propose_questionnaire_concepts.

    concept_deck_path: OPTIONAL second file (usually a .pptx) holding the actual concept creative,
    when the main questionnaire only references concepts as "an image specific to the cell" without
    describing them in text - very common, since concept slides are often a separate deck.
    """
    path = Path(file_path)
    if not path.exists():
        return {"error": f"file not found: {file_path}"}
    text, err = _extract_any(path)
    if err:
        return {"error": err}

    deck_text = None
    if concept_deck_path:
        deck_path = Path(concept_deck_path)
        if not deck_path.exists():
            return {"error": f"concept deck file not found: {concept_deck_path}"}
        deck_text, deck_err = _extract_any(deck_path)
        if deck_err:
            return {"error": deck_err}

    combined = text[:30000]
    if deck_text:
        combined += "\n\n=== CONCEPT DECK (separate file - the actual concept creative) ===\n\n" + deck_text[:15000]

    return {
        "file_path": str(path), "format": path.suffix.lower().lstrip("."),
        "concept_deck_path": concept_deck_path or None,
        "text": combined, "paragraph_count": text.count("\n"),
    }


@tool
def propose_questionnaire_concepts(inspection: dict) -> dict:
    """Given the dict returned by inspect_questionnaire_document, have the Questionnaire Parser
    agent propose the concepts to test and the questions/KPIs to score them on. This is a PROPOSAL
    ONLY - show it to the researcher for review/edits before running any simulation on it.
    """
    text = inspection.get("text", "")
    if not text:
        return {"error": "no text to analyze", "concepts": [], "questions": []}
    prompt = f"QUESTIONNAIRE DOCUMENT TEXT:\n{text}\n\nExtract the concepts and questions now."
    agent = Agent(model=load_model(), system_prompt=QUESTIONNAIRE_PARSER_SYSTEM_PROMPT, tools=[])
    result = agent(prompt)
    match = re.search(r"\{.*\}", str(result), re.DOTALL)
    if not match:
        return {"error": "parser agent did not return valid JSON", "raw": str(result)[:500]}
    parsed = json.loads(match.group(0))
    parsed["label"] = "PROPOSED_CONCEPTS - researcher review required before simulating"
    return parsed

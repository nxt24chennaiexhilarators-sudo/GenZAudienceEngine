"""Data Ingestion Agent: lets a researcher onboard a NEW survey dataset (a new category,
not just the butter test) without hand-writing a parser like data_prep.py every time.

Three-step, human-in-the-loop flow (never silently loads a new dataset):
  1. inspect_uploaded_file()  - read raw structure (sheets, headers, sample rows) - no LLM.
  2. propose_data_schema()    - an LLM sub-agent proposes a semantic mapping (which column is
                                 the concept/cell assignment, which are KPI questions, which are
                                 demographic) for the researcher to review and edit.
  3. load_proposed_schema()   - only after the researcher approves, build a new DuckDB file
                                 from the APPROVED schema - no LLM, deterministic load.
"""
import csv
import json
import re
from pathlib import Path

import duckdb
import openpyxl
from strands import Agent, tool

from model.load import load_model

UPLOADS_DIR = Path(__file__).parent / "data" / "uploads"

INGESTION_SYSTEM_PROMPT = """You are a data-ingestion analyst for a concept-testing research tool.
You are given a raw summary of an uploaded survey export (sheet names, column headers, a few sample
rows, and optionally a codebook/datamap sheet's text). Your job is to propose - NOT apply - a
semantic schema mapping so the file could be loaded into a concept-test database like the one this
tool already uses for a butter study (cell/group assignment, KPI outcome questions on a numeric
scale, demographic columns).

Be conservative: if you're not confident about a column's role, say so in "uncertain_columns"
rather than guessing silently. A wrong guess that looks confident is worse than an honest "unsure."

Always return ONLY a single JSON object, no prose, no markdown fences, in exactly this shape:
{
  "cell_column": {"header": "<column header or 'unknown'>", "possible_values": ["<value>", ...]},
  "kpi_columns": [{"header": "<column header>", "proposed_name": "<short_snake_case_name>",
                    "scale_min": <number or null>, "scale_max": <number or null>,
                    "high_value_meaning": "<what a high score means>"}],
  "demographic_columns": [{"header": "<column header>", "proposed_name": "<short_snake_case_name>",
                            "type": "<categorical|numeric|free_text>"}],
  "uncertain_columns": ["<header>", ...],
  "notes": "<2-3 sentences on your overall confidence and anything the researcher should double-check>"
}
"""


@tool
def inspect_uploaded_file(file_path: str, max_sample_rows: int = 5) -> dict:
    """Read the raw structure of an uploaded survey export (.xlsx or .csv) - sheet names, column
    headers, a few sample rows, and (for xlsx) the text of any sheet that looks like a codebook
    (name containing 'map', 'codebook', or 'key'). Does not interpret anything - pure structure
    extraction, no LLM call. Call this before propose_data_schema.
    """
    path = Path(file_path)
    if not path.exists():
        return {"error": f"file not found: {file_path}"}

    if path.suffix.lower() == ".csv":
        with open(path, newline="") as f:
            reader = csv.reader(f)
            rows = [next(reader, None) for _ in range(max_sample_rows + 1)]
        rows = [r for r in rows if r is not None]
        return {
            "file_path": str(path), "format": "csv", "sheets": ["(csv has no sheets)"],
            "headers": rows[0] if rows else [], "sample_rows": rows[1:],
            "codebook_text": None,
        }

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    sheet_names = wb.sheetnames
    data_sheet_name = next((s for s in sheet_names if not re.search(r"map|codebook|key", s, re.I)), sheet_names[0])
    ws = wb[data_sheet_name]
    rows_iter = ws.iter_rows(min_row=1, max_row=max_sample_rows + 1, values_only=True)
    rows = [list(r) for r in rows_iter]

    codebook_text = None
    codebook_sheet_name = next((s for s in sheet_names if re.search(r"map|codebook|key", s, re.I)), None)
    if codebook_sheet_name:
        cb_ws = wb[codebook_sheet_name]
        lines = []
        # Codebooks can run thousands of rows (ours is ~1250) - a shallow cap here silently starved
        # the ingestion agent of the KPI column definitions it needed, producing confident-looking
        # but wrong guesses. 2000 rows / 40000 chars comfortably covers real-world codebooks of this
        # size while staying well inside the model's context window.
        for r in cb_ws.iter_rows(min_row=1, max_row=2000, values_only=True):
            if any(v is not None for v in r):
                lines.append(" | ".join(str(v) for v in r if v is not None))
        codebook_text = "\n".join(lines)[:40000]
    wb.close()

    return {
        "file_path": str(path), "format": "xlsx", "sheets": sheet_names,
        "data_sheet_used": data_sheet_name,
        "headers": rows[0] if rows else [], "sample_rows": rows[1:],
        "codebook_sheet_used": codebook_sheet_name, "codebook_text": codebook_text,
    }


@tool
def propose_data_schema(inspection: dict) -> dict:
    """Given the dict returned by inspect_uploaded_file, have the Data Ingestion Agent propose a
    semantic schema (cell/group column, KPI columns + scale meaning, demographic columns). This is
    a PROPOSAL ONLY - show it to the researcher for review/edits before calling load_proposed_schema.
    """
    prompt = (
        "RAW FILE STRUCTURE:\n" + json.dumps(inspection, indent=2, default=str)[:50000] +
        "\n\nPropose the schema now."
    )
    agent = Agent(model=load_model(), system_prompt=INGESTION_SYSTEM_PROMPT, tools=[])
    result = agent(prompt)
    text = str(result)
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return {"error": "ingestion agent did not return valid JSON", "raw": text[:500]}
    schema = json.loads(match.group(0))
    schema["label"] = "PROPOSED_SCHEMA - researcher review required before loading"
    return schema


@tool
def load_proposed_schema(file_path: str, proposed_schema: dict, dataset_name: str) -> dict:
    """Load a new DuckDB dataset from an uploaded file using an APPROVED schema (the dict from
    propose_data_schema, after the researcher has reviewed/edited it). Deterministic, no LLM call.
    Writes to data/uploads/<dataset_name>.duckdb and returns row/column counts - never overwrites
    the main butter-study database.
    """
    path = Path(file_path)
    if not path.exists():
        return {"error": f"file not found: {file_path}"}
    if not re.match(r"^[a-zA-Z0-9_\-]+$", dataset_name):
        return {"error": "dataset_name must be alphanumeric/underscore/hyphen only"}

    headers = []
    col_rows = []
    if path.suffix.lower() == ".csv":
        with open(path, newline="") as f:
            reader = csv.reader(f)
            headers = next(reader)
            col_rows = list(reader)
    else:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        sheet = wb[proposed_schema.get("_data_sheet", wb.sheetnames[0])] if proposed_schema.get("_data_sheet") in wb.sheetnames else wb[wb.sheetnames[0]]
        rows_iter = sheet.iter_rows(values_only=True)
        headers = list(next(rows_iter))
        col_rows = [list(r) for r in rows_iter]
        wb.close()

    kept_cols = {}
    for kpi in proposed_schema.get("kpi_columns", []):
        if kpi["header"] in headers:
            kept_cols[kpi["header"]] = f"kpi_{kpi['proposed_name']}"
    for demo in proposed_schema.get("demographic_columns", []):
        if demo["header"] in headers:
            kept_cols[demo["header"]] = f"demo_{demo['proposed_name']}"
    cell_header = proposed_schema.get("cell_column", {}).get("header")
    if cell_header in headers:
        kept_cols[cell_header] = "cell"

    if not kept_cols:
        return {"error": "none of the schema's column headers matched the file's actual headers"}

    header_idx = {h: i for i, h in enumerate(headers)}
    col_names = list(kept_cols.values())
    records = []
    for row in col_rows:
        record = {}
        for orig_header, new_name in kept_cols.items():
            idx = header_idx[orig_header]
            record[new_name] = row[idx] if idx < len(row) else None
        records.append(record)

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    db_path = UPLOADS_DIR / f"{dataset_name}.duckdb"
    con = duckdb.connect(str(db_path))
    con.execute("DROP TABLE IF EXISTS responses")
    col_defs = ", ".join(f'"{c}" VARCHAR' for c in col_names)
    con.execute(f"CREATE TABLE responses ({col_defs})")
    placeholders = ", ".join(f"${c}" for c in col_names)
    con.executemany(f"INSERT INTO responses VALUES ({placeholders})", records)
    n = con.execute("SELECT count(*) FROM responses").fetchone()[0]
    con.close()

    return {
        "dataset_name": dataset_name, "db_path": str(db_path), "rows_loaded": n,
        "columns_loaded": col_names,
        "note": "Loaded into its own database file, separate from the butter-study benchmark. "
                "Full simulate/validate pipeline support for a new category is a follow-on step "
                "(new KPI/system-prompt wiring), not automatic from this load alone.",
    }

"""One-off script: builds data/benchmark.duckdb from the hackathon-provided
NXT24 concept test files (human benchmark responses + concept definitions).

Run once with: uv run python data_prep.py <path-to-"Project NXT24 Concept XXX1"-folder>
"""
import sys
from pathlib import Path

import duckdb
import openpyxl

CELL_LABELS = {1: "Control", 2: "Concept 1", 3: "Concept 2", 4: "Concept 3"}

CONCEPTS = [
    {
        "cell": "Control",
        "name": "Butter One – Olive Oil Butter Spread",
        "claim": "Real butter, blended with olive oil. Squeeze, spread, done.",
        "oils": "Olive oil only",
    },
    {
        "cell": "Concept 1",
        "name": "Butter One – Canola & Olive Oil Butter Spread",
        "claim": "Real butter, blended with canola and olive oils. Squeeze, spread, done.",
        "oils": "Canola + olive oil",
    },
    {
        "cell": "Concept 2",
        "name": "Butter One – Sunflower & Olive Oil Butter Spread",
        "claim": "Real butter, blended with sunflower and olive oils. Squeeze, spread, done.",
        "oils": "Sunflower + olive oil",
    },
    {
        "cell": "Concept 3",
        "name": "Butter One – Olive Oil & Sea Salt Butter Spread",
        "claim": "Real butter, blended with olive oil and a pinch of sea salt. Squeeze, spread, done.",
        "oils": "Olive oil + sea salt",
    },
]

BRAND_COLS = {
    27: "Butter One", 28: "Kerrygold", 29: "Cabot Creamery", 30: "Danish Creamery",
    31: "Plugra", 32: "Challenge", 33: "Tillamook", 34: "President", 35: "Darigold",
    36: "Vermont Creamery", 37: "Vital Farms", 38: "Store Brand butter",
}
PREMIUM_BRAND_COLS = {28, 29, 30, 31, 36, 37}  # Kerrygold, Cabot, Danish Creamery, Plugra, Vermont Creamery, Vital Farms
STORE_BRAND_COL = 38
# Q9r2 (Sunflower Oil), Q9r3 (Canola Oil) = seed-oil wariness; Q9r10-13 = chemical/additive wariness
Q9_CLEAN_LABEL_COLS = {82, 83, 90, 91, 92, 93}

GENDER = {1: "Male", 2: "Female", 3: "Non-binary"}
INCOME = {
    1: "Under $15k", 2: "$15k-$25k", 3: "$25k-$35k", 4: "$35k-$50k", 5: "$50k-$75k",
    6: "$75k-$100k", 7: "$100k-$150k", 8: "$150k-$200k", 9: "$200k-$250k",
    10: "$250k+", 11: "Prefer not to say",
}
LOW_INCOME_CODES = {1, 2, 3, 4}  # under $50k


def derive_persona(brand_cols_checked: set, income_code, q9_checked: set) -> str:
    """Derive a behavioral persona proxy from real survey columns (not asked directly).
    Priority order (first match wins) is a documented design choice, not a data fact:
      1. Health-Conscious  - flagged a seed oil or synthetic additive as a dealbreaker (Q9)
      2. Premium Shopper   - buys an artisan/premium butter brand
      3. Trend Seeker      - buys 3+ different brands (variety/experimentation proxy)
      4. Budget-Conscious  - buys store brand, or household income under $50k
      5. Mainstream Buyer  - fallback: none of the above signals present
    """
    if len(q9_checked & Q9_CLEAN_LABEL_COLS) >= 2:  # single flags are too common to be a real signal
        return "Health-Conscious"
    if brand_cols_checked & PREMIUM_BRAND_COLS:
        return "Premium Shopper"
    if len(brand_cols_checked) >= 3:
        return "Trend Seeker"
    if STORE_BRAND_COL in brand_cols_checked or income_code in LOW_INCOME_CODES:
        return "Budget-Conscious"
    return "Mainstream Buyer"


def main(src_dir: Path, out_path: Path):
    xlsx = src_dir / "NXT24 Concept Dummy Data.xlsx"
    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    ws = wb["A1"]
    rows = ws.iter_rows(min_row=2, values_only=True)

    records = []
    for r in rows:
        status = r[4]
        if status != 3:  # only qualified completes
            continue
        age_code = r[22]
        age = None if age_code is None else (age_code + 16 if isinstance(age_code, int) and age_code >= 2 else None)
        cell = CELL_LABELS.get(r[41])
        if cell is None:
            continue
        brand_cols_checked = {col for col in BRAND_COLS if r[col] == 1}
        q9_checked = {col for col in Q9_CLEAN_LABEL_COLS if r[col] == 1}
        brands = [BRAND_COLS[col] for col in brand_cols_checked]
        income_code = r[145]
        records.append({
            "record": r[0],
            "cell": cell,
            "age": age,
            "gen_z": bool(age is not None and age < 29),
            "gender": GENDER.get(r[26]),
            "income": INCOME.get(income_code),
            "brands_purchased": ", ".join(brands) if brands else "None",
            "persona": derive_persona(brand_cols_checked, income_code, q9_checked),
            "k1_purchase_intent": r[46],
            "q1_incremental": {1: "In addition to", 2: "Instead of"}.get(r[47]),
            "k2_relevance": r[48],
            "k3_uniqueness": r[49],
            "k4_liking": r[50],
            "k5_brand_fit": r[51] if r[51] != 99 else None,  # 99 = "Not familiar with this brand"
            "k6_value": r[52],
            "q5_clarity": r[63],
        })

    con = duckdb.connect(str(out_path))
    con.execute("DROP TABLE IF EXISTS responses")
    con.execute("""
        CREATE TABLE responses (
            record INTEGER, cell TEXT, age INTEGER, gen_z BOOLEAN, gender TEXT,
            income TEXT, brands_purchased TEXT, persona TEXT, k1_purchase_intent INTEGER,
            q1_incremental TEXT, k2_relevance INTEGER, k3_uniqueness INTEGER,
            k4_liking INTEGER, k5_brand_fit INTEGER, k6_value INTEGER, q5_clarity INTEGER
        )
    """)
    con.executemany(
        """INSERT INTO responses VALUES
        ($record,$cell,$age,$gen_z,$gender,$income,$brands_purchased,$persona,
         $k1_purchase_intent,$q1_incremental,$k2_relevance,$k3_uniqueness,
         $k4_liking,$k5_brand_fit,$k6_value,$q5_clarity)""",
        records,
    )

    con.execute("DROP TABLE IF EXISTS concepts")
    con.execute("CREATE TABLE concepts (cell TEXT, name TEXT, claim TEXT, oils TEXT)")
    con.executemany("INSERT INTO concepts VALUES ($cell,$name,$claim,$oils)", CONCEPTS)

    n = con.execute("SELECT count(*) FROM responses").fetchone()[0]
    n_genz = con.execute("SELECT count(*) FROM responses WHERE gen_z").fetchone()[0]
    print(f"Loaded {n} qualified responses ({n_genz} Gen Z) into {out_path}")
    con.close()


if __name__ == "__main__":
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("../../../Project NXT24 Concept XXX1")
    out = Path(__file__).parent / "data" / "benchmark.duckdb"
    out.parent.mkdir(exist_ok=True)
    main(src, out)

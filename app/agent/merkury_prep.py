"""One-off script: loads the real Merkury-style audience panel (dataset_NXT24.csv,
50,000 people, 154 real demographic/purchase-propensity columns) into benchmark.duckdb,
filtered to Gen Z (age 18-29).

This is a SEPARATE, unlinked population from the butter-study respondents (no shared ID) -
it does not and cannot replace the butter survey's real K1-K6 outcome scores, which remain
the only validation benchmark. It exists purely to ground the Simulator in a much larger,
genuinely third-party "permitted Merkury-grounded audience data" source, as the original
challenge brief asked for - rather than relying only on butter-survey self-reported brand
checkboxes as a grounding proxy.

Run once with: uv run python merkury_prep.py <path-to-dataset_NXT24.csv>
"""
import csv
import sys
from pathlib import Path

import duckdb

# Persona-matching rules here are INDEPENDENT of data_prep.py's butter-survey persona rules -
# same persona names, same spirit, but computed from different real signals because this is a
# different, unlinked population. Priority order (first match wins), documented, not a fact:
#   1. Health-Conscious  - real propensity to buy organic groceries
#   2. Premium Shopper   - high wealth rank, or real propensity to buy upscale/luxury apparel
#   3. Trend Seeker      - buys across many product categories (top ~10%, >=8 of 53 categories)
#   4. Budget-Conscious  - real propensity to buy discount stores, or a bargain-seeker buyer
#   5. Mainstream Buyer  - fallback
WEALTH_PREMIUM_THRESHOLD = 13
BUYER_DIVERSITY_TREND_THRESHOLD = 8


def derive_merkury_persona(row: dict, purchased_cols: list[str]) -> str:
    def flag(col):
        return row.get(col, "0") == "1"

    if flag("PROPENSITY_TO_BUY_GROCERY_ORGANIC"):
        return "Health-Conscious"
    wealth = row.get("WEALTH_RANKING_INDEX", "")
    wealth_n = int(wealth) if wealth.isdigit() else -1
    if wealth_n >= WEALTH_PREMIUM_THRESHOLD or flag("PROPENSITY_TO_BUY_UPSCALE_APPAREL") or flag("PROPENSITY_TO_BUY_APPAREL_FROM_LUX_DEPT_STORE"):
        return "Premium Shopper"
    diversity = sum(1 for c in purchased_cols if row.get(c, "0").isdigit() and int(row[c]) > 0)
    if diversity >= BUYER_DIVERSITY_TREND_THRESHOLD:
        return "Trend Seeker"
    bargain = row.get("PURCHASED_BARGAIN_SEEKERS", "0")
    bargain_n = int(bargain) if bargain.isdigit() else 0
    if flag("PROPENSITY_TO_BUY_DISCOUNT_STORES") or bargain_n > 0:
        return "Budget-Conscious"
    return "Mainstream Buyer"


def main(csv_path: Path, out_path: Path):
    with open(csv_path, newline="") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames
        purchased_cols = [h for h in header if h.startswith("PURCHASED_") and "PUBLISH" not in h]

        records = []
        for row in reader:
            age = row.get("AGE", "")
            if not (age.isdigit() and 18 <= int(age) <= 29):
                continue
            wealth = row.get("WEALTH_RANKING_INDEX", "")
            records.append({
                "age": int(age),
                "gender": row.get("GENDER", ""),
                "wealth_ranking_index": int(wealth) if wealth.isdigit() else None,
                "net_worth_thousands": row.get("AVERAGE_NET_WORTH", ""),
                "home_ownership": row.get("HOME_OWNERSHIP_STATUS", ""),
                "organic_grocery": row.get("PROPENSITY_TO_BUY_GROCERY_ORGANIC", "0") == "1",
                "discount_stores": row.get("PROPENSITY_TO_BUY_DISCOUNT_STORES", "0") == "1",
                "upscale_apparel": row.get("PROPENSITY_TO_BUY_UPSCALE_APPAREL", "0") == "1",
                "lux_dept_store": row.get("PROPENSITY_TO_BUY_APPAREL_FROM_LUX_DEPT_STORE", "0") == "1",
                "buyer_diversity": sum(1 for c in purchased_cols if row.get(c, "0").isdigit() and int(row[c]) > 0),
                "merkury_persona": derive_merkury_persona(row, purchased_cols),
            })

    con = duckdb.connect(str(out_path))
    con.execute("DROP TABLE IF EXISTS merkury_panel")
    con.execute("""
        CREATE TABLE merkury_panel (
            age INTEGER, gender TEXT, wealth_ranking_index INTEGER, net_worth_thousands TEXT,
            home_ownership TEXT, organic_grocery BOOLEAN, discount_stores BOOLEAN,
            upscale_apparel BOOLEAN, lux_dept_store BOOLEAN, buyer_diversity INTEGER,
            merkury_persona TEXT
        )
    """)
    con.executemany(
        """INSERT INTO merkury_panel VALUES
        ($age,$gender,$wealth_ranking_index,$net_worth_thousands,$home_ownership,
         $organic_grocery,$discount_stores,$upscale_apparel,$lux_dept_store,
         $buyer_diversity,$merkury_persona)""",
        records,
    )
    n = con.execute("SELECT count(*) FROM merkury_panel").fetchone()[0]
    print(f"Loaded {n} real Gen Z (18-29) Merkury panel respondents into {out_path}")
    print(con.execute("SELECT merkury_persona, count(*) FROM merkury_panel GROUP BY merkury_persona ORDER BY 2 DESC").fetchall())
    con.close()


if __name__ == "__main__":
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("../../../dataset_NXT24.csv")
    out = Path(__file__).parent / "data" / "benchmark.duckdb"
    main(src, out)

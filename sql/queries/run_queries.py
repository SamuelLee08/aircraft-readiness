"""Run every query in this folder and save the answers to docs/query-results.txt.

Usage: python sql/queries/run_queries.py
"""
import sqlite3
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent


def main():
    database = ROOT / "data" / "readiness.db"
    if not database.exists():  # connect() would quietly create an empty one
        raise SystemExit(f"Missing {database}. Run python src/run_pipeline.py first.")
    conn = sqlite3.connect(database)
    parts = ["All data is synthetic. Period: calendar year 2025 (UTC)."]
    for path in sorted(HERE.glob("*.sql")):
        query = path.read_text(encoding="utf-8")
        question = query.splitlines()[0].removeprefix("-- ")
        answer = pd.read_sql(query, conn).to_string(index=False)
        parts.append(f"{question}\n({path.name})\n\n{answer}")
    conn.close()
    text = "\n\n\n".join(parts) + "\n"
    (ROOT / "docs" / "query-results.txt").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()

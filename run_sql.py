"""Run every analysis query against the PostgreSQL warehouse and print readable tables.

Run:  python run_sql.py
      python run_sql.py path/to/other.sql
"""
import os
import sys
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent


def split_statements(sql_text: str) -> list[tuple[str, str]]:
    """Return (comment, statement) pairs for this project's semicolon-terminated SQL files."""
    pairs, comments, statement = [], [], []
    for line in sql_text.splitlines():
        stripped = line.strip()
        if not statement and stripped.startswith("--"):
            comments.append(stripped.lstrip("- ").rstrip())
            continue
        if not statement and not stripped:
            if comments:
                comments.append("")
            continue
        statement.append(line)
        if stripped.endswith(";"):
            comment = "\n".join(comments).strip().split("\n\n")[-1]
            pairs.append((comment, "\n".join(statement)))
            comments, statement = [], []
    return pairs


def main() -> None:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    url = os.getenv("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is missing. Add it to .env before running analysis queries.")
    try:
        import psycopg
    except ImportError:
        sys.exit("psycopg[binary] is missing. Run `pip install -r requirements.txt`.")

    sql_file = Path(sys.argv[1]) if len(sys.argv) > 1 else PROJECT_ROOT / "sql" / "analysis_queries.sql"
    with psycopg.connect(url) as conn:
        with conn.cursor() as cursor:
            for comment, statement in split_statements(sql_file.read_text(encoding="utf-8")):
                cursor.execute(statement)
                columns = [column.name for column in cursor.description]
                frame = pd.DataFrame(cursor.fetchall(), columns=columns)
                print("=" * 100)
                print(comment)
                print("-" * 100)
                print(frame.to_string(index=False))
                print()


if __name__ == "__main__":
    main()

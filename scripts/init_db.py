#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from pokechamp_db.db import connect, initialize_database, seed_defaults  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize SQLite database for Pokémon Champions starter.")
    parser.add_argument("--db", default="data/pokemon_champions.db", help="SQLite DB path")
    parser.add_argument("--schema", default="schema.sql", help="Schema SQL path")
    parser.add_argument("--reset", action="store_true", help="Delete existing DB before initializing")
    args = parser.parse_args()

    db_path = PROJECT_ROOT / args.db
    schema_path = PROJECT_ROOT / args.schema

    if args.reset and db_path.exists():
        db_path.unlink()

    conn = connect(db_path)
    initialize_database(conn, schema_path)
    seed_defaults(conn)

    counts = {
        "sources": conn.execute("SELECT COUNT(*) AS c FROM sources").fetchone()["c"],
        "types": conn.execute("SELECT COUNT(*) AS c FROM types").fetchone()["c"],
        "type_relations": conn.execute("SELECT COUNT(*) AS c FROM type_relations").fetchone()["c"],
        "formats": conn.execute("SELECT COUNT(*) AS c FROM formats").fetchone()["c"],
    }
    conn.close()

    print("Initialized database:", db_path)
    for key, value in counts.items():
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

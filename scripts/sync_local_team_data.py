#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = PROJECT_ROOT.parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from pokechamp_db.db import connect, initialize_database, seed_defaults  # noqa: E402
from pokechamp_db.team_store import sync_local_team_data  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync local team notes and battle reviews into the SQLite DB.")
    parser.add_argument("--db", default="data/pokemon_champions.db", help="SQLite DB path relative to pokemon_champions_local_app")
    parser.add_argument("--schema", default="schema.sql", help="Schema SQL path relative to pokemon_champions_local_app")
    parser.add_argument(
        "--workspace-root",
        default=str(WORKSPACE_ROOT),
        help="Workspace root that contains ポケモンの構成* directories",
    )
    args = parser.parse_args()

    db_path = PROJECT_ROOT / args.db
    schema_path = PROJECT_ROOT / args.schema
    workspace_root = Path(args.workspace_root).resolve()

    conn = connect(db_path)
    initialize_database(conn, schema_path)
    seed_defaults(conn)
    counts = sync_local_team_data(conn, workspace_root)
    conn.close()

    print("Synced local team data into:", db_path)
    for key, value in counts.items():
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

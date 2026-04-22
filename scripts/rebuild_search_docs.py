#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from pokechamp_db.db import connect, rebuild_pokemon_search_document  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Rebuild FTS source documents for pokemon forms.")
    parser.add_argument("--db", default="data/pokemon_champions.db")
    args = parser.parse_args()

    conn = connect(PROJECT_ROOT / args.db)
    try:
        rows = conn.execute("SELECT id FROM pokemon_forms ORDER BY id").fetchall()
        for row in rows:
            rebuild_pokemon_search_document(conn, int(row["id"]))
        conn.commit()
        print(f"Rebuilt search documents for {len(rows)} pokemon forms")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())

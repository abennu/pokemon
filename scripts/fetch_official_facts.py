#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from pokechamp_db.db import connect, save_raw_document  # noqa: E402
from pokechamp_db.http import CachedHttpClient  # noqa: E402
from pokechamp_db.parsers.official_champions import parse_gameplay_facts, parse_home_facts  # noqa: E402


GAMEPLAY_URL = "https://champions.pokemon.com/en-us/gameplay/"
HOME_MOVE_URL = "https://home.pokemon.com/en-us/move/"


def upsert_official_facts(conn, facts):
    for fact in facts:
        conn.execute(
            '''
            INSERT INTO official_facts (fact_key, title, fact_text, source_url)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(fact_key) DO UPDATE SET
              title = excluded.title,
              fact_text = excluded.fact_text,
              source_url = excluded.source_url,
              verified_at = CURRENT_TIMESTAMP
            ''',
            (fact["fact_key"], fact["title"], fact["fact_text"], fact["source_url"]),
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch official Pokémon Champions and HOME facts.")
    parser.add_argument("--db", default="data/pokemon_champions.db")
    parser.add_argument("--cache-dir", default=".cache/official")
    parser.add_argument("--ttl-minutes", type=int, default=1440)
    args = parser.parse_args()

    conn = connect(PROJECT_ROOT / args.db)
    client = CachedHttpClient(cache_dir=PROJECT_ROOT / args.cache_dir)

    gameplay = client.get(GAMEPLAY_URL, ttl_minutes=args.ttl_minutes)
    save_raw_document(
        conn,
        source_code="official-champions",
        source_key="gameplay",
        url=GAMEPLAY_URL,
        body=gameplay.body,
        content_type=gameplay.headers.get("content-type"),
        parser_version="official_champions.py:v1",
    )
    upsert_official_facts(conn, parse_gameplay_facts(gameplay.body, GAMEPLAY_URL))

    home = client.get(HOME_MOVE_URL, ttl_minutes=args.ttl_minutes)
    save_raw_document(
        conn,
        source_code="official-home",
        source_key="move-home",
        url=HOME_MOVE_URL,
        body=home.body,
        content_type=home.headers.get("content-type"),
        parser_version="official_champions.py:v1",
    )
    upsert_official_facts(conn, parse_home_facts(home.body, HOME_MOVE_URL))

    conn.commit()
    count = conn.execute("SELECT COUNT(*) AS c FROM official_facts").fetchone()["c"]
    conn.close()
    print(f"Saved official facts: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

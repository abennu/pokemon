#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from pokechamp_db.db import connect, save_raw_document  # noqa: E402
from pokechamp_db.guide_store import replace_guide_builds, upsert_guide_article  # noqa: E402
from pokechamp_db.http import CachedHttpClient  # noqa: E402
from pokechamp_db.parsers.game8_build import parse_game8_article  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch Game8 guide articles.")
    parser.add_argument("--db", default="data/pokemon_champions.db")
    parser.add_argument("--cache-dir", default=".cache/game8")
    parser.add_argument("--ttl-minutes", type=int, default=1440)
    parser.add_argument("--url", action="append", required=True, help="Article URL, may be repeated")
    args = parser.parse_args()

    conn = connect(PROJECT_ROOT / args.db)
    client = CachedHttpClient(cache_dir=PROJECT_ROOT / args.cache_dir)

    inserted_articles = 0
    for url in args.url:
        response = client.get(url, ttl_minutes=args.ttl_minutes)
        save_raw_document(
            conn,
            source_code="game8",
            source_key=f"article:{url.rsplit('/', 1)[-1]}",
            url=url,
            body=response.body,
            content_type=response.headers.get("content-type"),
            parser_version="game8_build.py:v1",
        )
        article = parse_game8_article(response.body, url)
        article_id, pokemon_form_id = upsert_guide_article(conn, "game8", article)
        replace_guide_builds(
            conn,
            article_id=article_id,
            pokemon_form_id=pokemon_form_id,
            pokemon_name_raw=str(article["pokemon_name_raw"]),
            builds=list(article.get("builds", [])),
        )

        conn.commit()
        inserted_articles += 1

    conn.close()
    print(f"Saved Game8 guide articles: {inserted_articles}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

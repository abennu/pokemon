#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import quote

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from pokechamp_db.db import connect, find_pokemon_form_id, get_source_id, save_raw_document  # noqa: E402
from pokechamp_db.http import CachedHttpClient  # noqa: E402
from pokechamp_db.parsers.pikalytics_ai import parse_index, parse_pokemon_page  # noqa: E402

BASE_URL = "https://www.pikalytics.com"
FORMAT_URL_TEMPLATE = BASE_URL + "/ai/pokedex/{format_code}"
POKEMON_URL_TEMPLATE = BASE_URL + "/ai/pokedex/{format_code}/{pokemon_slug}"


def first_nonempty(record: dict[str, str], *keys: str) -> str | None:
    for key in keys:
        value = record.get(key)
        if value:
            return value.strip()
    return None


def parse_usage_value(record: dict[str, str]) -> float | None:
    raw = first_nonempty(record, "usage_pct", "usage", "percent", "percentage")
    if not raw:
        return None
    match = re.search(r"(\d+(?:\.\d+)?)", raw)
    return float(match.group(1)) if match else None


def ensure_move(conn, move_name: str) -> int:
    slug = move_name.strip().lower().replace(" ", "-")
    conn.execute(
        '''
        INSERT INTO moves (slug, name_ja, name_en, move_type, category)
        VALUES (?, ?, ?, 'normal', 'unknown')
        ON CONFLICT(slug) DO NOTHING
        ''',
        (slug, move_name, move_name),
    )
    return int(conn.execute("SELECT id FROM moves WHERE slug = ?", (slug,)).fetchone()["id"])


def ensure_item(conn, item_name: str) -> int:
    slug = item_name.strip().lower().replace(" ", "-")
    conn.execute(
        '''
        INSERT INTO items (slug, name_ja, name_en)
        VALUES (?, ?, ?)
        ON CONFLICT(slug) DO NOTHING
        ''',
        (slug, item_name, item_name),
    )
    return int(conn.execute("SELECT id FROM items WHERE slug = ?", (slug,)).fetchone()["id"])


def ensure_ability(conn, ability_name: str) -> int:
    slug = ability_name.strip().lower().replace(" ", "-")
    conn.execute(
        '''
        INSERT INTO abilities (slug, name_ja, name_en)
        VALUES (?, ?, ?)
        ON CONFLICT(slug) DO NOTHING
        ''',
        (slug, ability_name, ability_name),
    )
    return int(conn.execute("SELECT id FROM abilities WHERE slug = ?", (slug,)).fetchone()["id"])


def create_snapshot(conn, format_code: str, data_label: str | None, source_url: str) -> int:
    source_id = get_source_id(conn, "pikalytics")
    conn.execute(
        '''
        INSERT INTO meta_snapshots (source_id, source_format_code, data_label, source_url)
        VALUES (?, ?, ?, ?)
        ''',
        (source_id, format_code, data_label, source_url),
    )
    return int(conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch Pikalytics AI markdown and store meta snapshots.")
    parser.add_argument("--db", default="data/pokemon_champions.db")
    parser.add_argument("--cache-dir", default=".cache/pikalytics")
    parser.add_argument("--ttl-minutes", type=int, default=180)
    parser.add_argument("--format", default="championspreview")
    parser.add_argument("--max-pokemon", type=int, default=10)
    parser.add_argument("--index-file", help="Use local markdown file instead of fetching /ai/pokedex/[format]")
    parser.add_argument("--pokemon", nargs="*", help="Explicit pokemon slugs to fetch")
    args = parser.parse_args()

    conn = connect(PROJECT_ROOT / args.db)
    client = CachedHttpClient(cache_dir=PROJECT_ROOT / args.cache_dir)

    if args.index_file:
        index_markdown = (PROJECT_ROOT / args.index_file).read_text(encoding="utf-8")
        format_url = FORMAT_URL_TEMPLATE.format(format_code=args.format)
    else:
        format_url = FORMAT_URL_TEMPLATE.format(format_code=args.format)
        index_response = client.get(format_url, ttl_minutes=args.ttl_minutes)
        index_markdown = index_response.body
        save_raw_document(
            conn,
            source_code="pikalytics",
            source_key=f"format-index:{args.format}",
            url=format_url,
            body=index_markdown,
            content_type=index_response.headers.get("content-type"),
            parser_version="pikalytics_ai.py:v1",
        )

    parsed_index = parse_index(index_markdown, BASE_URL)
    entries = parsed_index.get("pokemon_entries", [])

    if args.pokemon:
        entries = [
            {
                "display_name": pokemon_slug.replace("-", " "),
                "pokemon_slug": pokemon_slug,
                "url": POKEMON_URL_TEMPLATE.format(format_code=args.format, pokemon_slug=quote(pokemon_slug)),
            }
            for pokemon_slug in args.pokemon
        ]

    entries = entries[: args.max_pokemon]
    snapshot_id = create_snapshot(conn, args.format, parsed_index.get("data_date"), format_url)

    for entry in entries:
        pokemon_url = entry["url"]
        pokemon_response = client.get(pokemon_url, ttl_minutes=args.ttl_minutes)
        save_raw_document(
            conn,
            source_code="pikalytics",
            source_key=f"pokemon:{args.format}:{entry['pokemon_slug']}",
            url=pokemon_url,
            body=pokemon_response.body,
            content_type=pokemon_response.headers.get("content-type"),
            parser_version="pikalytics_ai.py:v1",
        )

        parsed = parse_pokemon_page(pokemon_response.body)
        pokemon_name = parsed.get("pokemon_name") or entry["display_name"]
        pokemon_form_id = find_pokemon_form_id(conn, str(pokemon_name))
        if pokemon_form_id is None:
            print(f"[warn] unmatched pokemon: {pokemon_name}")
            continue

        if parsed.get("usage_pct") is not None:
            conn.execute(
                '''
                INSERT OR REPLACE INTO pokemon_usage (snapshot_id, pokemon_form_id, usage_pct, rank)
                VALUES (?, ?, ?, ?)
                ''',
                (snapshot_id, pokemon_form_id, parsed["usage_pct"], parsed.get("rank")),
            )

        for rank, record in enumerate(parsed.get("moves", []), start=1):
            label = first_nonempty(record, "move", "name", "label")
            usage_pct = parse_usage_value(record)
            if not label or usage_pct is None:
                continue
            move_id = ensure_move(conn, label)
            conn.execute(
                '''
                INSERT OR REPLACE INTO pokemon_move_usage (snapshot_id, pokemon_form_id, move_id, usage_pct, rank)
                VALUES (?, ?, ?, ?, ?)
                ''',
                (snapshot_id, pokemon_form_id, move_id, usage_pct, rank),
            )

        for rank, record in enumerate(parsed.get("items", []), start=1):
            label = first_nonempty(record, "item", "name", "label")
            usage_pct = parse_usage_value(record)
            if not label or usage_pct is None:
                continue
            item_id = ensure_item(conn, label)
            conn.execute(
                '''
                INSERT OR REPLACE INTO pokemon_item_usage (snapshot_id, pokemon_form_id, item_id, usage_pct, rank)
                VALUES (?, ?, ?, ?, ?)
                ''',
                (snapshot_id, pokemon_form_id, item_id, usage_pct, rank),
            )

        for rank, record in enumerate(parsed.get("abilities", []), start=1):
            label = first_nonempty(record, "ability", "name", "label")
            usage_pct = parse_usage_value(record)
            if not label or usage_pct is None:
                continue
            ability_id = ensure_ability(conn, label)
            conn.execute(
                '''
                INSERT OR REPLACE INTO pokemon_ability_usage (snapshot_id, pokemon_form_id, ability_id, usage_pct, rank)
                VALUES (?, ?, ?, ?, ?)
                ''',
                (snapshot_id, pokemon_form_id, ability_id, usage_pct, rank),
            )

        for rank, record in enumerate(parsed.get("spreads", []), start=1):
            ev_spread_text = first_nonempty(record, "spread", "ev spread", "ev_spread", "label", "name")
            usage_pct = parse_usage_value(record)
            nature_text = first_nonempty(record, "nature")
            if not ev_spread_text:
                continue
            conn.execute(
                '''
                INSERT INTO pokemon_spread_usage (snapshot_id, pokemon_form_id, nature_text, ev_spread_text, usage_pct, rank)
                VALUES (?, ?, ?, ?, ?, ?)
                ''',
                (snapshot_id, pokemon_form_id, nature_text, ev_spread_text, usage_pct, rank),
            )

        for rank, record in enumerate(parsed.get("teammates", []), start=1):
            label = first_nonempty(record, "pokemon", "name", "label")
            usage_pct = parse_usage_value(record)
            if not label:
                continue
            teammate_id = find_pokemon_form_id(conn, label)
            if teammate_id is None:
                continue
            conn.execute(
                '''
                INSERT OR REPLACE INTO pokemon_teammates (snapshot_id, pokemon_form_id, teammate_pokemon_form_id, usage_pct, rank)
                VALUES (?, ?, ?, ?, ?)
                ''',
                (snapshot_id, pokemon_form_id, teammate_id, usage_pct, rank),
            )

        for rank, record in enumerate(parsed.get("counters", []), start=1):
            label = first_nonempty(record, "pokemon", "name", "label")
            score = parse_usage_value(record)
            if not label:
                continue
            counter_id = find_pokemon_form_id(conn, label)
            if counter_id is None:
                continue
            conn.execute(
                '''
                INSERT OR REPLACE INTO pokemon_counters (snapshot_id, pokemon_form_id, counter_pokemon_form_id, score, rank, notes)
                VALUES (?, ?, ?, ?, ?, NULL)
                ''',
                (snapshot_id, pokemon_form_id, counter_id, score, rank),
            )

        conn.commit()

    conn.close()
    print(f"Saved Pikalytics snapshot for format={args.format}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

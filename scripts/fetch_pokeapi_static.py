#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from pokechamp_db.db import (  # noqa: E402
    compute_and_store_weaknesses,
    connect,
    rebuild_pokemon_search_document,
    upsert_alias,
)
from pokechamp_db.http import CachedHttpClient  # noqa: E402
from pokechamp_db.slug import build_form_aliases, guess_species_and_form, normalize_text  # noqa: E402


POKEAPI_BASE = "https://pokeapi.co/api/v2"


def choose_localized_name(names: list[dict], fallbacks: list[str], default: str) -> str:
    for language_name in fallbacks:
        for row in names:
            if row.get("language", {}).get("name") == language_name:
                return row.get("name") or default
    return default


def choose_localized_flavor_text(entries: list[dict], fallbacks: list[str], default: str = "") -> str:
    for language_name in fallbacks:
        for row in reversed(entries):
            if row.get("language", {}).get("name") == language_name:
                return " ".join((row.get("flavor_text") or "").split()) or default
    return default


def choose_localized_effect_text(entries: list[dict], fallbacks: list[str], default: str = "") -> str:
    for language_name in fallbacks:
        for row in entries:
            if row.get("language", {}).get("name") == language_name:
                text = " ".join((row.get("short_effect") or row.get("effect") or "").split())
                if text:
                    return text
    return default


def extract_base_stats(detail: dict) -> dict[str, int | None]:
    stat_map = {row["stat"]["name"]: row["base_stat"] for row in detail.get("stats", [])}
    return {
        "hp": stat_map.get("hp"),
        "attack": stat_map.get("attack"),
        "defense": stat_map.get("defense"),
        "special-attack": stat_map.get("special-attack"),
        "special-defense": stat_map.get("special-defense"),
        "speed": stat_map.get("speed"),
    }


def upsert_ability(conn, ability_json: dict) -> int:
    slug = ability_json["name"]
    name_en = choose_localized_name(ability_json.get("names", []), ["en"], slug.title())
    name_ja = choose_localized_name(ability_json.get("names", []), ["ja-Hrkt", "ja"], name_en)
    effect_entries = ability_json.get("effect_entries", [])
    flavor_text_entries = ability_json.get("flavor_text_entries", [])
    short_effect = choose_localized_flavor_text(flavor_text_entries, ["ja", "ja-Hrkt"])
    full_effect = ""
    for entry in effect_entries:
        if entry.get("language", {}).get("name") == "en":
            full_effect = entry.get("effect") or ""
            if not short_effect:
                short_effect = entry.get("short_effect") or ""
            break

    conn.execute(
        '''
        INSERT INTO abilities (
          slug, name_ja, name_en, short_effect, full_effect, pokeapi_id, source_url
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
          name_ja = excluded.name_ja,
          name_en = excluded.name_en,
          short_effect = excluded.short_effect,
          full_effect = excluded.full_effect,
          pokeapi_id = excluded.pokeapi_id,
          source_url = excluded.source_url
        ''',
        (
            slug,
            name_ja,
            name_en,
            short_effect,
            full_effect,
            ability_json.get("id"),
            f'{POKEAPI_BASE}/ability/{ability_json.get("id")}/',
        ),
    )
    row = conn.execute("SELECT id FROM abilities WHERE slug = ?", (slug,)).fetchone()
    return int(row["id"])


def upsert_move(conn, move_json: dict) -> int:
    slug = move_json["name"]
    name_en = choose_localized_name(move_json.get("names", []), ["en"], slug.replace("-", " ").title())
    name_ja = choose_localized_name(move_json.get("names", []), ["ja-Hrkt", "ja"], name_en)
    effect_entries = move_json.get("effect_entries", [])
    flavor_text_entries = move_json.get("flavor_text_entries", [])
    short_effect = choose_localized_flavor_text(flavor_text_entries, ["ja", "ja-Hrkt"])
    if not short_effect:
        short_effect = choose_localized_effect_text(effect_entries, ["ja", "ja-Hrkt"])
    full_effect = ""
    for entry in effect_entries:
        if entry.get("language", {}).get("name") == "en":
            if not short_effect:
                short_effect = entry.get("short_effect") or ""
            full_effect = entry.get("effect") or ""
            break

    category = move_json.get("damage_class", {}).get("name") or "unknown"
    conn.execute(
        '''
        INSERT INTO moves (
          slug, name_ja, name_en, move_type, category, power, accuracy, pp, priority,
          target, short_effect, full_effect, pokeapi_id, source_url
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
          name_ja = excluded.name_ja,
          name_en = excluded.name_en,
          move_type = excluded.move_type,
          category = excluded.category,
          power = excluded.power,
          accuracy = excluded.accuracy,
          pp = excluded.pp,
          priority = excluded.priority,
          target = excluded.target,
          short_effect = excluded.short_effect,
          full_effect = excluded.full_effect,
          pokeapi_id = excluded.pokeapi_id,
          source_url = excluded.source_url
        ''',
        (
            slug,
            name_ja,
            name_en,
            move_json.get("type", {}).get("name") or "normal",
            category,
            move_json.get("power"),
            move_json.get("accuracy"),
            move_json.get("pp"),
            move_json.get("priority", 0),
            move_json.get("target", {}).get("name"),
            short_effect,
            full_effect,
            move_json.get("id"),
            f'{POKEAPI_BASE}/move/{move_json.get("id")}/',
        ),
    )
    row = conn.execute("SELECT id FROM moves WHERE slug = ?", (slug,)).fetchone()
    return int(row["id"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch basic Pokémon static data from PokéAPI.")
    parser.add_argument("--db", default="data/pokemon_champions.db")
    parser.add_argument("--cache-dir", default=".cache/pokeapi")
    parser.add_argument("--ttl-minutes", type=int, default=10080)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--sleep-seconds", type=float, default=0.15)
    parser.add_argument("--fetch-ability-details", dest="fetch_ability_details", action="store_true")
    parser.add_argument("--skip-ability-details", dest="fetch_ability_details", action="store_false")
    parser.add_argument("--fetch-move-details", action="store_true")
    parser.add_argument("--refresh-move-details-only", action="store_true")
    parser.set_defaults(fetch_ability_details=True)
    args = parser.parse_args()

    conn = connect(PROJECT_ROOT / args.db)
    client = CachedHttpClient(cache_dir=PROJECT_ROOT / args.cache_dir)

    if args.refresh_move_details_only:
        rows = conn.execute(
            """
            SELECT slug, source_url
            FROM moves
            WHERE source_url LIKE 'https://pokeapi.co/api/v2/move/%'
              AND (
                COALESCE(short_effect, '') = ''
                OR COALESCE(category, 'unknown') = 'unknown'
              )
            ORDER BY id ASC
            """
        ).fetchall()
        updated = 0
        for row in rows:
            slug = row["slug"]
            if not slug:
                continue
            move_url = row["source_url"] or f"{POKEAPI_BASE}/move/{slug}/"
            move_json = client.get_json(move_url, ttl_minutes=args.ttl_minutes)
            upsert_move(conn, move_json)
            conn.commit()
            updated += 1
            time.sleep(args.sleep_seconds)
        conn.close()
        print(f"Updated move rows: {updated}")
        return 0

    list_url = f"{POKEAPI_BASE}/pokemon?limit={args.limit}&offset={args.offset}"
    listing = client.get_json(list_url, ttl_minutes=args.ttl_minutes)
    results = listing.get("results", [])

    imported = 0
    for entry in results:
        detail = client.get_json(entry["url"], ttl_minutes=args.ttl_minutes)
        species = client.get_json(detail["species"]["url"], ttl_minutes=args.ttl_minutes)

        slug = detail["name"]
        species_slug, form_slug = guess_species_and_form(slug)

        name_en = choose_localized_name(species.get("names", []), ["en"], species_slug.replace("-", " ").title())
        name_ja = choose_localized_name(species.get("names", []), ["ja-Hrkt", "ja"], name_en)

        ordered_types = sorted(detail.get("types", []), key=lambda row: row["slot"])
        type1 = ordered_types[0]["type"]["name"]
        type2 = ordered_types[1]["type"]["name"] if len(ordered_types) > 1 else None
        stats = extract_base_stats(detail)
        is_mega = 1 if "mega" in form_slug or slug.startswith("mega-") or "-mega" in slug else 0

        conn.execute(
            '''
            INSERT INTO pokemon_forms (
              national_dex_no, species_slug, form_slug, name_ja, name_en,
              type1, type2, base_hp, base_atk, base_def, base_spa, base_spd, base_spe,
              is_mega, is_champions_available, pokeapi_id, source_url
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            ON CONFLICT(species_slug, form_slug) DO UPDATE SET
              national_dex_no = excluded.national_dex_no,
              name_ja = excluded.name_ja,
              name_en = excluded.name_en,
              type1 = excluded.type1,
              type2 = excluded.type2,
              base_hp = excluded.base_hp,
              base_atk = excluded.base_atk,
              base_def = excluded.base_def,
              base_spa = excluded.base_spa,
              base_spd = excluded.base_spd,
              base_spe = excluded.base_spe,
              is_mega = excluded.is_mega,
              pokeapi_id = excluded.pokeapi_id,
              source_url = excluded.source_url,
              updated_at = CURRENT_TIMESTAMP
            ''',
            (
                species.get("id"),
                species_slug,
                form_slug,
                name_ja,
                name_en,
                type1,
                type2,
                stats["hp"],
                stats["attack"],
                stats["defense"],
                stats["special-attack"],
                stats["special-defense"],
                stats["speed"],
                is_mega,
                detail.get("id"),
                entry["url"],
            ),
        )
        row = conn.execute(
            "SELECT id FROM pokemon_forms WHERE species_slug = ? AND form_slug = ?",
            (species_slug, form_slug),
        ).fetchone()
        pokemon_form_id = int(row["id"])

        upsert_alias(conn, pokemon_form_id, name_en, "pokeapi")
        upsert_alias(conn, pokemon_form_id, name_ja, "pokeapi")
        upsert_alias(conn, pokemon_form_id, slug, "pokeapi")
        for alias in build_form_aliases(name_ja, name_en, form_slug):
            upsert_alias(conn, pokemon_form_id, alias, "form")

        conn.execute("DELETE FROM pokemon_abilities WHERE pokemon_form_id = ?", (pokemon_form_id,))
        for ability_row in detail.get("abilities", []):
            ability_slug = ability_row["ability"]["name"]
            if args.fetch_ability_details:
                ability_json = client.get_json(ability_row["ability"]["url"], ttl_minutes=args.ttl_minutes)
                ability_id = upsert_ability(conn, ability_json)
            else:
                conn.execute(
                    '''
                    INSERT INTO abilities (slug, name_ja, name_en, source_url)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(slug) DO NOTHING
                    ''',
                    (ability_slug, ability_slug, ability_slug.replace("-", " ").title(), ability_row["ability"]["url"]),
                )
                ability_id = int(conn.execute("SELECT id FROM abilities WHERE slug = ?", (ability_slug,)).fetchone()["id"])

            slot_map = {1: "ability1", 2: "ability2"}
            slot = "hidden" if ability_row.get("is_hidden") else slot_map.get(ability_row["slot"], "special")
            conn.execute(
                '''
                INSERT OR REPLACE INTO pokemon_abilities (pokemon_form_id, ability_id, slot)
                VALUES (?, ?, ?)
                ''',
                (pokemon_form_id, ability_id, slot),
            )

        for move_row in detail.get("moves", []):
            move_slug = move_row["move"]["name"]
            if args.fetch_move_details:
                move_json = client.get_json(move_row["move"]["url"], ttl_minutes=args.ttl_minutes)
                move_id = upsert_move(conn, move_json)
            else:
                conn.execute(
                    '''
                    INSERT INTO moves (slug, name_ja, name_en, move_type, category, source_url)
                    VALUES (?, ?, ?, 'normal', 'unknown', ?)
                    ON CONFLICT(slug) DO NOTHING
                    ''',
                    (move_slug, move_slug, move_slug.replace("-", " ").title(), move_row["move"]["url"]),
                )
                move_id = int(conn.execute("SELECT id FROM moves WHERE slug = ?", (move_slug,)).fetchone()["id"])

            if move_row.get("version_group_details"):
                latest = move_row["version_group_details"][-1]
                learn_method = latest.get("move_learn_method", {}).get("name")
                version_group = latest.get("version_group", {}).get("name") or "unknown"
            else:
                learn_method = None
                version_group = "unknown"

            conn.execute(
                '''
                INSERT OR IGNORE INTO pokemon_move_pool (
                  pokemon_form_id, move_id, learn_method, source_game, source_version_group, champions_usable, notes
                )
                VALUES (?, ?, ?, ?, ?, NULL, ?)
                ''',
                (
                    pokemon_form_id,
                    move_id,
                    learn_method,
                    "pokeapi",
                    version_group,
                    "PokéAPI import candidate pool",
                ),
            )

        compute_and_store_weaknesses(conn, pokemon_form_id, type1, type2)
        rebuild_pokemon_search_document(conn, pokemon_form_id)
        conn.commit()
        imported += 1
        time.sleep(args.sleep_seconds)

    conn.close()
    print(f"Imported Pokémon rows: {imported}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

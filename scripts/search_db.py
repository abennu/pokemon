#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from pokechamp_db.db import connect, find_pokemon_form_id  # noqa: E402


def print_section(title: str) -> None:
    print()
    print(f"== {title} ==")


def main() -> int:
    parser = argparse.ArgumentParser(description="Simple CLI search for local Pokémon Champions DB.")
    parser.add_argument("query", help="Pokemon name or alias")
    parser.add_argument("--db", default="data/pokemon_champions.db")
    args = parser.parse_args()

    conn = connect(PROJECT_ROOT / args.db)
    pokemon_form_id = find_pokemon_form_id(conn, args.query)
    if pokemon_form_id is None:
        print("一致するポケモンが見つかりませんでした。")
        return 1

    pokemon = conn.execute(
        '''
        SELECT pf.*, t1.name_ja AS type1_ja, t2.name_ja AS type2_ja
        FROM pokemon_forms pf
        LEFT JOIN types t1 ON t1.slug = pf.type1
        LEFT JOIN types t2 ON t2.slug = pf.type2
        WHERE pf.id = ?
        ''',
        (pokemon_form_id,),
    ).fetchone()

    print(f'{pokemon["name_ja"]}')
    print(f'タイプ: {pokemon["type1_ja"]}' + (f' / {pokemon["type2_ja"]}' if pokemon["type2_ja"] else ""))
    print(
        "種族値:",
        f'HP {pokemon["base_hp"]} / こうげき {pokemon["base_atk"]} / ぼうぎょ {pokemon["base_def"]} / '
        f'とくこう {pokemon["base_spa"]} / とくぼう {pokemon["base_spd"]} / すばやさ {pokemon["base_spe"]}'
    )

    aliases = conn.execute(
        '''
        SELECT alias_text
        FROM pokemon_aliases
        WHERE pokemon_form_id = ?
        ORDER BY alias_text
        ''',
        (pokemon_form_id,),
    ).fetchall()
    if aliases:
        print("別名:", ", ".join(row["alias_text"] for row in aliases[:8]))

    print_section("弱点")
    weaknesses = conn.execute(
        '''
        SELECT t.name_ja AS attacking_type_ja, pwp.multiplier
        FROM pokemon_weakness_profile pwp
        JOIN types t ON t.slug = pwp.attacking_type
        WHERE pwp.pokemon_form_id = ?
          AND pwp.multiplier > 1
        ORDER BY pwp.multiplier DESC, pwp.attacking_type ASC
        ''',
        (pokemon_form_id,),
    ).fetchall()
    if weaknesses:
        for row in weaknesses:
            print(f'- {row["attacking_type_ja"]}: {row["multiplier"]}x')
    else:
        print("弱点データなし。")

    print_section("最新メタ技")
    latest_snapshot = conn.execute(
        '''
        SELECT id
        FROM meta_snapshots
        ORDER BY observed_at DESC
        LIMIT 1
        '''
    ).fetchone()
    if latest_snapshot:
        rows = conn.execute(
            '''
            SELECT COALESCE(m.name_ja, m.name_en) AS move_name, pmu.usage_pct, pmu.rank
            FROM pokemon_move_usage pmu
            JOIN moves m ON m.id = pmu.move_id
            WHERE pmu.snapshot_id = ?
              AND pmu.pokemon_form_id = ?
            ORDER BY pmu.rank ASC
            LIMIT 10
            ''',
            (latest_snapshot["id"], pokemon_form_id),
        ).fetchall()
        if rows:
            for row in rows:
                print(f'- #{row["rank"]}: {row["move_name"]} ({row["usage_pct"]}%)')
        else:
            print("メタ技データなし。")
    else:
        print("メタスナップショットなし。")

    print_section("育成論")
    guide_rows = conn.execute(
        '''
        SELECT ga.id,
               s.code AS source_code,
               ga.article_title,
               ga.source_url,
               ga.updated_at,
               COUNT(gb.id) AS build_count
        FROM guide_articles ga
        JOIN sources s ON s.id = ga.source_id
        LEFT JOIN guide_builds gb ON gb.guide_article_id = ga.id
        WHERE COALESCE(gb.pokemon_form_id, ga.pokemon_form_id) = ?
        GROUP BY ga.id, s.code, ga.article_title, ga.source_url, ga.updated_at
        ORDER BY CASE s.code
                   WHEN 'gamewith' THEN 1
                   WHEN 'game8' THEN 2
                   WHEN 'altema' THEN 3
                   ELSE 9
                 END ASC,
                 ga.updated_at DESC
        LIMIT 3
        ''',
        (pokemon_form_id,),
    ).fetchall()
    guides = []
    best_by_source = {}
    for row in guide_rows:
        source_code = row["source_code"]
        current = best_by_source.get(source_code)
        current_key = (
            int(current["build_count"]) if current else -1,
            int(current["id"]) if current else -1,
        )
        row_key = (int(row["build_count"]), int(row["id"]))
        if current is None or row_key > current_key:
            best_by_source[source_code] = row
    guides = [
        best_by_source[source_code]
        for source_code in sorted(
            best_by_source.keys(),
            key=lambda code: {"gamewith": 1, "game8": 2, "altema": 3}.get(code, 9),
        )
    ]
    if guides:
        for row in guides[:3]:
            label = {"gamewith": "GameWith", "game8": "Game8", "altema": "アルテマ"}.get(row["source_code"], row["source_code"])
            print(f'- {label}: {row["article_title"]} (型 {row["build_count"]}件)')
            print(f'  参照元: {row["source_url"]}')
            builds = conn.execute(
                '''
                SELECT id, build_name, held_item_text, nature_text, ev_spread_text, ability_text
                FROM guide_builds
                WHERE guide_article_id = ?
                  AND pokemon_form_id = ?
                ORDER BY display_order ASC, id ASC
                LIMIT 3
                ''',
                (row["id"], pokemon_form_id),
            ).fetchall()
            for build in builds:
                parts = [build["build_name"]]
                if build["held_item_text"]:
                    parts.append(f'持ち物={build["held_item_text"]}')
                if build["nature_text"]:
                    parts.append(f'性格={build["nature_text"]}')
                if build["ability_text"]:
                    parts.append(f'特性={build["ability_text"]}')
                if build["ev_spread_text"]:
                    parts.append(f'配分={build["ev_spread_text"]}')
                moves = conn.execute(
                    '''
                    SELECT COALESCE(m.name_ja, m.name_en, gbm.move_name_raw) AS move_name
                    FROM guide_build_moves gbm
                    LEFT JOIN moves m ON m.id = gbm.move_id
                    WHERE gbm.guide_build_id = ?
                    ORDER BY gbm.display_order ASC, gbm.id ASC
                    LIMIT 4
                    ''',
                    (build["id"],),
                ).fetchall()
                if moves:
                    parts.append("技=" + " / ".join(str(move["move_name"]) for move in moves))
                print("  - " + " | ".join(parts))
    else:
        print("育成論データなし。")

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

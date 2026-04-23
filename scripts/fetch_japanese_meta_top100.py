#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup, Tag

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from pokechamp_db.db import connect, find_pokemon_form_id, get_source_id, save_raw_document, seed_defaults  # noqa: E402
from pokechamp_db.http import CachedHttpClient  # noqa: E402

GAMEWITH_USAGE_URL = "https://gamewith.jp/pokemon-champions/555373"
GAMEWITH_TIER_URL = "https://gamewith.jp/pokemon-champions/555389"
ALTEMA_SINGLE_USAGE_URL = "https://altema.jp/pokemonchampions/top50"
ALTEMA_DOUBLE_USAGE_URL = "https://altema.jp/pokemonchampions/top30"

RANKING_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS ranking_snapshots (
  id INTEGER PRIMARY KEY,
  source_id INTEGER NOT NULL,
  ranking_code TEXT NOT NULL,
  ranking_label TEXT NOT NULL,
  battle_type TEXT,
  observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  source_last_updated_at TEXT,
  source_url TEXT,
  notes TEXT,
  FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_ranking_snapshots_code_time
  ON ranking_snapshots(ranking_code, observed_at DESC);

CREATE TABLE IF NOT EXISTS ranking_snapshot_entries (
  snapshot_id INTEGER NOT NULL,
  rank INTEGER NOT NULL,
  pokemon_form_id INTEGER,
  pokemon_name_raw TEXT NOT NULL,
  display_name TEXT,
  usage_pct REAL,
  tier_label TEXT,
  detail_json TEXT,
  PRIMARY KEY (snapshot_id, rank),
  FOREIGN KEY (snapshot_id) REFERENCES ranking_snapshots(id) ON DELETE CASCADE,
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_ranking_entries_pokemon
  ON ranking_snapshot_entries(pokemon_form_id, snapshot_id, rank);
"""

ALLOWED_CHANGE_TOKENS = {"NEW"}
TIER_ORDER = {"SS": 0, "S": 1, "A": 2, "B": 3}


def clean_text(value: Any) -> str:
    return " ".join(str(value or "").split())


def ensure_ranking_tables(conn) -> None:
    conn.executescript(RANKING_SCHEMA_SQL)
    conn.commit()


def extract_updated_at(soup: BeautifulSoup) -> str | None:
    text = clean_text(soup.get_text(" ", strip=True))
    match = re.search(
        r"最終更新[：:]\s*([0-9]{4}年[0-9]{1,2}月[0-9]{1,2}日(?:\([^)]+\))?\s*[0-9]{1,2}:[0-9]{2})",
        text,
    )
    if match:
        return match.group(1)
    return None


def create_ranking_snapshot(
    conn,
    *,
    source_code: str,
    ranking_code: str,
    ranking_label: str,
    battle_type: str | None,
    source_url: str | None,
    source_last_updated_at: str | None,
    notes: str | None = None,
) -> int:
    source_id = get_source_id(conn, source_code)
    conn.execute(
        """
        INSERT INTO ranking_snapshots (
          source_id, ranking_code, ranking_label, battle_type, source_last_updated_at, source_url, notes
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (source_id, ranking_code, ranking_label, battle_type, source_last_updated_at, source_url, notes),
    )
    return int(conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"])


def insert_ranking_entries(conn, snapshot_id: int, records: list[dict[str, Any]]) -> None:
    conn.executemany(
        """
        INSERT OR REPLACE INTO ranking_snapshot_entries (
          snapshot_id, rank, pokemon_form_id, pokemon_name_raw, display_name, usage_pct, tier_label, detail_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                snapshot_id,
                int(record["rank"]),
                record.get("pokemon_form_id"),
                str(record["pokemon_name_raw"]),
                record.get("display_name"),
                record.get("usage_pct"),
                record.get("tier_label"),
                json.dumps(record.get("detail_json"), ensure_ascii=False) if record.get("detail_json") is not None else None,
            )
            for record in records
        ],
    )


def save_page_document(
    conn,
    *,
    source_code: str,
    source_key: str,
    url: str,
    response,
    parser_version: str,
) -> None:
    save_raw_document(
        conn,
        source_code=source_code,
        source_key=source_key,
        url=url,
        body=response.body,
        content_type=response.headers.get("content-type"),
        parser_version=parser_version,
    )


def resolve_pokemon_form(conn, pokemon_name: str) -> int | None:
    variants = [
        pokemon_name,
        pokemon_name.replace("♂", "(オス)").replace("♀", "(メス)"),
        pokemon_name.replace("(オス)", "♂").replace("(メス)", "♀"),
        pokemon_name.replace("♂", "オス").replace("♀", "メス"),
    ]
    seen: set[str] = set()
    for variant in variants:
        candidate = clean_text(variant)
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        pokemon_form_id = find_pokemon_form_id(conn, candidate)
        if pokemon_form_id is not None:
            return pokemon_form_id
    return None


def load_form_row(conn, pokemon_form_id: int | None) -> dict[str, Any] | None:
    if pokemon_form_id is None:
        return None
    row = conn.execute(
        """
        SELECT id, name_ja, name_en, form_slug, is_mega
        FROM pokemon_forms
        WHERE id = ?
        """,
        (pokemon_form_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def slugify_simple(text: str) -> str:
    text = clean_text(text).lower()
    text = re.sub(r"[()（）]", " ", text)
    text = re.sub(r"[^0-9a-zぁ-んァ-ヶ一-龠ー]+", "-", text)
    return text.strip("-") or "unknown"


def ensure_move(conn, move_name: str) -> int:
    slug = slugify_simple(move_name)
    conn.execute(
        """
        INSERT INTO moves (slug, name_ja, name_en, move_type, category)
        VALUES (?, ?, ?, 'normal', 'unknown')
        ON CONFLICT(slug) DO UPDATE SET
          name_ja = COALESCE(moves.name_ja, excluded.name_ja),
          name_en = COALESCE(moves.name_en, excluded.name_en)
        """,
        (slug, move_name, move_name),
    )
    return int(conn.execute("SELECT id FROM moves WHERE slug = ?", (slug,)).fetchone()["id"])


def ensure_item(conn, item_name: str) -> int:
    slug = slugify_simple(item_name)
    conn.execute(
        """
        INSERT INTO items (slug, name_ja, name_en)
        VALUES (?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
          name_ja = COALESCE(items.name_ja, excluded.name_ja),
          name_en = COALESCE(items.name_en, excluded.name_en)
        """,
        (slug, item_name, item_name),
    )
    return int(conn.execute("SELECT id FROM items WHERE slug = ?", (slug,)).fetchone()["id"])


def ensure_ability(conn, ability_name: str) -> int:
    slug = slugify_simple(ability_name)
    conn.execute(
        """
        INSERT INTO abilities (slug, name_ja, name_en)
        VALUES (?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
          name_ja = COALESCE(abilities.name_ja, excluded.name_ja),
          name_en = COALESCE(abilities.name_en, excluded.name_en)
        """,
        (slug, ability_name, ability_name),
    )
    return int(conn.execute("SELECT id FROM abilities WHERE slug = ?", (slug,)).fetchone()["id"])


def create_meta_snapshot(
    conn,
    *,
    source_code: str,
    source_format_code: str,
    data_label: str,
    source_url: str,
    source_last_updated_at: str | None,
    notes: str | None,
) -> int:
    source_id = get_source_id(conn, source_code)
    conn.execute(
        """
        INSERT INTO meta_snapshots (
          source_id, source_format_code, data_label, source_last_updated_at, source_url, notes
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (source_id, source_format_code, data_label, source_last_updated_at, source_url, notes),
    )
    return int(conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"])


def parse_card_percent_entries(container: Tag) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for card in container.find_all("card"):
        name = clean_text(card.get_text(" ", strip=True))
        if not name:
            continue
        tail_parts: list[str] = []
        sibling = card.next_sibling
        while sibling is not None:
            if isinstance(sibling, Tag) and sibling.name == "card":
                break
            if isinstance(sibling, Tag):
                tail_parts.append(clean_text(sibling.get_text(" ", strip=True)))
            else:
                tail_parts.append(clean_text(str(sibling)))
            sibling = sibling.next_sibling
        tail_text = " ".join(part for part in tail_parts if part)
        match = re.search(r"([\d.]+)\s*%", tail_text)
        entries.append(
            {
                "name": name,
                "usage_pct": float(match.group(1)) if match else None,
            }
        )
    return entries


def parse_gamewith_usage_list(list_node: Tag) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for li in list_node.find_all("li", recursive=False):
        head = li.select_one("div._head")
        if head is None:
            continue
        rank_match = re.search(r"(\d+)", clean_text((head.select_one("span._rank") or "").get_text(" ", strip=True)))
        anchor = head.select_one("a[href]")
        if not rank_match or anchor is None:
            continue
        rank = int(rank_match.group(1))
        pokemon_name = clean_text(anchor.get_text(" ", strip=True))
        type_text = clean_text((head.select_one("span.type") or "").get_text(" ", strip=True))
        content = li.select_one("div._content")
        details: dict[str, list[dict[str, Any]]] = {}
        if content is not None:
            current_label = ""
            for child in content.children:
                if not isinstance(child, Tag):
                    continue
                classes = child.get("class") or []
                text = clean_text(child.get_text(" ", strip=True))
                if any(str(cls).startswith("_label") for cls in classes):
                    current_label = text
                    continue
                if current_label:
                    details[current_label] = parse_card_percent_entries(child)
                    current_label = ""
        records.append(
            {
                "rank": rank,
                "pokemon_name_raw": pokemon_name,
                "detail_url": str(anchor.get("href") or "").split("#", 1)[0],
                "types_text": type_text,
                "items": details.get("持ち物", []),
                "abilities": details.get("特性", []),
                "moves": details.get("わざ", []),
                "natures": details.get("性格", []),
            }
        )
    return records


def find_next_rankbattle_list(heading: Tag) -> Tag | None:
    node = heading
    while node is not None:
        node = node.find_next_sibling()
        if node is None:
            return None
        if node.name == "h2":
            return None
        classes = node.get("class") or []
        if node.name == "ol" and "rankbattle" in classes:
            return node
    return None


def parse_gamewith_usage_page(html: str) -> tuple[str | None, list[dict[str, Any]]]:
    soup = BeautifulSoup(html, "lxml")
    updated_at = extract_updated_at(soup)
    sections: list[dict[str, Any]] = []
    configs = [
        ("シングルバトルの使用率ランキング", "gamewith-singles-usage-top30", "GameWith シングル使用率 top30", "singles"),
        ("ダブルバトルの使用率ランキング", "gamewith-doubles-usage-top30", "GameWith ダブル使用率 top30", "doubles"),
    ]
    for heading_text, ranking_code, ranking_label, battle_type in configs:
        heading = soup.find("h2", string=lambda s: s and heading_text in clean_text(s))
        if heading is None:
            continue
        list_node = find_next_rankbattle_list(heading)
        if list_node is None:
            continue
        sections.append(
            {
                "ranking_code": ranking_code,
                "ranking_label": ranking_label,
                "battle_type": battle_type,
                "records": parse_gamewith_usage_list(list_node),
            }
        )
    return updated_at, sections


def parse_altema_usage_page(html: str, heading_text: str) -> tuple[str | None, list[dict[str, Any]]]:
    soup = BeautifulSoup(html, "lxml")
    updated_at = extract_updated_at(soup)
    heading = soup.find("h2", string=lambda s: s and heading_text in clean_text(s))
    if heading is None:
        raise RuntimeError(f"Could not find heading: {heading_text}")
    block = heading.find_next_sibling("div")
    if block is None:
        raise RuntimeError(f"Could not find ranking block after: {heading_text}")
    tokens = clean_text(block.get_text(" ", strip=True)).split()
    records: list[dict[str, Any]] = []
    index = 0
    while index < len(tokens) and len(records) < 50:
        token = tokens[index]
        if token.isdigit():
            rank = int(token)
            if 1 <= rank <= 50 and index + 1 < len(tokens):
                pokemon_name = tokens[index + 1]
                change = None
                if index + 2 < len(tokens):
                    next_token = tokens[index + 2]
                    if next_token in ALLOWED_CHANGE_TOKENS or re.fullmatch(r"[↑↓]\d+", next_token) or next_token == "±0":
                        change = next_token
                records.append(
                    {
                        "rank": rank,
                        "pokemon_name_raw": pokemon_name,
                        "change": change,
                    }
                )
                index += 3 if change else 2
                continue
        index += 1
    return updated_at, records


def parse_gamewith_tier_page(html: str) -> tuple[str | None, list[dict[str, Any]]]:
    soup = BeautifulSoup(html, "lxml")
    updated_at = extract_updated_at(soup)
    records: list[dict[str, Any]] = []
    current_tier: str | None = None
    tier_index = 0
    for tag in soup.find_all(["h2", "h3"]):
        text = clean_text(tag.get_text(" ", strip=True))
        if tag.name == "h2" and text.endswith("ランクのポケモンの評価"):
            current_tier = text.replace("ランクのポケモンの評価", "")
            tier_index = 0
            continue
        if tag.name == "h3" and current_tier in TIER_ORDER:
            tier_index += 1
            records.append(
                {
                    "rank": len(records) + 1,
                    "pokemon_name_raw": text,
                    "tier_label": current_tier,
                    "tier_index": tier_index,
                }
            )
    return updated_at, records


def enrich_records_with_resolution(conn, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    enriched: list[dict[str, Any]] = []
    for record in records:
        pokemon_name = str(record["pokemon_name_raw"])
        pokemon_form_id = resolve_pokemon_form(conn, pokemon_name)
        form_row = load_form_row(conn, pokemon_form_id)
        display_name = str(form_row["name_ja"]) if form_row is not None else pokemon_name
        enriched_record = dict(record)
        enriched_record["pokemon_form_id"] = pokemon_form_id
        enriched_record["display_name"] = display_name
        if form_row is not None:
            enriched_record["resolved_name_ja"] = form_row["name_ja"]
            enriched_record["resolved_name_en"] = form_row["name_en"]
            enriched_record["form_slug"] = form_row["form_slug"]
            enriched_record["is_mega"] = form_row["is_mega"]
        enriched.append(enriched_record)
    return enriched


def import_gamewith_detail_lists_into_meta(conn, snapshot_id: int, records: list[dict[str, Any]]) -> None:
    for record in records:
        pokemon_form_id = record.get("pokemon_form_id")
        if pokemon_form_id is None:
            continue
        for rank, row in enumerate(record.get("moves", []), start=1):
            if not row.get("name") or row.get("usage_pct") is None:
                continue
            move_id = ensure_move(conn, str(row["name"]))
            conn.execute(
                """
                INSERT OR REPLACE INTO pokemon_move_usage (snapshot_id, pokemon_form_id, move_id, usage_pct, rank)
                VALUES (?, ?, ?, ?, ?)
                """,
                (snapshot_id, pokemon_form_id, move_id, float(row["usage_pct"]), rank),
            )
        for rank, row in enumerate(record.get("items", []), start=1):
            if not row.get("name") or row.get("usage_pct") is None:
                continue
            item_id = ensure_item(conn, str(row["name"]))
            conn.execute(
                """
                INSERT OR REPLACE INTO pokemon_item_usage (snapshot_id, pokemon_form_id, item_id, usage_pct, rank)
                VALUES (?, ?, ?, ?, ?)
                """,
                (snapshot_id, pokemon_form_id, item_id, float(row["usage_pct"]), rank),
            )
        for rank, row in enumerate(record.get("abilities", []), start=1):
            if not row.get("name") or row.get("usage_pct") is None:
                continue
            ability_id = ensure_ability(conn, str(row["name"]))
            conn.execute(
                """
                INSERT OR REPLACE INTO pokemon_ability_usage (snapshot_id, pokemon_form_id, ability_id, usage_pct, rank)
                VALUES (?, ?, ?, ?, ?)
                """,
                (snapshot_id, pokemon_form_id, ability_id, float(row["usage_pct"]), rank),
            )


def build_composite_top100(
    candidate_groups: list[tuple[str, list[dict[str, Any]]]],
    top_n: int,
) -> list[dict[str, Any]]:
    aggregated: dict[str, dict[str, Any]] = {}

    for source_key, records in candidate_groups:
        for record in records:
            pokemon_form_id = record.get("pokemon_form_id")
            aggregate_key = f"id:{pokemon_form_id}" if pokemon_form_id is not None else f"name:{record['pokemon_name_raw']}"
            entry = aggregated.setdefault(
                aggregate_key,
                {
                    "pokemon_form_id": pokemon_form_id,
                    "pokemon_name_raw": record["pokemon_name_raw"],
                    "display_name": record.get("display_name") or record["pokemon_name_raw"],
                    "source_hits": {},
                    "resolved_name_ja": record.get("resolved_name_ja"),
                    "resolved_name_en": record.get("resolved_name_en"),
                    "form_slug": record.get("form_slug"),
                },
            )
            entry["source_hits"][source_key] = {
                "rank": record.get("rank"),
                "tier_label": record.get("tier_label"),
                "pokemon_name_raw": record.get("pokemon_name_raw"),
            }

    def sort_key(entry: dict[str, Any]) -> tuple[Any, ...]:
        hits = entry["source_hits"]
        presence_count = len(hits)
        best_altema_single = hits.get("altema-singles-usage-top50", {}).get("rank", 9999)
        best_altema_double = hits.get("altema-doubles-usage-top50", {}).get("rank", 9999)
        best_gamewith_single = hits.get("gamewith-singles-usage-top30", {}).get("rank", 9999)
        best_gamewith_double = hits.get("gamewith-doubles-usage-top30", {}).get("rank", 9999)
        gamewith_tier = hits.get("gamewith-singles-tier-top89", {})
        tier_label = str(gamewith_tier.get("tier_label") or "")
        tier_rank = int(gamewith_tier.get("rank") or 9999)
        tier_score = TIER_ORDER.get(tier_label, 99)
        return (
            -presence_count,
            best_altema_single,
            best_altema_double,
            best_gamewith_single,
            best_gamewith_double,
            tier_score,
            tier_rank,
            clean_text(entry.get("display_name") or entry["pokemon_name_raw"]),
        )

    ordered = sorted(aggregated.values(), key=sort_key)
    selected = [entry for entry in ordered if entry.get("pokemon_form_id") is not None][:top_n]
    if len(selected) < top_n:
        unresolved_entries = [entry for entry in ordered if entry.get("pokemon_form_id") is None]
        selected.extend(unresolved_entries[: max(0, top_n - len(selected))])
    composite_records: list[dict[str, Any]] = []
    for index, entry in enumerate(selected, start=1):
        composite_records.append(
            {
                "rank": index,
                "pokemon_form_id": entry.get("pokemon_form_id"),
                "pokemon_name_raw": entry.get("pokemon_name_raw"),
                "display_name": entry.get("display_name"),
                "tier_label": None,
                "detail_json": {
                    "resolved_name_ja": entry.get("resolved_name_ja"),
                    "resolved_name_en": entry.get("resolved_name_en"),
                    "form_slug": entry.get("form_slug"),
                    "source_hits": entry.get("source_hits", {}),
                },
            }
        )
    return composite_records


def build_guide_name_set(conn, selected_records: list[dict[str, Any]]) -> list[str]:
    names: set[str] = set()
    for record in selected_records:
        raw_name = clean_text(record.get("pokemon_name_raw"))
        display_name = clean_text(record.get("display_name"))
        pokemon_form_id = record.get("pokemon_form_id")
        if raw_name:
            names.add(raw_name)
            names.add(raw_name.replace("♂", "(オス)").replace("♀", "(メス)"))
            names.add(raw_name.replace("(オス)", "♂").replace("(メス)", "♀"))
        if display_name:
            names.add(display_name)
        if pokemon_form_id is not None:
            row = conn.execute(
                """
                SELECT name_ja, form_slug
                FROM pokemon_forms
                WHERE id = ?
                """,
                (pokemon_form_id,),
            ).fetchone()
            if row is not None and row["name_ja"]:
                base_name = str(row["name_ja"])
                names.add(base_name)
                if row["form_slug"]:
                    names.add(base_name)
    return sorted(name for name in names if clean_text(name))


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch Japanese-only Pokemon Champions meta ranking sources and guides.")
    parser.add_argument("--db", default="data/pokemon_champions.db")
    parser.add_argument("--cache-dir", default=".cache/jp-meta")
    parser.add_argument("--ttl-minutes", type=int, default=720)
    parser.add_argument("--top-n", type=int, default=100)
    parser.add_argument("--fetch-guides", action="store_true", help="Fetch guides for the selected top-N roster")
    parser.add_argument("--guide-sources", default="gamewith,game8,altema")
    parser.add_argument("--guide-ttl-minutes", type=int, default=1440)
    args = parser.parse_args()

    db_path = PROJECT_ROOT / args.db
    conn = connect(db_path)
    seed_defaults(conn)
    ensure_ranking_tables(conn)

    client = CachedHttpClient(cache_dir=PROJECT_ROOT / args.cache_dir)

    # GameWith usage page with item / ability / move distributions.
    gamewith_usage_response = client.get(GAMEWITH_USAGE_URL, ttl_minutes=args.ttl_minutes)
    save_page_document(
        conn,
        source_code="gamewith",
        source_key="ranking:usage",
        url=GAMEWITH_USAGE_URL,
        response=gamewith_usage_response,
        parser_version="fetch_japanese_meta_top100.py:gamewith-usage:v1",
    )
    gamewith_updated_at, gamewith_usage_sections = parse_gamewith_usage_page(gamewith_usage_response.body)

    source_groups: list[tuple[str, list[dict[str, Any]]]] = []

    for section in gamewith_usage_sections:
        records = enrich_records_with_resolution(conn, section["records"])
        ranking_snapshot_id = create_ranking_snapshot(
            conn,
            source_code="gamewith",
            ranking_code=str(section["ranking_code"]),
            ranking_label=str(section["ranking_label"]),
            battle_type=str(section["battle_type"]),
            source_url=GAMEWITH_USAGE_URL,
            source_last_updated_at=gamewith_updated_at,
            notes="GameWith 使用率ランキング本文から取得",
        )
        insert_ranking_entries(
            conn,
            ranking_snapshot_id,
            [
                {
                    "rank": row["rank"],
                    "pokemon_form_id": row.get("pokemon_form_id"),
                    "pokemon_name_raw": row["pokemon_name_raw"],
                    "display_name": row.get("display_name"),
                    "tier_label": None,
                    "detail_json": {
                        "detail_url": row.get("detail_url"),
                        "types_text": row.get("types_text"),
                        "items": row.get("items", []),
                        "abilities": row.get("abilities", []),
                        "moves": row.get("moves", []),
                        "natures": row.get("natures", []),
                    },
                }
                for row in records
            ],
        )
        meta_snapshot_id = create_meta_snapshot(
            conn,
            source_code="gamewith",
            source_format_code=str(section["ranking_code"]),
            data_label=str(section["ranking_label"]),
            source_url=GAMEWITH_USAGE_URL,
            source_last_updated_at=gamewith_updated_at,
            notes="GameWith 使用率ランキングの上位ポケモン別採用技・持ち物・特性",
        )
        import_gamewith_detail_lists_into_meta(conn, meta_snapshot_id, records)
        source_groups.append((str(section["ranking_code"]), records))
        conn.commit()

    # Altema single usage top 50.
    altema_single_response = client.get(ALTEMA_SINGLE_USAGE_URL, ttl_minutes=args.ttl_minutes)
    save_page_document(
        conn,
        source_code="altema",
        source_key="ranking:singles-usage-top50",
        url=ALTEMA_SINGLE_USAGE_URL,
        response=altema_single_response,
        parser_version="fetch_japanese_meta_top100.py:altema-singles:v1",
    )
    altema_single_updated_at, altema_single_records = parse_altema_usage_page(
        altema_single_response.body,
        "ランクバトルの使用率トップ50",
    )
    altema_single_records = enrich_records_with_resolution(conn, altema_single_records)
    single_snapshot_id = create_ranking_snapshot(
        conn,
        source_code="altema",
        ranking_code="altema-singles-usage-top50",
        ranking_label="アルテマ シングル使用率 top50",
        battle_type="singles",
        source_url=ALTEMA_SINGLE_USAGE_URL,
        source_last_updated_at=altema_single_updated_at,
        notes="アルテマのシングル使用率 top50 から取得",
    )
    insert_ranking_entries(conn, single_snapshot_id, altema_single_records)
    source_groups.append(("altema-singles-usage-top50", altema_single_records))
    conn.commit()

    # Altema double usage top 50.
    altema_double_response = client.get(ALTEMA_DOUBLE_USAGE_URL, ttl_minutes=args.ttl_minutes)
    save_page_document(
        conn,
        source_code="altema",
        source_key="ranking:doubles-usage-top50",
        url=ALTEMA_DOUBLE_USAGE_URL,
        response=altema_double_response,
        parser_version="fetch_japanese_meta_top100.py:altema-doubles:v1",
    )
    altema_double_updated_at, altema_double_records = parse_altema_usage_page(
        altema_double_response.body,
        "ランクバトル(ダブル)の使用率トップ50",
    )
    altema_double_records = enrich_records_with_resolution(conn, altema_double_records)
    double_snapshot_id = create_ranking_snapshot(
        conn,
        source_code="altema",
        ranking_code="altema-doubles-usage-top50",
        ranking_label="アルテマ ダブル使用率 top50",
        battle_type="doubles",
        source_url=ALTEMA_DOUBLE_USAGE_URL,
        source_last_updated_at=altema_double_updated_at,
        notes="アルテマのダブル使用率 top50 から取得",
    )
    insert_ranking_entries(conn, double_snapshot_id, altema_double_records)
    source_groups.append(("altema-doubles-usage-top50", altema_double_records))
    conn.commit()

    # GameWith singles tier page to fill the broader top100 roster.
    gamewith_tier_response = client.get(GAMEWITH_TIER_URL, ttl_minutes=args.ttl_minutes)
    save_page_document(
        conn,
        source_code="gamewith",
        source_key="ranking:singles-tier-top89",
        url=GAMEWITH_TIER_URL,
        response=gamewith_tier_response,
        parser_version="fetch_japanese_meta_top100.py:gamewith-tier:v1",
    )
    gamewith_tier_updated_at, gamewith_tier_records = parse_gamewith_tier_page(gamewith_tier_response.body)
    gamewith_tier_records = enrich_records_with_resolution(conn, gamewith_tier_records)
    tier_snapshot_id = create_ranking_snapshot(
        conn,
        source_code="gamewith",
        ranking_code="gamewith-singles-tier-top89",
        ranking_label="GameWith シングル Tier",
        battle_type="singles",
        source_url=GAMEWITH_TIER_URL,
        source_last_updated_at=gamewith_tier_updated_at,
        notes="GameWith 最強ポケモンランキング Tier 表から取得",
    )
    insert_ranking_entries(conn, tier_snapshot_id, gamewith_tier_records)
    source_groups.append(("gamewith-singles-tier-top89", gamewith_tier_records))
    conn.commit()

    composite_records = build_composite_top100(source_groups, args.top_n)
    composite_snapshot_id = create_ranking_snapshot(
        conn,
        source_code="jp-meta-composite",
        ranking_code=f"jp-meta-top{args.top_n}",
        ranking_label=f"日本語メタ top{args.top_n}",
        battle_type="mixed",
        source_url=None,
        source_last_updated_at=None,
        notes="アルテマ使用率 + GameWith使用率 + GameWith Tier を合成",
    )
    insert_ranking_entries(conn, composite_snapshot_id, composite_records)
    conn.commit()

    guide_names: list[str] = []
    if args.fetch_guides:
        guide_names = build_guide_name_set(conn, composite_records)
        cmd = [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "fetch_major_guides.py"),
            "--db",
            args.db,
            "--ttl-minutes",
            str(args.guide_ttl_minutes),
            "--sources",
            args.guide_sources,
        ]
        for name in guide_names:
            cmd.extend(["--pokemon", name])
        subprocess.run(cmd, cwd=str(PROJECT_ROOT), check=True)

    unresolved = sum(1 for row in composite_records if row.get("pokemon_form_id") is None)
    guide_article_count = conn.execute("SELECT COUNT(*) AS c FROM guide_articles").fetchone()["c"]
    guide_build_count = conn.execute("SELECT COUNT(*) AS c FROM guide_builds").fetchone()["c"]
    ranking_snapshot_count = conn.execute("SELECT COUNT(*) AS c FROM ranking_snapshots").fetchone()["c"]
    ranking_entry_count = conn.execute("SELECT COUNT(*) AS c FROM ranking_snapshot_entries").fetchone()["c"]
    conn.close()

    print("Saved Japanese meta rankings:")
    print(f"  ranking_snapshots={ranking_snapshot_count}")
    print(f"  ranking_entries={ranking_entry_count}")
    print(f"  composite_top_n={len(composite_records)}")
    print(f"  unresolved_top_n={unresolved}")
    print(f"  guide_targets={len(guide_names)}")
    print(f"  guide_articles={guide_article_count}")
    print(f"  guide_builds={guide_build_count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

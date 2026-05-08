from __future__ import annotations

import os
import re
import sys
import threading
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from pokechamp_db.db import (
    connect,
    fetchall_dicts,
    find_pokemon_form_id,
    get_latest_snapshot_id,
    initialize_database,
    list_pokemon_name_prefix_results,
    list_pokemon_search_results,
    preferred_display_name_ja,
    seed_defaults,
)
from pokechamp_db.http import CachedHttpClient
from pokechamp_db.parsers.altema_build import extract_altema_sections
from pokechamp_db.parsers.game8_build import extract_game8_sections
from pokechamp_db.parsers.gamewith_build import extract_gamewith_sections
from pokechamp_db.team_store import (
    document_type_label,
    get_team_build,
    get_team_build_document,
    list_recent_team_documents,
    list_team_build_documents,
    list_team_build_members,
    list_team_builds,
    sync_local_team_data,
)

APP_TITLE = "ポケモンチャンピオンズ ローカル検索"
BOARD_TITLE = "ポケモンチャンピオンズ 構築ボード"
BATTLE_VIEW_TITLE = "ポケモンチャンピオンズ 対戦ビュー"
REFERENCE_IMAGE_TITLE = "参考画像ビュー"
REFERENCE_IMAGE_URL = "https://img.gamewith.jp/img/7540793783e2d60a288c750237cc51c7.png"
DEFAULT_DB = PROJECT_ROOT / "data" / "pokemon_champions.db"
WORKSPACE_ROOT = PROJECT_ROOT.parents[1]
SCHEMA_PATH = PROJECT_ROOT / "schema.sql"
_DB_SETUP_LOCK = threading.Lock()
_DB_READY = False
_ITEM_DETAIL_LOCK = threading.Lock()
_ITEM_DETAIL_CLIENT: CachedHttpClient | None = None
INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
POKEAPI_BASE = "https://pokeapi.co/api/v2"
ITEM_DETAIL_TTL_MINUTES = 60 * 24 * 7
NEUTRAL_DEFENSE_BENCHMARK = 120
STORED_POWER_MAX_POSITIVE_STAGE_TOTAL = 42

app = FastAPI(title=APP_TITLE)
app.mount("/static", StaticFiles(directory=str(PROJECT_ROOT / "app" / "static")), name="static")
app.mount("/workspace", StaticFiles(directory=str(WORKSPACE_ROOT)), name="workspace")
templates = Jinja2Templates(directory=str(PROJECT_ROOT / "app" / "templates"))

SLOT_LABELS = {
    "ability1": "通常特性1",
    "ability2": "通常特性2",
    "hidden": "隠れ特性",
    "special": "特別枠",
}

TYPE_ICON_SLUGS = {
    "normal",
    "fire",
    "water",
    "electric",
    "grass",
    "ice",
    "fighting",
    "poison",
    "ground",
    "flying",
    "psychic",
    "bug",
    "rock",
    "ghost",
    "dragon",
    "dark",
    "steel",
    "fairy",
}

MOVE_CATEGORY_LABELS = {
    "physical": "物理",
    "special": "特殊",
    "status": "変化",
    "unknown": "不明",
}

NATURE_LABELS_EN = {
    "Adamant": "いじっぱり",
    "Bold": "ずぶとい",
    "Brave": "ゆうかん",
    "Calm": "おだやか",
    "Careful": "しんちょう",
    "Docile": "すなお",
    "Gentle": "おとなしい",
    "Hardy": "がんばりや",
    "Hasty": "せっかち",
    "Impish": "わんぱく",
    "Jolly": "ようき",
    "Lax": "のうてんき",
    "Lonely": "さみしがり",
    "Mild": "おっとり",
    "Modest": "ひかえめ",
    "Naive": "むじゃき",
    "Naughty": "やんちゃ",
    "Quiet": "れいせい",
    "Quirky": "きまぐれ",
    "Rash": "うっかりや",
    "Relaxed": "のんき",
    "Sassy": "なまいき",
    "Serious": "まじめ",
    "Timid": "おくびょう",
}

STAT_TOKEN_LABELS_EN = {
    "Attack": "A",
    "Atk": "A",
    "Defense": "B",
    "Def": "B",
    "Special Attack": "C",
    "SpA": "C",
    "Special Defense": "D",
    "SpD": "D",
    "Speed": "S",
    "Spe": "S",
}

COMMON_ITEM_LABELS_EN = {
    "Assault Vest": "とつげきチョッキ",
    "Booster Energy": "ブーストエナジー",
    "Chimechite": "チリーンナイト",
    "Choice Band": "こだわりハチマキ",
    "Choice Scarf": "こだわりスカーフ",
    "Choice Specs": "こだわりメガネ",
    "Clefablite": "ピクシナイト",
    "Clear Amulet": "クリアチャーム",
    "Covert Cloak": "おんみつマント",
    "Dragoninite": "カイリュナイト",
    "Eviolite": "しんかのきせき",
    "Expert Belt": "たつじんのおび",
    "Focus Sash": "きあいのタスキ",
    "Glimmoranite": "キラフロルナイト",
    "Hawluchanite": "ルチャブルナイト",
    "Leftovers": "たべのこし",
    "Life Orb": "いのちのたま",
    "Light Clay": "ひかりのねんど",
    "Lum Berry": "ラムのみ",
    "Meganiumite": "メガニウムナイト",
    "Mental Herb": "メンタルハーブ",
    "Rocky Helmet": "ゴツゴツメット",
    "Safety Goggles": "ぼうじんゴーグル",
    "Sitrus Berry": "オボンのみ",
    "Throat Spray": "のどスプレー",
    "Weakness Policy": "じゃくてんほけん",
    "White Herb": "しろいハーブ",
    "Yache Berry": "ヤチェのみ",
}
COMMON_ITEM_LABELS_JA = {ja: en for en, ja in COMMON_ITEM_LABELS_EN.items()}
ITEM_SLUG_OVERRIDES = {
    "きあいのタスキ": "focus-sash",
    "たべのこし": "leftovers",
    "オボンのみ": "sitrus-berry",
    "こだわりスカーフ": "choice-scarf",
    "メンタルハーブ": "mental-herb",
    "しろいハーブ": "white-herb",
    "ラムのみ": "lum-berry",
    "ヤチェのみ": "yache-berry",
    "りゅうのキバ": "dragon-fang",
    "もくたん": "charcoal",
    "ひかりのこな": "bright-powder",
    "のろいのおふだ": "spell-tag",
    "くろいメガネ": "black-glasses",
    "くろいめがね": "black-glasses",
    "かたいいし": "hard-stone",
    "とけないこおり": "never-melt-ice",
    "ヨプのみ": "chople-berry",
    "きせきのタネ": "miracle-seed",
    "しんぴのしずく": "mystic-water",
    "ようせいのハネ": "pixie-plate",
    "せんせいのツメ": "quick-claw",
}
GENERIC_MEGA_ITEM_DESCRIPTION = "対応するポケモンを メガシンカさせる。"

STAT_DISPLAY_LABELS = (
    ("hp", "HP"),
    ("atk", "こうげき"),
    ("def", "ぼうぎょ"),
    ("spa", "とくこう"),
    ("spd", "とくぼう"),
    ("spe", "すばやさ"),
)

STAT_ALIASES = {
    "hp": "hp",
    "h": "hp",
    "こうげき": "atk",
    "攻撃": "atk",
    "attack": "atk",
    "atk": "atk",
    "a": "atk",
    "ぼうぎょ": "def",
    "防御": "def",
    "defense": "def",
    "def": "def",
    "b": "def",
    "とくこう": "spa",
    "特攻": "spa",
    "specialattack": "spa",
    "spattack": "spa",
    "spatk": "spa",
    "spa": "spa",
    "c": "spa",
    "とくぼう": "spd",
    "特防": "spd",
    "specialdefense": "spd",
    "spdefense": "spd",
    "spdef": "spd",
    "spd": "spd",
    "d": "spd",
    "すばやさ": "spe",
    "素早さ": "spe",
    "speed": "spe",
    "spe": "spe",
    "s": "spe",
}

NATURE_EFFECTS = {
    "がんばりや": (None, None),
    "さみしがり": ("atk", "def"),
    "ゆうかん": ("atk", "spe"),
    "いじっぱり": ("atk", "spa"),
    "やんちゃ": ("atk", "spd"),
    "ずぶとい": ("def", "atk"),
    "すなお": (None, None),
    "のんき": ("def", "spe"),
    "わんぱく": ("def", "spa"),
    "のうてんき": ("def", "spd"),
    "ひかえめ": ("spa", "atk"),
    "おっとり": ("spa", "def"),
    "れいせい": ("spa", "spe"),
    "てれや": (None, None),
    "うっかりや": ("spa", "spd"),
    "おだやか": ("spd", "atk"),
    "おとなしい": ("spd", "def"),
    "なまいき": ("spd", "spe"),
    "しんちょう": ("spd", "spa"),
    "きまぐれ": (None, None),
    "おくびょう": ("spe", "atk"),
    "せっかち": ("spe", "def"),
    "ようき": ("spe", "spa"),
    "むじゃき": ("spe", "spd"),
    "まじめ": (None, None),
    "Hardy": (None, None),
    "Lonely": ("atk", "def"),
    "Brave": ("atk", "spe"),
    "Adamant": ("atk", "spa"),
    "Naughty": ("atk", "spd"),
    "Bold": ("def", "atk"),
    "Docile": (None, None),
    "Relaxed": ("def", "spe"),
    "Impish": ("def", "spa"),
    "Lax": ("def", "spd"),
    "Modest": ("spa", "atk"),
    "Mild": ("spa", "def"),
    "Quiet": ("spa", "spe"),
    "Bashful": (None, None),
    "Rash": ("spa", "spd"),
    "Calm": ("spd", "atk"),
    "Gentle": ("spd", "def"),
    "Sassy": ("spd", "spe"),
    "Careful": ("spd", "spa"),
    "Quirky": (None, None),
    "Timid": ("spe", "atk"),
    "Hasty": ("spe", "def"),
    "Jolly": ("spe", "spa"),
    "Naive": ("spe", "spd"),
    "Serious": (None, None),
}

BATTLE_SNAPSHOT_FORMAT_CODE = "championspreview"
JAPANESE_GUIDE_SOURCES = {"gamewith", "game8", "altema"}


def has_japanese_text(value: Any) -> bool:
    text = str(value or "")
    return any(
        ("\u3040" <= ch <= "\u30ff")
        or ("\u3400" <= ch <= "\u4dbf")
        or ("\u4e00" <= ch <= "\u9fff")
        for ch in text
    )


def choose_localized_name(names: list[dict[str, Any]], fallbacks: list[str], default: str) -> str:
    for language_name in fallbacks:
        for row in names:
            if row.get("language", {}).get("name") == language_name:
                return row.get("name") or default
    return default


def choose_localized_flavor_text(entries: list[dict[str, Any]], fallbacks: list[str], default: str = "") -> str:
    for language_name in fallbacks:
        for row in reversed(entries):
            if row.get("language", {}).get("name") == language_name:
                return " ".join((row.get("text") or row.get("flavor_text") or "").split()) or default
    return default


def choose_localized_effect_text(entries: list[dict[str, Any]], fallbacks: list[str], default: str = "") -> str:
    for language_name in fallbacks:
        for row in entries:
            if row.get("language", {}).get("name") == language_name:
                text = " ".join((row.get("short_effect") or row.get("effect") or "").split())
                if text:
                    return text
    return default


def guide_display_title(article: dict[str, Any]) -> str:
    title = str(article.get("article_title") or "").strip()
    if has_japanese_text(title):
        return title
    source_url = str(article.get("source_url") or "")
    if "game8.co" in source_url:
        return "Game8 育成記事"
    return "外部ガイド"


def source_label(source_url: str) -> str:
    if "gamewith.jp" in source_url:
        return "GameWith"
    if "game8.co" in source_url:
        return "Game8"
    if "altema.jp" in source_url:
        return "アルテマ"
    if "pikalytics.com" in source_url:
        return "Pikalytics"
    return "ソース"


def group_type_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[float, list[dict[str, Any]]] = {}
    for row in rows:
        multiplier = float(row["multiplier"])
        grouped.setdefault(multiplier, []).append(row)
    return [
        {"multiplier": multiplier, "rows": grouped[multiplier]}
        for multiplier in sorted(grouped.keys(), reverse=True)
    ]


def display_name(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    item_label = COMMON_ITEM_LABELS_EN.get(text)
    if item_label:
        return item_label
    nature_label = localize_nature_text(text)
    if nature_label != text:
        return nature_label
    if has_japanese_text(text):
        return text
    if "-" in text:
        return text.replace("-", " ").title()
    return text


def item_name_to_slug(value: Any) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return ""
    text = text.replace("’", "").replace("'", "").replace(".", "")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")


def is_mega_item_name(value: Any) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    lowered = text.lower()
    return text.endswith("ナイト") or lowered.endswith("ite")


def item_lookup_variants(*values: Any) -> tuple[list[str], list[str]]:
    names: list[str] = []
    slugs: list[str] = []
    seen_names: set[str] = set()
    seen_slugs: set[str] = set()

    def add_name(text: str) -> None:
        candidate = text.strip()
        if not candidate or candidate in seen_names:
            return
        seen_names.add(candidate)
        names.append(candidate)

    def add_slug(text: str) -> None:
        candidate = text.strip()
        if not candidate or candidate in seen_slugs:
            return
        seen_slugs.add(candidate)
        slugs.append(candidate)

    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        add_name(text)
        localized = display_name(text)
        add_name(localized)
        english = COMMON_ITEM_LABELS_JA.get(text)
        if english:
            add_name(english)
            add_name(display_name(english))

    for name in list(names):
        override_slug = ITEM_SLUG_OVERRIDES.get(name)
        if override_slug:
            add_slug(override_slug)
        if not has_japanese_text(name):
            add_slug(item_name_to_slug(name))

    return names, slugs


def get_item_detail_client() -> CachedHttpClient:
    global _ITEM_DETAIL_CLIENT
    with _ITEM_DETAIL_LOCK:
        if _ITEM_DETAIL_CLIENT is None:
            _ITEM_DETAIL_CLIENT = CachedHttpClient(cache_dir=PROJECT_ROOT / ".cache" / "pokeapi-items")
        return _ITEM_DETAIL_CLIENT


def upsert_item_from_pokeapi(conn: Any, item_json: dict[str, Any]) -> None:
    slug = item_json["name"]
    name_en = choose_localized_name(item_json.get("names", []), ["en"], slug.replace("-", " ").title())
    name_ja = choose_localized_name(item_json.get("names", []), ["ja-Hrkt", "ja"], name_en)
    short_effect = choose_localized_flavor_text(item_json.get("flavor_text_entries", []), ["ja", "ja-Hrkt"])
    if not short_effect:
        short_effect = choose_localized_effect_text(item_json.get("effect_entries", []), ["ja", "ja-Hrkt"])
    full_effect = choose_localized_effect_text(item_json.get("effect_entries", []), ["en"])
    conn.execute(
        """
        INSERT INTO items (
          slug, name_ja, name_en, item_kind, short_effect, full_effect,
          pokeapi_id, source_url
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
          name_ja = excluded.name_ja,
          name_en = excluded.name_en,
          item_kind = excluded.item_kind,
          short_effect = excluded.short_effect,
          full_effect = excluded.full_effect,
          pokeapi_id = excluded.pokeapi_id,
          source_url = excluded.source_url
        """,
        (
            slug,
            name_ja,
            name_en,
            item_json.get("category", {}).get("name"),
            short_effect,
            full_effect,
            item_json.get("id"),
            f"{POKEAPI_BASE}/item/{item_json.get('id')}/",
        ),
    )


def ensure_generic_item_description(conn: Any, item_name: str) -> None:
    slug = item_name_to_slug(item_name) or item_name_to_slug(display_name(item_name)) or "custom-item"
    display_item_name = display_name(item_name) or item_name
    conn.execute(
        """
        INSERT INTO items (slug, name_ja, name_en, short_effect, source_url)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
          name_ja = excluded.name_ja,
          name_en = excluded.name_en,
          short_effect = COALESCE(items.short_effect, excluded.short_effect),
          source_url = COALESCE(items.source_url, excluded.source_url)
        """,
        (
            slug,
            display_item_name,
            COMMON_ITEM_LABELS_JA.get(display_item_name) or item_name,
            GENERIC_MEGA_ITEM_DESCRIPTION,
            "local:generic-mega-item",
        ),
    )


def find_item_row(conn: Any, *values: Any) -> dict[str, Any] | None:
    names, slugs = item_lookup_variants(*values)
    for slug in slugs:
        row = conn.execute(
            """
            SELECT *
            FROM items
            WHERE slug = ?
            ORDER BY CASE WHEN COALESCE(short_effect, '') <> '' THEN 0 ELSE 1 END, id ASC
            LIMIT 1
            """,
            (slug,),
        ).fetchone()
        if row is not None:
            return dict(row)
    for name in names:
        row = conn.execute(
            """
            SELECT *
            FROM items
            WHERE name_ja = ? OR name_en = ?
            ORDER BY CASE WHEN COALESCE(short_effect, '') <> '' THEN 0 ELSE 1 END, id ASC
            LIMIT 1
            """,
            (name, name),
        ).fetchone()
        if row is not None:
            return dict(row)
    return None


def lookup_item_description(conn: Any, *values: Any) -> str:
    row = find_item_row(conn, *values)
    if row is not None and str(row.get("short_effect") or "").strip():
        return display_name(row.get("short_effect"))

    _names, slugs = item_lookup_variants(*values)
    if slugs:
        client = get_item_detail_client()
        with _ITEM_DETAIL_LOCK:
            for slug in slugs:
                try:
                    item_json = client.get_json(f"{POKEAPI_BASE}/item/{slug}/", ttl_minutes=ITEM_DETAIL_TTL_MINUTES)
                except Exception:
                    continue
                upsert_item_from_pokeapi(conn, item_json)
                conn.commit()
                row = find_item_row(conn, *values, slug)
                if row is not None and str(row.get("short_effect") or "").strip():
                    return display_name(row.get("short_effect"))

    for value in values:
        if is_mega_item_name(value):
            ensure_generic_item_description(conn, str(value))
            conn.commit()
            return GENERIC_MEGA_ITEM_DESCRIPTION
    return ""


def lookup_ability_description(conn: Any, *values: Any) -> str:
    names: list[str] = []
    slugs: list[str] = []
    seen_names: set[str] = set()
    seen_slugs: set[str] = set()
    for value in values:
        for name in (str(value or "").strip(), display_name(value)):
            if not name or name in seen_names:
                continue
            seen_names.add(name)
            names.append(name)
            slug = name.strip().lower().replace(" ", "-")
            if slug and slug not in seen_slugs:
                seen_slugs.add(slug)
                slugs.append(slug)
    if not names and not slugs:
        return ""

    name_placeholders = ",".join("?" for _ in names) or "NULL"
    slug_placeholders = ",".join("?" for _ in slugs) or "NULL"
    row = conn.execute(
        f"""
        SELECT short_effect
        FROM abilities
        WHERE name_ja IN ({name_placeholders})
           OR name_en IN ({name_placeholders})
           OR slug IN ({slug_placeholders})
        ORDER BY CASE WHEN COALESCE(short_effect, '') <> '' THEN 0 ELSE 1 END,
                 id ASC
        LIMIT 1
        """,
        tuple(names) + tuple(names) + tuple(slugs),
    ).fetchone()
    if row is None:
        return ""
    return display_name(row["short_effect"])


def localize_nature_text(value: Any) -> str:
    text = str(value or "").strip()
    if not text or has_japanese_text(text):
        return text
    compact = " ".join(text.split())
    match = re.match(r"^([A-Za-z]+)\s*\(([^)]*)\)$", compact)
    if match:
        nature_name = NATURE_LABELS_EN.get(match.group(1), match.group(1))
        details = []
        for token in match.group(2).split(","):
            token = token.strip()
            stat_match = re.match(r"^([A-Za-z ]+)\s*([▲▼↑↓])$", token)
            if not stat_match:
                continue
            stat_name = STAT_TOKEN_LABELS_EN.get(stat_match.group(1).strip(), stat_match.group(1).strip())
            arrow = "↑" if stat_match.group(2) in {"▲", "↑"} else "↓"
            details.append(f"{stat_name}{arrow}")
        return f"{nature_name} ({' / '.join(details)})" if details else nature_name
    return NATURE_LABELS_EN.get(compact, compact)


def _canonical_stat_key(label: Any) -> str | None:
    text = str(label or "").strip()
    if not text:
        return None
    compact = re.sub(r"[\s_/\-]+", "", text).lower()
    compact = compact.replace("specialattack", "spa").replace("specialdefense", "spd")
    compact = compact.replace("spattack", "spa").replace("spdefense", "spd").replace("spdef", "spd")
    return STAT_ALIASES.get(compact)


def parse_point_spread(value: Any) -> dict[str, int]:
    points = {key: 0 for key, _ in STAT_DISPLAY_LABELS}
    text = str(value or "").strip()
    if not text:
        return points
    for part in text.replace("努力値:", "").split("/"):
        token = part.strip()
        match = re.match(r"^([A-Za-z\u3040-\u30ff\u3400-\u9fff]+)\s*\+?\s*(\d+)$", token)
        if not match:
            continue
        stat_key = _canonical_stat_key(match.group(1))
        if not stat_key:
            continue
        points[stat_key] = int(match.group(2))
    return points


def parse_stats_text(value: Any) -> dict[str, int]:
    stats: dict[str, int] = {}
    text = str(value or "").strip()
    if not text:
        return stats
    for part in text.split("/"):
        token = part.strip()
        match = re.match(r"^([A-Za-z\u3040-\u30ff\u3400-\u9fff]+)\s*([0-9]+)", token)
        if not match:
            continue
        stat_key = _canonical_stat_key(match.group(1))
        if not stat_key:
            continue
        stats[stat_key] = int(match.group(2))
    return stats


def _points_to_evs(points: int) -> int:
    if points <= 0:
        return 0
    return max(4, points * 8 - 4)


def derive_stats_from_base(
    *,
    base_stats: dict[str, int | None],
    nature_text: Any,
    points: dict[str, int],
) -> dict[str, int]:
    localized_nature = localize_nature_text(nature_text)
    nature_name = re.sub(r"\s*\(.*$", "", localized_nature).strip() or re.sub(r"\s*\(.*$", "", str(nature_text or "")).strip()
    up_stat, down_stat = NATURE_EFFECTS.get(nature_name, (None, None))
    derived: dict[str, int] = {}
    for stat_key, _label in STAT_DISPLAY_LABELS:
        base_value = base_stats.get(stat_key)
        if base_value is None:
            continue
        ev_value = _points_to_evs(points.get(stat_key, 0))
        iv_component = 31 + (ev_value // 4)
        if stat_key == "hp":
            derived[stat_key] = ((int(base_value) * 2 + iv_component) * 50) // 100 + 60
            continue
        nature_multiplier = 1.0
        if stat_key == up_stat:
            nature_multiplier = 1.1
        elif stat_key == down_stat:
            nature_multiplier = 0.9
        raw_stat = ((int(base_value) * 2 + iv_component) * 50) // 100 + 5
        derived[stat_key] = int(raw_stat * nature_multiplier)
    return derived


def compose_stat_points_text(
    *,
    stats_text: Any,
    ev_spread_text: Any,
    nature_text: Any,
    base_stats: dict[str, int | None],
) -> str | None:
    points = parse_point_spread(ev_spread_text)
    stats = parse_stats_text(stats_text)
    if len(stats) < len(STAT_DISPLAY_LABELS):
        derived = derive_stats_from_base(base_stats=base_stats, nature_text=nature_text, points=points)
        if len(derived) == len(STAT_DISPLAY_LABELS):
            stats = derived
    if len(stats) < len(STAT_DISPLAY_LABELS):
        return str(stats_text or "").strip() or None
    return " / ".join(
        f"{label}{stats[stat_key]}({points[stat_key]})" if points.get(stat_key, 0) > 0 else f"{label}{stats[stat_key]}"
        for stat_key, label in STAT_DISPLAY_LABELS
        if stat_key in stats
    )


def workspace_asset_url(path: Any) -> str:
    relative_path = str(path or "").strip().lstrip("/")
    if not relative_path:
        return ""
    return f"/workspace/{quote(relative_path)}"


def dedupe_highlights(items: list[dict[str, Any]], limit: int = 6) -> list[dict[str, Any]]:
    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in items:
        key = (str(item.get("title") or "").strip(), str(item.get("body") or "").strip())
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
        if len(unique) >= limit:
            break
    return unique


def _render_inline_code_html(text: str) -> str:
    parts: list[str] = []
    cursor = 0
    for match in INLINE_CODE_RE.finditer(text):
        parts.append(escape(text[cursor:match.start()]))
        parts.append(f"<code>{escape(match.group(1))}</code>")
        cursor = match.end()
    parts.append(escape(text[cursor:]))
    return "".join(parts)


def render_inline_markdown(value: Any) -> Markup:
    return Markup(_render_inline_code_html(str(value or "")))


def render_preformatted_markdown(value: Any) -> Markup:
    text = str(value or "")
    return Markup(_render_inline_code_html(text))


def guide_source_priority(source_code: str, source_url: str) -> int:
    code = str(source_code or "").strip()
    if code == "gamewith" or "gamewith.jp" in source_url:
        return 1
    if code == "altema" or "altema.jp" in source_url:
        return 2
    if code == "game8" or "game8.co" in source_url:
        return 3
    return 9


def extract_guide_sections(source_url: str, html: str) -> list[dict[str, Any]]:
    if "gamewith.jp" in source_url:
        return extract_gamewith_sections(html)
    if "game8.co" in source_url:
        return extract_game8_sections(html)
    if "altema.jp" in source_url:
        return extract_altema_sections(html)
    return []


def article_quality_key(article: dict[str, Any]) -> tuple[int, int, int]:
    return (
        int(article.get("build_count") or 0),
        1 if article.get("summary_text") else 0,
        int(article.get("guide_article_id") or 0),
    )


def build_summary_parts(value: Any) -> dict[str, str | None]:
    text = str(value or "").strip()
    if not text:
        return {"stats_text": None, "description_text": None}

    compact = " ".join(text.split())
    if re.search(r"HP\d+", compact) and compact.count("/") >= 3:
        return {"stats_text": compact, "description_text": None}
    return {"stats_text": None, "description_text": compact}


def build_text_parts(stats_value: Any, summary_value: Any) -> dict[str, str | None]:
    stats_text = str(stats_value or "").strip() or None
    summary_text = str(summary_value or "").strip() or None
    if stats_text:
        return {"stats_text": stats_text, "description_text": summary_text}
    return build_summary_parts(summary_text)


def guide_build_is_complete(build: dict[str, Any]) -> bool:
    required_fields = ("held_item_text", "nature_text", "ability_text", "ev_spread_text")
    if any(not str(build.get(field) or "").strip() for field in required_fields):
        return False
    moves = build.get("moves") or []
    return len(moves) >= 4


templates.env.globals["slot_label"] = lambda slot: SLOT_LABELS.get(str(slot), str(slot))
templates.env.globals["has_japanese_text"] = has_japanese_text
templates.env.globals["guide_display_title"] = guide_display_title
templates.env.globals["source_label"] = source_label
templates.env.globals["display_name"] = display_name
templates.env.globals["workspace_asset_url"] = workspace_asset_url
templates.env.globals["document_type_label"] = document_type_label
templates.env.globals["render_inline_markdown"] = render_inline_markdown
templates.env.globals["render_preformatted_markdown"] = render_preformatted_markdown


def get_db_path() -> Path:
    return Path(os.environ.get("POKECHAMP_DB", str(DEFAULT_DB)))


def ensure_database_ready() -> None:
    global _DB_READY
    if _DB_READY:
        return
    with _DB_SETUP_LOCK:
        if _DB_READY:
            return
        conn = connect(get_db_path())
        try:
            initialize_database(conn, SCHEMA_PATH)
            seed_defaults(conn)
            sync_local_team_data(conn, WORKSPACE_ROOT)
        finally:
            conn.close()
        _DB_READY = True


def db_connect():
    ensure_database_ready()
    return connect(get_db_path())


@app.on_event("startup")
def app_startup() -> None:
    ensure_database_ready()


def _row_or_none(row: Any) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _resolve_pokemon_form_id(conn, identifier: str) -> int | None:
    if identifier.isdigit():
        return int(identifier)
    return find_pokemon_form_id(conn, identifier)


def team_member_name_candidates(raw_name: Any) -> list[str]:
    text = str(raw_name or "").strip()
    if not text:
        return []
    candidates = [text]
    candidates.extend(match.group(1).strip() for match in re.finditer(r"[（(]([^（）()]+)[）)]", text))
    without_parentheses = re.sub(r"[（(][^（）()]+[）)]", "", text).strip()
    if without_parentheses:
        candidates.append(without_parentheses)

    unique: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        if candidate and candidate not in seen:
            seen.add(candidate)
            unique.append(candidate)
    return unique


def resolve_team_member_pokemon_form_id(conn: Any, pokemon_form_id: Any, raw_name: Any) -> int | None:
    if pokemon_form_id is not None:
        return int(pokemon_form_id)
    for candidate in team_member_name_candidates(raw_name):
        resolved_id = find_pokemon_form_id(conn, candidate)
        if resolved_id is not None:
            return int(resolved_id)
    return None


def team_member_pokemon_row(conn: Any, pokemon_form_id: int) -> dict[str, Any] | None:
    return _row_or_none(
        conn.execute(
            """
            SELECT pf.id AS pokemon_form_id,
                   pf.name_ja AS pokemon_name_ja,
                   pf.name_en AS pokemon_name_en,
                   pf.national_dex_no,
                   pf.type1,
                   pf.type2,
                   t1.name_ja AS type1_ja,
                   t2.name_ja AS type2_ja
            FROM pokemon_forms pf
            LEFT JOIN types t1 ON t1.slug = pf.type1
            LEFT JOIN types t2 ON t2.slug = pf.type2
            WHERE pf.id = ?
            """,
            (pokemon_form_id,),
        ).fetchone()
    )


def type_icon_path(type_slug: Any) -> str | None:
    slug = str(type_slug or "").strip()
    if slug in TYPE_ICON_SLUGS:
        return f"/static/type-icons/{slug}.png"
    return None


def battle_weakness_groups(conn: Any, pokemon_form_id: Any) -> list[dict[str, Any]]:
    if pokemon_form_id is None:
        return []
    matchups = fetchall_dicts(
        conn,
        """
        SELECT pwp.attacking_type,
               t.name_ja AS attacking_type_ja,
               pwp.multiplier
        FROM pokemon_weakness_profile pwp
        JOIN types t ON t.slug = pwp.attacking_type
        WHERE pwp.pokemon_form_id = ?
          AND pwp.multiplier <> 1
        ORDER BY pwp.multiplier DESC, pwp.attacking_type ASC
        """,
        (int(pokemon_form_id),),
    )
    weakness_groups = group_type_rows(matchups)
    for group in weakness_groups:
        for row in group["rows"]:
            row["icon_path"] = type_icon_path(row["attacking_type"])
    return weakness_groups


def move_category_icon_path(category: Any) -> str:
    slug = str(category or "unknown").strip()
    if slug not in MOVE_CATEGORY_LABELS:
        slug = "unknown"
    if slug == "unknown":
        return f"/static/move-category-icons/{slug}.svg"
    return f"/static/move-category-icons/{slug}.jpg"


def is_stored_power_move(move: dict[str, Any]) -> bool:
    if move.get("power_formula") == "stored_power":
        return True
    names = {
        str(move.get("name") or "").strip().lower(),
        str(move.get("name_ja") or "").strip().lower(),
        str(move.get("name_en") or "").strip().lower(),
        str(move.get("move_name_raw") or "").strip().lower(),
    }
    return "stored power" in names or "アシストパワー" in names


def clamp_stored_power_stage_total(value: Any) -> int:
    try:
        stage_total = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, min(STORED_POWER_MAX_POSITIVE_STAGE_TOTAL, stage_total))


def effective_move_power(move: dict[str, Any], *, positive_stage_total: Any = 0) -> int | None:
    power = move.get("power")
    try:
        power_value = int(power)
    except (TypeError, ValueError):
        return None
    if power_value <= 0:
        return None
    if is_stored_power_move(move):
        return 20 + 20 * clamp_stored_power_stage_total(positive_stage_total)
    return power_value


def move_payload(row: dict[str, Any]) -> dict[str, Any]:
    category = str(row.get("category") or "unknown").strip()
    if category not in MOVE_CATEGORY_LABELS:
        category = "unknown"
    move_type = str(row.get("move_type") or "").strip()
    move = {
        "name": display_name(row.get("name_ja") or row.get("name_en") or row.get("move_name_raw")),
        "name_ja": row.get("name_ja"),
        "name_en": row.get("name_en"),
        "move_name_raw": row.get("move_name_raw"),
    }
    return {
        "name": move["name"],
        "usage_pct": row.get("usage_pct"),
        "power": row.get("power"),
        "power_formula": "stored_power" if is_stored_power_move(move) else None,
        "category": category,
        "move_type": move_type,
        "type_label": row.get("move_type_ja") or move_type,
        "type_icon_path": type_icon_path(move_type) if category != "unknown" else None,
        "category_label": MOVE_CATEGORY_LABELS[category],
        "category_icon_path": move_category_icon_path(category),
        "description": display_name(row.get("short_effect")),
    }


def estimate_move_damage(
    move: dict[str, Any],
    *,
    build_stats_text: Any,
    attacker_types: set[str],
    positive_stage_total: Any = 0,
) -> int | None:
    category = str(move.get("category") or "unknown").strip()
    if category not in {"physical", "special"}:
        return None
    power_value = effective_move_power(move, positive_stage_total=positive_stage_total)
    if power_value is None:
        return None
    stats = parse_stats_text(build_stats_text)
    attack_stat = stats.get("atk" if category == "physical" else "spa")
    if not attack_stat:
        return None
    stab = 1.5 if str(move.get("move_type") or "").strip() in attacker_types else 1.0
    damage = (((22 * power_value * attack_stat) / NEUTRAL_DEFENSE_BENCHMARK) / 50.0) + 2.0
    damage *= stab
    return max(1, int(round(damage)))


def annotate_battle_moves(
    moves: list[dict[str, Any]],
    *,
    build_stats_text: Any,
    attacker_types: set[str],
) -> list[dict[str, Any]]:
    annotated: list[dict[str, Any]] = []
    for move in moves:
        next_move = dict(move)
        if is_stored_power_move(next_move):
            next_move["damage_value"] = None
            next_move["damage_text"] = "変動"
            annotated.append(next_move)
            continue
        damage_value = estimate_move_damage(next_move, build_stats_text=build_stats_text, attacker_types=attacker_types)
        next_move["damage_value"] = damage_value
        next_move["damage_text"] = f"約{damage_value}" if damage_value is not None else ""
        annotated.append(next_move)
    return annotated


def pick_or_first(rows: list[dict[str, Any]], index: int) -> dict[str, Any] | None:
    if not rows:
        return None
    if index < len(rows):
        return rows[index]
    return rows[0]


def compose_meta_move_sets(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    if not rows:
        return []
    patterns = (
        (0, 1, 2, 3),
        (0, 1, 2, 4),
        (0, 1, 3, 4),
    )
    move_sets: list[list[dict[str, Any]]] = []
    for pattern in patterns:
        selected: list[dict[str, Any]] = []
        seen_names: set[str] = set()
        for idx in pattern:
            if idx >= len(rows):
                continue
            row = rows[idx]
            name = str(row.get("name") or "")
            if name in seen_names:
                continue
            selected.append(row)
            seen_names.add(name)
        if not selected:
            selected = rows[: min(4, len(rows))]
        move_sets.append(selected)
    return move_sets


def get_pokemon_payload(identifier: str, format_code: str | None = None) -> dict[str, Any]:
    conn = db_connect()
    try:
        pokemon_form_id = _resolve_pokemon_form_id(conn, identifier)
        if pokemon_form_id is None:
            raise HTTPException(status_code=404, detail="ポケモンが見つかりません")

        pokemon = conn.execute(
            """
            SELECT pf.*, t1.name_ja AS type1_ja, t1.name_en AS type1_en,
                   t2.name_ja AS type2_ja, t2.name_en AS type2_en
            FROM pokemon_forms pf
            LEFT JOIN types t1 ON t1.slug = pf.type1
            LEFT JOIN types t2 ON t2.slug = pf.type2
            WHERE pf.id = ?
            """,
            (pokemon_form_id,),
        ).fetchone()
        if pokemon is None:
            raise HTTPException(status_code=404, detail="ポケモンが見つかりません")

        base_stats_map = {
            "hp": pokemon["base_hp"],
            "atk": pokemon["base_atk"],
            "def": pokemon["base_def"],
            "spa": pokemon["base_spa"],
            "spd": pokemon["base_spd"],
            "spe": pokemon["base_spe"],
        }

        aliases = fetchall_dicts(
            conn,
            """
            SELECT alias_text, alias_source
            FROM pokemon_aliases
            WHERE pokemon_form_id = ?
            ORDER BY alias_source, alias_text
            """,
            (pokemon_form_id,),
        )
        pokemon_data = dict(pokemon)
        pokemon_data["display_name_ja"] = preferred_display_name_ja(pokemon_data, alias_rows=aliases)
        weaknesses = fetchall_dicts(
            conn,
            """
            SELECT pwp.attacking_type, t.name_ja AS attacking_type_ja, t.name_en AS attacking_type_en, pwp.multiplier
            FROM pokemon_weakness_profile pwp
            JOIN types t ON t.slug = pwp.attacking_type
            WHERE pwp.pokemon_form_id = ?
              AND pwp.multiplier > 1
            ORDER BY pwp.multiplier DESC, pwp.attacking_type ASC
            """,
            (pokemon_form_id,),
        )
        resistances = fetchall_dicts(
            conn,
            """
            SELECT pwp.attacking_type, t.name_ja AS attacking_type_ja, t.name_en AS attacking_type_en, pwp.multiplier
            FROM pokemon_weakness_profile pwp
            JOIN types t ON t.slug = pwp.attacking_type
            WHERE pwp.pokemon_form_id = ?
              AND pwp.multiplier < 1
            ORDER BY pwp.multiplier ASC, pwp.attacking_type ASC
            """,
            (pokemon_form_id,),
        )
        abilities = fetchall_dicts(
            conn,
            """
            SELECT a.name_ja, a.name_en, pa.slot, a.short_effect
            FROM pokemon_abilities pa
            JOIN abilities a ON a.id = pa.ability_id
            WHERE pa.pokemon_form_id = ?
            ORDER BY CASE pa.slot WHEN 'ability1' THEN 1 WHEN 'ability2' THEN 2 WHEN 'hidden' THEN 3 ELSE 4 END,
                     a.name_en ASC
            """,
            (pokemon_form_id,),
        )

        snapshot_id = get_latest_snapshot_id(conn, format_code=format_code)
        meta: dict[str, Any] = {"snapshot": None, "moves": [], "items": [], "abilities": [], "spreads": [], "teammates": [], "counters": []}
        if snapshot_id is not None:
            snapshot = conn.execute(
                "SELECT * FROM meta_snapshots WHERE id = ?",
                (snapshot_id,),
            ).fetchone()
            meta["snapshot"] = _row_or_none(snapshot)
            meta["usage"] = _row_or_none(
                conn.execute(
                    "SELECT usage_pct, rank FROM pokemon_usage WHERE snapshot_id = ? AND pokemon_form_id = ?",
                    (snapshot_id, pokemon_form_id),
                ).fetchone()
            )
            meta["moves"] = fetchall_dicts(
                conn,
                """
                SELECT m.name_ja, m.name_en, pmu.usage_pct, pmu.rank
                FROM pokemon_move_usage pmu
                JOIN moves m ON m.id = pmu.move_id
                WHERE pmu.snapshot_id = ? AND pmu.pokemon_form_id = ?
                ORDER BY COALESCE(pmu.rank, 9999), pmu.usage_pct DESC
                LIMIT 12
                """,
                (snapshot_id, pokemon_form_id),
            )
            meta["items"] = fetchall_dicts(
                conn,
                """
                SELECT i.name_ja, i.name_en, piu.usage_pct, piu.rank
                FROM pokemon_item_usage piu
                JOIN items i ON i.id = piu.item_id
                WHERE piu.snapshot_id = ? AND piu.pokemon_form_id = ?
                ORDER BY COALESCE(piu.rank, 9999), piu.usage_pct DESC
                LIMIT 12
                """,
                (snapshot_id, pokemon_form_id),
            )
            meta["abilities"] = fetchall_dicts(
                conn,
                """
                SELECT a.name_ja, a.name_en, pau.usage_pct, pau.rank
                FROM pokemon_ability_usage pau
                JOIN abilities a ON a.id = pau.ability_id
                WHERE pau.snapshot_id = ? AND pau.pokemon_form_id = ?
                ORDER BY COALESCE(pau.rank, 9999), pau.usage_pct DESC
                LIMIT 12
                """,
                (snapshot_id, pokemon_form_id),
            )
            meta["spreads"] = fetchall_dicts(
                conn,
                """
                SELECT nature_text, ev_spread_text, usage_pct, rank
                FROM pokemon_spread_usage
                WHERE snapshot_id = ? AND pokemon_form_id = ?
                ORDER BY COALESCE(rank, 9999), usage_pct DESC
                LIMIT 12
                """,
                (snapshot_id, pokemon_form_id),
            )
            for spread in meta["spreads"]:
                spread["nature_text"] = display_name(spread.get("nature_text"))
                spread["stat_points_text"] = compose_stat_points_text(
                    stats_text=None,
                    ev_spread_text=spread.get("ev_spread_text"),
                    nature_text=spread.get("nature_text"),
                    base_stats=base_stats_map,
                )
            meta["teammates"] = fetchall_dicts(
                conn,
                """
                SELECT pf.name_ja, pf.name_en, pt.usage_pct, pt.rank
                FROM pokemon_teammates pt
                JOIN pokemon_forms pf ON pf.id = pt.teammate_pokemon_form_id
                WHERE pt.snapshot_id = ? AND pt.pokemon_form_id = ?
                ORDER BY COALESCE(pt.rank, 9999), pt.usage_pct DESC
                LIMIT 12
                """,
                (snapshot_id, pokemon_form_id),
            )
            meta["counters"] = fetchall_dicts(
                conn,
                """
                SELECT pf.name_ja, pf.name_en, pc.score, pc.rank, pc.notes
                FROM pokemon_counters pc
                JOIN pokemon_forms pf ON pf.id = pc.counter_pokemon_form_id
                WHERE pc.snapshot_id = ? AND pc.pokemon_form_id = ?
                ORDER BY COALESCE(pc.rank, 9999), pc.score DESC
                LIMIT 12
                """,
                (snapshot_id, pokemon_form_id),
            )

        guides = fetchall_dicts(
            conn,
            """
            SELECT ga.id AS guide_article_id,
                   s.code AS source_code,
                   ga.article_title,
                   ga.source_url,
                   ga.updated_at,
                   ga.summary_text,
                   ga.strengths_text,
                   ga.weaknesses_text,
                   ga.checks_text,
                   gb.id AS guide_build_id,
                   gb.build_name,
                   gb.display_order,
                   gb.held_item_text,
                   gb.nature_text,
                   gb.ev_spread_text,
                   gb.ability_text,
                   gb.stats_text,
                   gb.summary_text AS build_summary_text
            FROM guide_articles ga
            JOIN sources s ON s.id = ga.source_id
            LEFT JOIN guide_builds gb ON gb.guide_article_id = ga.id
            WHERE COALESCE(gb.pokemon_form_id, ga.pokemon_form_id) = ?
              AND s.code IN ('gamewith', 'game8', 'altema')
            ORDER BY CASE s.code
                       WHEN 'gamewith' THEN 1
                       WHEN 'altema' THEN 2
                       WHEN 'game8' THEN 3
                       ELSE 9
                     END ASC,
                     ga.updated_at DESC,
                     ga.id DESC,
                     gb.display_order ASC
            """,
            (pokemon_form_id,),
        )
        build_moves = fetchall_dicts(
            conn,
            """
            SELECT gbm.guide_build_id, gbm.display_order, gbm.move_name_raw, m.name_en, m.name_ja
            FROM guide_build_moves gbm
            LEFT JOIN moves m ON m.id = gbm.move_id
            WHERE gbm.guide_build_id IN (
              SELECT id FROM guide_builds WHERE pokemon_form_id = ? OR pokemon_name_raw = ?
            )
            ORDER BY gbm.guide_build_id ASC, gbm.display_order ASC
            """,
            (pokemon_form_id, pokemon["name_en"]),
        )
        moves_by_build: dict[int, list[dict[str, Any]]] = {}
        for row in build_moves:
            moves_by_build.setdefault(int(row["guide_build_id"]), []).append(row)

        grouped_guides: list[dict[str, Any]] = []
        article_index: dict[int, dict[str, Any]] = {}
        for row in guides:
            article_id = int(row["guide_article_id"])
            article = article_index.get(article_id)
            if article is None:
                article = {
                    "guide_article_id": article_id,
                    "source_code": row["source_code"],
                    "source_priority": guide_source_priority(str(row["source_code"] or ""), str(row["source_url"] or "")),
                    "article_title": row["article_title"],
                    "source_url": row["source_url"],
                    "updated_at": row["updated_at"],
                    "summary_text": row["summary_text"],
                    "strengths_text": row["strengths_text"],
                    "weaknesses_text": row["weaknesses_text"],
                    "checks_text": row["checks_text"],
                    "build_count": 0,
                    "builds": [],
                    "build": None,
                }
                article_index[article_id] = article
                grouped_guides.append(article)
            if row["guide_build_id"] is None:
                continue
            summary_parts = build_text_parts(row.get("stats_text"), row["build_summary_text"])
            build = {
                "guide_build_id": row["guide_build_id"],
                "build_name": display_name(row["build_name"]),
                "held_item_text": display_name(row["held_item_text"]),
                "nature_text": display_name(row["nature_text"]),
                "ev_spread_text": row["ev_spread_text"],
                "ability_text": display_name(row["ability_text"]),
                "summary_text": row["build_summary_text"],
                "stats_text": summary_parts["stats_text"],
                "stat_points_text": compose_stat_points_text(
                    stats_text=summary_parts["stats_text"],
                    ev_spread_text=row["ev_spread_text"],
                    nature_text=row["nature_text"],
                    base_stats=base_stats_map,
                ),
                "description_text": summary_parts["description_text"],
                "moves": moves_by_build.get(int(row["guide_build_id"]), []),
            }
            article["builds"].append(build)
        for article in grouped_guides:
            article["builds"] = [build for build in article["builds"] if guide_build_is_complete(build)]
            article["build_count"] = len(article["builds"])
            article["build"] = article["builds"][0] if article["builds"] else None

        best_by_source: dict[str, dict[str, Any]] = {}
        for article in grouped_guides:
            source_key = str(article.get("source_code") or article.get("source_url") or article.get("guide_article_id"))
            current = best_by_source.get(source_key)
            if current is None or article_quality_key(article) > article_quality_key(current):
                best_by_source[source_key] = article
        grouped_guides = sorted(
            best_by_source.values(),
            key=lambda article: (
                int(article.get("source_priority") or 9),
                -(int(article.get("build_count") or 0)),
                -(int(article.get("guide_article_id") or 0)),
            ),
        )

        meta["has_any"] = bool(
            meta.get("snapshot")
            or meta.get("usage")
            or meta.get("moves")
            or meta.get("items")
            or meta.get("abilities")
            or meta.get("spreads")
            or meta.get("teammates")
            or meta.get("counters")
        )

        return {
            "pokemon": pokemon_data,
            "aliases": aliases,
            "weaknesses": weaknesses,
            "weakness_groups": group_type_rows(weaknesses),
            "resistances": resistances,
            "resistance_groups": group_type_rows(resistances),
            "abilities": abilities,
            "meta": meta,
            "guides": grouped_guides,
        }
    finally:
        conn.close()


def get_guide_payload(guide_article_id: int) -> dict[str, Any]:
    conn = db_connect()
    try:
        article = conn.execute(
            """
            SELECT ga.*,
                   pf.name_ja,
                   pf.name_en
            FROM guide_articles ga
            LEFT JOIN pokemon_forms pf ON pf.id = ga.pokemon_form_id
            WHERE ga.id = ?
            """,
            (guide_article_id,),
        ).fetchone()
        if article is None:
            raise HTTPException(status_code=404, detail="ガイドが見つかりません")

        base_stats_map = {key: None for key, _label in STAT_DISPLAY_LABELS}
        if article["pokemon_form_id"] is not None:
            base_stats_row = conn.execute(
                """
                SELECT base_hp, base_atk, base_def, base_spa, base_spd, base_spe
                FROM pokemon_forms
                WHERE id = ?
                """,
                (article["pokemon_form_id"],),
            ).fetchone()
            if base_stats_row is not None:
                base_stats_map = {
                    "hp": base_stats_row["base_hp"],
                    "atk": base_stats_row["base_atk"],
                    "def": base_stats_row["base_def"],
                    "spa": base_stats_row["base_spa"],
                    "spd": base_stats_row["base_spd"],
                    "spe": base_stats_row["base_spe"],
                }

        raw_document = conn.execute(
            """
            SELECT rd.id, rd.body, rd.content_type, rd.fetched_at
            FROM raw_documents rd
            WHERE rd.url = ?
              AND rd.source_id = ?
            ORDER BY rd.fetched_at DESC, rd.id DESC
            LIMIT 1
            """,
            (article["source_url"], article["source_id"]),
        ).fetchone()
        if raw_document is None:
            raise HTTPException(status_code=404, detail="ローカル保存済みガイドが見つかりません")

        builds = fetchall_dicts(
            conn,
            """
            SELECT gb.id AS guide_build_id,
                   gb.build_name,
                   gb.display_order,
                   gb.held_item_text,
                   gb.nature_text,
                   gb.ev_spread_text,
                   gb.ability_text,
                   gb.stats_text,
                   gb.summary_text
            FROM guide_builds gb
            WHERE gb.guide_article_id = ?
            ORDER BY gb.display_order ASC, gb.id ASC
            """,
            (guide_article_id,),
        )
        build_moves = fetchall_dicts(
            conn,
            """
            SELECT gbm.guide_build_id,
                   gbm.display_order,
                   gbm.move_name_raw,
                   m.name_ja,
                   m.name_en
            FROM guide_build_moves gbm
            LEFT JOIN moves m ON m.id = gbm.move_id
            WHERE gbm.guide_build_id IN (
              SELECT id FROM guide_builds WHERE guide_article_id = ?
            )
            ORDER BY gbm.guide_build_id ASC, gbm.display_order ASC
            """,
            (guide_article_id,),
        )
        moves_by_build: dict[int, list[dict[str, Any]]] = {}
        for row in build_moves:
            moves_by_build.setdefault(int(row["guide_build_id"]), []).append(row)
        visible_builds: list[dict[str, Any]] = []
        for build in builds:
            summary_parts = build_text_parts(build.get("stats_text"), build.get("summary_text"))
            build["moves"] = moves_by_build.get(int(build["guide_build_id"]), [])
            build["build_name"] = display_name(build.get("build_name"))
            build["held_item_text"] = display_name(build.get("held_item_text"))
            build["nature_text"] = display_name(build.get("nature_text"))
            build["ability_text"] = display_name(build.get("ability_text"))
            build["stats_text"] = summary_parts["stats_text"]
            build["stat_points_text"] = compose_stat_points_text(
                stats_text=summary_parts["stats_text"],
                ev_spread_text=build.get("ev_spread_text"),
                nature_text=build.get("nature_text"),
                base_stats=base_stats_map,
            )
            build["description_text"] = summary_parts["description_text"]
            if guide_build_is_complete(build):
                visible_builds.append(build)

        sections = extract_guide_sections(str(article["source_url"] or ""), str(raw_document["body"] or ""))
        return {
            "article": dict(article),
            "raw_document": dict(raw_document),
            "builds": visible_builds,
            "sections": sections,
        }
    finally:
        conn.close()


def get_battle_pokemon_payload(identifier: str) -> dict[str, Any]:
    conn = db_connect()
    try:
        pokemon_form_id = _resolve_pokemon_form_id(conn, identifier)
        if pokemon_form_id is None:
            raise HTTPException(status_code=404, detail="ポケモンが見つかりません")

        pokemon = conn.execute(
            """
            SELECT pf.*,
                   t1.name_ja AS type1_ja,
                   t2.name_ja AS type2_ja
            FROM pokemon_forms pf
            LEFT JOIN types t1 ON t1.slug = pf.type1
            LEFT JOIN types t2 ON t2.slug = pf.type2
            WHERE pf.id = ?
            """,
            (pokemon_form_id,),
        ).fetchone()
        if pokemon is None:
            raise HTTPException(status_code=404, detail="ポケモンが見つかりません")

        base_stats_map = {
            "hp": pokemon["base_hp"],
            "atk": pokemon["base_atk"],
            "def": pokemon["base_def"],
            "spa": pokemon["base_spa"],
            "spd": pokemon["base_spd"],
            "spe": pokemon["base_spe"],
        }

        weakness_groups = battle_weakness_groups(conn, pokemon_form_id)

        abilities = fetchall_dicts(
            conn,
            """
            SELECT a.name_ja, a.name_en, pa.slot, a.short_effect
            FROM pokemon_abilities pa
            JOIN abilities a ON a.id = pa.ability_id
            WHERE pa.pokemon_form_id = ?
            ORDER BY CASE pa.slot WHEN 'ability1' THEN 1 WHEN 'ability2' THEN 2 WHEN 'hidden' THEN 3 ELSE 4 END,
                     a.name_en ASC
            """,
            (pokemon_form_id,),
        )
        aliases = fetchall_dicts(
            conn,
            """
            SELECT alias_text, alias_source
            FROM pokemon_aliases
            WHERE pokemon_form_id = ?
            ORDER BY alias_source ASC, alias_text ASC
            """,
            (pokemon_form_id,),
        )
        display_name_ja = preferred_display_name_ja(dict(pokemon), alias_rows=aliases)

        guide_rows = fetchall_dicts(
            conn,
            """
            SELECT ga.id AS guide_article_id,
                   ga.source_url,
                   ga.updated_at,
                   gb.id AS guide_build_id,
                   gb.build_name,
                   gb.display_order,
                   gb.held_item_text,
                   gb.nature_text,
                   gb.ev_spread_text,
                   gb.ability_text,
                   gb.stats_text,
                   gb.summary_text
            FROM guide_builds gb
            JOIN guide_articles ga ON ga.id = gb.guide_article_id
            JOIN sources s ON s.id = ga.source_id
            WHERE (
                    gb.pokemon_form_id = ?
                 OR lower(gb.pokemon_name_raw) = lower(?)
                 OR gb.pokemon_name_raw = ?
                  )
              AND s.code IN ('gamewith', 'game8', 'altema')
            ORDER BY CASE s.code
                       WHEN 'gamewith' THEN 1
                       WHEN 'altema' THEN 2
                       WHEN 'game8' THEN 3
                       ELSE 9
                     END ASC,
                     ga.updated_at DESC,
                     ga.id DESC,
                     gb.display_order ASC,
                     gb.id ASC
            LIMIT 9
            """,
            (pokemon_form_id, pokemon["name_en"], pokemon["name_ja"]),
        )
        guide_build_moves = fetchall_dicts(
            conn,
            """
            SELECT gbm.guide_build_id,
                   gbm.display_order,
                   gbm.move_name_raw,
                   COALESCE(
                     (
                       SELECT mm.name_ja
                       FROM moves mm
                       WHERE (
                         lower(mm.name_en) = lower(gbm.move_name_raw)
                         OR mm.name_ja = gbm.move_name_raw
                         OR mm.slug = lower(replace(gbm.move_name_raw, ' ', '-'))
                       )
                         AND COALESCE(mm.category, 'unknown') <> 'unknown'
                       LIMIT 1
                     ),
                     m.name_ja
                   ) AS name_ja,
                   COALESCE(
                     (
                       SELECT mm.name_en
                       FROM moves mm
                       WHERE (
                         lower(mm.name_en) = lower(gbm.move_name_raw)
                         OR mm.name_ja = gbm.move_name_raw
                         OR mm.slug = lower(replace(gbm.move_name_raw, ' ', '-'))
                       )
                         AND COALESCE(mm.category, 'unknown') <> 'unknown'
                       LIMIT 1
                     ),
                     m.name_en
                   ) AS name_en,
                   COALESCE(
                     (
                       SELECT mm.category
                       FROM moves mm
                       WHERE (
                         lower(mm.name_en) = lower(gbm.move_name_raw)
                         OR mm.name_ja = gbm.move_name_raw
                         OR mm.slug = lower(replace(gbm.move_name_raw, ' ', '-'))
                       )
                         AND COALESCE(mm.category, 'unknown') <> 'unknown'
                       LIMIT 1
                     ),
                     m.category
                   ) AS category,
                   COALESCE(
                     (
                       SELECT mm.move_type
                       FROM moves mm
                       WHERE (
                         lower(mm.name_en) = lower(gbm.move_name_raw)
                         OR mm.name_ja = gbm.move_name_raw
                         OR mm.slug = lower(replace(gbm.move_name_raw, ' ', '-'))
                       )
                         AND COALESCE(mm.category, 'unknown') <> 'unknown'
                       LIMIT 1
                     ),
                     m.move_type
                   ) AS move_type,
                   COALESCE(
                     (
                       SELECT mm.short_effect
                       FROM moves mm
                       WHERE (
                         lower(mm.name_en) = lower(gbm.move_name_raw)
                         OR mm.name_ja = gbm.move_name_raw
                         OR mm.slug = lower(replace(gbm.move_name_raw, ' ', '-'))
                       )
                         AND COALESCE(mm.category, 'unknown') <> 'unknown'
                       LIMIT 1
                     ),
                     m.short_effect
                   ) AS short_effect,
                   COALESCE(
                     (
                       SELECT mm.power
                       FROM moves mm
                       WHERE (
                         lower(mm.name_en) = lower(gbm.move_name_raw)
                         OR mm.name_ja = gbm.move_name_raw
                         OR mm.slug = lower(replace(gbm.move_name_raw, ' ', '-'))
                       )
                         AND COALESCE(mm.category, 'unknown') <> 'unknown'
                       LIMIT 1
                     ),
                     m.power
                   ) AS power,
                   t.name_ja AS move_type_ja
            FROM guide_build_moves gbm
            LEFT JOIN moves m ON m.id = gbm.move_id
            LEFT JOIN types t ON t.slug = COALESCE(
              (
                SELECT mm.move_type
                FROM moves mm
                WHERE (
                  lower(mm.name_en) = lower(gbm.move_name_raw)
                  OR mm.name_ja = gbm.move_name_raw
                  OR mm.slug = lower(replace(gbm.move_name_raw, ' ', '-'))
                )
                  AND COALESCE(mm.category, 'unknown') <> 'unknown'
                LIMIT 1
              ),
              m.move_type
            )
            WHERE gbm.guide_build_id IN (
              SELECT id
              FROM guide_builds
              WHERE pokemon_form_id = ?
                 OR lower(pokemon_name_raw) = lower(?)
                 OR pokemon_name_raw = ?
            )
            ORDER BY gbm.guide_build_id ASC, gbm.display_order ASC
            """,
            (pokemon_form_id, pokemon["name_en"], pokemon["name_ja"]),
        )
        guide_moves_by_build: dict[int, list[dict[str, Any]]] = {}
        for row in guide_build_moves:
            guide_moves_by_build.setdefault(int(row["guide_build_id"]), []).append(move_payload(row))

            guide_builds: list[dict[str, Any]] = []
        seen_guide_build_ids: set[int] = set()
        attacker_types = {slug for slug in (pokemon["type1"], pokemon["type2"]) if slug}
        for row in guide_rows:
            guide_build_id = int(row["guide_build_id"])
            if guide_build_id in seen_guide_build_ids:
                continue
            seen_guide_build_ids.add(guide_build_id)
            held_item_text = display_name(row["held_item_text"])
            held_item_description = lookup_item_description(conn, row["held_item_text"], held_item_text)
            ability_text = display_name(row["ability_text"])
            ability_description = lookup_ability_description(conn, row["ability_text"], ability_text)
            nature_text = display_name(row["nature_text"])
            summary_parts = build_text_parts(row.get("stats_text"), row["summary_text"])
            stat_points_text = compose_stat_points_text(
                stats_text=summary_parts["stats_text"],
                ev_spread_text=row["ev_spread_text"],
                nature_text=nature_text,
                base_stats=base_stats_map,
            )
            guide_builds.append(
                {
                    "build_id": guide_build_id,
                    "title": display_name(row["build_name"]) or "育成論",
                    "source_kind": "guide",
                    "source_label": f"{source_label(str(row['source_url'] or ''))} 育成論",
                    "source_url": row["source_url"],
                    "updated_at": row["updated_at"],
                    "held_item_text": held_item_text,
                    "held_item_description": held_item_description,
                    "ability_text": ability_text,
                    "ability_description": ability_description,
                    "nature_text": nature_text,
                    "ev_spread_text": row["ev_spread_text"],
                    "stats_text": summary_parts["stats_text"],
                    "stat_points_text": stat_points_text,
                    "description_text": summary_parts["description_text"],
                    "moves": annotate_battle_moves(
                        guide_moves_by_build.get(guide_build_id, []),
                        build_stats_text=stat_points_text or summary_parts["stats_text"],
                        attacker_types=attacker_types,
                    ),
                    "summary_tags": [tag for tag in (held_item_text, ability_text, nature_text) if tag],
                    "note": "Pokemon Champions の日本語育成記事から取得",
                }
            )
        guide_builds = [build for build in guide_builds if guide_build_is_complete(build)]

        snapshot_id = get_latest_snapshot_id(conn, format_code=BATTLE_SNAPSHOT_FORMAT_CODE)
        meta_snapshot = (
            _row_or_none(
                conn.execute(
                    "SELECT * FROM meta_snapshots WHERE id = ?",
                    (snapshot_id,),
                ).fetchone()
            )
            if snapshot_id is not None
            else None
        )

        meta_builds: list[dict[str, Any]] = []
        if snapshot_id is not None:
            meta_items = fetchall_dicts(
                conn,
                """
                SELECT i.name_ja, i.name_en, piu.usage_pct, piu.rank
                FROM pokemon_item_usage piu
                JOIN items i ON i.id = piu.item_id
                WHERE piu.snapshot_id = ? AND piu.pokemon_form_id = ?
                ORDER BY COALESCE(piu.rank, 9999), piu.usage_pct DESC
                LIMIT 3
                """,
                (snapshot_id, pokemon_form_id),
            )
            meta_abilities = fetchall_dicts(
                conn,
                """
                SELECT a.name_ja, a.name_en, a.short_effect, pau.usage_pct, pau.rank
                FROM pokemon_ability_usage pau
                JOIN abilities a ON a.id = pau.ability_id
                WHERE pau.snapshot_id = ? AND pau.pokemon_form_id = ?
                ORDER BY COALESCE(pau.rank, 9999), pau.usage_pct DESC
                LIMIT 3
                """,
                (snapshot_id, pokemon_form_id),
            )
            meta_spreads = fetchall_dicts(
                conn,
                """
                SELECT nature_text, ev_spread_text, usage_pct, rank
                FROM pokemon_spread_usage
                WHERE snapshot_id = ? AND pokemon_form_id = ?
                ORDER BY COALESCE(rank, 9999), usage_pct DESC
                LIMIT 3
                """,
                (snapshot_id, pokemon_form_id),
            )
            meta_moves = [
                move_payload(row)
                for row in fetchall_dicts(
                    conn,
                    """
                    SELECT m.name_ja,
                           m.name_en,
                           pmu.usage_pct,
                           pmu.rank,
                           m.category,
                           m.move_type,
                           m.power,
                           m.short_effect,
                           t.name_ja AS move_type_ja
                    FROM pokemon_move_usage pmu
                    JOIN moves m ON m.id = pmu.move_id
                    LEFT JOIN types t ON t.slug = m.move_type
                    WHERE pmu.snapshot_id = ? AND pmu.pokemon_form_id = ?
                    ORDER BY COALESCE(pmu.rank, 9999), pmu.usage_pct DESC
                    LIMIT 6
                    """,
                    (snapshot_id, pokemon_form_id),
                )
            ]
            move_sets = compose_meta_move_sets(meta_moves)

            for idx in range(3):
                item_row = pick_or_first(meta_items, idx)
                ability_row = pick_or_first(meta_abilities, idx)
                spread_row = pick_or_first(meta_spreads, idx)
                moves = move_sets[idx] if idx < len(move_sets) else []
                if not any((item_row, ability_row, spread_row, moves)):
                    continue

                held_item_text = display_name(
                    (item_row or {}).get("name_ja") or (item_row or {}).get("name_en")
                )
                held_item_description = lookup_item_description(
                    conn,
                    (item_row or {}).get("name_ja"),
                    (item_row or {}).get("name_en"),
                    held_item_text,
                )
                ability_text = display_name(
                    (ability_row or {}).get("name_ja") or (ability_row or {}).get("name_en")
                )
                ability_description = display_name(
                    (ability_row or {}).get("short_effect")
                ) or lookup_ability_description(
                    conn,
                    (ability_row or {}).get("name_ja"),
                    (ability_row or {}).get("name_en"),
                    ability_text,
                )
                nature_text = display_name((spread_row or {}).get("nature_text"))
                stat_points_text = compose_stat_points_text(
                    stats_text=None,
                    ev_spread_text=(spread_row or {}).get("ev_spread_text"),
                    nature_text=nature_text,
                    base_stats=base_stats_map,
                )
                usage_hints = [
                    text
                    for text in (
                        (
                            f"持ち物 {item_row['usage_pct']}%"
                            if item_row is not None and item_row.get("usage_pct") is not None
                            else None
                        ),
                        (
                            f"特性 {ability_row['usage_pct']}%"
                            if ability_row is not None and ability_row.get("usage_pct") is not None
                            else None
                        ),
                        (
                            f"配分 {spread_row['usage_pct']}%"
                            if spread_row is not None and spread_row.get("usage_pct") is not None
                            else None
                        ),
                    )
                    if text
                ]
                meta_builds.append(
                    {
                        "build_id": f"meta-{pokemon_form_id}-{idx}",
                        "title": f"メタ傾向 {idx + 1}",
                        "source_kind": "meta",
                        "source_label": "Champions メタ",
                        "source_url": (meta_snapshot or {}).get("source_url"),
                        "updated_at": (meta_snapshot or {}).get("observed_at"),
                        "held_item_text": held_item_text,
                        "held_item_description": held_item_description,
                        "ability_text": ability_text,
                        "ability_description": ability_description,
                        "nature_text": nature_text,
                        "ev_spread_text": (spread_row or {}).get("ev_spread_text"),
                        "stats_text": None,
                        "stat_points_text": stat_points_text,
                        "moves": annotate_battle_moves(
                            moves,
                            build_stats_text=stat_points_text,
                            attacker_types=attacker_types,
                        ),
                        "summary_tags": [tag for tag in (held_item_text, ability_text, nature_text) if tag],
                        "note": "Pikalytics championspreview の採用率上位から再構成",
                        "usage_hints": usage_hints,
                    }
                )

        builds = guide_builds[:4]
        if len(builds) < 4:
            builds.extend(meta_builds[: 4 - len(builds)])

        return {
            "pokemon": {
                "id": int(pokemon["id"]),
                "name_ja": pokemon["name_ja"],
                "display_name_ja": display_name_ja,
                "name_en": pokemon["name_en"],
                "national_dex_no": pokemon["national_dex_no"],
                "detail_url": f"/pokemon/{pokemon['id']}",
                "types": [
                    {
                        "slug": pokemon["type1"],
                        "label": pokemon["type1_ja"],
                        "icon_path": type_icon_path(pokemon["type1"]),
                    },
                    *(
                        [
                            {
                                "slug": pokemon["type2"],
                                "label": pokemon["type2_ja"],
                                "icon_path": type_icon_path(pokemon["type2"]),
                            }
                        ]
                        if pokemon["type2"]
                        else []
                    ),
                ],
                "base_stats": [
                    {"label": "HP", "value": pokemon["base_hp"]},
                    {"label": "A", "value": pokemon["base_atk"]},
                    {"label": "B", "value": pokemon["base_def"]},
                    {"label": "C", "value": pokemon["base_spa"]},
                    {"label": "D", "value": pokemon["base_spd"]},
                    {"label": "S", "value": pokemon["base_spe"]},
                ],
            },
            "abilities": [
                {
                    "name": display_name(row["name_ja"] or row["name_en"]),
                    "slot": SLOT_LABELS.get(str(row["slot"]), str(row["slot"])),
                    "description": display_name(row.get("short_effect"))
                    or lookup_ability_description(conn, row["name_ja"], row["name_en"]),
                }
                for row in abilities
            ],
            "weakness_groups": weakness_groups,
            "builds": builds,
            "empty_message": (
                None
                if builds
                else "Pokemon Champions 用の育成論・メタがまだローカル DB にありません。"
            ),
            "data_sources": {
                "has_guides": bool(guide_builds),
                "has_meta": snapshot_id is not None and bool(meta_builds),
                "snapshot_observed_at": (meta_snapshot or {}).get("observed_at"),
            },
        }
    finally:
        conn.close()


def _battle_member_move_rows(conn: Any, team_build_id: int) -> list[dict[str, Any]]:
    return fetchall_dicts(
        conn,
        """
        SELECT tmm.team_build_member_id,
               tmm.display_order,
               tmm.move_name_raw,
               tmm.pp_text,
               COALESCE(
                 (
                   SELECT mm.name_ja
                   FROM moves mm
                   WHERE (
                     lower(mm.name_en) = lower(tmm.move_name_raw)
                     OR mm.name_ja = tmm.move_name_raw
                     OR mm.slug = lower(replace(tmm.move_name_raw, ' ', '-'))
                   )
                     AND COALESCE(mm.category, 'unknown') <> 'unknown'
                   ORDER BY mm.id ASC
                   LIMIT 1
                 ),
                 m.name_ja,
                 tmm.move_name_raw
               ) AS name_ja,
               COALESCE(
                 (
                   SELECT mm.name_en
                   FROM moves mm
                   WHERE (
                     lower(mm.name_en) = lower(tmm.move_name_raw)
                     OR mm.name_ja = tmm.move_name_raw
                     OR mm.slug = lower(replace(tmm.move_name_raw, ' ', '-'))
                   )
                     AND COALESCE(mm.category, 'unknown') <> 'unknown'
                   ORDER BY mm.id ASC
                   LIMIT 1
                 ),
                 m.name_en,
                 tmm.move_name_raw
               ) AS name_en,
               COALESCE(
                 (
                   SELECT mm.category
                   FROM moves mm
                   WHERE (
                     lower(mm.name_en) = lower(tmm.move_name_raw)
                     OR mm.name_ja = tmm.move_name_raw
                     OR mm.slug = lower(replace(tmm.move_name_raw, ' ', '-'))
                   )
                     AND COALESCE(mm.category, 'unknown') <> 'unknown'
                   ORDER BY mm.id ASC
                   LIMIT 1
                 ),
                 m.category,
                 'unknown'
               ) AS category,
               COALESCE(
                 (
                   SELECT mm.move_type
                   FROM moves mm
                   WHERE (
                     lower(mm.name_en) = lower(tmm.move_name_raw)
                     OR mm.name_ja = tmm.move_name_raw
                     OR mm.slug = lower(replace(tmm.move_name_raw, ' ', '-'))
                   )
                     AND COALESCE(mm.category, 'unknown') <> 'unknown'
                   ORDER BY mm.id ASC
                   LIMIT 1
                 ),
                 m.move_type,
                 ''
               ) AS move_type,
               COALESCE(
                 (
                   SELECT mm.short_effect
                   FROM moves mm
                   WHERE (
                     lower(mm.name_en) = lower(tmm.move_name_raw)
                     OR mm.name_ja = tmm.move_name_raw
                     OR mm.slug = lower(replace(tmm.move_name_raw, ' ', '-'))
                   )
                     AND COALESCE(mm.category, 'unknown') <> 'unknown'
                   ORDER BY mm.id ASC
                   LIMIT 1
                 ),
                 m.short_effect
               ) AS short_effect,
               COALESCE(
                 (
                   SELECT mm.power
                   FROM moves mm
                   WHERE (
                     lower(mm.name_en) = lower(tmm.move_name_raw)
                     OR mm.name_ja = tmm.move_name_raw
                     OR mm.slug = lower(replace(tmm.move_name_raw, ' ', '-'))
                   )
                     AND COALESCE(mm.category, 'unknown') <> 'unknown'
                   ORDER BY mm.id ASC
                   LIMIT 1
                 ),
                 m.power
               ) AS power,
               t.name_ja AS move_type_ja
        FROM team_build_member_moves tmm
        LEFT JOIN moves m ON m.id = tmm.move_id
        LEFT JOIN types t ON t.slug = COALESCE(
          (
            SELECT mm.move_type
            FROM moves mm
            WHERE (
              lower(mm.name_en) = lower(tmm.move_name_raw)
              OR mm.name_ja = tmm.move_name_raw
              OR mm.slug = lower(replace(tmm.move_name_raw, ' ', '-'))
            )
              AND COALESCE(mm.category, 'unknown') <> 'unknown'
            ORDER BY mm.id ASC
            LIMIT 1
          ),
          m.move_type
        )
        WHERE tmm.team_build_member_id IN (
          SELECT id FROM team_build_members WHERE team_build_id = ?
        )
        ORDER BY tmm.team_build_member_id ASC, tmm.display_order ASC
        """,
        (team_build_id,),
    )


def get_battle_team_payload(team_slug: str) -> dict[str, Any]:
    conn = db_connect()
    try:
        team = get_team_build(conn, team_slug)
        if team is None:
            raise HTTPException(status_code=404, detail="構築が見つかりません")

        member_rows = fetchall_dicts(
            conn,
            """
            SELECT tm.*,
                   pf.name_ja AS pokemon_name_ja,
                   pf.name_en AS pokemon_name_en,
                   pf.national_dex_no,
                   pf.type1,
                   pf.type2,
                   t1.name_ja AS type1_ja,
                   t2.name_ja AS type2_ja
            FROM team_build_members tm
            LEFT JOIN pokemon_forms pf ON pf.id = tm.pokemon_form_id
            LEFT JOIN types t1 ON t1.slug = pf.type1
            LEFT JOIN types t2 ON t2.slug = pf.type2
            WHERE tm.team_build_id = ?
            ORDER BY tm.slot_no ASC
            """,
            (int(team["id"]),),
        )
        move_rows_by_member: dict[int, list[dict[str, Any]]] = {}
        for row in _battle_member_move_rows(conn, int(team["id"])):
            move_rows_by_member.setdefault(int(row["team_build_member_id"]), []).append(row)

        members: list[dict[str, Any]] = []
        for row in member_rows:
            row_data = dict(row)
            pokemon_form_id = resolve_team_member_pokemon_form_id(
                conn,
                row_data.get("pokemon_form_id"),
                row_data.get("pokemon_name_raw"),
            )
            if pokemon_form_id is not None and not row_data.get("type1"):
                resolved_pokemon = team_member_pokemon_row(conn, pokemon_form_id)
                if resolved_pokemon:
                    row_data.update(resolved_pokemon)

            type_slugs = [slug for slug in (row_data.get("type1"), row_data.get("type2")) if slug]
            moves = [
                {
                    **move_payload(move_row),
                    "pp_text": display_name(move_row.get("pp_text")),
                    "raw_name": display_name(move_row.get("move_name_raw")),
                    "display_order": move_row.get("display_order"),
                }
                for move_row in move_rows_by_member.get(int(row_data["id"]), [])
            ]
            stat_points_text = display_name(row_data.get("display_stats_text"))
            member_name = display_name(row_data.get("pokemon_name_raw"))
            display_name_ja = display_name(row_data.get("pokemon_name_ja") or row_data.get("pokemon_name_raw"))
            members.append(
                {
                    "member_id": int(row_data["id"]),
                    "slot_no": int(row_data["slot_no"]),
                    "weakness_groups": battle_weakness_groups(conn, pokemon_form_id),
                    "pokemon": {
                        "id": int(pokemon_form_id) if pokemon_form_id is not None else None,
                        "name_ja": display_name_ja,
                        "display_name_ja": member_name or display_name_ja,
                        "name_en": row_data.get("pokemon_name_en"),
                        "national_dex_no": row_data.get("national_dex_no"),
                        "types": [
                            {
                                "slug": row_data.get("type1"),
                                "label": row_data.get("type1_ja"),
                                "icon_path": type_icon_path(row_data.get("type1")),
                            },
                            *(
                                [
                                    {
                                        "slug": row_data.get("type2"),
                                        "label": row_data.get("type2_ja"),
                                        "icon_path": type_icon_path(row_data.get("type2")),
                                    }
                                ]
                                if row_data.get("type2")
                                else []
                            ),
                        ],
                    },
                    "build": {
                        "build_id": f"team-member-{row_data['id']}",
                        "title": "育成論1",
                        "source_kind": "team",
                        "source_label": "自分の構築",
                        "held_item_text": display_name(row_data.get("held_item_text")),
                        "ability_text": display_name(row_data.get("ability_text")),
                        "ability_description": lookup_ability_description(conn, row_data.get("ability_text")),
                        "nature_text": display_name(row_data.get("nature_text")),
                        "base_stats_text": display_name(row_data.get("base_stats_text")),
                        "stat_points_text": stat_points_text,
                        "right_value_text": display_name(row_data.get("right_value_text")),
                        "stats": parse_stats_text(stat_points_text),
                        "moves": annotate_battle_moves(
                            moves,
                            build_stats_text=stat_points_text,
                            attacker_types=set(str(slug) for slug in type_slugs),
                        ),
                        "note": display_name(row_data.get("notes_text")),
                    },
                }
            )

        return {
            "team": {
                "id": int(team["id"]),
                "slug": team["slug"],
                "name": team["name"],
                "member_count": team.get("member_count"),
            },
            "members": members,
        }
    finally:
        conn.close()


@app.get("/health")
def health() -> dict[str, Any]:
    db_path = get_db_path()
    conn = db_connect()
    try:
        pokemon_count = conn.execute("SELECT COUNT(*) AS c FROM pokemon_forms").fetchone()["c"]
        snapshot_count = conn.execute("SELECT COUNT(*) AS c FROM meta_snapshots").fetchone()["c"]
        guide_count = conn.execute("SELECT COUNT(*) AS c FROM guide_articles").fetchone()["c"]
        team_count = conn.execute("SELECT COUNT(*) AS c FROM team_builds").fetchone()["c"]
        review_count = conn.execute(
            "SELECT COUNT(*) AS c FROM team_build_documents WHERE document_type = 'battle_review'"
        ).fetchone()["c"]
        note_count = conn.execute(
            "SELECT COUNT(*) AS c FROM team_build_documents WHERE document_type IN ('cumulative_notes', 'matchup_memo', 'note')"
        ).fetchone()["c"]
    finally:
        conn.close()
    return {
        "ok": True,
        "db_path": str(db_path),
        "counts": {
            "pokemon_forms": pokemon_count,
            "meta_snapshots": snapshot_count,
            "guide_articles": guide_count,
            "team_builds": team_count,
            "battle_reviews": review_count,
            "team_notes": note_count,
        },
    }


@app.get("/api/search")
def api_search(q: str = Query("", min_length=0), limit: int = Query(20, ge=1, le=100)) -> dict[str, Any]:
    conn = db_connect()
    try:
        results = list_pokemon_search_results(conn, q, limit=limit) if q.strip() else []
        return {"query": q, "results": results}
    finally:
        conn.close()


@app.get("/api/suggest")
def api_suggest(q: str = Query("", min_length=0), limit: int = Query(8, ge=1, le=20)) -> dict[str, Any]:
    conn = db_connect()
    try:
        results = list_pokemon_name_prefix_results(conn, q, limit=limit) if q.strip() else []
        return {"query": q, "results": results}
    finally:
        conn.close()


@app.get("/api/battle-pokemon/{identifier}")
def api_battle_pokemon(identifier: str) -> dict[str, Any]:
    return get_battle_pokemon_payload(identifier)


@app.get("/api/battle-team/{team_slug}")
def api_battle_team(team_slug: str) -> dict[str, Any]:
    return get_battle_team_payload(team_slug)


@app.get("/api/pokemon/{identifier}")
def api_pokemon(identifier: str, format_code: str | None = None) -> dict[str, Any]:
    return get_pokemon_payload(identifier, format_code=format_code)


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    conn = db_connect()
    try:
        counts = {
            "team_builds": conn.execute("SELECT COUNT(*) AS c FROM team_builds").fetchone()["c"],
            "battle_reviews": conn.execute(
                "SELECT COUNT(*) AS c FROM team_build_documents WHERE document_type = 'battle_review'"
            ).fetchone()["c"],
            "team_notes": conn.execute(
                "SELECT COUNT(*) AS c FROM team_build_documents WHERE document_type IN ('cumulative_notes', 'matchup_memo', 'note')"
            ).fetchone()["c"],
            "pokemon_forms": conn.execute("SELECT COUNT(*) AS c FROM pokemon_forms").fetchone()["c"],
            "guide_articles": conn.execute("SELECT COUNT(*) AS c FROM guide_articles").fetchone()["c"],
            "meta_snapshots": conn.execute("SELECT COUNT(*) AS c FROM meta_snapshots").fetchone()["c"],
        }
        teams = list_team_builds(conn)
        recent_reviews = list_recent_team_documents(conn, document_type="battle_review", limit=6)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request=request,
        name="battle.html",
        context={
            "title": BOARD_TITLE,
            "counts": counts,
            "teams": teams,
            "recent_reviews": recent_reviews,
        },
    )


@app.get("/teams", response_class=HTMLResponse)
def teams_index(request: Request):
    return index(request)


@app.get("/battle", response_class=HTMLResponse)
def battle_view(request: Request):
    conn = db_connect()
    try:
        counts = {
            "pokemon_forms": conn.execute("SELECT COUNT(*) AS c FROM pokemon_forms").fetchone()["c"],
            "guide_builds": conn.execute("SELECT COUNT(*) AS c FROM guide_builds").fetchone()["c"],
            "meta_snapshots": conn.execute("SELECT COUNT(*) AS c FROM meta_snapshots").fetchone()["c"],
            "team_builds": conn.execute("SELECT COUNT(*) AS c FROM team_builds").fetchone()["c"],
        }
        teams = list_team_builds(conn)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request=request,
        name="battle_view.html",
        context={
            "title": BATTLE_VIEW_TITLE,
            "counts": counts,
            "teams": teams,
            "body_class": "battle-body",
        },
    )


@app.get("/reference-image", response_class=HTMLResponse)
def reference_image(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="reference_image.html",
        context={
            "title": REFERENCE_IMAGE_TITLE,
            "image_url": REFERENCE_IMAGE_URL,
        },
    )


@app.get("/lookup", response_class=HTMLResponse)
def lookup(request: Request, q: str = ""):
    conn = db_connect()
    try:
        results = list_pokemon_search_results(conn, q, limit=20) if q.strip() else []
        counts = {
            "pokemon_forms": conn.execute("SELECT COUNT(*) AS c FROM pokemon_forms").fetchone()["c"],
            "meta_snapshots": conn.execute("SELECT COUNT(*) AS c FROM meta_snapshots").fetchone()["c"],
            "guide_articles": conn.execute("SELECT COUNT(*) AS c FROM guide_articles").fetchone()["c"],
        }
    finally:
        conn.close()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "title": APP_TITLE,
            "query": q,
            "results": results,
            "counts": counts,
        },
    )


@app.get("/teams/{team_slug}", response_class=HTMLResponse)
def team_detail(request: Request, team_slug: str):
    conn = db_connect()
    try:
        team = get_team_build(conn, team_slug)
        if team is None:
            raise HTTPException(status_code=404, detail="構築が見つかりません")
        members = list_team_build_members(conn, int(team["id"]))
        documents = list_team_build_documents(conn, int(team["id"]))
    finally:
        conn.close()

    battle_member_ids = [
        str(member["pokemon_form_id"])
        for member in members
        if member.get("pokemon_form_id") is not None
    ]
    battle_view_href = None
    if battle_member_ids:
        battle_view_href = f"{request.url_for('battle_view')}?ids={','.join(battle_member_ids)}&replace=1"

    battle_reviews = [doc for doc in documents if doc["document_type"] == "battle_review"]
    note_documents = [
        doc for doc in documents if doc["document_type"] in {"cumulative_notes", "matchup_memo", "note"}
    ]
    recurring_issues = dedupe_highlights(
        [
            *[item for doc in note_documents for item in doc["issues"]],
            *[item for doc in battle_reviews[:3] for item in doc["issues"]],
        ],
        limit=6,
    )
    improvement_notes = dedupe_highlights(
        [
            *[item for doc in note_documents for item in doc["improvements"]],
            *[item for doc in battle_reviews[:3] for item in doc["improvements"]],
        ],
        limit=6,
    )
    return templates.TemplateResponse(
        request=request,
        name="team_detail.html",
        context={
            "title": team["name"],
            "team": team,
            "members": members,
            "battle_view_href": battle_view_href,
            "battle_member_count": len(battle_member_ids),
            "battle_reviews": battle_reviews,
            "note_documents": note_documents,
            "recurring_issues": recurring_issues,
            "improvement_notes": improvement_notes,
        },
    )


@app.get("/teams/{team_slug}/documents/{document_slug}", response_class=HTMLResponse)
def team_document_detail(request: Request, team_slug: str, document_slug: str):
    conn = db_connect()
    try:
        team = get_team_build(conn, team_slug)
        if team is None:
            raise HTTPException(status_code=404, detail="構築が見つかりません")
        document = get_team_build_document(conn, int(team["id"]), document_slug)
        if document is None:
            raise HTTPException(status_code=404, detail="ドキュメントが見つかりません")
    finally:
        conn.close()

    return templates.TemplateResponse(
        request=request,
        name="team_document_detail.html",
        context={
            "title": document["title"],
            "team": team,
            "document": document,
        },
    )


@app.get("/pokemon/{identifier}", response_class=HTMLResponse)
def pokemon_detail(request: Request, identifier: str, format_code: str | None = None):
    payload = get_pokemon_payload(identifier, format_code=format_code)
    return templates.TemplateResponse(
        request=request,
        name="pokemon_detail.html",
        context={
            "title": payload["pokemon"].get("display_name_ja") or payload["pokemon"]["name_ja"],
            "payload": payload,
            "format_code": format_code,
        },
    )


@app.get("/guides/{guide_article_id}", response_class=HTMLResponse)
def guide_detail(request: Request, guide_article_id: int):
    payload = get_guide_payload(guide_article_id)
    article = payload["article"]
    title_name = article["name_ja"] or article["pokemon_name_raw"]
    return templates.TemplateResponse(
        request=request,
        name="guide_detail.html",
        context={
            "title": f"{title_name} のローカルガイド",
            "payload": payload,
        },
    )

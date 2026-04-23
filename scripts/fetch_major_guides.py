#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from pokechamp_db.db import connect, save_raw_document  # noqa: E402
from pokechamp_db.guide_store import replace_guide_builds, upsert_guide_article  # noqa: E402
from pokechamp_db.http import CachedHttpClient  # noqa: E402
from pokechamp_db.parsers.altema_build import parse_altema_article  # noqa: E402
from pokechamp_db.parsers.game8_build import parse_game8_article  # noqa: E402
from pokechamp_db.parsers.gamewith_build import parse_gamewith_article  # noqa: E402

DISCOVERY_URLS = {
    "gamewith": "https://gamewith.jp/pokemon-champions/554146",
    "game8": "https://game8.co/games/Pokemon-Champions/archives/592129",
    "altema": "https://altema.jp/pokemonchampions/",
}

GAMEWITH_EXTRA_ARTICLE_URLS = {
    "スターミー": "https://gamewith.jp/pokemon-champions/557345",
}

SOURCE_PARSERS = {
    "gamewith": parse_gamewith_article,
    "game8": parse_game8_article,
    "altema": parse_altema_article,
}

PARSER_VERSIONS = {
    "gamewith": "gamewith_build.py:v2",
    "game8": "game8_build.py:v1",
    "altema": "altema_build.py:v1",
}

GAMEWITH_API_BASE = "https://pokemon-champions.gamewith.workers.dev"
GAMEWITH_MASTER_BASE = "https://firebasestorage.googleapis.com/v0/b/walkthrough-tool.appspot.com/o/pokemon-champions%2Fmaster%2F"
GAMEWITH_MASTER_URLS = {
    "abilities": f"{GAMEWITH_MASTER_BASE}abilities.json?alt=media",
    "items": f"{GAMEWITH_MASTER_BASE}items.json?alt=media",
    "moves": f"{GAMEWITH_MASTER_BASE}moves.json?alt=media",
}
GAMEWITH_NATURES = {
    "1": "さみしがり",
    "2": "いじっぱり",
    "3": "やんちゃ",
    "4": "ゆうかん",
    "5": "ずぶとい",
    "6": "わんぱく",
    "7": "のうてんき",
    "8": "のんき",
    "9": "ひかえめ",
    "10": "おっとり",
    "11": "うっかりや",
    "12": "れいせい",
    "13": "おだやか",
    "14": "おとなしい",
    "15": "しんちょう",
    "16": "なまいき",
    "17": "おくびょう",
    "18": "せっかち",
    "19": "ようき",
    "20": "むじゃき",
    "21": "まじめ",
}
GAMEWITH_EV_LABELS = (
    ("ev_hp", "HP"),
    ("ev_attack", "こうげき"),
    ("ev_defense", "ぼうぎょ"),
    ("ev_sp_attack", "とくこう"),
    ("ev_sp_defense", "とくぼう"),
    ("ev_speed", "すばやさ"),
)


def _clean_text(text: str) -> str:
    return " ".join((text or "").split())


def _has_japanese_text(value: str) -> bool:
    return any(
        ("\u3040" <= ch <= "\u30ff")
        or ("\u3400" <= ch <= "\u4dbf")
        or ("\u4e00" <= ch <= "\u9fff")
        for ch in str(value or "")
    )


def _source_key_for_url(url: str) -> str:
    path = urlparse(url).path.rstrip("/")
    tail = path.rsplit("/", 1)[-1] if path else "index"
    return f"article:{tail}"


def _save_discovery_page(conn, source_code: str, url: str, body: str, content_type: str | None, parser_version: str) -> None:
    save_raw_document(
        conn,
        source_code=source_code,
        source_key="index:guides",
        url=url,
        body=body,
        content_type=content_type,
        parser_version=parser_version,
    )


def _clean_gamewith_markdown(text: str | None) -> str | None:
    lines: list[str] = []
    for raw_line in str(text or "").splitlines():
        line = _clean_text(re.sub(r"^#+\s*", "", raw_line.strip()))
        if line:
            lines.append(line)
    return " / ".join(lines[:4]) if lines else None


def _gamewith_ev_spread_text(payload: dict[str, object]) -> str | None:
    parts: list[str] = []
    for key, label in GAMEWITH_EV_LABELS:
        try:
            amount = int(payload.get(key) or 0)
        except (TypeError, ValueError):
            amount = 0
        if amount > 0:
            parts.append(f"{label}+{amount}")
    return " / ".join(parts) if parts else None


def _load_gamewith_master_maps(client: CachedHttpClient, ttl_minutes: int) -> dict[str, dict[str, str]]:
    return {
        "abilities": {
            str(row.get("ID")): str(row.get("名前"))
            for row in client.get_json(GAMEWITH_MASTER_URLS["abilities"], ttl_minutes=ttl_minutes)
            if row.get("ID") is not None and row.get("名前")
        },
        "items": {
            str(row.get("ID")): str(row.get("名前"))
            for row in client.get_json(GAMEWITH_MASTER_URLS["items"], ttl_minutes=ttl_minutes)
            if row.get("ID") is not None and row.get("名前")
        },
        "moves": {
            str(row.get("ID")): str(row.get("名前"))
            for row in client.get_json(GAMEWITH_MASTER_URLS["moves"], ttl_minutes=ttl_minutes)
            if row.get("ID") is not None and row.get("名前")
        },
        "natures": dict(GAMEWITH_NATURES),
    }


def _enrich_gamewith_article(
    conn,
    *,
    article: dict[str, object],
    client: CachedHttpClient,
    ttl_minutes: int,
    parser_version: str,
) -> dict[str, object]:
    builds = list(article.get("builds", []))
    if not builds:
        return article

    master_maps = _load_gamewith_master_maps(client, ttl_minutes)
    for build in builds:
        build_id = str(build.get("gamewith_build_id") or "").strip()
        if not build_id:
            continue
        api_url = f"{GAMEWITH_API_BASE}/build-posts/{build_id}"
        try:
            response = client.get(api_url, ttl_minutes=ttl_minutes)
            payload = json.loads(response.body)
        except (httpx.HTTPError, json.JSONDecodeError):
            continue

        save_raw_document(
            conn,
            source_code="gamewith",
            source_key=f"build:{build_id}",
            url=api_url,
            body=response.body,
            content_type=response.headers.get("content-type"),
            parser_version=f"build-post:{parser_version}",
        )
        detail = payload.get("data")
        if not isinstance(detail, dict):
            continue

        item_id = str(detail.get("item_id") or "").strip()
        ability_id = str(detail.get("ability_id") or "").strip()
        nature_id = str(detail.get("nature_id") or "").strip()
        move_ids = [
            str(detail.get("move1_id") or "").strip(),
            str(detail.get("move2_id") or "").strip(),
            str(detail.get("move3_id") or "").strip(),
            str(detail.get("move4_id") or "").strip(),
        ]

        build["held_item_text"] = master_maps["items"].get(item_id) or build.get("held_item_text")
        build["ability_text"] = master_maps["abilities"].get(ability_id) or build.get("ability_text")
        build["nature_text"] = master_maps["natures"].get(nature_id) or build.get("nature_text")
        build["ev_spread_text"] = _gamewith_ev_spread_text(detail) or build.get("ev_spread_text")
        build["moves"] = [
            master_maps["moves"][move_id]
            for move_id in move_ids
            if move_id and move_id in master_maps["moves"]
        ] or list(build.get("moves", []))
        build["summary_text"] = build.get("summary_text") or _clean_gamewith_markdown(detail.get("body_lower"))
        build["source_anchor"] = build.get("source_anchor") or build.get("gamewith_detail_article_id") or build_id

    article["builds"] = builds
    return article


def discover_gamewith_articles(client: CachedHttpClient, local_names_ja: set[str], ttl_minutes: int) -> tuple[dict[str, str], object]:
    response = client.get(DISCOVERY_URLS["gamewith"], ttl_minutes=ttl_minutes)
    soup = BeautifulSoup(response.body, "lxml")
    discovered: dict[str, str] = {}
    for li in soup.select("ol.w-custom-list.builds.card li[data-name]"):
        pokemon_name = _clean_text(str(li.get("data-name") or ""))
        if not pokemon_name or pokemon_name not in local_names_ja:
            continue
        anchor = li.select_one("a[href]")
        if anchor is None or not anchor.get("href"):
            continue
        article_url = urljoin(response.url, str(anchor["href"])).split("#", 1)[0]
        discovered.setdefault(article_url, pokemon_name)
    for pokemon_name, article_url in GAMEWITH_EXTRA_ARTICLE_URLS.items():
        if pokemon_name in local_names_ja:
            discovered.setdefault(article_url, pokemon_name)
    return discovered, response


def discover_game8_articles(client: CachedHttpClient, local_names_en: set[str], ttl_minutes: int) -> tuple[dict[str, str], object]:
    response = client.get(DISCOVERY_URLS["game8"], ttl_minutes=ttl_minutes)
    soup = BeautifulSoup(response.body, "lxml")
    discovered: dict[str, str] = {}
    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"])
        if "/games/Pokemon-Champions/archives/" not in href:
            continue
        article_url = urljoin(response.url, href).split("#", 1)[0]
        if not re.search(r"/archives/\d+$", article_url):
            continue
        text = _clean_text(anchor.get_text(" ", strip=True))
        if not text or text not in local_names_en:
            continue
        discovered.setdefault(article_url, text)
    return discovered, response


def discover_altema_articles(client: CachedHttpClient, local_names_ja: set[str], ttl_minutes: int) -> tuple[dict[str, str], object]:
    response = client.get(DISCOVERY_URLS["altema"], ttl_minutes=ttl_minutes)
    soup = BeautifulSoup(response.body, "lxml")
    discovered: dict[str, str] = {}
    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"])
        if not re.search(r"/pokemonchampions/[^/?#]+-ikuseiron(?:$|[?#])", href):
            continue
        article_url = urljoin(response.url, href).split("?", 1)[0].split("#", 1)[0]
        text = _clean_text(anchor.get_text(" ", strip=True))
        if not text:
            image = anchor.find("img", alt=True)
            if image is not None:
                text = _clean_text(str(image.get("alt") or ""))
        if text.endswith("の育成論と対策"):
            text = text[: -len("の育成論と対策")]
        if not text or text not in local_names_ja:
            continue
        discovered.setdefault(article_url, text)
    return discovered, response


def fetch_source_articles(
    conn,
    *,
    source_code: str,
    urls: dict[str, str],
    client: CachedHttpClient,
    ttl_minutes: int,
) -> int:
    parser = SOURCE_PARSERS[source_code]
    parser_version = PARSER_VERSIONS[source_code]
    inserted_articles = 0
    for article_url in sorted(urls.keys()):
        try:
            response = client.get(article_url, ttl_minutes=ttl_minutes)
        except httpx.HTTPError:
            continue
        save_raw_document(
            conn,
            source_code=source_code,
            source_key=_source_key_for_url(article_url),
            url=article_url,
            body=response.body,
            content_type=response.headers.get("content-type"),
            parser_version=parser_version,
        )
        article = parser(response.body, article_url)
        if source_code == "gamewith":
            article = _enrich_gamewith_article(
                conn,
                article=article,
                client=client,
                ttl_minutes=ttl_minutes,
                parser_version=parser_version,
            )
        builds = list(article.get("builds", []))
        if not builds:
            conn.execute("DELETE FROM guide_articles WHERE source_url = ?", (article_url,))
            conn.commit()
            continue
        article_id, pokemon_form_id = upsert_guide_article(conn, source_code, article)
        replace_guide_builds(
            conn,
            article_id=article_id,
            pokemon_form_id=pokemon_form_id,
            pokemon_name_raw=str(article["pokemon_name_raw"]),
            builds=builds,
        )
        conn.commit()
        inserted_articles += 1
    return inserted_articles


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch major Pokémon Champions guide articles from multiple sources.")
    parser.add_argument("--db", default="data/pokemon_champions.db")
    parser.add_argument("--cache-dir", default=".cache/guides")
    parser.add_argument("--ttl-minutes", type=int, default=1440)
    parser.add_argument("--sources", default="gamewith,game8,altema", help="Comma-separated source codes")
    parser.add_argument("--pokemon", action="append", default=[], help="Limit to specific local Pokemon names, may be repeated")
    args = parser.parse_args()

    source_codes = [code.strip() for code in args.sources.split(",") if code.strip()]
    if not source_codes:
        raise SystemExit("No sources selected")

    conn = connect(PROJECT_ROOT / args.db)
    client = CachedHttpClient(cache_dir=PROJECT_ROOT / args.cache_dir)

    rows = conn.execute("SELECT name_ja, name_en FROM pokemon_forms").fetchall()
    local_name_ja = {str(row["name_ja"]) for row in rows if row["name_ja"]}
    local_name_en = {str(row["name_en"]) for row in rows if row["name_en"]}
    alias_rows = conn.execute("SELECT alias_text FROM pokemon_aliases").fetchall()
    for row in alias_rows:
        alias_text = str(row["alias_text"] or "").strip()
        if not alias_text:
            continue
        if _has_japanese_text(alias_text):
            local_name_ja.add(alias_text)
        else:
            local_name_en.add(alias_text)

    if args.pokemon:
        wanted = {name.strip() for name in args.pokemon if name.strip()}
        local_name_ja &= wanted
        local_name_en &= wanted
        local_name_en |= {
            str(row["name_en"])
            for row in rows
            if row["name_ja"] in wanted and row["name_en"]
        }

    discoveries: dict[str, dict[str, str]] = {}

    for source_code in source_codes:
        if source_code == "gamewith":
            urls, response = discover_gamewith_articles(client, local_name_ja, args.ttl_minutes)
        elif source_code == "game8":
            urls, response = discover_game8_articles(client, local_name_en, args.ttl_minutes)
        elif source_code == "altema":
            urls, response = discover_altema_articles(client, local_name_ja, args.ttl_minutes)
        else:
            raise SystemExit(f"Unknown source code: {source_code}")

        _save_discovery_page(
            conn,
            source_code,
            DISCOVERY_URLS[source_code],
            response.body,
            response.headers.get("content-type"),
            f"discover:{PARSER_VERSIONS[source_code]}",
        )
        conn.commit()
        discoveries[source_code] = urls

    inserted_counts: dict[str, int] = {}
    for source_code in source_codes:
        inserted_counts[source_code] = fetch_source_articles(
            conn,
            source_code=source_code,
            urls=discoveries[source_code],
            client=client,
            ttl_minutes=args.ttl_minutes,
        )

    coverage_rows = conn.execute(
        """
        SELECT COALESCE(pf.name_ja, ga.pokemon_name_raw) AS pokemon_name,
               COUNT(DISTINCT s.code) AS source_count
        FROM guide_articles ga
        JOIN sources s ON s.id = ga.source_id
        LEFT JOIN pokemon_forms pf ON pf.id = ga.pokemon_form_id
        WHERE s.code IN ({placeholders})
        GROUP BY COALESCE(pf.name_ja, ga.pokemon_name_raw)
        ORDER BY source_count DESC, pokemon_name ASC
        """.format(placeholders=",".join("?" for _ in source_codes)),
        tuple(source_codes),
    ).fetchall()
    conn.close()

    print("Saved major guide articles:")
    for source_code in source_codes:
        print(f"  {source_code}: discovered={len(discoveries[source_code])} saved={inserted_counts[source_code]}")
    if coverage_rows:
        at_least_one = sum(1 for row in coverage_rows if int(row["source_count"]) >= 1)
        at_least_two = sum(1 for row in coverage_rows if int(row["source_count"]) >= 2)
        at_least_three = sum(1 for row in coverage_rows if int(row["source_count"]) >= 3)
        print(f"  coverage: >=1 source={at_least_one}, >=2 sources={at_least_two}, >=3 sources={at_least_three}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

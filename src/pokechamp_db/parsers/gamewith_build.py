from __future__ import annotations

import json
import re
from typing import Any

from bs4 import BeautifulSoup

GAMEWITH_BUILD_SECTION_CLASS = "gmf-pokemon-champions-build"


def _clean_text(text: str) -> str:
    return " ".join((text or "").split())


def _parse_json_ld(soup: BeautifulSoup) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = (script.string or script.get_text() or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(data, list):
            payloads.extend(item for item in data if isinstance(item, dict))
        elif isinstance(data, dict):
            payloads.append(data)
    return payloads


def _extract_title(soup: BeautifulSoup) -> str:
    heading = soup.find("h1")
    if heading is not None:
        text = _clean_text(heading.get_text(" ", strip=True))
        if text:
            return text
    meta = soup.find("meta", attrs={"property": "og:title"}) or soup.find("meta", attrs={"name": "twitter:title"})
    if meta is not None and meta.get("content"):
        return _clean_text(str(meta["content"]))
    return "GameWith Article"


def _extract_updated_at(soup: BeautifulSoup) -> str | None:
    time_tag = soup.select_one("time[datetime]")
    if time_tag is not None and time_tag.get("datetime"):
        return str(time_tag["datetime"]).strip()
    for payload in _parse_json_ld(soup):
        date_modified = payload.get("dateModified") or payload.get("datePublished")
        if isinstance(date_modified, str) and date_modified.strip():
            return date_modified.strip()
    return None


def _extract_pokemon_name(article_title: str) -> str:
    title = _clean_text(article_title)
    match = re.search(r"】\s*(.*?)の育成論と対策", title)
    if match:
        return match.group(1).strip()
    match = re.search(r"^(.*?)の育成論と対策", title)
    if match:
        return match.group(1).strip()
    return title


def _extract_meta_description(soup: BeautifulSoup) -> str | None:
    meta = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", attrs={"property": "og:description"})
    if meta is None or not meta.get("content"):
        return None
    return _clean_text(str(meta["content"]))


def _next_paragraph(start_tag: Any, stop_names: set[str] | None = None) -> str | None:
    stop_names = stop_names or {"h2", "h3", "h4"}
    sibling = start_tag.find_next_sibling()
    while sibling is not None and sibling.name not in stop_names:
        if sibling.name == "p":
            text = _clean_text(sibling.get_text(" ", strip=True))
            if text:
                return text
        sibling = sibling.find_next_sibling()
    return None


def _next_build_embed(start_tag: Any) -> Any | None:
    sibling = start_tag.find_next_sibling()
    while sibling is not None and sibling.name not in {"h2", "h3"}:
        if GAMEWITH_BUILD_SECTION_CLASS in (sibling.get("class") or []):
            return sibling
        sibling = sibling.find_next_sibling()
    return None


def _regex_first(text: str | None, patterns: list[str]) -> str | None:
    base = text or ""
    for pattern in patterns:
        match = re.search(pattern, base)
        if match:
            return match.group(1).strip()
    return None


def _compact_value(value: str | None, max_length: int) -> str | None:
    text = _clean_text(value or "")
    if not text or len(text) > max_length:
        return None
    return text


def _extract_checks_text(section_heading: Any) -> str | None:
    items: list[str] = []
    current_subheading: str | None = None
    sibling = section_heading.find_next_sibling()
    while sibling is not None:
        if sibling.name == "h2":
            break
        if sibling.name == "h3":
            current_subheading = _clean_text(sibling.get_text(" ", strip=True))
        elif sibling.name == "p":
            paragraph = _clean_text(sibling.get_text(" ", strip=True))
            if paragraph:
                if current_subheading:
                    items.append(f"{current_subheading}: {paragraph}")
                    current_subheading = None
                else:
                    items.append(paragraph)
        sibling = sibling.find_next_sibling()
    return " / ".join(items[:3]) if items else None


def _extract_eval_points(root: Any, pokemon_name_raw: str) -> tuple[str | None, str | None]:
    heading = root.find("h3", string=lambda value: _clean_text(value or "") == f"{pokemon_name_raw}の評価")
    if heading is None:
        return None, None
    sibling = heading.find_next_sibling("div")
    if sibling is None:
        return None, None
    text = _clean_text(sibling.get_text(" ", strip=True))
    match = re.search(r"強い点\s*(.*?)\s*弱い点\s*(.*)", text)
    if not match:
        return None, None
    strengths = match.group(1).replace("・", " ").strip()
    weaknesses = match.group(2).replace("・", " ").strip()
    return strengths or None, weaknesses or None


def extract_gamewith_sections(html: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "lxml")
    root = soup.select_one("#article-body") or soup.body
    if root is None:
        return []

    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for tag in root.find_all(["h2", "h3", "h4", "p"]):
        text = _clean_text(tag.get_text(" ", strip=True))
        if not text:
            continue
        if tag.name == "h2":
            current = {"title": text, "items": []}
            sections.append(current)
            continue
        if current is None:
            continue
        if tag.name in {"h3", "h4"}:
            current["items"].append({"kind": "subheading", "text": text})
            continue
        if tag.name == "p":
            current["items"].append({"kind": "paragraph", "text": text})

    return [section for section in sections if section["items"]]


def parse_gamewith_article(html: str, source_url: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "lxml")
    root = soup.select_one("#article-body") or soup.body
    if root is None:
        raise ValueError("GameWith article body not found")

    article_title = _extract_title(soup)
    pokemon_name_raw = _extract_pokemon_name(article_title)
    summary_text = None
    sub_info = root.select_one("p.sub-info")
    if sub_info is not None:
        summary_text = _clean_text(sub_info.get_text(" ", strip=True))
    if not summary_text:
        summary_text = _extract_meta_description(soup)

    strengths_text, weaknesses_text = _extract_eval_points(root, pokemon_name_raw)

    checks_text = None
    for tag in root.find_all("h2"):
        heading = _clean_text(tag.get_text(" ", strip=True))
        if heading == f"{pokemon_name_raw}の対策":
            checks_text = _extract_checks_text(tag)
            break

    builds: list[dict[str, Any]] = []
    for tag in root.find_all("h2"):
        heading = _clean_text(tag.get_text(" ", strip=True))
        if heading in {f"{pokemon_name_raw}の育成論一覧", f"{pokemon_name_raw}の対策", f"{pokemon_name_raw}の種族値・特性・弱点"}:
            continue
        if not heading.endswith("の育成論"):
            continue
        build_name = heading[: -len("の育成論")].strip()
        description = _next_paragraph(tag)
        build_embed = _next_build_embed(tag)
        held_item_text = _compact_value(
            _regex_first(description, [r"持ち物[はでを]?「?([^」」、。\s]+)", r"持ち物の([^、。\s]+)"]),
            max_length=12,
        )
        nature_text = _compact_value(
            _regex_first(description, [r"性格[はでを]?「?([^」」、。\s]+)"]),
            max_length=8,
        )
        ability_text = _compact_value(
            _regex_first(description, [r"特性[「『]?([^」』、。\s]+)", r"特性([^、。\s]+)"]),
            max_length=12,
        )
        builds.append(
            {
                "build_name": build_name,
                "held_item_text": held_item_text,
                "nature_text": nature_text,
                "ev_spread_text": None,
                "ability_text": ability_text,
                "moves": [],
                "summary_text": description,
                "stats_text": None,
                "source_anchor": tag.get("id"),
                "gamewith_build_id": str(build_embed.get("data-build-id") or "").strip() if build_embed is not None else None,
                "gamewith_detail_article_id": str(build_embed.get("data-detail-article-id") or "").strip() if build_embed is not None else None,
            }
        )

    return {
        "pokemon_name_raw": pokemon_name_raw,
        "article_title": article_title,
        "source_url": source_url,
        "updated_at": _extract_updated_at(soup),
        "summary_text": summary_text,
        "strengths_text": strengths_text,
        "weaknesses_text": weaknesses_text,
        "checks_text": checks_text,
        "builds": builds,
        "sections": extract_gamewith_sections(html),
    }

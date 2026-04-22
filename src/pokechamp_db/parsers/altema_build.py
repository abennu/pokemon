from __future__ import annotations

import json
import re
from typing import Any

from bs4 import BeautifulSoup

STAT_LABELS = {
    "HP": "HP",
    "攻撃": "こうげき",
    "防御": "ぼうぎょ",
    "特攻": "とくこう",
    "特防": "とくぼう",
    "素早": "すばやさ",
}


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
    meta = soup.find("meta", attrs={"property": "og:title"})
    if meta is not None and meta.get("content"):
        return _clean_text(str(meta["content"]))
    return "アルテマ記事"


def _extract_updated_at(soup: BeautifulSoup) -> str | None:
    time_tag = soup.find("time", attrs={"datetime": True}) or soup.find(attrs={"itemprop": "dateModified"})
    if time_tag is not None:
        if time_tag.get("datetime"):
            return str(time_tag["datetime"]).strip()
        text = _clean_text(time_tag.get_text(" ", strip=True))
        if text:
            return text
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


def _extract_root(soup: BeautifulSoup) -> Any:
    return soup.select_one("#article-main") or soup.select_one("#main") or soup.body


def _extract_check_items(cell: Any) -> list[str]:
    items: list[str] = []
    current: list[str] = []
    for chunk in cell.stripped_strings:
        text = _clean_text(str(chunk))
        if not text:
            continue
        if text == "✓":
            if current:
                items.append(" ".join(current).strip())
                current = []
            continue
        current.append(text)
    if current:
        items.append(" ".join(current).strip())
    return [item for item in items if item]


def _extract_strengths_and_weaknesses(root: Any, pokemon_name_raw: str) -> tuple[str | None, str | None]:
    heading = root.find(["h2", "h3"], string=lambda value: _clean_text(value or "") == f"{pokemon_name_raw}の強い点と弱い点")
    if heading is None:
        return None, None
    table = heading.find_next("table")
    if table is None:
        return None, None
    rows = table.find_all("tr")
    strengths = None
    weaknesses = None
    if len(rows) >= 2:
        cells = rows[1].find_all(["th", "td"])
        if cells:
            values = _extract_check_items(cells[-1])
            if values:
                strengths = " / ".join(values[:4])
    if len(rows) >= 3:
        cells = rows[2].find_all(["th", "td"])
        if cells:
            values = _extract_check_items(cells[-1])
            if values:
                weaknesses = " / ".join(values[:4])
    return strengths, weaknesses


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


def _normalize_build_name(heading: str, pokemon_name_raw: str) -> str:
    match = re.match(rf"^(.*?)の{re.escape(pokemon_name_raw)}育成論$", heading)
    if match:
        return match.group(1).strip()
    return heading


def _parse_build_table(table: Any) -> dict[str, Any]:
    rows: list[list[str]] = []
    for tr in table.find_all("tr"):
        cells = [_clean_text(cell.get_text(" ", strip=True)) for cell in tr.find_all(["th", "td"])]
        if any(cells):
            rows.append(cells)

    ability_text = None
    nature_text = None
    held_item_text = None
    stat_headers: list[str] = []
    stats_parts: list[str] = []
    ev_parts: list[str] = []
    moves: list[str] = []

    for cells in rows:
        label = cells[0]
        values = [value for value in cells[1:] if value]
        if not label and len(cells) >= 3 and cells[1] in {"特性", "性格", "もちもの", "役割", "技構成"}:
            label = cells[1]
            values = [value for value in cells[2:] if value]
        if label == "特性" and values:
            ability_text = values[-1]
        elif label == "性格" and values:
            nature_text = values[-1]
        elif label == "もちもの" and values:
            held_item_text = values[-1]
        elif label == "ステータス":
            stat_headers = [STAT_LABELS.get(value, value) for value in values]
        elif label == "実数値" and stat_headers:
            stats_parts = [
                f"{stat_label}{value}"
                for stat_label, value in zip(stat_headers, values)
                if value and value != "-"
            ]
        elif label == "能力ポイント" and stat_headers:
            ev_parts = [
                f"{stat_label}+{value}"
                for stat_label, value in zip(stat_headers, values)
                if value and value not in {"-", "0"}
            ]
        elif label == "技構成":
            moves.extend(value for value in values if value not in {"-", "技構成"})
        elif not label and moves:
            moves.extend(value for value in values if value not in {"-", "技構成"})

    return {
        "held_item_text": held_item_text,
        "nature_text": nature_text,
        "ev_spread_text": " / ".join(ev_parts) if ev_parts else None,
        "ability_text": ability_text,
        "moves": moves[:4],
        "stats_text": " / ".join(stats_parts) if stats_parts else None,
    }


def extract_altema_sections(html: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "lxml")
    root = _extract_root(soup)
    if root is None:
        return []

    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    skip_titles = {
        "ポケモンチャンピオンズの注目記事",
        "書き込み",
    }
    for tag in root.find_all(["h2", "h3", "h4", "p"]):
        text = _clean_text(tag.get_text(" ", strip=True))
        if not text:
            continue
        if tag.name == "h2":
            if text in skip_titles:
                current = None
                continue
            current = {"title": text, "items": []}
            sections.append(current)
            continue
        if current is None:
            continue
        if current["title"] in skip_titles:
            continue
        if tag.name in {"h3", "h4"}:
            current["items"].append({"kind": "subheading", "text": text})
            continue
        if tag.name == "p":
            current["items"].append({"kind": "paragraph", "text": text})

    return [
        section
        for section in sections
        if section["items"] and section["title"] not in skip_titles
    ]


def parse_altema_article(html: str, source_url: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "lxml")
    root = _extract_root(soup)
    if root is None:
        raise ValueError("Altema article body not found")

    article_title = _extract_title(soup)
    pokemon_name_raw = _extract_pokemon_name(article_title)
    summary_text = _extract_meta_description(soup)
    strengths_text, weaknesses_text = _extract_strengths_and_weaknesses(root, pokemon_name_raw)

    checks_text = None
    for tag in root.find_all("h2"):
        heading = _clean_text(tag.get_text(" ", strip=True))
        if heading == f"{pokemon_name_raw}の対策":
            checks_text = _extract_checks_text(tag)
            break

    builds: list[dict[str, Any]] = []
    for tag in root.find_all("h2"):
        heading = _clean_text(tag.get_text(" ", strip=True))
        if not heading.endswith("育成論") or pokemon_name_raw not in heading:
            continue
        if heading == f"{pokemon_name_raw}の育成論と対策":
            continue
        table = tag.find_next_sibling("table")
        if table is None:
            continue
        summary_paragraph = None
        sibling = table.find_next_sibling()
        while sibling is not None and sibling.name not in {"h2", "h3"}:
            if sibling.name == "p":
                summary_paragraph = _clean_text(sibling.get_text(" ", strip=True))
                if summary_paragraph:
                    break
            sibling = sibling.find_next_sibling()
        build = _parse_build_table(table)
        build["build_name"] = _normalize_build_name(heading, pokemon_name_raw)
        build["summary_text"] = summary_paragraph
        builds.append(build)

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
        "sections": extract_altema_sections(html),
    }

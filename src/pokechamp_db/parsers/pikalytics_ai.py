from __future__ import annotations

import re
from urllib.parse import urljoin

SECTION_KEYS = {
    "moves": ["moves"],
    "items": ["items"],
    "abilities": ["abilities"],
    "spreads": ["spreads", "ev spreads", "evs", "ev spreads & natures", "recommended ev spreads and natures"],
    "teammates": ["teammates", "partners"],
    "counters": ["counters", "checks", "counters/checks"],
}


def _strip_md(text: str) -> str:
    text = text.strip()
    text = re.sub(r"\[(.*?)\]\((.*?)\)", r"\1", text)
    text = text.replace("`", "")
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"\*(.*?)\*", r"\1", text)
    return text.strip()


def parse_index(markdown: str, base_url: str) -> dict[str, object]:
    data_date = None
    for line in markdown.splitlines():
        if "data date" in line.lower() or "last updated" in line.lower():
            data_date = _strip_md(line.split(":", 1)[-1])
            break

    entries: list[dict[str, str]] = []
    link_pattern = re.compile(r"\[(?P<label>[^\]]+)\]\((?P<url>[^)]+)\)")
    for line in markdown.splitlines():
        match = link_pattern.search(line)
        if not match:
            continue
        label = _strip_md(match.group("label"))
        href = match.group("url")
        if "/ai/pokedex/" not in href:
            continue
        if href.rstrip("/").count("/") < 5:
            continue
        url = urljoin(base_url, href)
        pokemon_slug = url.rstrip("/").rsplit("/", 1)[-1]
        entries.append(
            {
                "display_name": label,
                "pokemon_slug": pokemon_slug,
                "url": url,
            }
        )
    return {"data_date": data_date, "pokemon_entries": entries}


def _parse_pct(text: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
    return float(m.group(1)) if m else None


def _parse_rank(text: str) -> int | None:
    m = re.search(r"#\s*(\d+)", text)
    return int(m.group(1)) if m else None


def _normalize_section_name(raw: str) -> str | None:
    raw_l = raw.strip().lower().rstrip(":")
    for key, aliases in SECTION_KEYS.items():
        if raw_l in aliases:
            return key
    return None


def parse_pokemon_page(markdown: str) -> dict[str, object]:
    result: dict[str, object] = {
        "moves": [],
        "items": [],
        "abilities": [],
        "spreads": [],
        "teammates": [],
        "counters": [],
    }

    lines = markdown.splitlines()
    for line in lines[:20]:
        stripped = line.strip()
        if stripped.startswith("# "):
            result["pokemon_name"] = _strip_md(stripped[2:]).split(" - ")[0].strip()
            break

    for line in lines[:40]:
        low = line.lower()
        if "usage" in low and "%" in low and result.get("usage_pct") is None:
            pct = _parse_pct(line)
            if pct is not None:
                result["usage_pct"] = pct
                result["rank"] = _parse_rank(line)
                break

    current_section: str | None = None
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("##") or line.startswith("###"):
            title = _strip_md(line.lstrip("#").strip())
            current_section = _normalize_section_name(title)
            continue
        if current_section is None:
            continue
        if line.startswith(("-", "*")):
            item_text = _strip_md(line[1:].strip())
        elif re.match(r"^\d+[\).]", line):
            item_text = _strip_md(re.sub(r"^\d+[\).]\s*", "", line))
        else:
            continue

        pct = _parse_pct(item_text)
        record: dict[str, str | float | None] = {}
        if current_section == "spreads":
            nature_match = re.match(r"(?P<nature>[A-Za-z-]+)\s*[:\-]\s*(?P<spread>.*)", item_text)
            if nature_match:
                record["nature"] = nature_match.group("nature")
                record["ev_spread"] = nature_match.group("spread")
            else:
                record["ev_spread"] = item_text
            record["usage_pct"] = pct
        else:
            label = re.split(r"\s+[—\-:]\s+|\(|,\s*usage", item_text, maxsplit=1)[0].strip()
            key_name = {
                "moves": "move",
                "items": "item",
                "abilities": "ability",
                "teammates": "pokemon",
                "counters": "pokemon",
            }[current_section]
            record[key_name] = label
            record["usage_pct"] = pct
        result[current_section].append(record)

    return result

from __future__ import annotations

import re

from bs4 import BeautifulSoup


def _clean_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    text = soup.get_text("\n", strip=True)
    text = re.sub(r"\n{2,}", "\n", text)
    return text


def _extract_snippet(text: str, keywords: list[str], default_title: str, fact_key: str, source_url: str) -> dict[str, str] | None:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for idx, line in enumerate(lines):
        hay = line.lower()
        if all(keyword.lower() in hay for keyword in keywords):
            snippet = line
            if idx + 1 < len(lines) and len(snippet) < 160:
                snippet = f"{snippet} {lines[idx + 1]}".strip()
            return {
                "fact_key": fact_key,
                "title": default_title,
                "fact_text": snippet,
                "source_url": source_url,
            }
    return None


def parse_gameplay_facts(html: str, source_url: str) -> list[dict[str, str]]:
    text = _clean_text(html)
    candidates = [
        (["ranked", "casual", "private"], "Battle modes", "battle-modes"),
        (["single", "double"], "Battle types", "battle-types"),
        (["vp"], "VP system", "vp-system"),
        (["mega"], "Mega Evolution", "mega-evolution"),
        (["regulation"], "Regulations", "regulations"),
        (["roster", "ranch"], "Roster Ranch", "roster-ranch"),
    ]
    facts: list[dict[str, str]] = []
    for keywords, title, key in candidates:
        fact = _extract_snippet(text, keywords, title, key, source_url)
        if fact:
            facts.append(fact)
    return facts


def parse_home_facts(html: str, source_url: str) -> list[dict[str, str]]:
    text = _clean_text(html)
    candidates = [
        (["champions"], "HOME x Champions", "home-champions"),
        (["pokemon", "visit"], "HOME visit rules", "home-visit-rules"),
        (["move", "return"], "HOME return rules", "home-return-rules"),
    ]
    facts: list[dict[str, str]] = []
    for keywords, title, key in candidates:
        fact = _extract_snippet(text, keywords, title, key, source_url)
        if fact:
            facts.append(fact)
    return facts

"""Auto-tagging: ask the LLM which of the already defined tags fit an enhanced prompt."""

from __future__ import annotations

import json
import re
import unicodedata

from .llm import PROMPT_DIR, LlmClient


def tag_prompt() -> str:
    return (PROMPT_DIR / "tag-system.txt").read_text(encoding="utf8").strip()


def parse_tags(text: str, vocabulary: list[str]) -> list[str]:
    """Pull a JSON array out of the LLM reply. Numbers are 1-based positions in the list; names are accepted too."""
    match = re.search(r"\[.*?\]", text, re.DOTALL)
    try:
        items = json.loads(match.group(0)) if match else []
    except ValueError:
        items = re.split(r"[,\n]", match.group(0).strip("[]")) if match else []
    known = {unicodedata.normalize("NFKC", v).casefold(): v for v in vocabulary}
    picked: list[str] = []
    for item in items:
        if isinstance(item, str) and item.strip().isdecimal():
            item = int(item.strip())
        if isinstance(item, int) and not isinstance(item, bool):
            tag = vocabulary[item - 1] if 1 <= item <= len(vocabulary) else None
        elif isinstance(item, str):
            tag = known.get(unicodedata.normalize("NFKC", item.strip().strip("\"'`-• ")).casefold())
        else:
            tag = None
        if tag and tag not in picked:
            picked.append(tag)
    return picked

PAGE_SIZE = 40  # the quantized LLM copes badly with long lists, so show the tags page by page


async def auto_tag(llm: LlmClient, prompt: str, vocabulary: list[str], seed: int = 0, page_size: int = PAGE_SIZE) -> list[str]:
    system = tag_prompt()
    picked: list[str] = []
    for start in range(0, len(vocabulary), page_size):
        page = vocabulary[start:start + page_size]
        listing = "\n".join(f"{i}. {t}" for i, t in enumerate(page, 1))
        user = f"Allowed tags:\n{listing}\n\nDescription:\n{prompt[:4000]}"
        picked += parse_tags(await llm.complete(system, user, seed, temperature=0.0), page)
    return picked
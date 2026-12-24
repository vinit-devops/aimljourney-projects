"""Rule-based compaction, standing in for a model asked to summarise old turns.

It keeps the latest line for each decision and shortens long lines. Both choices lose
information on purpose, because real summaries do too. It does not check who was speaking.
"""

from collections.abc import Sequence

from .contracts import DECISION, Item, Turn


def compact(turns: Sequence[Turn], max_words: int) -> list[Item]:
    latest: dict[str, Item] = {}
    for turn in turns:
        match = DECISION.match(turn.text)
        if not match:
            continue
        words = turn.text.partition(": ")[2].split()
        text = " ".join(words[:max_words])
        latest.pop(match["key"], None)  # Re-insert so the summary stays in order of last change.
        latest[match["key"]] = Item(source="summary", ref=turn.id, tenant=turn.tenant, text=text)
    return list(latest.values())

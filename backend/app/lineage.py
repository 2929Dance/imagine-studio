"""Deciding what a delete removes and what it leaves behind."""
from __future__ import annotations

from dataclasses import dataclass, field

from .db import Database
from .schemas import AssetMeta, JobKind


@dataclass
class DeletePlan:
    doomed: list[AssetMeta]
    reattach: dict[str, str | None] = field(default_factory=dict)  # surviving asset id -> its new source_asset_id


async def plan_delete(db: Database, ids: list[str]) -> DeletePlan:
    """Deleting an image takes everything under it (videos, edits, their post-processed copies).
    Deleting a video takes only itself: what was derived from it (remixes, post-processed copies)
    moves up to the deleted video's own source, so it is not lost with the original."""
    found: dict[str, AssetMeta] = {}
    for i in dict.fromkeys(ids):
        if (m := await db.get_asset(i)) is not None:
            found[m.id] = m
    expanded: set[str] = set()
    level = [i for i, m in found.items() if m.kind is not JobKind.video]
    while level:
        expanded.update(level)
        kids = await db.list_children(level)
        found.update({k.id: k for k in kids})
        level = [k.id for k in kids if k.id not in expanded]

    videos = [m.id for m in found.values() if m.kind is JobKind.video and m.id not in expanded]
    reattach: dict[str, str | None] = {}
    for kid in await db.list_children(videos):
        if kid.id in found:
            continue
        up = kid.source_asset_id
        while up in found:
            up = found[up].source_asset_id
        reattach[kid.id] = up
    return DeletePlan(list(found.values()), reattach)
